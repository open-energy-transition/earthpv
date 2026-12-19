#!/usr/bin/env python
"""roofrank, Germany: a sub-floor PV level from randomly drawn roofs mapped in JOSM on the
Laender's open orthophotos, checked against a register the estimate never sees.

Plan and reasoning: `docs/issues/roofrank-germany-test-plan.md` (open question 27). This script
is Phases 0-3 of it. In one paragraph: every VIDA footprint in Germany (27.9M, each with a
roofclf score) is the frame; a stratified random sample of them (Land x roof size x score) is
mapped in JOSM, each PV array traced into OpenStreetMap; the stratified expansion estimator turns
the traced area into a national and per-Land total with a Rao-Wu bootstrap interval; only then
is the register (MaStR) opened, read at each Gemeinde's orthophoto flight date, and compared.

**Estimand.** Rooftop PV in arrays of at most 400 m2 (72 kWp at 0.18 kWp/m2) on roofs of ANY
size, at the imagery date. That matches MaStR's `Gebaeudesolaranlage` units of at most 72 kWp
directly, including the small units on large barns a "roofs below 400 m2" frame would miss.

**The seal.** `estimate` reads no register data. `evaluate` is the only reader of
`data/roofrank_germany/sealed/`, and it refuses to run unless the estimate it is handed matches
the hash `estimate` appended to `results/germany_roofrank/seal.log`. Two register reads are
outside the estimate by design: `design` uses Land unit counts to size the sample (a design
choice; the estimator is unbiased whatever the allocation), and `draw` hides register units of
30-72 kWp with coordinates among the roofs as reviewer controls, which the estimate excludes.

Subcommands, in order (all paths default to the layout below):

    pixi run python scripts/roofrank_germany.py truth          # register -> sealed tables + control pool
    pixi run python scripts/roofrank_germany.py frame          # 27.9M footprints -> frame.parquet (~20 min)
    pixi run python scripts/roofrank_germany.py imagery-dates  # flight date per Gemeinde from configs/roofrank/
    pixi run python scripts/roofrank_germany.py design         # sample size for the target, allocation
    pixi run python scripts/roofrank_germany.py draw           # sample + hidden controls -> review package
    #   map in JOSM, export the page's verdicts, save the OSM data layer (or pull OSM after upload)
    pixi run python scripts/roofrank_germany.py apply --verdicts <export.csv> --arrays <layer.osm>
    pixi run python scripts/roofrank_germany.py gate           # pilot checks (Gate 1)
    pixi run python scripts/roofrank_germany.py estimate       # frozen, hashed
    pixi run python scripts/roofrank_germany.py evaluate       # opens the register: R1-R4

Data: `data/roofrank_germany/` (symlink to /home). Review package and results:
`results/germany_roofrank/`.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from xml.sax.saxutils import quoteattr

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATA = ROOT / "data" / "roofrank_germany"
SEALED = DATA / "sealed"
OUT = ROOT / "results" / "germany_roofrank"
PROB_DIR = ROOT / "data" / "roofclf_national_germany_prod" / "germany" / "prob"
GRID = ROOT / "data" / "predictions" / "germany" / "density" / "grid.geoparquet"
GEMEINDEN = ROOT / "data" / "calibration" / "vg250_gem.parquet"
MASTR_DB = Path.home() / ".open-MaStR" / "data" / "sqlite" / "open-mastr.db"
MASTR_COUNTS = ROOT / "data" / "calibration" / "mastr_rooftop_counts.parquet"
FRANCE_ROOFS = ROOT / "data" / "roofclf_france" / "buildings.geoparquet"
DOP_CONFIG = ROOT / "configs" / "roofrank" / "germany_dop.yaml"

SEED = 20261121
ARRAY_MAX_M2 = 400.0           # the floor: an array above it is segmentation's, not this estimate's
ARRAY_MAX_KWP = 72.0           # the register's side of the same floor
KWP_PER_M2 = 0.18              # every country without a register uses it: the pass rules use it
KWP_PER_M2_ALT = 0.150         # France's measured constant (open question 6), reported beside it
SIZE_EDGES = (100.0, 200.0, 400.0)          # roof footprint classes <100, 100-200, 200-400, >=400
SIZE_LABELS = ("<100", "100-200", "200-400", ">=400")
SCORE_QUANTILES = (0.50, 0.90)              # national quantiles of p_roofclf -> 3 bins (+ unscored)
DENSITY_EDGES = (60.0, 100.0, 170.0)        # cell bldg/km2, roof-weighted quartiles (2026-11-21)
DENSITY_LABELS = ("<60", "60-100", "100-170", ">=170")
LANDS = {1: "Schleswig-Holstein", 2: "Hamburg", 3: "Niedersachsen", 4: "Bremen",
         5: "Nordrhein-Westfalen", 6: "Hessen", 7: "Rheinland-Pfalz", 8: "Baden-Wuerttemberg",
         9: "Bayern", 10: "Saarland", 11: "Berlin", 12: "Brandenburg",
         13: "Mecklenburg-Vorpommern", 14: "Sachsen", 15: "Sachsen-Anhalt", 16: "Thueringen"}
TARGET_HALF_WIDTH = 0.15       # the plan's national 90% half-width target
TARGET_ROOFS = 2200            # owner, 2026-11-21: map the plan's suggested ~2,200 roofs. The German
#                                design reaches +-15% at ~1,030, so 2,200 buys a tighter national
#                                interval and Land intervals narrow enough for R2 to mean something.
MISSING_ALLOWANCE = 0.10       # unclear or untraceable share expected (Gate 1 re-measures)
RESERVE_FACTOR = 1.35          # roofs drawn beyond the target, in later batches, for re-sizing
STRATUM_MIN = 3                # so a stratum keeps two answers after the expected 10% unclear
LAND_MIN = 100                 # roofs per Land at least: R2 needs Land intervals that can miss
PILOT_N = 300
BATCH_N = 400
CONTROL_SHARE = 0.05           # hidden register controls per batch
CONTROL_KWP = (30.0, 72.0)
CONTROL_LAG_DAYS = 90          # a control must be commissioned this long before the flight
MATCH_BUFFER_M = 3.0           # VIDA footprints and orthophotos disagree by a few metres
MATCH_SHARE = 0.5              # an array belongs to a roof if half of it lies on the buffered roof
N_BOOT = 2000
UTM = 25832                    # ETRS89 / UTM 32N, the German survey CRS
DO_NOT_UPLOAD = "earthpv roofrank task layer, NOT OSM data -- never upload"

# Declared 2026-11-21, before the frame was built or anything drawn. Copied from the plan's
# "Pass rules"; R1 judges capacity, and the count is reported beside it, because several
# register units on one roof make a roof count read low against units (a known bias, not a
# failure of the level).
RULE = {
    "R1_level": "the date-matched register capacity in units <= 72 kWp lies inside the national "
                "90% bootstrap interval of traced array area x 0.18 kWp/m2, and that interval's "
                "half-width is at most 20% of the point estimate",
    "R1b_count": "reported, not judged: PV roofs against register units <= 72 kWp",
    "R2_intervals": "the date-matched truth lies inside the Land's 90% interval in at least 12 "
                    "of 16 Laender (expected 14.4; 11 or fewer has ~2% chance if they are right)",
    "R3_reviewers": "recall on hidden register controls (30-72 kWp, commissioned >= 90 days "
                    "before the flight) is at least 0.9",
    "R4_ranker": "a ranker replaces roof area (G0) for German geography only if its median "
                 "absolute municipal error, levelled by the same survey factor per density band, "
                 "is at least 5 points below G0's",
    "reported": "L2 (France's mapped price borrowed) against L1; epoch gap (truth at the flight "
                "dates vs 2025-09-30); module constant from traced controls; 0.150 kWp/m2",
    "status": "declared 2026-11-21 before any draw",
}

MAPCSS = """\
/* earthpv roofrank task layer. JOSM: Preferences -> Map Paint Styles -> + */
way[earthpv=roofrank_roof] { color: #00e5ff; width: 3; fill-color: #00e5ff; fill-opacity: 0.06;
    text: tag("sample_id"); font-size: 15; text-color: #00e5ff; text-halo-radius: 2;
    text-halo-color: #000000; z-index: 10; }
"""


# --------------------------------------------------------------------------- shared helpers

def size_class(area: np.ndarray) -> np.ndarray:
    return np.searchsorted(np.asarray(SIZE_EDGES), area, side="right").astype(np.int8)


def density_band(d: np.ndarray) -> np.ndarray:
    return np.searchsorted(np.asarray(DENSITY_EDGES), d, side="right").astype(np.int8)


def stratum_id(land, size_c, score_b) -> np.ndarray:
    """Land 1-16 x size 0-3 x score 0-3 (3 = unscored) -> one integer."""
    return (np.asarray(land, np.int32) * 100 + np.asarray(size_c, np.int32) * 10
            + np.asarray(score_b, np.int32))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_frame(columns=None) -> pd.DataFrame:
    path = DATA / "frame.parquet"
    if not path.exists():
        raise SystemExit(f"{path} missing: run `frame` first")
    return pd.read_parquet(path, columns=columns)


def load_dop_config() -> dict:
    import yaml
    if not DOP_CONFIG.exists():
        raise SystemExit(f"{DOP_CONFIG} missing")
    cfg = yaml.safe_load(DOP_CONFIG.read_text())
    lands = {int(k): v for k, v in cfg["lands"].items()}
    missing = sorted(set(LANDS) - set(lands))
    if missing:
        raise SystemExit(f"{DOP_CONFIG}: no entry for Land(s) {missing}")
    return {**cfg, "lands": lands}


# --------------------------------------------------------------------------- truth (sealed)

def cmd_truth(args) -> int:
    """The register as dated events per Gemeinde, sealed, plus the pool of reviewer controls."""
    import sqlite3

    from earthpv.mastr import ROOFTOP_ART

    con = sqlite3.connect(f"file:{args.mastr_db}?mode=ro", uri=True)
    df = pd.read_sql_query(
        """SELECT EinheitMastrNummer AS id, Gemeindeschluessel AS ags, Bruttoleistung AS kw,
                  EinheitBetriebsstatus AS status, Inbetriebnahmedatum AS commissioned,
                  DatumEndgueltigeStilllegung AS decommissioned,
                  Laengengrad AS lon, Breitengrad AS lat
           FROM solar_extended WHERE ArtDerSolaranlage IN ({})""".format(
            ",".join("?" * len(ROOFTOP_ART))), con, params=list(ROOFTOP_ART))
    print(f"{len(df):,} rooftop units read; status: {df.status.value_counts().to_dict()}")
    df["kw"] = pd.to_numeric(df["kw"], errors="coerce")
    on = pd.to_datetime(df["commissioned"], errors="coerce")
    off = pd.to_datetime(df["decommissioned"], errors="coerce")
    # Physically present from commissioning to final decommissioning, whatever the status says
    # (temporarily shut units keep their panels on the roof); planned units have no date.
    ok = on.notna() & df["ags"].notna() & df["kw"].notna() & (df["status"] != "In Planung")
    le = df["kw"] <= ARRAY_MAX_KWP
    ev_on = pd.DataFrame({"ags": df["ags"], "date": on, "dn_le72": le.astype(np.int32),
                          "dkw_le72": df["kw"].where(le, 0.0), "dn_all": 1,
                          "dkw_all": df["kw"]})[ok]
    gone = ok & off.notna()
    ev_off = pd.DataFrame({"ags": df["ags"], "date": off, "dn_le72": -le.astype(np.int32),
                           "dkw_le72": -df["kw"].where(le, 0.0), "dn_all": -1,
                           "dkw_all": -df["kw"]})[gone]
    ev = (pd.concat([ev_on, ev_off]).groupby(["ags", "date"], as_index=False).sum()
          .sort_values(["ags", "date"]))
    ev["ags"] = ev["ags"].astype(str).str.zfill(8)
    SEALED.mkdir(parents=True, exist_ok=True)
    ev.to_parquet(SEALED / "truth_events.parquet", index=False)

    # Sanity check against the table the published pipeline uses (its status rule differs a
    # little: it drops temporarily shut units). These are public 2025-09-30 totals.
    at = ev[ev["date"] <= "2025-09-30"][["dn_le72", "dkw_le72"]].sum()
    ref = pd.read_parquet(MASTR_COUNTS)[["n_le_72", "kw_le_72"]].sum()
    print(f"sanity at 2025-09-30: n_le72 {int(at.dn_le72):,} (published table "
          f"{int(ref.n_le_72):,}), kW_le72 {at.dkw_le72:,.0f} ({ref.kw_le_72:,.0f})")

    lo, hi = CONTROL_KWP
    ctl = ok & off.isna() & (df["status"] == "In Betrieb") & df["kw"].between(lo, hi) \
        & pd.to_numeric(df["lon"], errors="coerce").between(5.5, 15.5) \
        & pd.to_numeric(df["lat"], errors="coerce").between(47.0, 55.2)
    pool = pd.DataFrame({"mastr_id": df["id"], "ags": df["ags"].astype(str).str.zfill(8),
                         "kw": df["kw"], "commissioned": on,
                         "lon": pd.to_numeric(df["lon"], errors="coerce"),
                         "lat": pd.to_numeric(df["lat"], errors="coerce")})[ctl]
    DATA.mkdir(parents=True, exist_ok=True)
    pool.to_parquet(DATA / "controls_pool.parquet", index=False)
    snapshot = str(on.max().date())
    (SEALED / "truth_meta.json").write_text(json.dumps({
        "generated_utc": now_utc(), "mastr_db": str(args.mastr_db),
        "snapshot_max_commissioned": snapshot, "rooftop_art": list(ROOFTOP_ART),
        "units_read": int(len(df)), "units_dated": int(ok.sum()),
        "units_decommissioned": int(gone.sum()), "array_max_kwp": ARRAY_MAX_KWP,
        "presence": "commissioned <= date < final decommissioning; 'In Planung' excluded",
    }, indent=1) + "\n")
    print(f"sealed {len(ev):,} event rows to {SEALED}; {len(pool):,} control candidates "
          f"(30-72 kWp with coordinates); register snapshot {snapshot}")
    return 0


# --------------------------------------------------------------------------- frame

_W: dict = {}


def _frame_init(gem_path: str) -> None:
    import geopandas as gpd
    import shapely

    g = gpd.read_parquet(gem_path)
    _W["tree"] = shapely.STRtree(g.geometry.values)


def _frame_cell(job):
    import pyarrow.parquet as pq
    import shapely

    i, path = job
    cols = ["geometry", "roof_area_m2", "p_roofclf"]
    if not set(cols) <= set(pq.read_schema(path).names):   # a cell with no buildings
        e = np.empty(0)
        return i, e.astype(np.float32), e.astype(np.float32), e, e, e.astype(np.int32)
    t = pq.read_table(path, columns=cols)
    geom = shapely.from_wkb(t.column("geometry").to_numpy())
    pts = shapely.centroid(geom)
    gi = np.full(len(pts), -1, np.int32)
    src, tgt = _W["tree"].query(pts, predicate="within")
    gi[src] = tgt
    miss = np.flatnonzero(gi < 0)
    if len(miss):   # border and coast slivers: nearest Gemeinde within ~500 m
        s2, t2 = _W["tree"].query_nearest(pts[miss], max_distance=0.005)
        gi[miss[s2]] = t2
    xy = shapely.get_coordinates(pts)
    return (i, t.column("roof_area_m2").to_numpy().astype(np.float32),
            t.column("p_roofclf").to_numpy(zero_copy_only=False).astype(np.float32),
            xy[:, 0], xy[:, 1], gi)


def cmd_frame(args) -> int:
    """Every scored footprint with its stratum keys. No register data."""
    from multiprocessing import Pool

    import geopandas as gpd

    grid = pd.read_parquet(GRID, columns=["cell", "bldg_density_km2", "n_buildings"])
    grid = grid.reset_index(drop=True)
    gem = gpd.read_parquet(GEMEINDEN)
    jobs = [(i, str(PROB_DIR / f"{c}.parquet")) for i, c in enumerate(grid["cell"])
            if (PROB_DIR / f"{c}.parquet").exists()]
    print(f"{len(jobs):,} of {len(grid):,} grid cells have a scoring file")
    parts = {}
    with Pool(args.workers, initializer=_frame_init, initargs=(str(GEMEINDEN),)) as pool:
        for k, (i, area, p, lon, lat, gi) in enumerate(pool.imap_unordered(_frame_cell, jobs, 4)):
            parts[i] = (area, p, lon, lat, gi)
            if k % 250 == 0:
                print(f"  {k:,}/{len(jobs):,} cells", flush=True)
    order = sorted(parts)
    n = np.array([len(parts[i][0]) for i in order])
    cell_i = np.repeat(np.array(order, np.int16), n)
    row = np.concatenate([np.arange(k, dtype=np.int32) for k in n])
    area, p, lon, lat, gi = (np.concatenate([parts[i][j] for i in order]) for j in range(5))
    ags = gem["ags"].astype(str).str.zfill(8).to_numpy()
    land = np.where(gi >= 0, np.array([int(a[:2]) for a in ags])[np.maximum(gi, 0)], 0)
    dens = grid["bldg_density_km2"].to_numpy()[cell_i]
    frame = pd.DataFrame({
        "cell_i": cell_i, "row": row, "p": p, "area": area, "lon": lon, "lat": lat,
        "gem_i": gi.astype(np.int16), "land": land.astype(np.int8),
        "size_c": size_class(area), "band": density_band(dens)})
    dropped = int((frame["gem_i"] < 0).sum())
    frame = frame[frame["gem_i"] >= 0].reset_index(drop=True)
    DATA.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(DATA / "frame.parquet", index=False)
    grid.assign(cell_i=np.arange(len(grid)), band=density_band(grid["bldg_density_km2"].to_numpy())) \
        .to_csv(DATA / "cells.csv", index=False)
    pd.DataFrame({"gem_i": np.arange(len(gem)), "ags": ags, "name": gem["name"]}) \
        .to_csv(DATA / "gemeinden.csv", index=False)
    meta = {"generated_utc": now_utc(), "prob_dir": str(PROB_DIR), "grid": str(GRID),
            "gemeinden": str(GEMEINDEN), "n_cells_scored": len(jobs),
            "n_footprints": int(len(frame)), "dropped_outside_every_gemeinde": dropped,
            "unscored_nan": int(frame["p"].isna().sum()),
            "by_land": frame.groupby("land").size().to_dict(),
            "by_size": frame.groupby("size_c").size().to_dict(),
            "by_band": frame.groupby("band").size().to_dict()}
    (DATA / "frame_meta.json").write_text(json.dumps(meta, indent=1, default=int) + "\n")
    print(json.dumps(meta, indent=1, default=int))
    return 0


# --------------------------------------------------------------------------- imagery dates

def parse_flight_dates(text: str) -> list[date]:
    """Every calendar date in a flight-date string: 20240415, 15.04.2024, 15-04-2024,
    2024-04-15, and Saxony's '20.03 + 21.03. + 28.04.2025' (day.month, the year once at the end)."""
    import re

    out = []

    def add(y, m, d):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass

    for d, m, y in re.findall(r"(?<!\d)(\d{1,2})[.-](\d{1,2})[.-](20\d\d)(?!\d)", text):
        add(y, m, d)
    for y, m, d in re.findall(r"(?<!\d)(20\d\d)-?(\d{2})-?(\d{2})(?!\d)", text):
        add(y, m, d)
    years = re.findall(r"20\d\d", text)
    if years:
        for d, m in re.findall(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.?(?=\s*(?:\+|,|;|und|$))", text):
            add(years[-1], m, d)
    return sorted(set(out))


def _query_point(spec: dict, lon: float, lat: float) -> str | None:
    """Raw date text at one point, from a WMS GetFeatureInfo or an ArcGIS REST tile query."""
    import re

    import requests

    headers = {"User-Agent": "earthpv-roofrank/1.0 (research; flight dates)"}
    if spec["kind"] == "arcgis_point":
        r = requests.get(spec["url"], params={
            "geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects", "outFields": spec["field"],
            "returnGeometry": "false", "f": "json"}, headers=headers, timeout=60)
        r.raise_for_status()
        feats = r.json().get("features") or []
        vals = [f["attributes"].get(spec["field"]) for f in feats]
        vals = [v for v in vals if v]
        if not vals:
            return None
        return " ".join(datetime.fromtimestamp(v / 1000, timezone.utc).strftime("%Y-%m-%d")
                        if isinstance(v, (int, float)) else str(v) for v in vals)
    d = 0.001
    p = {"SERVICE": "WMS", "VERSION": spec["version"], "REQUEST": "GetFeatureInfo",
         "LAYERS": spec["layer"], "QUERY_LAYERS": spec["layer"], "STYLES": "",
         "WIDTH": "101", "HEIGHT": "101", "INFO_FORMAT": spec["info_format"],
         "FORMAT": "image/png", "FEATURE_COUNT": "1"}
    if spec["version"] == "1.3.0":     # EPSG:4326 in WMS 1.3.0 is lat,lon
        p.update(CRS="EPSG:4326", BBOX=f"{lat - d},{lon - d},{lat + d},{lon + d}", I="50", J="50")
    else:
        p.update(SRS="EPSG:4326", BBOX=f"{lon - d},{lat - d},{lon + d},{lat + d}", X="50", Y="50")
    r = requests.get(spec["url"], params=p, headers=headers, timeout=60)
    r.raise_for_status()
    m = re.search(spec["regex"], r.text)
    if not m:
        return None
    return next((g for g in m.groups() if g), None)


def cmd_imagery_dates(args) -> int:
    """Flight-date window per Gemeinde from `configs/roofrank/germany_dop.yaml`.

    `fixed` Laender take their window. `featureinfo` and `arcgis_point` Laender are asked at up
    to `--points` random roofs per Gemeinde (seeded, cached in `imagery/point_dates.jsonl`, at
    most 3 requests at a time per server); a Gemeinde's window runs from its earliest to its
    latest answer. The point date is the window's middle; `evaluate` also reads the truth at
    both ends.
    """
    from concurrent.futures import ThreadPoolExecutor

    cfg = load_dop_config()
    gem = pd.read_csv(DATA / "gemeinden.csv", dtype={"ags": str})
    gem["land"] = gem["ags"].str[:2].astype(int)
    cache_path = DATA / "imagery" / "point_dates.jsonl"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache = {}
    if cache_path.exists():
        for line in cache_path.read_text().splitlines():
            r = json.loads(line)
            cache[(r["land"], r["gem_i"], r["k"])] = r

    query_lands = [l for l, e in cfg["lands"].items()
                   if e["dates"]["kind"] in ("featureinfo", "arcgis_point")]
    pts = pd.DataFrame()
    if query_lands:
        fr = load_frame(["lon", "lat", "gem_i", "land"])
        fr = fr[fr["land"].isin(query_lands)]
        rng = np.random.default_rng(SEED + 7)
        fr = fr.iloc[rng.permutation(len(fr))]
        pts = fr.groupby("gem_i", sort=False).head(args.points).copy()
        pts["k"] = pts.groupby("gem_i").cumcount()

    def run_land(land: int) -> list[dict]:
        spec = cfg["lands"][land]["dates"]
        todo = pts[pts["land"] == land]
        out = []

        def one(r):
            key = (land, int(r.gem_i), int(r.k))
            if key in cache:
                return cache[key]
            raw, err = None, ""
            for attempt in range(3):
                try:
                    raw = _query_point(spec, float(r.lon), float(r.lat))
                    err = ""
                    break
                except Exception as e:      # noqa: BLE001 - logged, retried, then left empty
                    err = f"{type(e).__name__}: {e}"[:200]
            return {"land": land, "gem_i": int(r.gem_i), "k": int(r.k),
                    "lon": round(float(r.lon), 6), "lat": round(float(r.lat), 6),
                    "raw": raw, "error": err}

        with ThreadPoolExecutor(3) as pool:
            for rec in pool.map(one, todo.itertuples()):
                out.append(rec)
        print(f"  Land {land:02d}: {len(out):,} points, "
              f"{sum(1 for r in out if r['raw']):,} with a date, "
              f"{sum(1 for r in out if r['error']):,} errors", flush=True)
        return out

    with ThreadPoolExecutor(6) as outer:
        results = [r for part in outer.map(run_land, query_lands) for r in part]
    with cache_path.open("w") as fh:
        for r in results:
            fh.write(json.dumps(r) + "\n")

    per_gem: dict[int, list[date]] = {}
    for r in results:
        if r["raw"]:
            per_gem.setdefault(r["gem_i"], []).extend(parse_flight_dates(r["raw"]))
    rows = []
    for land, entry in cfg["lands"].items():
        spec = entry["dates"]
        sub = gem[gem["land"] == land]
        if spec["kind"] == "fixed":
            for g in sub.itertuples():
                rows.append({"ags": g.ags, "land": land, "date_lo": spec["from"],
                             "date_hi": spec["to"], "source": f"fixed: {spec.get('note', '')}"})
            continue
        seen = [d for g in sub["gem_i"] for d in per_gem.get(int(g), [])]
        fb = spec.get("fallback") or {}
        fb_lo = fb.get("from") or (min(seen) if seen else None)
        fb_hi = fb.get("to") or (max(seen) if seen else None)
        rule = spec.get("lo_if_after")
        for g in sub.itertuples():
            ds = per_gem.get(int(g.gem_i), [])
            if ds:
                lo, hi, src = min(ds), max(ds), f"{spec['kind']} ({len(ds)} dates)"
                if rule and lo >= rule["after"]:
                    lo, src = rule["lo"], src + f", window from {rule['lo']}"
            else:
                lo, hi, src = fb_lo, fb_hi, "fallback"
            rows.append({"ags": g.ags, "land": land, "date_lo": lo, "date_hi": hi, "source": src})
    out = pd.DataFrame(rows)
    out["date_lo"] = pd.to_datetime(out["date_lo"])
    out["date_hi"] = pd.to_datetime(out["date_hi"])
    bad = out["date_lo"].isna() | out["date_hi"].isna()
    if bad.any():
        lands_bad = sorted(out.loc[bad, "land"].unique().tolist())
        raise SystemExit(f"no flight date for {int(bad.sum())} Gemeinden in Land(s) {lands_bad}")
    out["date_mid"] = out["date_lo"] + (out["date_hi"] - out["date_lo"]) / 2
    out.to_parquet(DATA / "imagery_dates.parquet", index=False)
    summary = out.assign(fallback=out["source"].eq("fallback"),
                         span_days=(out["date_hi"] - out["date_lo"]).dt.days) \
        .groupby("land").agg(lo=("date_lo", "min"), mid=("date_mid", "median"),
                             hi=("date_hi", "max"), gemeinden=("ags", "size"),
                             fallback=("fallback", "sum"), median_span_days=("span_days", "median"))
    summary.to_csv(DATA / "imagery" / "dates_by_land.csv")
    print(summary.to_string())
    return 0


# --------------------------------------------------------------------------- design

def strata_table(frame: pd.DataFrame, edges: np.ndarray) -> tuple[pd.DataFrame, np.ndarray]:
    p = frame["p"].to_numpy()
    score_b = np.where(np.isnan(p), 3, np.searchsorted(edges, p, side="right")).astype(np.int8)
    sid = stratum_id(frame["land"], frame["size_c"], score_b)
    g = pd.DataFrame({"sid": sid, "land": frame["land"].to_numpy(),
                      "size_c": frame["size_c"].to_numpy(), "score_b": score_b,
                      "p": np.nan_to_num(p), "area": frame["area"].to_numpy()})
    st = g.groupby("sid").agg(land=("land", "first"), size_c=("size_c", "first"),
                              score_b=("score_b", "first"), N=("p", "size"),
                              mean_p=("p", "mean"), sum_area=("area", "sum")).reset_index()
    return st, sid


def france_area_moments() -> pd.DataFrame:
    """PV area per PV roof by roof-size class in France's hand-mapped calibration areas,
    arrays capped at the floor (the estimand drops the part above it)."""
    f = pd.read_parquet(FRANCE_ROOFS, columns=["quadrat", "roof_area_m2", "pv_area_roof_m2",
                                               "has_pv"])
    f["size_c"] = size_class(f["roof_area_m2"].to_numpy())
    a = f["pv_area_roof_m2"].clip(upper=ARRAY_MAX_M2)
    f["a"], f["a_capped_share"] = a, (f["pv_area_roof_m2"] > ARRAY_MAX_M2)
    pv = f[f["has_pv"].astype(bool) & (f["pv_area_roof_m2"] > 0)]
    m = pv.groupby("size_c").agg(n_pv=("a", "size"), ea=("a", "mean"),
                                 ea2=("a", lambda x: float(np.mean(np.square(x)))))
    r = f.groupby("size_c").agg(n=("a", "size"), roof=("roof_area_m2", "sum"), pv=("a", "sum"))
    out = m.join(r, how="right").reindex(range(len(SIZE_LABELS)))
    out["ratio"] = out["pv"] / out["roof"]          # L2's borrowed price: PV m2 per roof m2
    out["n_quadrats"] = f["quadrat"].nunique()
    return out


def allocate(st: pd.DataFrame, n: int) -> np.ndarray:
    """Neyman allocation with a floor per stratum and per Land."""
    ns = st["N"].to_numpy(float) * st["S"].to_numpy(float)
    nh = np.maximum(STRATUM_MIN, np.round(n * ns / ns.sum())).astype(int)
    nh = np.minimum(nh, st["N"].to_numpy())
    for land in st["land"].unique():
        m = (st["land"] == land).to_numpy()
        tot = nh[m].sum()
        if tot < LAND_MIN:
            share = ns[m] / ns[m].sum() if ns[m].sum() > 0 else np.full(m.sum(), 1 / m.sum())
            add = np.round((LAND_MIN - tot) * share).astype(int)
            nh[m] = np.minimum(nh[m] + add, st["N"].to_numpy()[m])
    return nh


def half_width(st: pd.DataFrame, nh: np.ndarray, mask=None) -> float:
    s = st if mask is None else st[mask]
    k = nh if mask is None else nh[mask]
    N, S = s["N"].to_numpy(float), s["S"].to_numpy(float)
    v = np.sum(N ** 2 * S ** 2 / np.maximum(k, 1) * (1 - k / N))
    y = np.sum(N * s["mu"].to_numpy(float))
    return 1.645 * math.sqrt(v) / y if y > 0 else math.inf


def cmd_design(args) -> int:
    frame = load_frame(["p", "area", "land", "size_c"])
    p = frame["p"].to_numpy()
    edges = np.nanquantile(p, SCORE_QUANTILES)
    st, _ = strata_table(frame, edges)

    # Design-stage prior (the one register read before the draw, ground rule 1): each Land's
    # PV-roof count is taken as its units <= 72 kWp at 2025-09-30, spread over its strata by
    # the strata's mean score. Units on one roof are counted as one roof each, which overstates
    # PV roofs a little and so under-sizes nothing.
    units = pd.read_parquet(MASTR_COUNTS, columns=["ags", "n_le_72"])
    units["land"] = units["ags"].astype(str).str.zfill(8).str[:2].astype(int)
    u_land = units.groupby("land")["n_le_72"].sum()
    st["mean_p"] = st["mean_p"].clip(lower=1e-6)
    land_p = st.groupby("land").apply(lambda d: np.average(d["mean_p"], weights=d["N"]),
                                      include_groups=False)
    land_n = st.groupby("land")["N"].sum()
    lam = (u_land / land_n).reindex(st["land"]).to_numpy()
    rel = st["mean_p"].to_numpy() / land_p.reindex(st["land"]).to_numpy()
    st["prior_pv"] = np.clip(lam * rel, 0.0, 0.8)
    fm = france_area_moments()
    ea, ea2 = fm["ea"].to_numpy()[st["size_c"]], fm["ea2"].to_numpy()[st["size_c"]]
    q = st["prior_pv"].to_numpy()
    st["mu"] = q * ea
    st["S"] = np.sqrt(np.maximum(q * ea2 - (q * ea) ** 2, 1e-9))

    curve = []
    n_need = {}
    n_in = None
    for n in range(100, 40001, 25):
        nh = allocate(st, n)
        dec = np.maximum(1, np.floor(nh * (1 - MISSING_ALLOWANCE)))
        hw = half_width(st, dec)
        curve.append({"n_neyman_input": n, "n_mapped": int(nh.sum()), "half_width": round(hw, 4)})
        for target in (0.20, 0.15, 0.10, 0.07):
            if hw <= target and target not in n_need:
                n_need[target] = (n, int(nh.sum()))
        if n_in is None and nh.sum() >= TARGET_ROOFS:
            n_in = n
        if n_in is not None and 0.07 in n_need:
            break
    if n_in is None:
        raise SystemExit("allocation never reaches the target size")
    nh_map = allocate(st, n_in)
    st["n_target"] = nh_map
    st["n_draw"] = np.minimum(np.ceil(nh_map * RESERVE_FACTOR).astype(int), st["N"].to_numpy())
    dec_map = np.maximum(1, np.floor(nh_map * (1 - MISSING_ALLOWANCE)))
    land_hw = {LANDS[int(l)]: round(half_width(st, dec_map, (st["land"] == l).to_numpy()), 3)
               for l in sorted(st["land"].unique())}
    # Expected national half-width if mapping stops at the end of each batch (any prefix of the
    # drawn order holds each stratum in proportion; strata with < 2 decided are collapsed).
    n_map_total = int(nh_map.sum())
    ends = sorted({min(PILOT_N + k * BATCH_N, n_map_total) for k in range(0, 1 + n_map_total // BATCH_N)})
    prefix = {}
    for k in ends:
        f = k / n_map_total
        prefix[str(k)] = round(half_width(st, np.maximum(1, nh_map * f * (1 - MISSING_ALLOWANCE))), 3)
    OUT.mkdir(parents=True, exist_ok=True)
    st.to_csv(OUT / "strata.csv", index=False)
    pd.DataFrame(curve).to_csv(OUT / "design_curve.csv", index=False)
    fm.to_csv(OUT / "france_price.csv")
    design = {
        "generated_utc": now_utc(), "seed": SEED, "rule": RULE,
        "estimand": f"rooftop PV in arrays <= {ARRAY_MAX_M2:g} m2 on roofs of any size",
        "frame_footprints": int(st["N"].sum()), "n_strata": int(len(st)),
        "score_edges": [float(x) for x in edges], "score_quantiles": list(SCORE_QUANTILES),
        "size_edges_m2": list(SIZE_EDGES), "density_edges_bldg_km2": list(DENSITY_EDGES),
        "target_half_width": TARGET_HALF_WIDTH, "target_roofs": TARGET_ROOFS,
        "n_for_half_width": {str(k): {"neyman_input": v[0], "roofs_mapped": v[1]}
                             for k, v in sorted(n_need.items())},
        "expected_half_width_at_target": round(half_width(st, dec_map), 3),
        "expected_half_width_at_batch_end": prefix,
        "missing_allowance": MISSING_ALLOWANCE, "n_target_mapped": n_map_total,
        "reserve_factor": RESERVE_FACTOR, "n_drawn": int(st["n_draw"].sum()),
        "stratum_min": STRATUM_MIN, "land_min": LAND_MIN,
        "expected_land_half_width": land_hw,
        "prior": {"pv_roofs_per_land": "register units <= 72 kWp at 2025-09-30 (design only)",
                  "within_land": "stratum mean roofclf score / Land mean, capped at 0.8",
                  "area_per_pv_roof": "France's hand-mapped areas by roof-size class, capped "
                                      f"at {ARRAY_MAX_M2:g} m2",
                  "expected_pv_roofs_in_frame": round(float((st['N'] * st['prior_pv']).sum())),
                  "expected_total_km2": round(float((st['N'] * st['mu']).sum()) / 1e6, 2)},
        "france_area_per_pv_roof_m2": {SIZE_LABELS[i]: round(float(v), 1)
                                       for i, v in enumerate(fm["ea"]) if not np.isnan(v)},
    }
    (OUT / "design.json").write_text(json.dumps(design, indent=1) + "\n")
    print(json.dumps({k: design[k] for k in ("frame_footprints", "n_strata", "n_for_half_width",
                                             "n_target_mapped", "n_drawn",
                                             "expected_half_width_at_target",
                                             "expected_half_width_at_batch_end",
                                             "expected_land_half_width", "prior")}, indent=1))
    return 0


# --------------------------------------------------------------------------- draw

class CellGeoms:
    """Footprint geometry by (cell index, row), one scoring file read per cell."""

    def __init__(self):
        self.cells = pd.read_csv(DATA / "cells.csv")["cell"].tolist()
        self._cache: dict = {}

    def table(self, cell_i: int):
        import geopandas as gpd

        if cell_i not in self._cache:
            if len(self._cache) > 64:
                self._cache.pop(next(iter(self._cache)))
            try:
                self._cache[cell_i] = gpd.read_parquet(
                    PROB_DIR / f"{self.cells[cell_i]}.parquet", columns=["geometry", "roof_area_m2"])
            except ValueError:        # a cell with no buildings has no geometry column
                self._cache[cell_i] = None
        return self._cache[cell_i]

    def get(self, cell_i: int, row: int):
        g = self.table(cell_i).geometry.iloc[row]
        return max(g.geoms, key=lambda x: x.area) if g.geom_type == "MultiPolygon" else g


def balanced_order(sid: np.ndarray, rng) -> np.ndarray:
    """Order drawn units so that any prefix holds each stratum in proportion to its draw:
    priority (j + U) / m_h for the j-th unit of a stratum with m_h drawn."""
    pri = np.empty(len(sid))
    for h in np.unique(sid):
        idx = np.flatnonzero(sid == h)
        idx = rng.permutation(idx)
        pri[idx] = (np.arange(len(idx)) + rng.random(len(idx))) / len(idx)
    return np.argsort(pri, kind="stable")


def batch_of(k: int, n_target: int) -> int:
    """Batch number of the k-th unit (0-based) in drawn order: pilot, then BATCH_N each,
    with the target closing a batch so mapping can stop exactly there."""
    if k < PILOT_N:
        return 1
    if k < n_target:
        return 2 + (k - PILOT_N) // BATCH_N
    last = 2 + (n_target - 1 - PILOT_N) // BATCH_N
    return last + 1 + (k - n_target) // BATCH_N


def cmd_draw(args) -> int:
    import geopandas as gpd

    out = OUT
    if (out / "key_open_after_review.csv").exists() and not args.force:
        raise SystemExit("a draw exists; it is final. --force only before anyone has mapped")
    design = json.loads((out / "design.json").read_text())
    st = pd.read_csv(out / "strata.csv")
    cfg = load_dop_config()
    dates = pd.read_parquet(DATA / "imagery_dates.parquet")
    frame = load_frame()
    _, sid = strata_table(frame, np.asarray(design["score_edges"]))
    rng = np.random.default_rng(SEED)

    order = np.argsort(sid, kind="stable")
    bounds = np.searchsorted(sid[order], st["sid"].to_numpy())
    ends = np.searchsorted(sid[order], st["sid"].to_numpy(), side="right")
    picked = []
    for s, a, b in zip(st.itertuples(), bounds, ends):
        members = order[a:b]
        take = rng.choice(members, size=min(int(s.n_draw), len(members)), replace=False)
        picked.append(take)
    picked = np.concatenate(picked)
    seq = picked[balanced_order(sid[picked], rng)]
    n_target = int(design["n_target_mapped"])
    sample = frame.iloc[seq].copy()
    sample["sid"] = sid[seq]
    sample["frame_idx"] = seq
    sample["batch"] = [batch_of(k, n_target) for k in range(len(sample))]
    sample["is_control"] = False

    gem = pd.read_csv(DATA / "gemeinden.csv", dtype={"ags": str})
    sample["ags"] = gem["ags"].to_numpy()[sample["gem_i"].to_numpy()]
    controls = draw_controls(sample, dates, rng)
    print(f"{len(sample):,} roofs drawn ({n_target:,} to the target), {len(controls)} controls")

    # Interleave controls: each batch gets its share at random positions, then ids in order.
    blocks = []
    for b, part in sample.groupby("batch", sort=True):
        c = controls[controls["batch"] == b]
        both = pd.concat([part, c], ignore_index=True)
        blocks.append(both.iloc[rng.permutation(len(both))])
    allu = pd.concat(blocks, ignore_index=True)
    allu.insert(0, "sample_id", np.arange(1, len(allu) + 1))

    geoms = CellGeoms()
    shapes = [geoms.get(int(c), int(r)) for c, r in zip(allu["cell_i"], allu["row"])]
    allu = allu.merge(dates[["ags", "date_lo", "date_hi", "date_mid"]], on="ags", how="left")
    allu["imagery"] = [cfg["lands"][int(l)]["name"] for l in allu["land"]]
    out.mkdir(parents=True, exist_ok=True)
    g = gpd.GeoDataFrame(allu[["sample_id", "batch", "land", "imagery"]],
                         geometry=shapes, crs=4326)
    g.to_file(out / "sample_roofs.geojson", driver="GeoJSON")
    write_task_osm(out / "roofrank_task.osm", allu, shapes)
    (out / "roofrank.mapcss").write_text(MAPCSS)
    write_index(out / "index.html", allu, shapes, cfg, design)
    key_cols = ["sample_id", "batch", "is_control", "sid", "land", "size_c", "band", "ags",
                "p", "area", "lon", "lat", "cell_i", "row", "frame_idx", "mastr_id", "kw",
                "commissioned", "date_lo", "date_hi"]
    for c in key_cols:
        if c not in allu:
            allu[c] = np.nan
    for c in ("batch", "sid", "land", "size_c", "band", "cell_i", "row", "frame_idx"):
        allu[c] = allu[c].astype(int)
    allu["is_control"] = allu["is_control"].astype(bool)
    allu[key_cols].to_csv(out / "key_open_after_review.csv", index=False)
    batches = allu.groupby("batch").agg(roofs=("is_control", lambda x: int((~x.astype(bool)).sum())),
                                        controls=("is_control", "sum"))
    batches.to_csv(out / "batches.csv")
    design["draw"] = {"generated_utc": now_utc(), "n_units": int(len(allu)),
                      "n_roofs": int((~allu["is_control"].astype(bool)).sum()),
                      "n_controls": int(allu["is_control"].astype(bool).sum()),
                      "batches": batches.reset_index().to_dict(orient="records"),
                      "imagery_config": str(DOP_CONFIG), "imagery_config_sha256": sha256(DOP_CONFIG)}
    (out / "design.json").write_text(json.dumps(design, indent=1, default=int) + "\n")
    print(batches.to_string())
    print(f"wrote the review package to {out}")
    return 0


def draw_controls(sample: pd.DataFrame, dates: pd.DataFrame, rng) -> pd.DataFrame:
    """Register units of 30-72 kWp with coordinates, on a VIDA footprint, commissioned at least
    CONTROL_LAG_DAYS before the earliest flight date of their Gemeinde."""
    import shapely

    pool = pd.read_parquet(DATA / "controls_pool.parquet")
    pool = pool.merge(dates[["ags", "date_lo", "date_hi"]], on="ags", how="inner")
    pool = pool[pool["commissioned"] <= pool["date_lo"] - pd.Timedelta(days=CONTROL_LAG_DAYS)]
    pool = pool.iloc[rng.permutation(len(pool))].reset_index(drop=True)
    cells = pd.read_csv(DATA / "cells.csv")
    grid_cells = __import__("geopandas").read_parquet(GRID, columns=["cell", "geometry"])
    taken = set(zip(sample["cell_i"].astype(int), sample["row"].astype(int)))
    per_batch = sample.groupby("batch").size()
    need = {b: max(1, int(round(n * CONTROL_SHARE / (1 - CONTROL_SHARE)))) for b, n in per_batch.items()}
    total = sum(need.values())
    geoms = CellGeoms()
    tree = shapely.STRtree(grid_cells.geometry.values)
    cell_index = {c: i for i, c in enumerate(cells["cell"])}
    found = []
    frame = load_frame(["cell_i", "row", "p", "area", "gem_i", "land", "size_c", "band"])
    key = pd.Series(np.arange(len(frame)),
                    index=pd.MultiIndex.from_arrays([frame["cell_i"], frame["row"]]))
    for r in pool.itertuples():
        if len(found) >= total:
            break
        pt = shapely.Point(r.lon, r.lat)
        hit = tree.query(pt, predicate="within")
        if len(hit) == 0:
            continue
        ci = cell_index.get(grid_cells["cell"].iloc[int(hit[0])])
        if ci is None or not (PROB_DIR / f"{cells['cell'].iloc[ci]}.parquet").exists():
            continue
        t = geoms.table(ci)
        if t is None:
            continue
        rows = shapely.STRtree(t.geometry.values).query(pt, predicate="within")
        if len(rows) != 1:
            continue
        row = int(rows[0])
        need_m2 = 0.8 * r.kw / KWP_PER_M2
        if (ci, row) in taken or float(t["roof_area_m2"].iloc[row]) < need_m2:
            continue
        fi = key.get((ci, row))
        if fi is None:
            continue
        taken.add((ci, row))
        f = frame.iloc[int(fi)]
        found.append({"cell_i": ci, "row": row, "frame_idx": int(fi), "p": f["p"],
                      "area": f["area"], "gem_i": f["gem_i"], "land": f["land"],
                      "size_c": f["size_c"], "band": f["band"], "lon": r.lon, "lat": r.lat,
                      "ags": r.ags, "mastr_id": r.mastr_id, "kw": r.kw,
                      "commissioned": r.commissioned.date().isoformat(), "is_control": True,
                      "sid": -1})
    if len(found) < total:
        print(f"WARNING: {len(found)} controls found of {total} wanted")
    ctl = pd.DataFrame(found)
    labels = []
    for b, n in need.items():
        labels += [b] * n
    ctl["batch"] = labels[:len(ctl)]
    return ctl


def write_task_osm(path: Path, units: pd.DataFrame, shapes) -> None:
    """The JOSM task layer: one closed way per drawn roof, ids and imagery only, never uploadable."""
    lines = ["<?xml version='1.0' encoding='UTF-8'?>",
             "<osm version='0.6' generator='earthpv roofrank_germany' upload='never'>"]
    nid, wid, ways = -1, -1_000_000, []
    for r, shape in zip(units.itertuples(), shapes):
        refs = []
        for x, y in list(shape.exterior.coords)[:-1]:
            lines.append(f"  <node id='{nid}' lat='{y:.7f}' lon='{x:.7f}'/>")
            refs.append(nid)
            nid -= 1
        tags = {"earthpv": "roofrank_roof", "sample_id": str(r.sample_id), "batch": str(r.batch),
                "imagery": r.imagery, "note": DO_NOT_UPLOAD}
        ways.append((wid, refs + refs[:1], tags))
        wid -= 1
    for w, refs, tags in ways:
        lines.append(f"  <way id='{w}'>")
        lines += [f"    <nd ref='{n}'/>" for n in refs]
        lines += [f"    <tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in tags.items()]
        lines.append("  </way>")
    lines.append("</osm>")
    path.write_text("\n".join(lines) + "\n")


def josm_imagery_link(entry: dict) -> str:
    """JOSM remote control `/imagery`: `url` must come last and is taken verbatim to the end,
    with only the template braces encoded (Help/RemoteControlCommands)."""
    q = {"title": entry["name"], "type": entry.get("josm_type", "wms")}
    for k in ("min_zoom", "max_zoom"):
        if entry.get(k):
            q[k] = entry[k]
    if entry.get("attribution"):
        q["attribution-text"] = entry["attribution"]
    url = entry["josm_url"].replace("{", "%7B").replace("}", "%7D")
    return "http://127.0.0.1:8111/imagery?" + urlencode(q, quote_via=quote) + "&url=" + url


def write_index(path: Path, units: pd.DataFrame, shapes, cfg: dict, design: dict) -> None:
    """The mapper's page: batches, then Laender, one row per roof with a JOSM zoom link and
    three verdict buttons. Verdicts live in this browser (localStorage) until exported as CSV;
    the page never shows strata, scores or which roofs are controls."""
    rows_by = {}
    for r, s in zip(units.itertuples(), shapes):
        minx, miny, maxx, maxy = s.bounds
        pad_x, pad_y = 0.00045, 0.0003          # ~30 m around the roof
        zoom = ("http://127.0.0.1:8111/load_and_zoom?" + urlencode({
            "left": f"{minx - pad_x:.6f}", "right": f"{maxx + pad_x:.6f}",
            "bottom": f"{miny - pad_y:.6f}", "top": f"{maxy + pad_y:.6f}",
            "new_layer": "false"}))
        rows_by.setdefault(int(r.batch), {}).setdefault(int(r.land), []).append(
            (int(r.sample_id), zoom, f"{s.centroid.y:.6f}", f"{s.centroid.x:.6f}"))
    parts = []
    target = design["n_target_mapped"]
    for b in sorted(rows_by):
        n_b = sum(len(v) for v in rows_by[b].values())
        title = "Batch 1: pilot" if b == 1 else f"Batch {b}"
        parts.append(f"<section class='batch' data-batch='{b}'><h2>{title} "
                     f"<small>({n_b} roofs, <span class='done' data-batch='{b}'>0</span> done)"
                     "</small></h2>")
        for land in sorted(rows_by[b]):
            e = cfg["lands"][land]
            hold = e.get("osm_upload", "ok") != "ok"
            upload = ("<span class='hold'>save the layer, do not upload yet: "
                      f"{html.escape(e.get('osm_note', ''))}</span>" if hold else "upload to OSM")
            parts.append(
                f"<h3>{html.escape(LANDS[land])} <a class='img' href='{html.escape(josm_imagery_link(e))}' "
                f"target='josm'>add {html.escape(e['name'])} in JOSM</a> "
                f"<small>{html.escape(e.get('licence', ''))} &middot; {upload}</small></h3><table>")
            for sid_, zoom, lat, lon in sorted(rows_by[b][land]):
                parts.append(
                    f"<tr data-id='{sid_}'><td class='id'>{sid_}</td>"
                    f"<td><a href='{html.escape(zoom)}' target='josm'>open in JOSM</a></td>"
                    f"<td class='ll'>{lat}, {lon}</td>"
                    "<td class='v'><button data-v='pv'>PV mapped</button>"
                    "<button data-v='none'>no PV</button>"
                    "<button data-v='unclear'>unclear</button></td>"
                    "<td><input class='note' placeholder='note'></td></tr>")
            parts.append("</table>")
        parts.append("</section>")
    body = "\n".join(parts)
    page = INDEX_TEMPLATE.replace("{{BODY}}", body).replace("{{TARGET}}", str(target)) \
        .replace("{{PILOT}}", str(PILOT_N))
    path.write_text(page)


INDEX_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>roofrank Germany review</title>
<style>
:root { --bg:#fff; --fg:#1b1b1b; --mute:#666; --line:#ddd; --pv:#1e8e3e; --no:#777; --un:#c77700; }
@media (prefers-color-scheme: dark) { :root { --bg:#151515; --fg:#e8e8e8; --mute:#999; --line:#333; } }
body { background:var(--bg); color:var(--fg); font:14px/1.45 system-ui, sans-serif; margin:0 16px 80px; }
header { position:sticky; top:0; background:var(--bg); border-bottom:1px solid var(--line); padding:8px 0; z-index:2; }
h2 { margin:28px 0 4px; } h3 { margin:16px 0 4px; font-size:15px; } small { color:var(--mute); font-weight:normal; }
table { border-collapse:collapse; width:100%; } td { border-bottom:1px solid var(--line); padding:3px 6px; }
td.id { font-variant-numeric:tabular-nums; width:4em; } td.ll { color:var(--mute); font-size:12px; }
button { margin-right:4px; border:1px solid var(--line); background:transparent; color:var(--fg); border-radius:4px; padding:2px 8px; cursor:pointer; }
tr[data-v=pv] button[data-v=pv] { background:var(--pv); color:#fff; }
tr[data-v=none] button[data-v=none] { background:var(--no); color:#fff; }
tr[data-v=unclear] button[data-v=unclear] { background:var(--un); color:#fff; }
input.note { width:100%; min-width:8em; background:transparent; color:var(--fg); border:1px solid var(--line); }
a.img { font-size:12px; margin-left:8px; } details { margin:8px 0; } .hold { color:var(--un); }
</style></head><body>
<header><b>roofrank Germany</b> &middot; <span id="count">0</span> verdicts
&middot; <button id="export">export verdicts CSV</button>
<details><summary>How to map (read once)</summary><ol>
<li>JOSM with remote control on. Load <code>roofrank_task.osm</code> (never upload it) and the
style <code>roofrank.mapcss</code>. Keep a normal OSM data layer active: "open in JOSM" downloads
OSM data around the roof into it and zooms there.</li>
<li>Use only the Land's orthophoto ("add ... in JOSM" at each Land heading), not Esri, Bing,
Mapbox or Google.</li>
<li>On the cyan roof, map every PV array as a closed way: <code>power=generator</code>,
<code>generator:source=solar</code>, <code>generator:method=photovoltaic</code>,
<code>generator:type=solar_photovoltaic_panel</code>, <code>location=roof</code>. Trace the
panels, not the roof. Solar hot water is <code>generator:method=thermal</code>. An array
already in OSM counts: check its outline.</li>
<li>Then click <b>PV mapped</b> or <b>no PV</b>. <b>unclear</b> only if the photo cannot show
it (shadow, cloud, blur). Never skip a roof: work through a batch completely, in any order.</li>
<li>Save the OSM data layer to a file (File &gt; Save As) before uploading. Where a Land heading
says "do not upload yet", save only: its imagery has no confirmed OSM permission. Export the
verdicts here; the saved layers and the export go to <code>apply</code>.</li>
</ol><p>Batch 1 is the pilot ({{PILOT}} roofs). The sample is sized for {{TARGET}} roofs. Stop only at
the end of a batch.</p></details></header>
{{BODY}}
<script>
const KEY = "roofrank-germany-v1";
let store = {};
try { store = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { store = {}; }
function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {} }
function paint() {
  let n = 0; const per = {};
  document.querySelectorAll("tr[data-id]").forEach(tr => {
    const s = store[tr.dataset.id];
    if (s && s.v) { tr.dataset.v = s.v; n++; const b = tr.closest("section").dataset.batch; per[b] = (per[b] || 0) + 1; }
    else delete tr.dataset.v;
    const inp = tr.querySelector("input.note"); if (s && s.note && !inp.value) inp.value = s.note;
  });
  document.getElementById("count").textContent = n;
  document.querySelectorAll("span.done").forEach(sp => sp.textContent = per[sp.dataset.batch] || 0);
}
document.addEventListener("click", ev => {
  const b = ev.target.closest("button[data-v]"); if (!b) return;
  const id = b.closest("tr").dataset.id; const prev = store[id] || {};
  store[id] = { ...prev, v: b.dataset.v, t: new Date().toISOString() }; save(); paint();
});
document.addEventListener("change", ev => {
  if (!ev.target.matches("input.note")) return;
  const id = ev.target.closest("tr").dataset.id; store[id] = { ...(store[id] || {}), note: ev.target.value }; save();
});
document.getElementById("export").onclick = () => {
  const rows = [["sample_id", "verdict", "time_utc", "note"]];
  Object.keys(store).sort((a, b) => a - b).forEach(id => { const s = store[id]; if (s.v) rows.push([id, s.v, s.t || "", (s.note || "").replace(/[\\n,]/g, " ")]); });
  const blob = new Blob([rows.map(r => r.join(",")).join("\\n") + "\\n"], { type: "text/csv" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob);
  a.download = "roofrank_verdicts_" + new Date().toISOString().slice(0, 10) + ".csv"; a.click();
};
paint();
</script></body></html>
"""


# --------------------------------------------------------------------------- apply

def read_osm_arrays(path: Path) -> list[dict]:
    """Solar arrays (closed ways and multipolygon outers) from a JOSM-saved or downloaded .osm."""
    root = ET.parse(path).getroot()
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat")))
             for n in root.iter("node") if n.get("action") != "delete" and n.get("lat")}
    ways, out = {}, []
    for w in root.iter("way"):
        if w.get("action") == "delete":
            continue
        refs = [nd.get("ref") for nd in w.iter("nd")]
        tags = {t.get("k"): t.get("v") for t in w.iter("tag")}
        ways[w.get("id")] = (refs, tags)
    def solar(tags):
        return tags.get("generator:source") == "solar" and tags.get("earthpv") is None
    for wid, (refs, tags) in ways.items():
        if solar(tags) and len(refs) >= 4 and refs[0] == refs[-1] and all(r in nodes for r in refs):
            out.append({"osm": f"w{wid}", "tags": tags, "rings": [[nodes[r] for r in refs]]})
    for rel in root.iter("relation"):
        if rel.get("action") == "delete":
            continue
        tags = {t.get("k"): t.get("v") for t in rel.iter("tag")}
        if not solar(tags) or tags.get("type") != "multipolygon":
            continue
        rings = []
        for m in rel.iter("member"):
            if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("ref") in ways:
                refs = ways[m.get("ref")][0]
                if refs and refs[0] == refs[-1] and all(r in nodes for r in refs):
                    rings.append([nodes[r] for r in refs])
        if rings:
            out.append({"osm": f"r{rel.get('id')}", "tags": tags, "rings": rings})
    return out


def read_pull_arrays(path: Path) -> list[dict]:
    """Solar polygons from an OSM pull (GeoJSON or GeoParquet with an `osm_id`-like column)."""
    import geopandas as gpd

    g = gpd.read_parquet(path) if path.suffix == ".parquet" else gpd.read_file(path)
    g = g.to_crs(4326)
    out = []
    idcol = next((c for c in ("osm_id", "id", "@id") if c in g), None)
    for i, r in g.iterrows():
        geom = r.geometry
        if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        tags = {k: r[k] for k in g.columns if k.startswith("generator") and isinstance(r[k], str)}
        out.append({"osm": str(r[idcol]) if idcol else f"pull{i}", "tags": tags,
                    "rings": [list(p.exterior.coords) for p in polys]})
    return out


def method_of(tags: dict) -> str:
    m = (tags.get("generator:method") or "").lower()
    if m == "thermal" or tags.get("generator:output:hot_water"):
        return "thermal"
    return "pv"   # photovoltaic, or unset (German OSM leaves it off often; the page asks for it)


def cmd_apply(args) -> int:
    import geopandas as gpd
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    roofs = gpd.read_file(OUT / "sample_roofs.geojson").to_crs(UTM)
    verdicts = {}
    for p in args.verdicts:
        for r in csv.DictReader(Path(p).open()):
            v = (r.get("verdict") or "").strip().lower()
            if v not in ("pv", "none", "unclear"):
                raise SystemExit(f"{p}: sample {r.get('sample_id')} has verdict {v!r}")
            sid_ = int(r["sample_id"])
            t = r.get("time_utc", "")
            if sid_ in verdicts and verdicts[sid_]["time_utc"] > t:
                continue     # the later export wins
            verdicts[sid_] = {"verdict": v, "time_utc": t, "note": r.get("note", "")}
    arrays = []
    for p in args.arrays:
        p = Path(p)
        arrays += read_osm_arrays(p) if p.suffix == ".osm" else read_pull_arrays(p)
    seen, polys = set(), []
    for a in arrays:
        if a["osm"] in seen and not a["osm"].startswith("w-") and not a["osm"].startswith("r-"):
            continue          # the same OSM object from two files
        seen.add(a["osm"])
        try:
            geom = unary_union([Polygon(r) for r in a["rings"]]).buffer(0)
        except Exception:
            continue
        if not geom.is_empty:
            polys.append({"osm": a["osm"], "method": method_of(a["tags"]), "geometry": geom})
    arr = gpd.GeoDataFrame(polys, geometry="geometry", crs=4326).to_crs(UTM) if polys else \
        gpd.GeoDataFrame({"osm": [], "method": []}, geometry=[], crs=UTM)
    arr["area_m2"] = arr.geometry.area
    buf = roofs.copy()
    buf["geometry"] = roofs.geometry.buffer(MATCH_BUFFER_M)
    j = gpd.overlay(arr[["osm", "method", "area_m2", "geometry"]],
                    buf[["sample_id", "geometry"]], how="intersection", keep_geom_type=True) \
        if len(arr) else pd.DataFrame(columns=["osm", "method", "area_m2", "sample_id", "geometry"])
    if len(j):
        j["share"] = j.geometry.area / j["area_m2"]
        j = j.sort_values("share", ascending=False).drop_duplicates("osm")
        j = j[j["share"] >= MATCH_SHARE]
    rows, flags = [], []
    for r in roofs.itertuples():
        a = j[j["sample_id"] == r.sample_id] if len(j) else j
        pv, th = a[a["method"] == "pv"], a[a["method"] == "thermal"]
        v = verdicts.get(int(r.sample_id), {}).get("verdict", "")
        rec = {"sample_id": int(r.sample_id), "batch": int(r.batch), "verdict": v,
               "n_pv": len(pv), "area_pv_le400_m2": round(float(pv.loc[pv["area_m2"] <= ARRAY_MAX_M2, "area_m2"].sum()), 2),
               "area_pv_gt400_m2": round(float(pv.loc[pv["area_m2"] > ARRAY_MAX_M2, "area_m2"].sum()), 2),
               "n_thermal": len(th), "area_thermal_m2": round(float(th["area_m2"].sum()), 2),
               "time_utc": verdicts.get(int(r.sample_id), {}).get("time_utc", ""),
               "note": verdicts.get(int(r.sample_id), {}).get("note", ""),
               "arrays": ";".join(pv["osm"].astype(str))}
        if v == "pv" and len(pv) == 0:
            rec["flag"] = "PV marked, no traced array found"
        elif v == "none" and len(pv) > 0:
            rec["flag"] = "no PV marked, but a PV array lies on the roof: the map wins"
        else:
            rec["flag"] = ""
        if rec["flag"]:
            flags.append(rec)
        rows.append(rec)
    out = pd.DataFrame(rows)
    out.to_csv(OUT / "verdicts.csv", index=False)
    done = out[out["verdict"] != ""]
    print(f"{len(done):,} of {len(out):,} units have a verdict; {len(arr):,} solar polygons read, "
          f"{int((out['n_pv'] > 0).sum())} units with traced PV; {len(flags)} flags")
    for f in flags[:40]:
        print(f"  sample {f['sample_id']}: {f['flag']}")
    print(f"wrote {OUT / 'verdicts.csv'}")
    return 0


# --------------------------------------------------------------------------- estimate

def complete_batches(key: pd.DataFrame, ver: pd.DataFrame) -> list[int]:
    m = key.merge(ver[["sample_id", "verdict"]], on="sample_id", how="left")
    m["verdict"] = m["verdict"].fillna("")
    full = m.groupby("batch")["verdict"].apply(lambda v: bool((v != "").all()))
    out = []
    for b in sorted(full.index):          # a prefix: stopping is allowed only at batch ends
        if not full[b]:
            break
        out.append(int(b))
    return out


def unit_values(key: pd.DataFrame, ver: pd.DataFrame) -> pd.DataFrame:
    d = key.merge(ver, on=["sample_id", "batch"], how="left")
    d["verdict"] = d["verdict"].fillna("")
    traced = d["n_pv"].fillna(0) > 0
    # The map is the verdict: traced PV counts even if the button said "no PV"; "PV mapped" with
    # nothing traced is missing until the array is in the arrays file.
    d["decided"] = ((d["verdict"] == "none") | traced) & (d["verdict"] != "unclear")
    d["y_area"] = np.where(traced, d["area_pv_le400_m2"].fillna(0.0), 0.0)
    d["y_count"] = np.where(traced & (d["area_pv_le400_m2"].fillna(0) > 0), 1.0, 0.0)
    return d


def collapse(st: pd.DataFrame, n_dec: pd.Series) -> dict[int, int]:
    """Variance groups (collapsed strata): a stratum with fewer than two decided units is grouped
    with the next score bin of its Land x size, and a Land x size with fewer than two with
    another size class of the Land. Groups serve the variance and strata with no decided unit;
    every stratum with an answer keeps its own expansion weight (`design_weights`), so the
    point estimate stays unbiased."""
    st = st.copy()
    st["n_dec"] = n_dec.reindex(st["sid"]).fillna(0).to_numpy()
    st["est"] = st["sid"]
    for (land, size_c), g in st.groupby(["land", "size_c"]):
        g = g.sort_values("score_b")
        acc, members = 0, []
        groups = []
        for r in g.itertuples():
            members.append(r.sid)
            acc += r.n_dec
            if acc >= 2:
                groups.append(members)
                members, acc = [], 0
        if members:
            if groups:
                groups[-1] += members
            else:
                groups.append(members)
        for grp in groups:
            st.loc[st["sid"].isin(grp), "est"] = grp[0]
    for land, g in st.groupby("land"):
        e = g.groupby("est")["n_dec"].sum()
        weak = e[e < 2].index.tolist()
        if not weak:
            continue
        strong = e[e >= 2].index.tolist()
        target = strong[0] if strong else e.index[0]
        st.loc[st["est"].isin(weak), "est"] = target
    return dict(zip(st["sid"], st["est"]))


def design_weights(sid: np.ndarray, st: pd.DataFrame, est_map: dict) -> np.ndarray:
    """N_h / n_h per decided unit. A stratum with no decided unit hands its N to the decided
    strata of its variance group, in proportion to their N."""
    n_h = pd.Series(sid).value_counts()
    g = st[["sid", "N"]].assign(est=st["sid"].map(est_map),
                                n=st["sid"].map(n_h).fillna(0).to_numpy())
    wmap = {}
    for _, d in g.groupby("est"):
        have = d[d["n"] > 0]
        if have.empty:
            continue
        scale = 1.0 + d.loc[d["n"] == 0, "N"].sum() / have["N"].sum()
        for r in have.itertuples():
            wmap[r.sid] = r.N * scale / r.n
    return np.array([wmap[s] for s in sid], float)


def rao_wu_weights(est: np.ndarray, w: np.ndarray, rng, B: int) -> np.ndarray:
    """B Rao-Wu rescaled bootstrap replicates of the design weights (m_g = n_g - 1), resampling
    within each variance group."""
    W = np.empty((B, len(est)))
    for h in np.unique(est):
        idx = np.flatnonzero(est == h)
        ng = len(idx)
        if ng < 2:
            W[:, idx] = w[idx]
            continue
        r = rng.multinomial(ng - 1, np.full(ng, 1.0 / ng), size=B)
        W[:, idx] = w[idx] * (ng / (ng - 1)) * r
    return W


def summarize(y: np.ndarray, w: np.ndarray, W: np.ndarray, mask=None) -> dict:
    m = np.ones(len(y), bool) if mask is None else mask
    point = float(np.sum(w[m] * y[m]))
    reps = W[:, m] @ y[m]
    lo, hi = np.percentile(reps, [5, 95])
    return {"point": point, "lo90": float(lo), "hi90": float(hi), "se": float(reps.std(ddof=1)),
            "half_width_rel": float((hi - lo) / 2 / point) if point > 0 else None}


def cmd_estimate(args) -> int:
    design = json.loads((OUT / "design.json").read_text())
    st = pd.read_csv(OUT / "strata.csv")
    key = pd.read_csv(OUT / "key_open_after_review.csv", dtype={"ags": str})
    ver = pd.read_csv(OUT / "verdicts.csv")
    roofs_key = key[~key["is_control"].astype(bool)]
    batches = complete_batches(roofs_key, ver)
    if args.batches:
        batches = [b for b in batches if b <= args.batches]
    if not batches:
        raise SystemExit("no complete batch yet: every roof of batch 1 needs a verdict")
    d = unit_values(roofs_key[roofs_key["batch"].isin(batches)], ver)
    dec = d[d["decided"]].copy()
    unclear = int((~d["decided"]).sum())
    n_dec = dec.groupby("sid").size()
    est_map = collapse(st, n_dec)
    dec["est"] = dec["sid"].map(est_map)
    rng = np.random.default_rng(SEED + 1)
    w = design_weights(dec["sid"].to_numpy(), st, est_map)
    W = rao_wu_weights(dec["est"].to_numpy(), w, rng, N_BOOT)
    n_groups = int(dec["est"].nunique())
    ya, yc = dec["y_area"].to_numpy(float), dec["y_count"].to_numpy(float)

    def block(mask=None):
        a = summarize(ya, w, W, mask)
        return {"area_m2": a, "count": summarize(yc, w, W, mask),
                "mwp_018": {k: (v * KWP_PER_M2 / 1000 if k in ("point", "lo90", "hi90", "se") else v)
                            for k, v in a.items()},
                "mwp_0150": {k: (v * KWP_PER_M2_ALT / 1000 if k in ("point", "lo90", "hi90", "se") else v)
                             for k, v in a.items()},
                "n_decided": int(len(ya) if mask is None else mask.sum()),
                "n_pv": int(yc.sum() if mask is None else yc[mask].sum())}

    res = {"national": block(),
           "by_land": {str(l): block((dec["land"] == l).to_numpy()) for l in sorted(LANDS)},
           "by_size": {SIZE_LABELS[c]: block((dec["size_c"] == c).to_numpy()) for c in range(4)},
           "by_band": {DENSITY_LABELS[b]: block((dec["band"] == b).to_numpy()) for b in range(4)}}

    # The point estimate treats unclear roofs like their stratum (missing at random). Bounds:
    # re-estimate with them included as no PV, then as PV at the mean traced PV-roof area.
    mean_pv_area = dec.loc[dec["y_count"] > 0, "y_area"].mean() if (dec["y_count"] > 0).any() else 0.0
    unc = d[~d["decided"]]

    def with_unclear(fill: float) -> float:
        allu = pd.concat([dec.assign(y=dec["y_area"]), unc.assign(y=fill)], ignore_index=True)
        em = collapse(st, allu.groupby("sid").size())
        return float(np.sum(design_weights(allu["sid"].to_numpy(), st, em) * allu["y"].to_numpy()))
    res["unclear_sensitivity_area_m2"] = {"n_unclear_or_untraced": unclear,
                                          "as_no_pv": with_unclear(0.0) if unclear else None,
                                          "as_mean_pv_roof": with_unclear(mean_pv_area) if unclear else None}

    # L2: France's hand-mapped price borrowed: PV m2 per roof m2 by roof-size class.
    fp = pd.read_csv(OUT / "france_price.csv", index_col=0)
    frame = load_frame(["area", "p", "land", "size_c", "band", "gem_i"])
    ratio = fp["ratio"].reindex(range(4)).fillna(0).to_numpy()
    l2 = frame["area"].to_numpy(float) * ratio[frame["size_c"].to_numpy()]
    res["L2_france_price"] = {
        "national_area_m2": float(l2.sum()),
        "national_mwp_018": float(l2.sum() * KWP_PER_M2 / 1000),
        "by_land_mwp_018": {str(l): float(l2[(frame["land"] == l).to_numpy()].sum() * KWP_PER_M2 / 1000)
                            for l in sorted(LANDS)},
        "ratio_by_size": dict(zip(SIZE_LABELS, [float(x) for x in ratio]))}

    # Geography: each ranker's x summed per Gemeinde and density band, levelled by the survey's
    # band totals. G0 = roof area, G1 = roofclf score x roof area. Extra rankers (G2, G3) come in
    # as parquet files of (cell_i, row, score) via --ranker name=path.
    # ~10% of footprints have no roofclf score (cells or tiles the scoring pass missed): they take
    # the mean score of their Land x size class, so G1 does not read them as PV-free.
    p_g1 = frame["p"].astype(float)
    p_g1 = p_g1.fillna(p_g1.groupby([frame["land"], frame["size_c"]]).transform("mean")).fillna(0)
    xs = {"G0_roof_area": frame["area"].to_numpy(float),
          "G1_roofclf": p_g1.to_numpy() * frame["area"].to_numpy(float)}
    for spec in args.ranker or []:
        name, path = spec.split("=", 1)
        r = pd.read_parquet(path)
        full = load_frame(["cell_i", "row"])
        s = full.merge(r, on=["cell_i", "row"], how="left")["score"].fillna(0).to_numpy(float)
        xs[name] = s * frame["area"].to_numpy(float)
    gem = pd.read_csv(DATA / "gemeinden.csv", dtype={"ags": str})
    band = frame["band"].to_numpy()
    by_ags = pd.DataFrame({"ags": gem["ags"]})
    levels = {}
    for name, x in xs.items():
        f = np.zeros(4)
        for b in range(4):
            X = x[band == b].sum()
            Y = res["by_band"][DENSITY_LABELS[b]]["area_m2"]["point"]
            f[b] = Y / X if X > 0 else 0.0
        levels[name] = f.tolist()
        pred = pd.Series(x * f[band]).groupby(frame["gem_i"].to_numpy()).sum()
        by_ags[name + "_area_m2"] = pred.reindex(range(len(gem))).fillna(0).to_numpy()
    res["geography_levels_per_band"] = levels

    res["design"] = {"batches": batches, "n_roofs_in_batches": int(len(d)),
                     "n_decided": int(len(dec)), "n_unclear_or_untraced": unclear,
                     "n_strata_answered": int(len(n_dec)), "n_strata": int(len(st)),
                     "n_variance_groups": n_groups,
                     "kwp_per_m2": KWP_PER_M2, "kwp_per_m2_alt": KWP_PER_M2_ALT,
                     "n_boot": N_BOOT, "target_mapped": design["n_target_mapped"],
                     "final": bool(args.final)}
    res["generated_utc"] = now_utc()
    res["rule"] = RULE
    est_path, ags_path = OUT / "estimate.json", OUT / "estimate_by_ags.parquet"
    est_path.write_text(json.dumps(res, indent=1) + "\n")
    by_ags.to_parquet(ags_path, index=False)
    h1, h2 = sha256(est_path), sha256(ags_path)
    with (OUT / "seal.log").open("a") as fh:
        fh.write(json.dumps({"time_utc": res["generated_utc"], "batches": batches,
                             "final": bool(args.final), "estimate.json": h1,
                             "estimate_by_ags.parquet": h2}) + "\n")
    nat = res["national"]
    print(f"batches {batches}: {len(dec):,} decided roofs, {int(yc.sum())} with PV, "
          f"{unclear} unclear/untraced")
    print(f"national, arrays <= 400 m2: {nat['mwp_018']['point']:,.0f} MWp at 0.18 "
          f"(90% {nat['mwp_018']['lo90']:,.0f}-{nat['mwp_018']['hi90']:,.0f}, "
          f"half-width {nat['area_m2']['half_width_rel']:.1%}); PV roofs {nat['count']['point']:,.0f}")
    print(f"L2 (France price): {res['L2_france_price']['national_mwp_018']:,.0f} MWp")
    print(f"sealed: {est_path.name} {h1[:12]}, {ags_path.name} {h2[:12]} -> seal.log")
    return 0


# --------------------------------------------------------------------------- gate (pilot)

def cmd_gate(args) -> int:
    """Gate 1, after the pilot: controls' recall, unclear share, PV rate against the prior,
    minutes per roof and the hours the target would take."""
    design = json.loads((OUT / "design.json").read_text())
    st = pd.read_csv(OUT / "strata.csv")
    key = pd.read_csv(OUT / "key_open_after_review.csv", dtype={"ags": str})
    ver = pd.read_csv(OUT / "verdicts.csv")
    m = key.merge(ver, on=["sample_id", "batch"], how="left")
    m["verdict"] = m["verdict"].fillna("")
    m = m[m["batch"] <= args.batch]
    roofs, ctl = m[~m["is_control"].astype(bool)], m[m["is_control"].astype(bool)]
    seen = roofs[roofs["verdict"] != ""]
    traced = seen["n_pv"].fillna(0) > 0
    unclear = float(((seen["verdict"] == "unclear") | ((seen["verdict"] == "pv") & ~traced)).mean()) \
        if len(seen) else math.nan
    w = st.set_index("sid")["N"] / st.set_index("sid")["n_target"].clip(lower=1)
    pv_rate = float(np.average(traced, weights=seen["sid"].map(w))) if len(seen) else math.nan
    prior = float((st["N"] * st["prior_pv"]).sum() / st["N"].sum())
    cdone = ctl[ctl["verdict"] != ""]
    recall = float((cdone["n_pv"].fillna(0) > 0).mean()) if len(cdone) else math.nan
    t = pd.to_datetime(m.loc[m["verdict"] != "", "time_utc"], errors="coerce", utc=True).dropna().sort_values()
    gaps = t.diff().dt.total_seconds().dropna() / 60
    mpr = float(gaps[gaps < 15].median()) if len(gaps) else math.nan
    hours = mpr * design["n_target_mapped"] * (1 + CONTROL_SHARE) / 60 if mpr == mpr else math.nan
    kwp_m2 = None
    if len(cdone):
        c = cdone[cdone["n_pv"].fillna(0) > 0]
        area = c["area_pv_le400_m2"].fillna(0) + c["area_pv_gt400_m2"].fillna(0)
        if area.sum() > 0:
            kwp_m2 = float(c["kw"].sum() / area.sum())
    checks = {
        "controls_recall": (recall, recall >= 0.9 if recall == recall else None, f"{len(cdone)} controls seen"),
        "unclear_share": (unclear, unclear <= 0.10 if unclear == unclear else None, f"{len(seen)} roofs seen"),
        "pv_rate_vs_prior": (pv_rate / prior if prior else math.nan,
                             0.5 <= pv_rate / prior <= 2 if pv_rate == pv_rate else None,
                             f"weighted PV rate {pv_rate:.3f} vs prior {prior:.3f}"),
        "minutes_per_roof": (mpr, None, f"projected {hours:.0f} h for the target"),
    }
    for k, (v, ok, note) in checks.items():
        flag = "" if ok is None else ("PASS" if ok else "FAIL")
        print(f"{k:<18} {v:8.3f}  {flag:<4}  {note}")
    if kwp_m2:
        print(f"module constant from traced controls: {kwp_m2:.3f} kWp/m2 (all their arrays)")
    (OUT / f"gate_batch{args.batch}.json").write_text(json.dumps(
        {k: {"value": v, "pass": ok, "note": n} for k, (v, ok, n) in checks.items()}
        | {"kwp_per_m2_controls": kwp_m2, "generated_utc": now_utc()}, indent=1) + "\n")
    return 0


# --------------------------------------------------------------------------- evaluate (opens the register)

def check_seal() -> dict:
    log = OUT / "seal.log"
    if not log.exists():
        raise SystemExit("no seal.log: run `estimate` first")
    last = json.loads(log.read_text().strip().splitlines()[-1])
    for name in ("estimate.json", "estimate_by_ags.parquet"):
        if sha256(OUT / name) != last[name]:
            raise SystemExit(f"{name} does not match its sealed hash: re-run `estimate`")
    return last


def truth_at(ev: pd.DataFrame, when: pd.DataFrame, col: str) -> pd.DataFrame:
    """Register totals per AGS at that AGS's date in `when[col]`."""
    m = ev.merge(when[["ags", col]], on="ags", how="inner")
    m = m[m["date"] <= m[col]]
    return m.groupby("ags")[["dn_le72", "dkw_le72", "dn_all", "dkw_all"]].sum()


def cmd_evaluate(args) -> int:
    seal = check_seal()
    est = json.loads((OUT / "estimate.json").read_text())
    by_ags = pd.read_parquet(OUT / "estimate_by_ags.parquet")
    ev = pd.read_parquet(SEALED / "truth_events.parquet")
    dates = pd.read_parquet(DATA / "imagery_dates.parquet")
    # Register Gemeinden the frame's (newer) boundaries do not know: their Land's middle date.
    extra = pd.DataFrame({"ags": sorted(set(ev["ags"]) - set(dates["ags"]))})
    extra["land"] = extra["ags"].str[:2].astype(int)
    for c in ("date_lo", "date_hi", "date_mid"):
        extra[c] = extra["land"].map(dates.groupby("land")[c].median())
    when = pd.concat([dates, extra], ignore_index=True)
    t_mid = truth_at(ev, when, "date_mid")
    t_lo, t_hi = truth_at(ev, when, "date_lo"), truth_at(ev, when, "date_hi")
    fixed = when.assign(fixed=pd.Timestamp("2025-09-30"))
    t_ref = truth_at(ev, fixed, "fixed")

    def land_sum(t):
        return t.groupby(t.index.str[:2].astype(int)).sum()

    out = {"seal": seal, "estimate_batches": est["design"]["batches"],
           "estimate_final": est["design"]["final"], "generated_utc": now_utc(), "rule": RULE}
    nat_mwp = t_mid["dkw_le72"].sum() / 1000
    e = est["national"]
    hw = e["area_m2"]["half_width_rel"]
    r1 = e["mwp_018"]["lo90"] <= nat_mwp <= e["mwp_018"]["hi90"] and hw is not None and hw <= 0.20
    out["R1_level"] = {
        "truth_mwp_le72_at_flight_dates": nat_mwp,
        "truth_range_mwp_over_flight_windows": [t_lo["dkw_le72"].sum() / 1000, t_hi["dkw_le72"].sum() / 1000],
        "estimate_mwp_018": e["mwp_018"], "estimate_mwp_0150": e["mwp_0150"],
        "rel_error_018": e["mwp_018"]["point"] / nat_mwp - 1,
        "rel_error_0150": e["mwp_0150"]["point"] / nat_mwp - 1,
        "half_width_rel": hw, "pass": bool(r1)}
    out["R1b_count"] = {"truth_units_le72": float(t_mid["dn_le72"].sum()),
                        "estimate_pv_roofs": e["count"],
                        "ratio": e["count"]["point"] / t_mid["dn_le72"].sum()}
    lt, ltl, lth = land_sum(t_mid), land_sum(t_lo), land_sum(t_hi)
    lands = {}
    covered = 0
    for l in sorted(LANDS):
        b = est["by_land"][str(l)]["mwp_018"]
        tr = lt["dkw_le72"].get(l, 0.0) / 1000
        ok = b["lo90"] <= tr <= b["hi90"]
        covered += int(bool(ok))
        lands[LANDS[l]] = {"truth_mwp": tr, "truth_range": [ltl["dkw_le72"].get(l, 0) / 1000,
                                                             lth["dkw_le72"].get(l, 0) / 1000],
                           "estimate": b, "rel_error": b["point"] / tr - 1 if tr else None,
                           "covered": bool(ok),
                           "L2_mwp": est["L2_france_price"]["by_land_mwp_018"][str(l)]}
    out["R2_intervals"] = {"covered": covered, "of": len(LANDS), "pass": covered >= 12, "lands": lands}

    key = pd.read_csv(OUT / "key_open_after_review.csv", dtype={"ags": str})
    ver = pd.read_csv(OUT / "verdicts.csv")
    c = key[key["is_control"].astype(bool) & key["batch"].isin(est["design"]["batches"])] \
        .merge(ver, on=["sample_id", "batch"], how="left")
    c = c[c["verdict"].fillna("") != ""]
    found = c["n_pv"].fillna(0) > 0
    recall = float(found.mean()) if len(c) else None
    area = (c.loc[found, "area_pv_le400_m2"].fillna(0) + c.loc[found, "area_pv_gt400_m2"].fillna(0)).sum()
    out["R3_reviewers"] = {"controls_seen": int(len(c)), "found": int(found.sum()),
                           "recall": recall, "pass": recall is not None and recall >= 0.9,
                           "kwp_per_m2_from_controls": float(c.loc[found, "kw"].sum() / area) if area > 0 else None}

    geo = by_ags.set_index("ags").join(t_mid[["dkw_le72"]], how="inner")
    geo = geo[geo["dkw_le72"] > 0]
    res4 = {}
    for col in [c for c in by_ags.columns if c.endswith("_area_m2")]:
        pred = geo[col] * KWP_PER_M2
        err = (pred / geo["dkw_le72"] - 1).abs()
        res4[col.removesuffix("_area_m2")] = {
            "median_abs_pct_err": float(err.median() * 100),
            "spearman": float(pred.rank().corr(geo["dkw_le72"].rank())),
            "n_gemeinden": int(len(geo))}
    g0 = res4.get("G0_roof_area", {}).get("median_abs_pct_err")
    for k, v in res4.items():
        if k != "G0_roof_area" and g0 is not None:
            v["beats_G0_by_5_points"] = bool(v["median_abs_pct_err"] <= g0 - 5)
    out["R4_ranker"] = res4
    out["unmatched_register_gemeinden"] = int(len(extra))
    out["L2_france_price"] = {"mwp_018": est["L2_france_price"]["national_mwp_018"],
                              "rel_error": est["L2_france_price"]["national_mwp_018"] / nat_mwp - 1}
    out["epoch_gap"] = {"truth_mwp_at_2025_09_30": t_ref["dkw_le72"].sum() / 1000,
                        "truth_mwp_at_flight_dates": nat_mwp,
                        "ratio": nat_mwp / (t_ref["dkw_le72"].sum() / 1000)}
    (OUT / "evaluation.json").write_text(json.dumps(out, indent=1, default=float) + "\n")
    print(json.dumps({k: out[k] for k in ("R1_level", "R1b_count")}, indent=1, default=float))
    print(f"R2: {covered}/16 Laender covered -> {'PASS' if covered >= 12 else 'FAIL'}")
    print(f"R3: recall {recall} on {len(c)} controls")
    print(json.dumps(res4, indent=1))
    print(f"L2 France price: {out['L2_france_price']}")
    print(f"wrote {OUT / 'evaluation.json'}")
    return 0


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("truth")
    p.add_argument("--mastr-db", type=Path, default=MASTR_DB)
    p = sub.add_parser("frame")
    p.add_argument("--workers", type=int, default=4)
    p = sub.add_parser("imagery-dates")
    p.add_argument("--points", type=int, default=2, help="roofs asked per Gemeinde")
    sub.add_parser("design")
    p = sub.add_parser("draw")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("apply")
    p.add_argument("--verdicts", nargs="+", required=True, help="CSV exports of index.html")
    p.add_argument("--arrays", nargs="*", default=[],
                   help="JOSM-saved .osm data layers and/or OSM solar pulls (.geojson/.parquet)")
    p = sub.add_parser("gate")
    p.add_argument("--batch", type=int, default=1)
    p = sub.add_parser("estimate")
    p.add_argument("--batches", type=int, default=None, help="use complete batches up to this one")
    p.add_argument("--ranker", action="append", help="name=parquet of (cell_i,row,score)")
    p.add_argument("--final", action="store_true")
    sub.add_parser("evaluate")
    args = ap.parse_args()
    return {"truth": cmd_truth, "frame": cmd_frame, "imagery-dates": cmd_imagery_dates,
            "design": cmd_design, "draw": cmd_draw, "apply": cmd_apply, "gate": cmd_gate,
            "estimate": cmd_estimate, "evaluate": cmd_evaluate}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

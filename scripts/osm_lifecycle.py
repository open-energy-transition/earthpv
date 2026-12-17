#!/usr/bin/env python
"""Planned, under-construction and disused solar parks in OpenStreetMap, per AOI.

The steps of `earthpv.osm_lifecycle` (its docstring has the owner's rule of 2026-12-17):

    pull     Overpass, tile by tile over the AOI's bbox, clipped to its border:
             data/labels/<aoi>_osm_lifecycle.parquet
    pull-pbf the same from the AOI's Geofabrik extract(s) (--pbf), for when the public
             Overpass instances refuse scripts (2026-12-17)
    screen   the ground screen (scripts/screen_osm_ground_perimeters.py) over the planned and
             under-construction outlines, at the run's own prediction rasters and threshold:
             results/<aoi>_osm_lifecycle/screen.csv. Its det_frac is the share an
             under-construction park is counted at.
    review   the parks tagged as built but named or dated as not built, with no decision in
             configs/osm_lifecycle_overrides.yaml yet: results/<aoi>_osm_lifecycle/review.csv
    publish  the map layer every atlas page fetches at run time:
             docs/assets/labels/osm_lifecycle/<aoi>.geojson

    python scripts/osm_lifecycle.py all --aoi kosovo
    python scripts/osm_lifecycle.py screen --aoi united_kingdom --prob-dir ... --threshold 0.98

`screen` reads the prediction folder and threshold from the last `start screen:` line of
data/<aoi>_pipeline.log unless given. Run `publish` after `prepare_national_osm_solar.py`, so
the counted share it shows is the one the atlas counts.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from earthpv import osm_lifecycle as lc  # noqa: E402

log = logging.getLogger("osm_lifecycle")
DOCS_DIR = Path("docs/assets/labels/osm_lifecycle")


def _tiles(bbox, tile_deg: float):
    x0, y0, x1, y1 = bbox
    for x in np.arange(x0, x1, tile_deg):
        for y in np.arange(y0, y1, tile_deg):
            yield (round(float(x), 4), round(float(y), 4),
                   round(float(min(x + tile_deg, x1)), 4), round(float(min(y + tile_deg, y1)), 4))


def _backoff_query(q: str, timeout: int, tries: int = 7) -> dict:
    """`overpass._run_query` with exponential backoff (60 s doubling), as overpass-api.de asks
    automated clients to retry when it is at capacity."""
    import time

    from earthpv.overpass import _run_query

    wait = 60
    for k in range(tries):
        try:
            return _run_query(q, timeout)
        except RuntimeError as e:
            if k == tries - 1:
                raise
            log.warning("all Overpass instances failed (%s); retrying in %d s", str(e)[:120], wait)
            time.sleep(wait)
            wait *= 2
    raise AssertionError


def pull(aoi: str, tile_deg: float = 10.0, timeout: int = 300) -> Path:
    import geopandas as gpd
    import shapely

    from earthpv.config import Settings
    from earthpv.density import aoi_border
    from earthpv.labels import resolve_aoi
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)

    border = aoi_border(aoi, cfg, settings)
    els, stamps, plant_ids, hits_all = [], [], [], []
    tiles = list(_tiles(cfg["bbox"], tile_deg))
    if border is not None:
        # Indonesia's, Canada's or Chile's bbox is mostly sea or a neighbour.
        near = border.buffer(0.05)
        tiles = [t for t in tiles if shapely.box(*t).intersects(near)]
    for k, t in enumerate(tiles, 1):
        q_plants, q_other = lc.overpass_queries(t, timeout)
        dp = _backoff_query(q_plants, timeout)
        hits = [e for e in dp.get("elements", []) if lc.wanted(e.get("tags", {}))]
        hits_all += hits
        plant_ids += [f"osm-{e['type']}/{e['id']}" for e in hits]
        do = _backoff_query(q_other, timeout)
        els += do.get("elements", [])
        stamps += [(d.get("osm3s") or {}).get("timestamp_osm_base") for d in (dp, do)]
        log.info("%s tile %d/%d %s: %d plants, %d kept; %d other features", aoi, k, len(tiles),
                 t, len(dp.get("elements", [])), len(hits), len(do.get("elements", [])))
    # A plant already in the AOI's label pull takes its outline from there: only the tags
    # had to travel. The rest (mapped since that pull) is fetched with geometry by id.
    geoms = {}
    lab = Path("data/labels") / f"{aoi}_overpass_solar.parquet"
    if lab.exists() and plant_ids:
        L = gpd.read_parquet(lab, columns=["id", "geometry"])
        L = L[L["id"].isin(set(plant_ids))]
        geoms = dict(zip(L["id"], L.geometry))
        tag_of = {f"osm-{e['type']}/{e['id']}": e for e in hits_all}
        els += [{**tag_of[i], "_geom": g} for i, g in geoms.items()]
    ids = sorted(set(plant_ids) - set(geoms))
    for k in range(0, len(ids), 200):
        by_type: dict[str, list[str]] = {}
        for s in ids[k:k + 200]:
            typ, num = s[len("osm-"):].split("/")
            by_type.setdefault(typ, []).append(num)
        q = f"[out:json][timeout:{timeout}];(" + "".join(
            f"{typ}(id:{','.join(nums)});" for typ, nums in by_type.items()) + ");out meta geom;"
        els += _backoff_query(q, timeout).get("elements", [])
    g = lc.elements_to_frame(els)
    if border is not None and len(g):
        rep = g.geometry.representative_point()
        g = g[shapely.contains_xy(border, rep.x.values, rep.y.values)].reset_index(drop=True)
    g["osm_as_of"] = min(s for s in stamps if s) if any(stamps) else None
    out = lc.pull_path(aoi)
    g.to_parquet(out)
    log.info("%s: %d features (%s) -> %s", aoi, len(g),
             g["tag_status"].fillna("flag only").value_counts().to_dict(), out)
    return out


def _keep(tags: dict) -> bool:
    """What the pull keeps: a plant whose tags or name/date say not built, a generator whose
    tags do, and anything carrying its lifecycle on the source tag itself."""
    if any(tags.get(f"{p}:{s}:source") == "solar" for p in ("construction", "proposed", "planned")
           for s in ("plant", "generator")):
        return True
    if tags.get("plant:source") == "solar":
        return lc.wanted(tags)
    if tags.get("generator:source") == "solar":
        return lc.classify(tags) is not None
    return False


def pull_pbf(aoi: str, pbfs: list[Path], keep_dir: Path | None = None) -> Path:
    """The same pull from Geofabrik extracts (`scripts/labels_from_pbf.py`'s osmium steps):
    the public Overpass instances refused automated queries on 2026-12-17. `osm_as_of` is
    the extract's replication time."""
    import importlib.util
    import shutil

    import shapely

    from earthpv.config import Settings
    from earthpv.density import aoi_border
    from earthpv.labels import resolve_aoi

    spec = importlib.util.spec_from_file_location("labels_from_pbf",
                                                  ROOT / "scripts" / "labels_from_pbf.py")
    lfp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lfp)
    filters = (*lfp.SOLAR_FILTERS,
               *(f"nwr/{p}:{s}:source=solar" for p in ("construction", "proposed", "planned")
                 for s in ("plant", "generator")))
    with tempfile.TemporaryDirectory(dir=str(keep_dir) if keep_dir else None) as td:
        opl = lfp.extract_solar_opl([Path(p) for p in pbfs], Path(td), filters)
        if keep_dir:
            for f in Path(td).glob("solar_*.osm.pbf"):
                shutil.copy(f, Path(keep_dir) / f"{aoi}_{f.name}")
        objs, way_coords = lfp.read_opl(opl)
    els = lfp.to_elements(objs, way_coords, keep=_keep)
    g = lc.elements_to_frame(els)
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    border = aoi_border(aoi, cfg, settings)
    if border is not None and len(g):
        rep = g.geometry.representative_point()
        g = g[shapely.contains_xy(border, rep.x.values, rep.y.values)].reset_index(drop=True)
    stamps = [lfp.replication_time(Path(p)) for p in pbfs]
    g["osm_as_of"] = min(s for s in stamps if s) if any(stamps) else None
    g["source_file"] = ",".join(Path(p).name for p in pbfs)
    out = lc.pull_path(aoi)
    g.to_parquet(out)
    log.info("%s: %d features (%s) from %s -> %s", aoi, len(g),
             g["tag_status"].fillna("flag only").value_counts().to_dict(),
             ",".join(map(str, pbfs)), out)
    return out


def _last_screen_args(aoi: str) -> tuple[Path | None, float]:
    """`--prob-dir` and `--threshold` of the run's own ground screen (its pipeline log)."""
    log_path = Path("data") / f"{aoi}_pipeline.log"
    if not log_path.exists():
        return None, 0.3
    lines = [ln for ln in log_path.read_text(errors="replace").splitlines()
             if "start screen:" in ln]
    if not lines:
        return None, 0.3
    ln = lines[-1]
    pd_m = re.search(r"--prob-dir (\S+)", ln)
    th_m = re.search(r"--threshold (\S+)", ln)
    return (Path(pd_m.group(1)) if pd_m else None), (float(th_m.group(1)) if th_m else 0.3)


def screen(aoi: str, prob_dir: Path | None = None, threshold: float | None = None) -> Path | None:
    g = lc.load(aoi)
    if g is None:
        raise SystemExit(f"{aoi}: no pull yet ({lc.pull_path(aoi)})")
    if prob_dir is None or threshold is None:
        p0, t0 = _last_screen_args(aoi)
        prob_dir = prob_dir or p0
        threshold = t0 if threshold is None else threshold
    if prob_dir is None:
        raise SystemExit(f"{aoi}: no --prob-dir given and none in data/{aoi}_pipeline.log")
    sub = g[g["status"].isin(("planned", "construction"))
            & g.geometry.geom_type.isin(("Polygon", "MultiPolygon"))].copy()
    out = lc.screen_path(aoi)
    out.parent.mkdir(parents=True, exist_ok=True)
    if sub.empty:
        pd.DataFrame(columns=["id", "area_m2", "area_km2", "imaged_frac", "det_frac", "p_max",
                              "osm_timestamp", "screen"]).to_csv(out, index=False)
        log.info("%s: nothing planned or under construction to screen", aoi)
        return out
    sub["placement"] = "ground"
    with tempfile.TemporaryDirectory() as td:
        lab = Path(td) / "lifecycle.parquet"
        sub[["id", "placement", "area_m2", "osm_timestamp", "geometry"]].to_parquet(lab)
        cmd = [sys.executable, str(ROOT / "scripts" / "screen_osm_ground_perimeters.py"),
               "--aoi", aoi, "--labels", str(lab), "--prob-dir", str(prob_dir),
               "--min-area-m2", "0", "--threshold", str(threshold), "--out", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            sys.stderr.write(r.stdout[-2000:] + r.stderr[-4000:])
            raise SystemExit(f"{aoi}: screen failed (rc {r.returncode})")
    s = pd.read_csv(out)
    (out.parent / "screen_args.json").write_text(json.dumps(
        {"prob_dir": str(prob_dir), "threshold": threshold, "made": str(date.today())}, indent=2))
    log.info("%s: screened %d outlines at %s > %g: %s", aoi, len(s), prob_dir, threshold,
             s["screen"].value_counts().to_dict())
    return out


def review(aoi: str) -> Path | None:
    p = lc.pending_review(aoi)
    if p is None:
        return None
    out = lc.screen_path(aoi).parent / "review.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["id", "flag", "name", "rated", "start_date", "tags_state", "area_m2", "osm_timestamp"]
    p = p.assign(osm_url=p["id"].str.replace("osm-", "https://www.openstreetmap.org/", regex=False))
    p.sort_values("area_m2", ascending=False)[cols + ["osm_url"]].to_csv(out, index=False)
    log.info("%s: %d flagged parks await a decision -> %s", aoi, len(p), out)
    return out


def _counted(aoi: str) -> dict[str, float]:
    """OSM id -> MWp the national OSM file counts for it (after the construction credit)."""
    p = Path("data/labels") / f"{aoi}_national_osm_solar.parquet"
    if not p.exists():
        return {}
    n = pd.read_parquet(p, columns=["id", "placement", "area_m2", "panel_traced"])
    k = np.where((n["placement"] == "rooftop") | n["panel_traced"].fillna(False).astype(bool),
                 0.18, lc.KWP_PER_M2_LAND)
    return dict(zip(n["id"], n["area_m2"].to_numpy(float) * k / 1e3))


def _text(v) -> str | None:
    """A tag value or None: pandas gives NaN for a missing one, and NaN is truthy."""
    return v if isinstance(v, str) and v else None


def publish(aoi: str, docs_dir: Path = DOCS_DIR) -> Path | None:
    import shapely

    from earthpv import atlas_config

    # A cells-only country (`publish_cells_only` in its atlas config; Ukraine, owner 2026-12-17)
    # publishes nothing that locates a single park, and this layer is outlines, names and
    # points. Exit 0, so the chain logs no "LIFECYCLE LAYER MISSING"; the screen and review
    # files stay local (results/ is ignored).
    if getattr(atlas_config, "publishes_cells_only", lambda _aoi: False)(aoi):
        log.info("%s: configs/atlas/%s.yaml sets publish_cells_only: no lifecycle layer, "
                 "nothing written", aoi, aoi)
        return None

    g = lc.load(aoi)
    if g is None:
        return None
    show = g[g["status"].isin(("planned", "construction"))].copy()
    out = docs_dir / f"{aoi}.geojson"
    counted = _counted(aoi)
    feats = []
    n = {"planned": 0, "construction": 0}
    mw = {"planned": 0.0, "construction": 0.0, "construction_counted": 0.0}
    for _, r in show.sort_values("area_m2", ascending=False).iterrows():
        geom = r.geometry
        if geom.geom_type not in ("Polygon", "MultiPolygon"):
            continue  # a node or an open way: no outline to draw or to price
        st = r["status"]
        if_built = r["area_m2"] * lc.KWP_PER_M2_LAND / 1e3
        cnt = counted.get(r["id"]) if st == "construction" else None
        n[st] += 1
        mw[st] += if_built
        if cnt:
            mw["construction_counted"] += cnt
        props = {
            "id": r["id"], "s": st, "nm": _text(r["name"]),
            "ha": round(r["area_m2"] / 1e4, 1), "mwp": round(if_built, 1),
            "cnt": None if cnt is None else round(cnt, 1),
            "det": None if pd.isna(r["det_frac"]) else round(float(r["det_frac"]), 3),
            "tag": _text(r["tags_state"]), "rated": _text(r["rated"]),
            "sd": _text(r["start_date"]), "by": _text(r["decided_by"]),
            "lab": bool(r["source_tagged"]),
        }
        simple = shapely.set_precision(geom.simplify(0.00005, preserve_topology=True), 1e-5)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": json.loads(shapely.to_geojson(simple))})
        if props["ha"] < 1:
            continue  # a panel row tagged on its own: its outline, but no marker at country zoom
        c = geom.representative_point()
        feats.append({"type": "Feature", "properties": {**props, "pt": True},
                      "geometry": {"type": "Point", "coordinates": [round(c.x, 5), round(c.y, 5)]}})
    fc = {"type": "FeatureCollection",
          "earthpv": {"aoi": aoi, "osm_as_of": str(g["osm_as_of"].iloc[0])[:10] if len(g) else None,
                      "made": str(date.today()), "n": n,
                      "mwp_if_built": {k: round(v, 1) for k, v in mw.items()},
                      "kwp_per_m2_land": lc.KWP_PER_M2_LAND},
          "features": feats}
    out.parent.mkdir(parents=True, exist_ok=True)
    # allow_nan=False: a NaN is not JSON, and the page's fetch would drop the whole layer.
    out.write_text(json.dumps(fc, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    log.info("%s: %d planned (%.0f MWp if built), %d under construction (%.0f MWp outline, "
             "%.0f counted) -> %s", aoi, n["planned"], mw["planned"], n["construction"],
             mw["construction"], mw["construction_counted"], out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["pull", "pull-pbf", "screen", "review", "publish", "all"])
    ap.add_argument("--pbf", type=Path, nargs="+", default=None,
                    help="pull-pbf, or all instead of Overpass: the AOI's Geofabrik extract(s)")
    ap.add_argument("--keep-dir", type=Path, default=None,
                    help="pull-pbf: keep the osmium-filtered extract here")
    ap.add_argument("--aoi", required=True, nargs="+")
    ap.add_argument("--tile-deg", type=float, default=10.0)
    ap.add_argument("--prob-dir", type=Path, default=None)
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--docs-dir", type=Path, default=DOCS_DIR,
                    help="publish: where the page layer goes (default: this tree's "
                         "docs/assets/labels/osm_lifecycle)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for aoi in a.aoi:
        # `all` reads the run's Geofabrik extract when given one (the chain passes the one its
        # labels and the thermal filter came from), Overpass otherwise.
        if a.step == "pull-pbf" or (a.step == "all" and a.pbf):
            pull_pbf(aoi, a.pbf, a.keep_dir)
        if a.step == "pull" or (a.step == "all" and not a.pbf):
            pull(aoi, a.tile_deg)
        if a.step in ("screen", "all"):
            screen(aoi, a.prob_dir, a.threshold)
        if a.step in ("review", "all"):
            review(aoi)
        if a.step == "publish":
            publish(aoi, a.docs_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

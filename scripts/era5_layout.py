#!/usr/bin/env python
"""A published evidence atlas on ERA5's 0.25 degree grid, ready for atlite.

ERA5 (and atlite's cutouts on it) put grid points on whole multiples of 0.25 degree and
treat each as the centre of a cell running from x - 0.125 to x + 0.125 (atlite
`Cutout.grid`; `Cutout.layout_from_capacity_list` snaps a capacity to the nearest centre).
The atlases' 0.1 degree cells do not nest in those: four columns in ten straddle an ERA5
edge, so 64% of the cells cross one.

Nothing is re-estimated. The member's own atlas is recomputed from its own inputs and must
reproduce the published Verified and Best (the control). Each 0.1 degree cell's components
are then split across the ERA5 cells it overlaps by where the things behind them sit:

- hand-mapped OSM (CSP plants included): each installation's point, at the kWp the atlas
  priced it (`osm_mwp`; `osm_mwp_unmatched` from the ones Best counts from the map);
- the model's detections: each priced candidate's recall-corrected kWp, from `density`'s
  own pricing (`seg_ground_mwp`; `mwp_large_roof` outside roofclf's >= 400 m2 domain);
- roofclf's per-cell rows (`small_central`, and `mwp_large_roof` inside its domain): the
  scored buildings of that cell and size bin, weighted by p_roofclf x roof area (cell
  density and size bin, which set the coverage ratio and recall, are fixed within a row);
- the AND-gate floor (`small_low`, on pages built before 2026-11-13 only): its buildings;
- judged parks: their outlines; Best's per-cell floor lift: the cell's Verified
  installations and judged parks, which are what the floor holds Best to.

A component with nothing to locate it in a cell is split by area. Every national total is
therefore the page's to rounding, and the per-cell rules (the floor, roofclf's domain, the
OSM absorption) stay those of the 0.1 degree cells they were defined on.

Best is also split by what an atlite user models differently: rooftop PV, ground-mounted
PV and CSP (a solar thermal plant, at its electric rating, not PV). The model detections
beyond the country's border (a border cell is kept whole) are carried apart, so a layout
summing two neighbours can leave them out (`--combine`).

    python scripts/era5_layout.py --aoi pakistan --aoi india --combine pakistan_india
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

log = logging.getLogger("era5_layout")

ERA5_DEG = 0.25
HALF = ERA5_DEG / 2
NATIVE_DEG = 0.1
EPS = 1e-9

PK_D = "data/roofclf_national_with_sppi/pakistan/density"
MEMBERS = {
    # The published v16 chain (/home/tobi/earthpv_data/stage_wt_q41/run_chain.sh).
    "pakistan": {
        "spec": {
            "osm_solar": "data/labels/pakistan_overpass_solar.parquet",
            "sub400_central_cells": f"{PK_D}/sub400_central_incremental_buildings.parquet",
            "ge400_roof_cells": f"{PK_D}/ge400_roof_incremental_buildings.parquet",
            "published_page": "docs/assets/interactive/pakistan_evidence_atlas.html",
        },
        "roofclf_prob": "data/roofclf_national_with_sppi/pakistan/prob",
        "label": "Pakistan",
    },
    # scripts/run_country_compute.sh's atlas step, rebuilt 2026-11-07 for CSP.
    "india": {
        "spec": {
            "osm_solar": "data/labels/india_national_osm_solar.parquet",
            "include_offgrid_osm": True,
            "published_page": "results/india_pv_evidence_atlas.html",
        },
        "label": "India",
    },
}
SIZE_EDGES = (0.0, 100.0, 400.0, 1000.0, 5000.0, 20000.0, 100000.0, float("inf"))
# Components split with a sub-key: placement (roof / ground / csp) or border (in / out).
SUBBED = ("osm_mwp", "osm_mwp_unmatched", "best_floor_lift", "mwp_large_roof", "seg_ground_mwp")


def era5_k(v) -> np.ndarray:
    """ERA5 cell index along one axis: the cell centred on k * 0.25."""
    return np.floor((np.asarray(v, dtype=float) + HALF) / ERA5_DEG + EPS).astype(np.int64)


def page_data(path: str | Path) -> tuple[str, dict, re.Match]:
    html = Path(path).read_text()
    m = re.search(r'(<script id="pv" type="application/json">)(.*?)(</script>)', html, re.S)
    if not m:
        raise ValueError(f"{path}: no `pv` data block")
    return html, json.loads(m.group(2)), m


# --------------------------------------------------------------------------------------
# 1. The control: the member's atlas recomputed, with the per-item joins it made
# --------------------------------------------------------------------------------------

def control(inp: dict, work: Path) -> tuple[dict, list[pd.DataFrame]]:
    """`build_evidence_atlas(cells_only=True)` on the member's own inputs, keeping every
    frame it joined to the grid's cells (OSM installations, roofclf rows, judged parks)."""
    import geopandas

    from earthpv.atlas import build_evidence_atlas
    from earthpv.combine import _atlas_kwargs

    captured: list[pd.DataFrame] = []
    orig = geopandas.sjoin

    def _sjoin(left, right, *a, **k):
        out = orig(left, right, *a, **k)
        if "cell" in right.columns:
            captured.append(out)
        return out

    geopandas.sjoin = _sjoin
    try:
        res = build_evidence_atlas(
            inp["aoi"], Path(inp["density_dir"]), out=work / f"{inp['aoi']}_control.html",
            cells_only=True, fetch_imagery_dates=False, fetch_irradiance=False,
            **_atlas_kwargs(inp, global_roofclf=False))
    finally:
        geopandas.sjoin = orig
    _, data, _ = page_data(inp["published_page"])
    pub = data["totals"]
    got = {"mwp_verified": round(res["total_verified"], 1), "mwp_best": round(res["total_best"], 1)}
    bad = {k: (got[k], pub[k]) for k in got if abs(got[k] - float(pub[k])) > 0.15}
    if bad:
        raise RuntimeError(f"{inp['aoi']}: control does not reproduce the page {bad}")
    log.info("%s control reproduces the page: Verified %.1f, Best %.1f MWp",
             inp["aoi"], got["mwp_verified"], got["mwp_best"])
    return res, captured


def _pick(captured, test, what, required=True):
    for df in captured:
        if test(set(df.columns)):
            return df.dropna(subset=["cell"])
    if required:
        raise RuntimeError(f"the control made no {what} join")
    return None


# --------------------------------------------------------------------------------------
# 2. Items: where each component's capacity sits inside its 0.1 degree cell
# --------------------------------------------------------------------------------------

def _items(cell, x, y, w, sub) -> pd.DataFrame:
    return pd.DataFrame({"cell": np.asarray(cell, dtype=object), "kx": era5_k(x),
                         "ky": era5_k(y), "sub": np.asarray(sub, dtype=object),
                         "w": np.asarray(w, dtype=float)})


def _pt(df):
    g = df.geometry
    return g.x.to_numpy(), g.y.to_numpy()


def candidate_items(inp: dict, border) -> pd.DataFrame:
    """Every priced detection with its recall-corrected kWp, exactly as `density` priced
    it (checked against the run's own grid), and whether it lies inside the border."""
    from earthpv import capacity_calibration as cc
    from earthpv import density as dn
    from earthpv.combine import _origin_from_grid

    ddir = Path(inp["density_dir"])
    meta = json.loads((ddir / "meta.json").read_text())
    raw = gpd.read_parquet(inp["candidates"])
    table = cc.load_table(Path(meta.get("calibration") or cc.default_table_path(inp["aoi"])))
    cands, _ = dn.priced_candidates(inp["aoi"], raw, table,
                                    meta.get("max_candidate_m2", dn.MAX_CANDIDATE_M2))
    grid = gpd.read_parquet(ddir / "grid.geoparquet")
    origin = tuple(meta.get("grid_origin") or _origin_from_grid(grid))
    est = dn.candidate_estimates(
        cands, table, origin, set(grid["cell"]),
        recall_floor=meta.get("recall_floor", cc.DEFAULT_RECALL_FLOOR),
        kwp_module=meta.get("kwp_per_m2_module", dn.DEFAULT_KWP_PER_M2_MODULE),
        kwp_land=meta.get("kwp_per_m2_land", dn.DEFAULT_KWP_PER_M2_LAND), country=border)
    est = est[est["in_manifest"].astype(bool)]
    a, b = est["est_kwp_rc"].sum() / 1000, float(grid["est_mwp_rc"].sum())
    if abs(a - b) > max(0.5, 1e-4 * b):
        raise RuntimeError(f"{inp['aoi']}: priced candidates give {a:,.1f} MWp against the "
                           f"density run's {b:,.1f}; not the run's population")
    log.info("%s: %d priced detections, %.1f MWp recall-corrected (density run %.1f), "
             "%.1f MWp of it beyond the border", inp["aoi"], len(est), a, b,
             est.loc[~est["in_country"].astype(bool), "est_kwp_rc"].sum() / 1000)
    roof = est["placement"].astype(str).to_numpy() == "rooftop"
    sub = np.where(est["in_country"].astype(bool), "in", "out")
    it = _items(est["cell"], est["x"], est["y"], est["est_kwp_rc"], sub)
    it["comp"] = np.where(roof, "seg_roof", "seg_ground")
    return it


def _bins(r: np.ndarray) -> np.ndarray:
    edges = np.asarray(SIZE_EDGES)
    return np.clip(np.searchsorted(edges, r, side="right") - 1, 0, len(edges) - 2)


def _cell_building_shares(args) -> pd.DataFrame | None:
    """One scored cell's buildings, summed per (size bin, ERA5 cell): p_roofclf x roof
    area (what a probability-weighted row is proportional to) and roof area."""
    import pyarrow.parquet as pq
    import shapely

    path, cell = args
    if not Path(path).exists() or pq.read_metadata(path).num_rows == 0:
        return None
    tab = pq.read_table(path, columns=["geometry", "roof_area_m2", "p_roofclf"])
    r = tab.column("roof_area_m2").to_numpy(zero_copy_only=False).astype(float)
    p = tab.column("p_roofclf").to_numpy(zero_copy_only=False).astype(float)
    c = shapely.centroid(shapely.from_wkb(tab.column("geometry").to_numpy(zero_copy_only=False)))
    x, y = shapely.get_x(c), shapely.get_y(c)
    ok = np.isfinite(x) & np.isfinite(y) & (r > 0)
    pw = np.where(np.isfinite(p), p, 0.0) * r
    df = pd.DataFrame({"bin": _bins(r[ok]), "kx": era5_k(x[ok]), "ky": era5_k(y[ok]),
                       "pr": pw[ok], "roof": r[ok]})
    out = df.groupby(["bin", "kx", "ky"], as_index=False)[["pr", "roof"]].sum()
    out["cell"] = cell
    return out


def roofclf_shares(prob_dir: Path, cells: list[str], workers: int = 6) -> pd.DataFrame:
    jobs = [(str(prob_dir / f"{c}.parquet"), c) for c in cells]
    out = []
    with ProcessPoolExecutor(workers) as ex:
        for k, df in enumerate(ex.map(_cell_building_shares, jobs, chunksize=4)):
            if df is not None:
                out.append(df)
            if (k + 1) % 250 == 0:
                log.info("roofclf building shares: %d/%d straddling cells read", k + 1, len(jobs))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(
        columns=["bin", "kx", "ky", "pr", "roof", "cell"])


def row_items(rows: gpd.GeoDataFrame, joined: pd.DataFrame, value_col: str,
              shares: pd.DataFrame, comp: str) -> pd.DataFrame:
    """roofclf's (cell, size bin) rows as items: a row whose cell straddles an ERA5 edge is
    split by its buildings' p x roof area in that bin; any other row sits at its point."""
    r = rows.loc[joined.index].copy()
    r["cell"] = joined["cell"].to_numpy()
    r["bin"] = _bins(r["size_bin_lo"].to_numpy(float) + 1e-6)
    x, y = _pt(r)
    r["kx"], r["ky"] = era5_k(x), era5_k(y)
    sh = shares.merge(r[["cell", "bin"]].drop_duplicates(), on=["cell", "bin"])
    sh = sh[sh["pr"] > 0]
    tot = sh.groupby(["cell", "bin"])["pr"].transform("sum")
    sh = sh.assign(s=sh["pr"] / tot)
    split = r.merge(sh[["cell", "bin", "kx", "ky", "s"]], on=["cell", "bin"],
                    suffixes=("_row", ""))
    split["w"] = split[value_col] * split["s"]
    whole = r[~r.set_index(["cell", "bin"]).index.isin(
        split.set_index(["cell", "bin"]).index)]
    out = pd.concat([
        split[["cell", "kx", "ky", "w"]],
        whole.assign(w=whole[value_col])[["cell", "kx", "ky", "w"]],
    ], ignore_index=True)
    out["sub"] = "in"
    out["comp"] = comp
    log.info("%s: %d rows, %d split across ERA5 cells by their buildings, %.1f MWp",
             comp, len(r), split.groupby(["cell", "bin"]).ngroups, out["w"].sum() / 1000)
    return out


# --------------------------------------------------------------------------------------
# 3. Splitting each 0.1 degree cell's components across ERA5 cells
# --------------------------------------------------------------------------------------

def area_parts(cells: pd.DataFrame) -> pd.DataFrame:
    """Each 0.1 degree cell's overlap with ERA5 cells, as fractions of its area."""
    rows = []
    for cell, x0, y0 in zip(cells["cell"], cells["lon0"], cells["lat0"]):
        x1, y1 = x0 + NATIVE_DEG, y0 + NATIVE_DEG
        for kx in range(int(era5_k(x0)), int(era5_k(x1 - EPS)) + 1):
            ox = min(x1, kx * ERA5_DEG + HALF) - max(x0, kx * ERA5_DEG - HALF)
            for ky in range(int(era5_k(y0)), int(era5_k(y1 - EPS)) + 1):
                oy = min(y1, ky * ERA5_DEG + HALF) - max(y0, ky * ERA5_DEG - HALF)
                if ox > EPS and oy > EPS:
                    rows.append((cell, kx, ky, ox * oy / NATIVE_DEG ** 2))
    return pd.DataFrame(rows, columns=["cell", "kx", "ky", "frac"])


def split(values: pd.Series, items: pd.DataFrame, parts: pd.DataFrame,
          default_sub: str) -> tuple[pd.DataFrame, float]:
    """`values` (per 0.1 degree cell) spread over (ERA5 cell, sub) by the items' weights in
    each cell; a cell with no weighted item is spread by area. Returns the pieces and the
    share of the total that had to be spread by area."""
    values = values[values != 0]
    it = items[items["cell"].isin(values.index) & (items["w"] > 0)]
    g = it.groupby(["cell", "kx", "ky", "sub"], as_index=False)["w"].sum()
    g["v"] = g["w"] / g.groupby("cell")["w"].transform("sum") * g["cell"].map(values)
    miss = values.index.difference(pd.Index(g["cell"].unique()))
    p = parts[parts["cell"].isin(miss)].copy()
    p["sub"] = default_sub
    p["v"] = p["frac"] * p["cell"].map(values)
    total = float(values.sum())
    by_area = float(values.loc[miss].sum()) / total if total else 0.0
    return pd.concat([g[["cell", "kx", "ky", "sub", "v"]],
                      p[["cell", "kx", "ky", "sub", "v"]]], ignore_index=True), by_area


def build_member(aoi: str, out_dir: Path, workers: int) -> dict:
    from earthpv.combine import country_border, member_inputs

    m = MEMBERS[aoi]
    inp = member_inputs(aoi, m["spec"])
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    res, captured = control(inp, work)
    cells = res["cells"].drop(columns="geometry").copy()
    cells["cell"] = cells["cell"].astype(str)
    border = country_border(aoi)

    # Items, by component.
    osm = _pick(captured, lambda c: {"matched", "kwp", "csp", "placement"} <= c, "OSM")
    ge = _pick(captured, lambda c: "est_kwp_ge400_roof" in c, "ge400 roofclf", required=False)
    low = _pick(captured, lambda c: "est_kwp_sub400_and_gate" in c, "AND-gate", required=False)
    cen = _pick(captured, lambda c: "est_kwp_sub400" in c, "sub-400 roofclf", required=False)
    jud = _pick(captured, lambda c: c - {"geometry", "index_right", "cell"} == {"mwp"},
                "judged parks", required=False)
    ge_domain = set(ge["cell"]) if ge is not None else set()

    ox, oy = _pt(osm)
    place = np.where(osm["csp"].astype(bool), "csp",
                     np.where(osm["placement"].astype(str) == "rooftop", "roof", "ground"))
    counted = ~osm["matched"].astype(bool).to_numpy()
    if ge_domain:
        counted |= (osm["placement"].astype(str) == "rooftop").to_numpy() & osm["cell"].isin(
            ge_domain).to_numpy()
    kwp = osm["kwp"].to_numpy(float)
    items = {
        "osm_mwp": _items(osm["cell"], ox, oy, kwp, place),
        "osm_mwp_unmatched": _items(osm["cell"], ox, oy, kwp * counted, place),
        "csp_mwp": _items(osm["cell"], ox, oy, kwp * (place == "csp"), "csp"),
        "osm_n": _items(osm["cell"], ox, oy, np.ones(len(osm)), "all"),
    }
    # Best always counts a CSP plant in full, so the floor never lifts a cell for one.
    floor_parts = [items["osm_mwp"][items["osm_mwp"]["sub"] != "csp"]]
    if low is not None:
        lx, ly = _pt(low)
        items["small_low"] = _items(low["cell"], lx, ly, low["est_kwp_sub400_and_gate"], "roof")
        floor_parts.append(items["small_low"])
    if jud is not None:
        jx, jy = _pt(jud)
        items["judged_park_mwp"] = _items(jud["cell"], jx, jy, jud["mwp"], "ground")
        floor_parts.append(items["judged_park_mwp"])
    items["best_floor_lift"] = pd.concat(floor_parts, ignore_index=True)

    seg = candidate_items(inp, border)
    items["seg_ground_mwp"] = seg[seg["comp"] == "seg_ground"]
    items["n_pv_buildings"] = seg[seg["comp"] == "seg_roof"].assign(w=1.0, sub="all")
    seg_roof = seg[(seg["comp"] == "seg_roof") & ~seg["cell"].isin(ge_domain)]

    lon0 = cells.set_index("cell")["lon0"]
    lat0 = cells.set_index("cell")["lat0"]

    def straddles(cs):
        cs = pd.Index(cs).intersection(lon0.index)
        x0, y0 = lon0.loc[cs].to_numpy(), lat0.loc[cs].to_numpy()
        s = (era5_k(x0) != era5_k(x0 + NATIVE_DEG - EPS)) | (era5_k(y0) != era5_k(y0 + NATIVE_DEG - EPS))
        return list(cs[s])

    shares = None
    if m.get("roofclf_prob") and (cen is not None or ge is not None):
        need = set()
        for j in (cen, ge):
            if j is not None:
                need |= set(j["cell"])
        todo = straddles(sorted(need))
        log.info("%s: reading %d scored cells that straddle an ERA5 edge (of %d with roofclf "
                 "rows)", aoi, len(todo), len(need))
        shares = roofclf_shares(Path(m["roofclf_prob"]), todo, workers)
    if cen is not None:
        rows = gpd.read_parquet(inp["sub400_central_cells"])
        items["small_central"] = row_items(rows, cen, "est_kwp_sub400", shares, "small_central")
        items["small_outdomain"] = items["small_central"]
    if ge is not None:
        rows = gpd.read_parquet(inp["ge400_roof_cells"])
        ge_items = row_items(rows, ge, "est_kwp_ge400_roof", shares, "ge400")
        items["mwp_large_roof"] = pd.concat([ge_items, seg_roof], ignore_index=True)
    else:
        items["mwp_large_roof"] = seg_roof

    # The page's own cells, for what only the page carries (potential, is_extended).
    html, data, _ = page_data(inp["published_page"])
    pc = pd.DataFrame(data["cells"], columns=data["cell_cols"])
    key = lambda a, b: (np.round(np.asarray(a, float), 3), np.round(np.asarray(b, float), 3))  # noqa: E731
    cells["_k"] = list(zip(*key(cells["lon0"], cells["lat0"])))
    pc["_k"] = list(zip(*key(pc["lon0"], pc["lat0"])))
    extra = [c for c in ("potential_gwh", "potential_mwp", "is_extended") if c in pc.columns]
    cells = cells.merge(pc[["_k", *extra]], on="_k", how="left")
    if len(pc) != len(cells) or (bool(cells[extra].isna().any().any()) if extra else False):
        log.warning("%s: %d page cells against %d control cells", aoi, len(pc), len(cells))
    if shares is not None and "potential_gwh" in cells.columns:
        items["potential"] = shares.assign(w=shares["roof"], sub="all")[
            ["cell", "kx", "ky", "sub", "w"]]

    parts = area_parts(cells[["cell", "lon0", "lat0"]])
    comps = {
        "osm_mwp": ("osm_mwp", "ground"), "osm_mwp_unmatched": ("osm_mwp_unmatched", "ground"),
        "csp_mwp": ("csp_mwp", "csp"), "osm_n": ("osm_n", "all"),
        "small_low": ("small_low", "roof"), "small_central": ("small_central", "in"),
        "small_outdomain": ("small_outdomain", "in"), "small_ground": (None, "ground"),
        "mwp_large_roof": ("mwp_large_roof", "in"), "seg_ground_mwp": ("seg_ground_mwp", "in"),
        "judged_park_mwp": ("judged_park_mwp", "ground"),
        "best_floor_lift": ("best_floor_lift", "ground"),
        "n_pv_buildings": ("n_pv_buildings", "all"),
        "potential_gwh": ("potential", "all"), "potential_mwp": ("potential", "all"),
    }
    vals = cells.set_index("cell")
    pieces, by_area = [], {}
    empty = pd.DataFrame(columns=["cell", "kx", "ky", "sub", "w"])
    for col, (src, dflt) in comps.items():
        if col not in vals.columns:
            continue
        it = items.get(src, empty) if src else empty
        p, a = split(vals[col].astype(float).fillna(0.0), it, parts, dflt)
        by_area[col] = round(a, 4)
        p["col"] = col if col not in SUBBED else col + "__" + p["sub"].astype(str)
        pieces.append(p)
        if col in SUBBED:
            pieces.append(p.assign(col=col))
    long = pd.concat(pieces, ignore_index=True)
    # An empty piece is object-typed and would make every value object, which a numeric
    # sum later drops without a word.
    long = long.astype({"v": float, "kx": np.int64, "ky": np.int64})
    era = long.pivot_table(index=["kx", "ky"], columns="col", values="v", aggfunc="sum",
                           fill_value=0.0)
    era.columns.name = None
    for col in comps:  # a component that is zero in every cell left no pieces
        if col in vals.columns and col not in era.columns:
            era[col] = 0.0

    # Flags and coverage, by area.
    fl = parts.merge(cells[["cell", "in_domain", "model_covered", *(
        ["is_extended"] if "is_extended" in cells.columns else [])]], on="cell")
    agg = fl.assign(imaged=fl["frac"] * fl["model_covered"].astype(bool) * NATIVE_DEG ** 2,
                    native=1).groupby(["kx", "ky"]).agg(
        in_domain=("in_domain", "max"), model_covered=("model_covered", "max"),
        imaged_deg2=("imaged", "sum"), n_native_cells=("native", "sum"),
        **({"is_extended": ("is_extended", "max")} if "is_extended" in fl.columns else {}))
    # Outer: a scored building's centroid can sit just past its 0.1 degree cell's edge.
    era = agg.join(era, how="outer").fillna(0.0).reset_index()
    era["imaged_frac"] = (era.pop("imaged_deg2") / ERA5_DEG ** 2).clip(upper=1.0)

    era = finish(era)
    # Every component is only redistributed: its national sum is the 0.1 degree one.
    check = {}
    for col in [c for c in comps if c in vals.columns]:
        a, b = float(era[col].sum()), float(vals[col].astype(float).fillna(0).sum())
        check[col] = (round(a, 3), round(b, 3))
        if abs(a - b) > max(1e-3, 1e-7 * abs(b)):
            raise RuntimeError(f"{aoi}: {col} sums to {a} on ERA5 against {b} on 0.1 degree")
    for t in ("mwp_best", "mwp_verified"):
        a, b = float(era[t].sum()), float(vals[t].sum())
        if abs(a - b) > 1e-3 * max(1.0, abs(b)):
            raise RuntimeError(f"{aoi}: {t} {a} on ERA5 against {b} (components do not add up)")
    era["country"] = aoi
    meta = {
        "aoi": aoi, "published_page": inp["published_page"],
        "page_totals": {k: data["totals"][k] for k in ("mwp_verified", "mwp_best",
                                                      "mwp_verified_ci", "mwp_best_ci")},
        "n_native_cells": int(len(cells)), "n_era5_cells": int(len(era)),
        "share_split_by_area": by_area,
        "beyond_border_mwp": round(float(era["mwp_best_beyond_border"].sum()), 1),
    }
    return {"era": era, "meta": meta, "html": html, "data": data, "cells_native": cells}


def finish(era: pd.DataFrame) -> pd.DataFrame:
    """Tiers and their splits from the components, as the atlas composes them."""
    def c(name):
        return era[name] if name in era.columns else 0.0

    era["mwp_large"] = c("mwp_large_roof") + c("seg_ground_mwp")
    era["mwp_verified"] = c("osm_mwp") + c("small_low")
    era["mwp_best"] = (c("osm_mwp_unmatched") + era["mwp_large"] + c("small_central")
                       + c("small_outdomain") + c("small_ground") + c("best_floor_lift"))
    era["best_rooftop_mwp"] = (c("mwp_large_roof") + c("small_central") + c("small_outdomain")
                               + c("osm_mwp_unmatched__roof") + c("best_floor_lift__roof"))
    era["best_ground_mwp"] = (c("seg_ground_mwp") + c("small_ground")
                              + c("osm_mwp_unmatched__ground") + c("best_floor_lift__ground"))
    era["best_csp_mw"] = c("osm_mwp_unmatched__csp") + c("best_floor_lift__csp")
    era["verified_rooftop_mwp"] = c("osm_mwp__roof") + c("small_low")
    era["verified_ground_mwp"] = c("osm_mwp__ground")
    era["verified_csp_mw"] = c("osm_mwp__csp")
    era["mwp_best_beyond_border"] = c("mwp_large_roof__out") + c("seg_ground_mwp__out")
    gap = (era["best_rooftop_mwp"] + era["best_ground_mwp"] + era["best_csp_mw"]
           - era["mwp_best"]).abs().max()
    if gap > 1e-6:
        raise RuntimeError(f"rooftop + ground + CSP misses Best by {gap}")
    era["x"] = era["kx"] * ERA5_DEG
    era["y"] = era["ky"] * ERA5_DEG
    era["lon0"] = era["x"] - HALF
    era["lat0"] = era["y"] - HALF
    return era


# --------------------------------------------------------------------------------------
# 4. Outputs: cells, an atlite layout, the page
# --------------------------------------------------------------------------------------

LAYOUT_VARS = {
    "best_mw": ("mwp_best", "Best estimate, all solar (MWp; CSP at its electric MW)"),
    "best_rooftop_mw": ("best_rooftop_mwp", "Best estimate, rooftop PV (MWp)"),
    "best_ground_mw": ("best_ground_mwp", "Best estimate, ground-mounted PV (MWp)"),
    "best_csp_mw": ("best_csp_mw", "Solar thermal power plants (CSP), electric MW, not PV"),
    "verified_mw": ("mwp_verified", "Verified: hand-mapped OSM plus the roofclf+SPPI floor (MWp)"),
    "verified_rooftop_mw": ("verified_rooftop_mwp", "Verified, rooftop PV (MWp)"),
    "verified_ground_mw": ("verified_ground_mwp", "Verified, ground-mounted PV (MWp)"),
    "best_beyond_border_mw": ("mwp_best_beyond_border",
                              "Part of best_mw detected beyond the country's border (MWp)"),
    "imaged_frac": ("imaged_frac", "Share of the cell's area imaged and run through the detectors"),
}


def write_layout(era: pd.DataFrame, path: Path, attrs: dict) -> None:
    """A NetCDF on ERA5's own coordinates (x, y = cell centres, ascending): pass a variable
    straight to atlite as a `layout` (`cutout.pv(..., layout=ds.best_rooftop_mw.reindex_like(
    cutout.data).fillna(0))`). Units are MW, as atlite expects."""
    import xarray as xr

    kx = np.arange(era["kx"].min(), era["kx"].max() + 1)
    ky = np.arange(era["ky"].min(), era["ky"].max() + 1)
    ds = xr.Dataset(coords={"x": np.round(kx * ERA5_DEG, 5), "y": np.round(ky * ERA5_DEG, 5)})
    ix = (era["kx"] - kx[0]).to_numpy()
    iy = (era["ky"] - ky[0]).to_numpy()
    for name, (col, desc) in LAYOUT_VARS.items():
        a = np.zeros((len(ky), len(kx)), dtype="float32")
        a[iy, ix] = era[col].to_numpy(float)
        ds[name] = (("y", "x"), a, {"units": "1" if name == "imaged_frac" else "MW",
                                    "long_name": desc})
    ds["x"].attrs.update(units="degrees_east", long_name="ERA5 cell centre longitude")
    ds["y"].attrs.update(units="degrees_north", long_name="ERA5 cell centre latitude")
    ds.attrs.update({k: (json.dumps(v) if not isinstance(v, (str, int, float)) else v)
                     for k, v in attrs.items()})
    ds.to_netcdf(path, format="NETCDF3_64BIT")


def write_cells(era: pd.DataFrame, path_stem: Path) -> None:
    g = gpd.GeoDataFrame(
        era, geometry=[box(x - HALF, y - HALF, x + HALF, y + HALF)
                       for x, y in zip(era["x"], era["y"])], crs="EPSG:4326")
    g.to_parquet(path_stem.with_suffix(".geoparquet"))
    era.to_csv(path_stem.with_suffix(".csv"), index=False, float_format="%.4f")


PAGE_SUBS = [
    # (old, new, expected count). CELL and HALF come from the data block (0.1 by default).
    ('const KM_PER_DEG_LAT = 110.574, KM_PER_DEG_LON = 111.320;',
     'const KM_PER_DEG_LAT = 110.574, KM_PER_DEG_LON = 111.320;\n'
     '  const CELL = DATA.cell_deg || 0.1, HALF = CELL / 2, CELL_LABEL = DATA.cell_label || "0.1°";', 1),
    ('const cellKm2 = lat0 => (0.1 * KM_PER_DEG_LON * Math.cos((lat0 + 0.05) * Math.PI / 180))\n'
     '    * (0.1 * KM_PER_DEG_LAT);',
     'const cellKm2 = lat0 => (CELL * KM_PER_DEG_LON * Math.cos((lat0 + HALF) * Math.PI / 180))\n'
     '    * (CELL * KM_PER_DEG_LAT);', 1),
    ('coordinates: [[[x, y], [x + 0.1, y], [x + 0.1, y + 0.1], [x, y + 0.1], [x, y]]]}};',
     'coordinates: [[[x, y], [x + CELL, y], [x + CELL, y + CELL], [x, y + CELL], [x, y]]]}};', 1),
    ('geometry: {type: "Point", coordinates: [c[0] + 0.05, c[1] + 0.05]}});',
     'geometry: {type: "Point", coordinates: [c[0] + HALF, c[1] + HALF]}});', 1),
    ('const x = c[0], y = c[1], s = 0.1;', 'const x = c[0], y = c[1], s = CELL;', 1),
    ('const CELLPX0 = 512 * 0.1 / 360;', 'const CELLPX0 = 512 * CELL / 360;', 1),
    ('by 0.1° cell` : MAP_TITLE;', 'by ${CELL_LABEL} cell` : MAP_TITLE;', 1),
    ('const clon = (c[0] + 0.05).toFixed(2), clat = (c[1] + 0.05).toFixed(2);',
     'const clon = (c[0] + HALF).toFixed(3), clat = (c[1] + HALF).toFixed(3);', 1),
    ('per 0.1° cell`;', 'per ${CELL_LABEL} cell`;', 1),
    ('coordinates: [[[x, y], [+(x + 0.1).toFixed(4), y], [+(x + 0.1).toFixed(4), +(y + 0.1).toFixed(4)],\n'
     '          [x, +(y + 0.1).toFixed(4)], [x, y]]]}};',
     'coordinates: [[[x, y], [+(x + CELL).toFixed(4), y], [+(x + CELL).toFixed(4), +(y + CELL).toFixed(4)],\n'
     '          [x, +(y + CELL).toFixed(4)], [x, y]]]}};', 1),
    ('cells × 0.1° ·', 'cells × ${CELL_LABEL} ·', 1),
]


def write_page(member: dict, path: Path, label: str) -> None:
    """The published page with its map, hover and grid downloads on ERA5 cells. Totals,
    provinces, the size chart and the uncertainty are the page's own (they are unchanged);
    the unimaged hatching stays on the 0.1 degree cells it describes."""
    html, data, era = member["html"], dict(member["data"]), member["era"]
    cols = data["cell_cols"]
    rows = []
    for _, r in era.sort_values(["ky", "kx"]).iterrows():
        row = []
        for c in cols:
            v = r[c] if c in r.index else 0.0
            if c in ("lon0", "lat0"):
                row.append(round(float(v), 3))
            elif c in ("in_domain", "is_extended", "model_covered", "n_pv_buildings", "osm_n"):
                row.append(int(round(float(v))))
            else:
                row.append(round(float(v), 3))
        rows.append(row)
    data["cells"] = rows
    data["cell_deg"] = ERA5_DEG
    data["cell_label"] = "0.25° ERA5"
    for old, new, n in PAGE_SUBS:
        k = html.count(old)
        if k != n:
            raise RuntimeError(f"{path.name}: expected {n} of {old[:60]!r}, found {k}")
        html = html.replace(old, new)
    html = re.sub(r'(<script id="pv" type="application/json">)(.*?)(</script>)',
                  lambda m: m.group(1) + json.dumps(data, separators=(",", ":")) + m.group(3),
                  html, count=1, flags=re.S)
    html = re.sub(r"PV capacity, by 0\.1&deg; cell", "PV capacity, by 0.25&deg; ERA5 cell", html)
    html = re.sub(r'(<div class="map-sub" id="mapSub">)[^<]*(</div>)',
                  r"\g<1>ERA5 grid cells, about 25 &times; 28 km &middot; log scale\2",
                  html, count=1)
    html = re.sub(r"0\.1-degree cell", "0.25-degree ERA5 cell", html)
    html = re.sub(r"<title>([^<]*)</title>", lambda m: f"<title>{m.group(1)} · ERA5 0.25°</title>",
                  html, count=1)
    path.write_text(html)
    log.info("%s page -> %s (%d ERA5 cells)", label, path, len(rows))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", action="append", required=True, choices=sorted(MEMBERS))
    ap.add_argument("--out", type=Path, default=Path("data/era5_grid"))
    ap.add_argument("--combine", help="name of a layout summing every --aoi, beyond-border "
                                      "detections left out")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--combine-only", action="store_true",
                    help="only (re)build --combine from the members' files already written")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    built = {}
    for aoi in ([] if args.combine_only else args.aoi):
        d = args.out / aoi
        d.mkdir(parents=True, exist_ok=True)
        mem = build_member(aoi, d, args.workers)
        era, meta = mem["era"], mem["meta"]
        meta.update({
            "grid": "ERA5 0.25 degree: cells centred on whole multiples of 0.25 degree, "
                    "edges at +-0.125 (atlite Cutout.grid)",
            "method": __doc__.split("\n\n")[2].replace("\n", " "),
            "era5_totals": {k: round(float(era[v].sum()), 1) for k, (v, _) in LAYOUT_VARS.items()
                            if k != "imaged_frac"},
        })
        write_cells(era, d / f"{aoi}_era5_cells")
        write_layout(era, d / f"{aoi}_era5_layout.nc",
                     {"title": f"EarthPV {MEMBERS[aoi]['label']} solar capacity on the ERA5 grid",
                      "source_page": meta["published_page"], "crs": "EPSG:4326",
                      "page_mwp_best": meta["page_totals"]["mwp_best"],
                      "page_mwp_verified": meta["page_totals"]["mwp_verified"]})
        write_page(mem, d / f"{aoi}_pv_evidence_atlas_era5.html", MEMBERS[aoi]["label"])
        (d / "summary.json").write_text(json.dumps(meta, indent=2))
        log.info("%s: %d ERA5 cells; %s", aoi, len(era), meta["era5_totals"])
        built[aoi] = mem

    if args.combine:
        combine(args.combine, args.aoi, args.out)


def combine(name: str, aois: list[str], out: Path) -> dict:
    """Sum the members' ERA5 cells (read back from their files), each country keeping
    only what it detected inside its own border."""
    d = out / name
    d.mkdir(parents=True, exist_ok=True)
    num = [v for v, _ in LAYOUT_VARS.values() if v != "imaged_frac"]
    frames, beyond = [], {}
    for aoi in aois:
        era = pd.read_parquet(out / aoi / f"{aoi}_era5_cells.geoparquet").drop(columns="geometry")
        e = era[["kx", "ky"]].astype(np.int64).join(era[[*num, "imaged_frac"]].astype(float))
        outb = e["mwp_best_beyond_border"]
        roof_out = era["mwp_large_roof__out"].astype(float) if "mwp_large_roof__out" in era else 0.0
        e["mwp_best"] = e["mwp_best"] - outb
        e["best_rooftop_mwp"] = e["best_rooftop_mwp"] - roof_out
        e["best_ground_mwp"] = e["best_ground_mwp"] - (outb - roof_out)
        e["mwp_best_beyond_border"] = 0.0
        for col in ("mwp_best", "mwp_verified"):
            e[f"{col}__{aoi}"] = e[col]
        beyond[aoi] = round(float(outb.sum()), 1)
        frames.append(e)
    allc = pd.concat(frames, ignore_index=True).fillna(0.0)
    agg = allc.groupby(["kx", "ky"], as_index=False).sum()
    agg["imaged_frac"] = agg["imaged_frac"].clip(upper=1.0)
    agg["x"], agg["y"] = agg["kx"] * ERA5_DEG, agg["ky"] * ERA5_DEG
    agg["lon0"], agg["lat0"] = agg["x"] - HALF, agg["y"] - HALF
    write_cells(agg, d / f"{name}_era5_cells")
    write_layout(agg, d / f"{name}_era5_layout.nc",
                 {"title": f"EarthPV solar capacity on the ERA5 grid: {', '.join(aois)}",
                  "note": "each country's detections beyond its own border left out"})
    summ = {
        "members": aois,
        "mwp_best": round(float(agg["mwp_best"].sum()), 1),
        "mwp_verified": round(float(agg["mwp_verified"].sum()), 1),
        "beyond_border_left_out_mwp": beyond,
        "n_era5_cells": int(len(agg)),
        "n_era5_cells_shared": int((allc.groupby(["kx", "ky"]).size() > 1).sum()),
        "era5_totals": {k: round(float(agg[v].sum()), 1) for k, (v, _) in LAYOUT_VARS.items()
                        if k != "imaged_frac"},
    }
    (d / "summary.json").write_text(json.dumps(summ, indent=2))
    log.info("combined %s: %s", name, summ)
    return summ


if __name__ == "__main__":
    main()

#!/usr/bin/env python
"""Each run's own roof outline ratio, for pricing judged roof leads (open question 17).

A large lead a person judged solar on a roof counts 1/`rooftop_outline_ratio` of its model
outline (`density._lead_verdicts`), because the model's roof outline is larger than the array
it found. The default, 2.5 (`capacity_calibration.LEAD_ROOF_OUTLINE_RATIO`), was measured on
Pakistan's v16, and the ratio differs by run (docs/experiments.md, "SPPI three more ways").
This measures it on the run whose leads were judged, over the review's own pool:

1. re-draws the run's model outlines from its probability rasters as
   `postprocess.polygonize_chips` does (at the threshold its density ran at), before any OSM
   swap, in the cells holding mapped solar and their neighbours;
2. gives each outline its placement with the pipeline's own building join
   (`postprocess._join_buildings_chunked` on the AOI's footprints);
3. matches the dissolved installations of the review's `mapped_reference` to the outlines,
   each installation to the outline overlapping it most (as `candidate_area_bias.py`);
4. ratio = summed outline over summed mapped array, for ROOFTOP outlines from the block's
   `min_area_m2` up to the cap (the review's pool), with a 90% interval from a cluster
   bootstrap by 0.1 degree cell.

It checks itself against the run: the re-drawn outlines must reproduce the model outlines of
the run's candidate file in those cells, area and placement, and the review's judged leads
must name that candidate file.

``apply`` writes the result into the `lead_review` block where at least ``--min-n`` (40) roof
outlines matched, floored at 1 (`density` refuses a ratio below 1); with fewer the block keeps
2.5 and records the measurement. The ratio leans low where mappers outline whole roofs and
high where an outline covers roofs nobody mapped.

    python scripts/lead_roof_ratio.py measure --aoi netherlands
    python scripts/lead_roof_ratio.py measure --aoi yemen --pred-dir data/predictions_v25
    python scripts/lead_roof_ratio.py apply --aoi netherlands
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.warp
import shapely
from rasterio import features as rio_features
from shapely.geometry import shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

EQUAL_AREA = "EPSG:6933"
OUT_DIR = Path("results/lead_roof_ratio")
MIN_N = 40
N_BOOT = 2000
CELL_DEG = 0.1


def _table_path(aoi: str) -> Path:
    return Path("configs/calibration") / f"{aoi}_candidate_precision.yaml"


def _tif_box(tif: str) -> tuple[str, tuple]:
    with rasterio.open(tif) as src:
        return tif, rasterio.warp.transform_bounds(src.crs, "EPSG:4326", *src.bounds)


def _tif_shapes(job: tuple) -> list:
    """One raster's outlines in WGS84, as `postprocess.polygonize_chips` draws them."""
    tif, threshold = job
    with rasterio.open(tif) as src:
        prob = src.read(1).astype("float32") / 255.0
        hot = (prob >= threshold).astype("uint8")
        if hot.sum() == 0:
            return []
        geoms = [shape(g) for g, _ in rio_features.shapes(hot, mask=hot.astype(bool),
                                                          transform=src.transform)]
        crs = src.crs
    return list(gpd.GeoSeries(geoms, crs=crs).to_crs("EPSG:4326").to_wkb())


def _redraw(prob_dir: Path, osm: gpd.GeoDataFrame, threshold: float,
            workers: int) -> tuple[gpd.GeoDataFrame, shapely.Geometry]:
    """Model outlines in the rasters touching mapped solar and their neighbours. Returns the
    outlines and the core area (the rasters touching mapped solar), where none is cut."""
    from earthpv.labels import geodesic_area_m2

    tifs = sorted(str(t) for t in prob_dir.glob("*.tif"))
    with ProcessPoolExecutor(workers) as ex:
        boxes = dict(ex.map(_tif_box, tifs, chunksize=16))
    cells = gpd.GeoDataFrame({"tif": list(boxes)},
                             geometry=[shapely.box(*b) for b in boxes.values()], crs=4326)
    core = cells[cells.index.isin(gpd.sjoin(cells, osm[["geometry"]],
                                            predicate="intersects").index)]
    ring = gpd.sjoin(cells, core[["geometry"]].set_geometry(core.buffer(0.001)),
                     predicate="intersects")
    sel = cells[cells.index.isin(ring.index)]
    print(f"{len(core)} of {len(cells)} rasters hold mapped solar, {len(sel)} with neighbours",
          flush=True)
    wkb = []
    with ProcessPoolExecutor(workers) as ex:
        for part in ex.map(_tif_shapes, [(t, threshold) for t in sel["tif"]], chunksize=4):
            wkb.extend(part)
    merged = unary_union(shapely.from_wkb(wkb))
    parts = list(merged.geoms) if merged.geom_type == "MultiPolygon" else [merged]
    g = gpd.GeoDataFrame(geometry=parts, crs=4326)
    g["area_m2"] = [geodesic_area_m2(p) for p in g.geometry]
    g = g[g["area_m2"] >= 50].reset_index(drop=True)          # as run_postprocess
    return g, shapely.union_all(core.geometry.to_numpy())


def _placement(g: gpd.GeoDataFrame, aoi: str) -> pd.Series:
    """The pipeline's placement for each outline (`postprocess._join_buildings_chunked`)."""
    from earthpv.buildings import _iso3_for, fetch_vida_near
    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi
    from earthpv.postprocess import _join_buildings_chunked

    _, cfg = resolve_aoi(aoi, Settings.load())
    iso3 = _iso3_for(cfg)
    if iso3 is None or g.empty:
        raise SystemExit(f"{aoi}: no footprint country, placement cannot be given")
    buildings = fetch_vida_near(g.geometry, iso3, buffer_m=2000.0)
    j = _join_buildings_chunked(g[["geometry"]].assign(key_=np.arange(len(g))), buildings)
    return j.set_index("key_")["placement"].reindex(np.arange(len(g))).fillna("no_building")


def _match(g: gpd.GeoDataFrame, osm: gpd.GeoDataFrame) -> pd.Series:
    """Mapped area credited to each outline: every installation goes to the outline
    overlapping it most."""
    from earthpv.labels import geodesic_area_m2

    c = g.to_crs(EQUAL_AREA)
    o = osm.to_crs(EQUAL_AREA)
    c["geometry"] = shapely.make_valid(c.geometry.to_numpy())
    o["geometry"] = shapely.make_valid(o.geometry.to_numpy())
    pairs = gpd.sjoin(c[["geometry"]], o[["geometry"]], predicate="intersects")
    li, ri = pairs.index.to_numpy(), pairs["index_right"].to_numpy()
    inter = shapely.area(shapely.intersection(c.geometry.to_numpy()[li], o.geometry.to_numpy()[ri]))
    p = pd.DataFrame({"cand": li, "osm": ri, "inter": inter})
    best = p[p["inter"] > 0].sort_values("inter").groupby("osm").tail(1)
    o_area = np.array([geodesic_area_m2(x) for x in osm.geometry])
    return (best.assign(a=o_area[best["osm"].to_numpy()]).groupby("cand")["a"].sum()
            .reindex(np.arange(len(g)), fill_value=0.0))


def _reproduce(g: gpd.GeoDataFrame, cands: gpd.GeoDataFrame, core, lo: float, hi: float,
               placement: pd.Series | None) -> dict:
    """Do the re-drawn outlines hold the run's own model outlines (pool size, core area)?"""
    m = cands[(cands["geometry_source"].fillna("model") == "model")
              & cands["area_m2"].between(lo, hi)]
    m = m[m.geometry.representative_point().within(core)]
    if m.empty:
        return {"n_model_outlines": 0}
    pairs = gpd.sjoin(gpd.GeoDataFrame(m[["area_m2", "placement"]],
                                       geometry=m.geometry.representative_point(), crs=4326),
                      g[["geometry", "area_m2"]], predicate="within")
    same = np.isclose(pairs["area_m2_left"], pairs["area_m2_right"], rtol=1e-6, atol=1.0)
    hit = pairs[same]
    out = {"n_model_outlines": int(len(m)),
           "reproduced": round(float(hit.index.nunique() / len(m)), 4)}
    if placement is not None and len(hit):
        mine = placement.reindex(hit["index_right"].to_numpy()).to_numpy()
        out["placement_agrees"] = round(float(np.mean(mine == hit["placement"].to_numpy())), 4)
    return out


def _boot(outline: np.ndarray, true: np.ndarray, cell: np.ndarray, rng) -> list[float]:
    u, inv = np.unique(cell, return_inverse=True)
    so = np.bincount(inv, weights=outline)
    st = np.bincount(inv, weights=true)
    k = len(u)
    draws = rng.integers(0, k, size=(N_BOOT, k))
    r = so[draws].sum(axis=1) / np.maximum(st[draws].sum(axis=1), 1e-9)
    return [round(float(v), 3) for v in np.percentile(r, [5, 95])]


def cmd_measure(a) -> int:
    from earthpv import capacity_calibration as cc
    from earthpv.labels import dissolve_overlapping

    table = cc.load_table(_table_path(a.aoi))
    block = table.get(cc.LEAD_REVIEW_KEY)
    if not block:
        raise SystemExit(f"{a.aoi}: no lead_review block in {_table_path(a.aoi)}")
    run = Path(a.pred_dir) / a.aoi
    meta = json.loads((run / "density" / "meta.json").read_text())
    threshold = float(a.threshold if a.threshold is not None else meta["threshold"])
    lo, hi = float(block["min_area_m2"]), float(block["max_candidate_m2"])
    cands = gpd.read_parquet(run / "candidates.parquet")
    rev = pd.read_csv(block["review_csv"])
    judged = rev[rev["verdict"].fillna("").isin(("pv", "not_pv"))]
    if not (judged["candidate_index"].isin(cands.index).all() and np.allclose(
            cands.loc[judged["candidate_index"], "area_m2"], judged["area_m2"],
            rtol=1e-6, atol=1.0)):
        raise SystemExit(f"{a.aoi}: {block['review_csv']} does not name {run}/candidates.parquet"
                         ": measure the run whose leads were judged (--pred-dir)")
    ref = Path(a.osm_solar or block["mapped_reference"])
    osm = gpd.read_parquet(ref)
    osm = osm[osm.geom_type.isin(("Polygon", "MultiPolygon"))]
    osm = dissolve_overlapping(osm, group_col=None).reset_index(drop=True)

    g, core = _redraw(run / "prob", osm, threshold, a.workers)
    g["true_m2"] = _match(g, osm).to_numpy()
    pool = g["area_m2"].between(lo, hi).to_numpy()
    look = (g["true_m2"] > 0).to_numpy() & pool
    print(f"{len(g)} outlines at {threshold:g}; {int(look.sum())} in the pool's sizes found "
          "mapped solar", flush=True)
    # Placement for every pool outline in the core (for the check) and every matched one.
    rep = g.geometry.representative_point()
    want = look | (pool & rep.within(core).to_numpy())
    placement = pd.Series(np.nan, index=g.index, dtype="object")
    placement[want] = _placement(g[want].reset_index(drop=True), a.aoi).to_numpy()
    check = _reproduce(g, cands, core, lo, hi, placement)
    print("reproduction of the run's model outlines:", check, flush=True)

    rng = np.random.default_rng(20261209)
    cell = (np.floor(rep.x.to_numpy() / CELL_DEG).astype(int) * 100000
            + np.floor(rep.y.to_numpy() / CELL_DEG).astype(int))
    res = {}
    for name, sel in (("rooftop", ["rooftop"]), ("ground", ["ground_adjacent", "no_building"])):
        m = look & placement.isin(sel).to_numpy()
        o, t = g["area_m2"].to_numpy()[m], g["true_m2"].to_numpy()[m]
        res[name] = {"n": int(m.sum())}
        if m.sum():
            res[name].update({
                "outline_m2": round(float(o.sum())), "mapped_m2": round(float(t.sum())),
                "ratio": round(float(o.sum() / t.sum()), 3),
                "ci90": _boot(o, t, cell[m], rng) if m.sum() >= 5 else None,
                "median_outline_over_mapped": round(float(np.median(o / t)), 3)})
    roof = res["rooftop"]
    use = roof["n"] >= a.min_n
    priced = round(max(1.0, roof["ratio"]), 3) if use else cc.LEAD_ROOF_OUTLINE_RATIO
    out = {
        "aoi": a.aoi, "derived": date.today().isoformat(), "run": str(run),
        "threshold": threshold, "mapped_reference": str(ref),
        "pool_m2": [lo, hi], "min_n": a.min_n, "results": res, "reproduction": check,
        "priced_ratio": priced,
        "rule": (f"the run's rooftop ratio, floored at 1, where at least {a.min_n} rooftop "
                 f"outlines of the pool's sizes matched mapped solar; else "
                 f"{cc.LEAD_ROOF_OUTLINE_RATIO:g} (Pakistan v16)"),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{a.aoi}.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(res, indent=1))
    print(f"{a.aoi}: roof outline / mapped array {roof.get('ratio')} over {roof['n']} outlines "
          f"(90% {roof.get('ci90')}) -> priced at 1/{priced:g} -> {path}")
    return 0


def cmd_apply(a) -> int:
    from earthpv import capacity_calibration as cc

    m = json.loads((OUT_DIR / f"{a.aoi}.json").read_text())
    path = _table_path(a.aoi)
    table = cc.load_table(path)
    block = table[cc.LEAD_REVIEW_KEY]
    roof = m["results"]["rooftop"]
    before = float(block.get("rooftop_outline_ratio", cc.LEAD_ROOF_OUTLINE_RATIO))
    block["rooftop_outline_ratio"] = float(m["priced_ratio"])
    block[cc.LEAD_ROOF_RATIO_SOURCE_KEY] = {
        "file": str(OUT_DIR / f"{a.aoi}.json"), "derived": m["derived"], "run": m["run"],
        "threshold": m["threshold"], "n_rooftop_matched": roof["n"],
        "measured": roof.get("ratio"), "ci90": roof.get("ci90"), "rule": m["rule"]}
    cc.write_table(table, path)
    print(f"{a.aoi}: rooftop_outline_ratio {before:g} -> {m['priced_ratio']:g} -> {path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("measure", help="measure the run's roof outline ratio")
    p.add_argument("--aoi", required=True)
    p.add_argument("--pred-dir", default="data/predictions",
                   help="the run whose leads were judged (its <aoi>/prob, candidates, density)")
    p.add_argument("--threshold", type=float, default=None,
                   help="default: the threshold in the run's density/meta.json")
    p.add_argument("--osm-solar", default=None, help="default: the block's mapped_reference")
    p.add_argument("--min-n", type=int, default=MIN_N)
    p.add_argument("--workers", type=int, default=6)
    p.set_defaults(func=cmd_measure)
    q = sub.add_parser("apply", help="write the measured ratio into the lead_review block")
    q.add_argument("--aoi", required=True)
    q.set_defaults(func=cmd_apply)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())

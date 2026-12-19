"""A country's ground-mounted PV installations as their own release, each model outline checked
by SPPI (owner, 2026-12-09: "a separated release of India's ground mounted PV installations,
validated with the new SPPI filter method, and a GeoJSON for review").

One row per installation, from the run behind the published atlas:
- `source = osm`: every ground-mount PV outline of the atlas's own OSM layer (Verified).
  Point nodes (no outline) and CSP are left out.
- `source = model`: every segmentation outline placed on the ground (`no_building`,
  `ground_adjacent`) more than 100 m from any mapped solar (`export.new_lead_mask`), inside the
  page's regions, after the lead screens `release_leads.build` applies (steep, low-confidence
  open ground; a `pv` verdict outranks both). An outline a person judged not solar is left out.
  Outlines above the merge cap (`oversize`) keep their verdict; unjudged ones are flagged.

**SPPI as a check, never a drop.** Each outline gets `sppi_p90` (`earthpv.sppi.outline_sppi_p90`'s
statistic: SPPI's 90th percentile inside the outline on composite_0, the 2026-12-09 review-order
signal) and `sppi_pass`, against a threshold per size band set on licence-clean truth in the same
country: model outlines within 100 m of mapped ground PV (positives) against the same outlines
displaced to nearby ground that holds no mapped solar and no model outline (negatives; the
Swiss test's displacement design). The threshold keeps `SENSITIVITY` of the positives. A model
outline below it is flagged, not removed (SPPI is in no atlas and may not veto, owner
2026-11-13 and 2026-12-09); the review GeoJSON carries the flag and the review order.

    pixi run python scripts/release_ground_pv.py build --aoi india --workers 6
    pixi run python scripts/release_ground_pv.py upload --aoi india   # GitHub release
    pixi run python scripts/release_ground_pv.py manifest --aoi india # the atlas's link

Bronze/Silver/Gold: every file names the atlas's tier (`earthpv_quality_level`).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
import shapely.affinity
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from release_leads import (JUDGED_NOT_PV, low_confidence_lead_screen,  # noqa: E402
                           steep_lead_screen)
from release_polygons import (MAX_CANDIDATE_M2, POLY_SOURCES, SOURCES,  # noqa: E402
                              atlas_osm_solar, model_rows, osm_rows)

REPO = "open-energy-transition/earthpv"
DATE = "2026-12-09"
SENSITIVITY = 0.95
GROUND = ("no_building", "ground_adjacent")
# Size bands the threshold is set in: small outlines mix PV with their surroundings in a 10 m
# pixel, so their SPPI p90 runs lower for the same panels.
BANDS = [0, 1_000, 10_000, 100_000, np.inf]
BAND_NAMES = ["<1,000 m2", "1,000-10,000 m2", "10,000-100,000 m2", ">=100,000 m2"]
# Placebo: the outline moved 0.5-1 km plus its own extent, onto ground with no mapped solar and
# no model outline within PLACEBO_CLEAR_M; up to PLACEBO_TRIES directions.
PLACEBO_CLEAR_M = 50.0
PLACEBO_TRIES = 12
SEED = 20261209


def out_dir(aoi: str) -> Path:
    return Path(f"/home/tobi/earthpv_data/{aoi}_ground_pv_{DATE}")


# --- SPPI and NDVI inside an outline ------------------------------------------------------
def _stats_cell(job):
    """`sppi._outline_p90_cell` with the outline's median NDVI and pixel count added; the
    SPPI p90 is the same number (same pixels, same mask, same formula)."""
    import rasterio
    import rasterio.features as rfeat
    from pyproj import Transformer
    from rasterio.windows import Window, from_bounds
    from rasterio.windows import transform as window_transform
    from shapely.ops import transform as shp_transform

    from earthpv.config import LOCAL_BANDS
    from earthpv.sppi import compute_sppi

    path, items = job
    bands = [LOCAL_BANDS.index(b) + 1 for b in ("B02", "B03", "B04", "B08", "B11", "B12")]
    out = []
    with rasterio.open(path) as src:
        to_src = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
        full = Window(0, 0, src.width, src.height)
        for pos, wkb in items:
            geom = shp_transform(to_src.transform, shapely.from_wkb(wkb))
            try:
                win = from_bounds(*geom.bounds, transform=src.transform)
                win = win.round_offsets().round_lengths().intersection(full)
            except rasterio.errors.WindowError:
                continue
            if win.width < 1 or win.height < 1:
                continue
            tf = window_transform(win, src.transform)
            shp = (int(win.height), int(win.width))
            inside = rfeat.geometry_mask([geom], out_shape=shp, transform=tf, invert=True)
            if not inside.any():
                inside = rfeat.geometry_mask([geom], out_shape=shp, transform=tf, invert=True,
                                             all_touched=True)
            b02, b03, b04, b08, b11, b12 = src.read(bands, window=win).astype("float32")
            ok = inside & (b03 > 0) & (b11 > 0)
            if ok.any():
                sp = compute_sppi(b02[ok], b03[ok], b08[ok], b11[ok], b12[ok])
                ndvi = (b08[ok] - b04[ok]) / np.maximum(b08[ok] + b04[ok], 1e-6)
                out.append((pos, float(np.percentile(sp, 90)), float(np.median(ndvi)),
                            int(ok.sum())))
    return out


def outline_stats(geoms, comp_dir: Path, origin, workers: int, cell_deg: float = 0.1):
    from collections import defaultdict
    from concurrent.futures import ProcessPoolExecutor

    geoms = np.asarray(list(geoms), dtype=object)
    res = np.full((len(geoms), 3), np.nan)
    reps = shapely.point_on_surface(geoms)
    ox, oy = origin
    groups = defaultdict(list)
    for pos, (g, p) in enumerate(zip(geoms, reps)):
        f = comp_dir / (f"{int((p.x - ox) // cell_deg):04d}_"
                        f"{int((p.y - oy) // cell_deg):04d}") / "composite_0.tif"
        if f.exists():
            groups[f].append((pos, shapely.to_wkb(g)))
    jobs = list(groups.items())
    print(f"  SPPI: {len(geoms):,} outlines in {len(jobs):,} cells", flush=True)
    with ProcessPoolExecutor(workers) as ex:
        for k, part in enumerate(ex.map(_stats_cell, jobs, chunksize=8)):
            for pos, sp, nd, n in part:
                res[pos] = (sp, nd, n)
            if k and k % 2000 == 0:
                print(f"    {k:,}/{len(jobs):,} cells", flush=True)
    return res


# --- placebo outlines -----------------------------------------------------------------------
def placebos(geoms: gpd.GeoSeries, blockers: gpd.GeoSeries, seed: int = SEED) -> gpd.GeoSeries:
    """Each outline moved to nearby ground clear of every blocker (mapped solar, model
    outlines): 0.5-1 km plus the outline's own extent, in a random direction. None where no
    direction is clear."""
    rng = np.random.default_rng(seed)
    tree = shapely.STRtree(blockers.to_numpy())
    out = []
    for g in geoms.to_numpy():
        c = g.representative_point()
        kx = 111_320.0 * np.cos(np.radians(c.y))
        ky = 110_540.0
        minx, miny, maxx, maxy = g.bounds
        extent = max((maxx - minx) * kx, (maxy - miny) * ky)
        got = None
        for _ in range(PLACEBO_TRIES):
            a = rng.uniform(0, 2 * np.pi)
            d = rng.uniform(500.0, 1000.0) + extent
            moved = shapely.affinity.translate(g, d * np.cos(a) / kx, d * np.sin(a) / ky)
            probe = moved.buffer(PLACEBO_CLEAR_M / ky)
            if not len(tree.query(probe, predicate="intersects")):
                got = moved
                break
        out.append(got)
    return gpd.GeoSeries(out, index=geoms.index, crs=geoms.crs)


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    pos, neg = pos[np.isfinite(pos)], neg[np.isfinite(neg)]
    if not len(pos) or not len(neg):
        return float("nan")
    r = pd.Series(np.concatenate([pos, neg])).rank().to_numpy()
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def band_of(area: np.ndarray) -> np.ndarray:
    return np.digitize(np.asarray(area, float), BANDS[1:-1])


# --- build ----------------------------------------------------------------------------------
def build(aoi: str, workers: int, sample: int = 0) -> None:
    from earthpv import atlas
    from earthpv.config import Settings
    from earthpv.density import _grid_origin

    out = out_dir(aoi) / ("sample" if sample else "")
    out.mkdir(parents=True, exist_ok=True)
    src = {**SOURCES, **POLY_SOURCES}.get(aoi, {})
    pred = ROOT / src.get("pred", f"data/predictions/{aoi}")
    s = Settings.load()
    origin = _grid_origin(aoi, s.aois[aoi], s)
    comp = ROOT / f"data/composites/{aoi}/composites"
    # The tier the atlas page carries (configs/atlas/<aoi>.yaml `validation.score`).
    acfg = yaml.safe_load((ROOT / f"configs/atlas/{aoi}.yaml").read_text()) or {}
    level = str((acfg.get("validation") or {}).get("score", "bronze")).capitalize()

    print(f"{aoi}: model rows", flush=True)
    model, mstats = model_rows(aoi, src)
    osm_path = atlas_osm_solar(aoi)
    osm, ostats = osm_rows(aoi, osm_path)
    regions = atlas._page_regions(aoi, pred / "density" / "regions.geoparquet")

    ground = model[model["placement"].isin(GROUND)].copy()
    judged_no = ground["review_verdict"].isin(JUDGED_NOT_PV).to_numpy()
    matched = ground[ground["osm_within_100m"].astype(bool).to_numpy() & ~judged_no].copy()
    leads = ground[~ground["osm_within_100m"].astype(bool).to_numpy() & ~judged_no].copy()
    n0 = {"model_ground": len(ground), "judged_not_pv": int(judged_no.sum()),
          "matched_to_osm": len(matched), "unmapped": len(leads)}

    # The lead screens, as release_leads.build applies them; a pv verdict outranks both.
    sure = leads["review_verdict"].eq("pv").to_numpy()
    slope, steep_drop, steep_review = steep_lead_screen(leads)
    steep_drop = np.asarray(steep_drop) & ~sure
    leads["slope_deg"], leads["steep_review"] = np.round(slope, 1), steep_review
    leads, sure = leads[~steep_drop].copy(), sure[~steep_drop]
    lowconf = np.asarray(low_confidence_lead_screen(leads)) & ~sure
    leads = leads[~lowconf].copy()
    n0.update(steep_dropped=int(steep_drop.sum()), lowconf_dropped=int(lowconf.sum()),
              steep_review=int(leads["steep_review"].sum()), unmapped_kept=len(leads))

    og = osm[(osm["technology"] == "pv") & (osm["placement"] == "ground")
             & osm.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    n0.update(osm_ground=len(og), osm_points_left_out=int(
        (~osm.geometry.geom_type.isin(["Polygon", "MultiPolygon"])).sum()),
        osm_csp_left_out=int((osm["technology"] == "csp").sum()))
    # Positives: the matched outlines that overlap a mapped ground park (within 100 m of a
    # rooftop feature alone is not enough).
    hit = gpd.sjoin(matched[["geometry"]], og[["geometry"]], predicate="intersects", how="inner")
    on_park = matched.index.isin(hit.index)
    n0.update(matched_on_ground_park=int(on_park.sum()))
    matched = matched[on_park].copy()
    print(json.dumps(n0), flush=True)
    if sample:  # a dry run on a few rows of each set
        leads, matched, og = (d.sample(min(sample, len(d)), random_state=0)
                              for d in (leads, matched, og))

    # Placebos for the two positive sets, clear of every mapped feature and every candidate.
    cands_all = gpd.read_parquet(pred / "candidates.parquet", columns=["geometry"])
    blockers = gpd.GeoSeries(pd.concat([osm.geometry, cands_all.geometry], ignore_index=True),
                             crs="EPSG:4326")
    blockers = blockers[blockers.notna() & ~blockers.is_empty]
    print("placebos", flush=True)
    pl_matched = placebos(matched.geometry, blockers, SEED)
    pl_osm = placebos(og.geometry, blockers, SEED + 1)

    # One SPPI pass over everything.
    parts = {"lead": leads.geometry, "matched": matched.geometry, "osm": og.geometry,
             "pl_matched": pl_matched.dropna(), "pl_osm": pl_osm.dropna()}
    allg = pd.concat(parts.values(), keys=parts.keys())
    st = outline_stats(allg.to_numpy(), comp, origin, workers)
    st = pd.DataFrame(st, index=allg.index, columns=["sppi_p90", "ndvi_med", "n_px"])

    def take(key, idx):
        return st.loc[key].reindex(idx)

    for key, df in (("lead", leads), ("matched", matched), ("osm", og)):
        t = take(key, df.index)
        df["sppi_p90"], df["ndvi_med"] = t["sppi_p90"].round(4), t["ndvi_med"].round(3)
    pm, po = take("pl_matched", matched.index), take("pl_osm", og.index)

    # Region per outline (ADM1 of the page).
    def region(df):
        rep = gpd.GeoDataFrame(geometry=df.geometry.representative_point(), crs="EPSG:4326")
        j = gpd.sjoin(rep, regions[["name", "geometry"]], predicate="within", how="left")
        return j[~j.index.duplicated()]["name"].reindex(df.index)

    for df in (leads, matched, og):
        df["region"] = region(df)

    # --- validation ---------------------------------------------------------------------
    val = {"aoi": aoi, "made": DATE, "sensitivity_target": SENSITIVITY,
           "composite_window": s.aois[aoi].get("compose_window"), "counts": n0, "bands": []}
    thr = np.full(len(BANDS) - 1, np.nan)
    bm, bo = band_of(matched["area_m2"]), band_of(og.geometry.to_crs(6933).area)
    for b, name in enumerate(BAND_NAMES):
        p = matched["sppi_p90"].to_numpy()[bm == b]
        n = pm["sppi_p90"].to_numpy()[bm == b]
        p2 = og["sppi_p90"].to_numpy()[bo == b]
        n2 = po["sppi_p90"].to_numpy()[bo == b]
        pf = p[np.isfinite(p)]
        t = float(np.quantile(pf, 1 - SENSITIVITY)) if len(pf) >= 30 else np.nan
        thr[b] = t
        row = {"band": name, "model_pos": int(np.isfinite(p).sum()),
               "model_placebo": int(np.isfinite(n).sum()), "auc_model": round(auc(p, n), 3),
               "osm_pos": int(np.isfinite(p2).sum()), "osm_placebo": int(np.isfinite(n2).sum()),
               "auc_osm": round(auc(p2, n2), 3), "threshold": None if np.isnan(t) else round(t, 4)}
        if np.isfinite(t):
            row["placebo_pass_model"] = round(float((n[np.isfinite(n)] >= t).mean()), 3)
            row["osm_pass"] = round(float((p2[np.isfinite(p2)] >= t).mean()), 3)
            row["placebo_pass_osm"] = round(float((n2[np.isfinite(n2)] >= t).mean()), 3)
        val["bands"].append(row)
    # A band with too few positives borrows its neighbour's threshold (the smaller one).
    own = np.isfinite(thr)
    for _ in range(len(thr)):
        for b in np.flatnonzero(~np.isfinite(thr)):
            near = [thr[k] for k in (b - 1, b + 1) if 0 <= k < len(thr) and np.isfinite(thr[k])]
            if near:
                thr[b] = min(near)
    for b in np.flatnonzero(~own):
        val["bands"][b]["threshold_borrowed"] = None if np.isnan(thr[b]) else round(thr[b], 4)

    # Bare ground: the placebo's own NDVI says how bare the surroundings are.
    strata = {}
    for lab, lo, hi in (("bare (NDVI < 0.15)", -1, 0.15), ("sparse (0.15-0.30)", 0.15, 0.30),
                        ("vegetated (>= 0.30)", 0.30, 2)):
        k = (pm["ndvi_med"] >= lo).to_numpy() & (pm["ndvi_med"] < hi).to_numpy()
        p, n = matched["sppi_p90"].to_numpy()[k], pm["sppi_p90"].to_numpy()[k]
        t = thr[bm[k]]
        strata[lab] = {"pairs": int(k.sum()), "auc": round(auc(p, n), 3),
                       "pos_pass": round(float(np.mean(p[np.isfinite(p)] >= t[np.isfinite(p)])), 3)
                       if np.isfinite(p).any() else None,
                       "placebo_pass": round(float(np.mean(n[np.isfinite(n)] >= t[np.isfinite(n)])), 3)
                       if np.isfinite(n).any() else None}
    val["by_surroundings"] = strata
    # Mapped by the time the composite window closed (last OSM edit by then): a park built
    # after the window shows no panels on composite_0 and reads as a miss.
    end = pd.Timestamp(s.aois[aoi]["compose_window"][1], tz="UTC")
    early = (pd.to_datetime(og["osm_timestamp"], utc=True, errors="coerce") <= end).to_numpy()
    p2, n2 = og["sppi_p90"].to_numpy()[early], po["sppi_p90"].to_numpy()[early]
    t2 = thr[bo[early]]
    val["osm_edited_by_window_end"] = {
        "n": int(early.sum()), "auc": round(auc(p2, n2), 3),
        "pass": round(float(np.mean(p2[np.isfinite(p2)] >= t2[np.isfinite(p2)])), 3),
        "pass_later_edits": round(float(np.mean(
            og["sppi_p90"].to_numpy()[~early][np.isfinite(og["sppi_p90"].to_numpy()[~early])]
            >= thr[bo[~early]][np.isfinite(og["sppi_p90"].to_numpy()[~early])])), 3)}
    by_reg = {}
    for reg, k in matched.groupby("region").groups.items():
        k = matched.index.get_indexer(k)
        if len(k) >= 40:
            by_reg[reg] = {"pairs": len(k), "auc": round(auc(matched["sppi_p90"].to_numpy()[k],
                                                             pm["sppi_p90"].to_numpy()[k]), 3)}
    val["by_region_model"] = by_reg

    # --- apply to the unmapped outlines ------------------------------------------------------
    bl = band_of(leads["area_m2"])
    leads["sppi_threshold"] = np.round(thr[bl], 4)
    sp = leads["sppi_p90"].to_numpy()
    leads["sppi_pass"] = pd.array(np.where(np.isfinite(sp) & np.isfinite(thr[bl]),
                                           sp >= thr[bl], pd.NA),
                                  dtype="boolean")
    # The adopted review order (oversize_review.review_order): mean percentile of rank_score
    # and SPPI p90 among the open outlines, most likely solar first.
    pct = np.vstack([leads[c].rank(pct=True).to_numpy() for c in ("rank_score", "sppi_p90")])
    nok = np.isfinite(pct).sum(axis=0)
    score = np.where(nok > 0, np.nansum(pct, axis=0) / np.maximum(nok, 1), np.nan)
    order = np.lexsort((-leads["area_m2"].to_numpy(), np.where(np.isfinite(score), -score, np.inf)))
    leads["review_order"] = 0
    leads.iloc[order, leads.columns.get_loc("review_order")] = np.arange(1, len(leads) + 1)
    leads["review_score"] = np.round(score, 4)

    applied = {}
    for b, name in enumerate(BAND_NAMES):
        k = bl == b
        sub = leads[k]
        applied[name] = {"n": int(k.sum()), "unscored": int(sub["sppi_pass"].isna().sum()),
                         "pass": int(sub["sppi_pass"].eq(True).sum()),
                         "flagged": int(sub["sppi_pass"].eq(False).sum()),
                         "area_km2": round(float(sub["area_m2"].sum()) / 1e6, 2),
                         "area_km2_pass": round(float(sub.loc[sub["sppi_pass"].fillna(False).to_numpy(bool),
                                                              "area_m2"].sum()) / 1e6, 2)}
    val["applied_to_unmapped"] = applied
    og["sppi_threshold"] = np.round(thr[bo], 4)
    osp = og["sppi_p90"].to_numpy()
    og["sppi_pass"] = pd.array(np.where(np.isfinite(osp) & np.isfinite(thr[bo]),
                                        osp >= thr[bo], pd.NA), dtype="boolean")

    # --- write ---------------------------------------------------------------------------
    leads["status"] = np.where(leads["review_verdict"].eq("pv"), "judged_solar",
                               np.where(leads["oversize"].astype(bool), "unjudged_above_cap",
                                        "detected"))
    og["status"] = "mapped"
    og["id"] = og["id"].astype(str)
    og["area_m2"] = og.geometry.to_crs(6933).area.round(1)
    cols = ["source", "id", "status", "placement", "area_m2", "region", "confidence",
            "rank_score", "review_verdict", "oversize", "slope_deg", "steep_review",
            "sppi_p90", "sppi_threshold", "sppi_pass", "ndvi_med", "review_order",
            "review_score", "osm_timestamp", "name"]
    rel = pd.concat([og.assign(source="osm"), leads.assign(source="model")], ignore_index=True)
    rel = gpd.GeoDataFrame(rel, geometry="geometry", crs="EPSG:4326")
    for c in cols:
        if c not in rel:
            rel[c] = None
    rel = rel[cols + ["geometry"]]
    rel.insert(0, "earthpv_quality_level", level)
    for c in ("confidence", "rank_score"):
        rel[c] = rel[c].astype(float).round(4)
    rel["review_order"] = rel["review_order"].astype("Int64")
    for c in ("oversize", "steep_review"):
        rel[c] = rel[c].astype("boolean")
    rel["osm_timestamp"] = pd.to_datetime(rel["osm_timestamp"], utc=True, errors="coerce")
    stem = f"{aoi}_ground_pv_{level.lower()}"
    pq, gj, fl = write_files(rel, out, stem)
    val["files"] = {f.name: f.stat().st_size for f in (pq, gj, fl)}
    val["level"] = level
    val["osm_solar"] = str(osm_path.relative_to(ROOT)) if osm_path.is_relative_to(ROOT) else str(osm_path)
    val["osm_as_of"] = ostats.get("osm_as_of")
    val["pred"] = mstats["pred"]
    (out / "sppi_validation.json").write_text(json.dumps(val, indent=2, default=str))
    # Every scored outline, for re-analysis without a second SPPI pass.
    st.reset_index(names=["set", "pos"]).to_parquet(out / "sppi_scores.parquet")
    print(json.dumps(val, indent=2, default=str))


def _round_coords(geoms: gpd.GeoSeries, decimals: int) -> gpd.GeoSeries:
    return gpd.GeoSeries(shapely.transform(geoms.to_numpy(), lambda c: np.round(c, decimals)),
                         index=geoms.index, crs=geoms.crs)


def write_files(rel: gpd.GeoDataFrame, out: Path, stem: str):
    """The GeoParquet (Hilbert order, bbox column, as the polygons release) and the two review
    GeoJSONs (model rows, most likely solar first; and only the SPPI-flagged ones). Areas to
    0.1 m2; model coordinates to 6 decimals, OSM ones to 7, as `release_polygons.build`, an
    outline that rounding would make invalid keeping its own."""
    rel = rel.copy()
    rel["area_m2"] = rel["area_m2"].astype(float).round(1)
    is_model = (rel["source"] == "model").to_numpy()
    geoms = rel.geometry.copy()
    geoms[is_model] = _round_coords(geoms[is_model], 6)
    geoms[~is_model] = _round_coords(geoms[~is_model], 7)
    broke = (~geoms.is_valid & rel.geometry.is_valid).to_numpy()
    geoms[broke] = rel.geometry[broke]
    rel["geometry"] = geoms
    rel = rel.iloc[np.argsort(rel.geometry.hilbert_distance(), kind="stable")].reset_index(drop=True)
    pq = out / f"{stem}.parquet"
    pq.unlink(missing_ok=True)
    rel.to_parquet(pq, compression="zstd", compression_level=19, row_group_size=16_384,
                   write_covering_bbox=True, schema_version="1.1.0")
    back = gpd.read_parquet(pq)
    assert len(back) == len(rel) and back.geometry.is_valid.all(), "invalid geometry written"
    rev = rel[rel["source"] == "model"].sort_values("review_order")
    rev = rev.drop(columns=["osm_timestamp", "name"])
    gj = out / f"{stem}_review.geojson"
    gj.unlink(missing_ok=True)
    rev.to_file(gj, driver="GeoJSON", COORDINATE_PRECISION=6)
    fl = out / f"{stem}_sppi_flagged.geojson"
    fl.unlink(missing_ok=True)
    rev[rev["sppi_pass"].eq(False).fillna(False).to_numpy(bool)].to_file(
        fl, driver="GeoJSON", COORDINATE_PRECISION=6)
    print(f"  {pq.name}: {len(rel):,} rows ({int(broke.sum())} kept unrounded); "
          f"{gj.name}: {len(rev):,}", flush=True)
    return pq, gj, fl


def rewrite(aoi: str) -> None:
    """Rewrite the files of an earlier build through `write_files` (no second SPPI pass)."""
    out = out_dir(aoi)
    val = json.loads((out / "sppi_validation.json").read_text())
    stem = f"{aoi}_ground_pv_{val['level'].lower()}"
    rel = gpd.read_parquet(out / f"{stem}.parquet")
    files = write_files(rel, out, stem)
    val["files"] = {f.name: f.stat().st_size for f in files}
    (out / "sppi_validation.json").write_text(json.dumps(val, indent=2, default=str))


def sums(out: Path, names: list[str]) -> None:
    lines = [f"{hashlib.sha256((out / n).read_bytes()).hexdigest()}  {n}" for n in names]
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n")


TITLE = "{country} ground-mounted PV installations, SPPI-checked ({date})"


def upload(aoi: str) -> None:
    """The release: the GeoParquet, the validation record, README.md and SHA256SUMS. The review
    GeoJSONs stay local: unchecked outlines reach mappers only once a person confirms them
    (owner, 2026-11-19), so they are for the owner's review, not the release."""
    out = out_dir(aoi)
    val = json.loads((out / "sppi_validation.json").read_text())
    stem = f"{aoi}_ground_pv_{val['level'].lower()}"
    vjson = out / f"{stem}_sppi_validation.json"
    vjson.write_text(json.dumps(val, indent=2))
    readme = out / "README.md"
    if not readme.exists():
        raise SystemExit(f"write {readme} first")
    assets = [f"{stem}.parquet", vjson.name, "README.md"]
    sums(out, assets)
    assets.append("SHA256SUMS")
    tag = f"{aoi}-ground-pv-{DATE}"
    title = TITLE.format(country=aoi.replace("_", " ").title(), date=DATE)
    have = subprocess.run(["gh", "release", "view", tag, "-R", REPO], capture_output=True)
    if have.returncode:
        subprocess.run(["gh", "release", "create", tag, "-R", REPO, "--latest=false",
                        "--title", title, "--notes-file", str(readme)], check=True)
    else:
        subprocess.run(["gh", "release", "edit", tag, "-R", REPO, "--title", title,
                        "--notes-file", str(readme)], check=True)
    subprocess.run(["gh", "release", "upload", tag, "-R", REPO, "--clobber",
                    *[str(out / n) for n in assets]], check=True)
    # A multi-file upload can silently leave one out: compare by name and size.
    got = json.loads(subprocess.run(["gh", "release", "view", tag, "-R", REPO, "--json",
                                     "assets,url"], capture_output=True, check=True,
                                    text=True).stdout)
    size = {x["name"]: x["size"] for x in got["assets"]}
    bad = [n for n in assets if size.get(n) != (out / n).stat().st_size]
    if bad:
        raise SystemExit(f"upload incomplete: {bad}")
    print(f"{got['url']}: {len(assets)} assets verified by name and size")


MANIFEST = ROOT / "configs" / "atlas_ground_pv.json"


def manifest(aoi: str, path: Path = MANIFEST) -> None:
    """Write the AOI's entry of the manifest `atlas.ground_pv_release` reads, from the file
    as uploaded: counts by `status` and SPPI result from the GeoParquet itself, its size
    checked against the release asset. The atlas links the file from its Downloads section
    (owner, 2026-12-10); `scripts/patch_atlas_ground_pv.py` adds the card to a published page."""
    out = out_dir(aoi)
    val = json.loads((out / "sppi_validation.json").read_text())
    stem = f"{aoi}_ground_pv_{val['level'].lower()}"
    pq = out / f"{stem}.parquet"
    tag = f"{aoi}-ground-pv-{DATE}"
    got = json.loads(subprocess.run(["gh", "release", "view", tag, "-R", REPO, "--json",
                                     "assets,url"], capture_output=True, check=True,
                                    text=True).stdout)
    asset = {x["name"]: x for x in got["assets"]}.get(pq.name)
    if not asset or asset["size"] != pq.stat().st_size:
        raise SystemExit(f"{pq.name} on {tag} differs from {pq} or is missing")
    rel = pd.read_parquet(pq, columns=["source", "status", "sppi_pass"])
    model = rel[rel["source"] == "model"]
    st = rel["status"].value_counts()
    sp = model["sppi_pass"]
    entry = {
        "file": pq.name,
        "url": f"https://github.com/{REPO}/releases/download/{tag}/{pq.name}",
        "release_url": got["url"],
        "size_bytes": pq.stat().st_size,
        "format": "GeoParquet 1.1, zstd",
        "made": val["made"],
        "level": val["level"],
        "n_osm": int(st.get("mapped", 0)),
        "n_judged": int(st.get("judged_solar", 0)),
        "n_detected": int(st.get("detected", 0)),
        "n_unjudged_above_cap": int(st.get("unjudged_above_cap", 0)),
        "n_sppi_pass": int(sp.eq(True).sum()),
        "n_sppi_flagged": int(sp.eq(False).sum()),
        "n_sppi_unscored": int(sp.isna().sum()),
        "sppi_sensitivity": val["sensitivity_target"],
        "osm_as_of": val["osm_as_of"],
        "sources": {"pred": val["pred"], "osm_solar": val["osm_solar"],
                    "composite_window": val["composite_window"]},
    }
    assert entry["n_osm"] + entry["n_judged"] + entry["n_detected"] \
        + entry["n_unjudged_above_cap"] == len(rel), "a status the manifest does not count"
    man = json.loads(path.read_text()) if path.exists() else {}
    man.setdefault("aois", {})[aoi] = entry
    man["aois"] = dict(sorted(man["aois"].items()))
    path.write_text(json.dumps(man, indent=1) + "\n")
    print(f"{path}: {aoi} -> {entry['url']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--aoi", required=True)
    b.add_argument("--workers", type=int, default=6)
    b.add_argument("--sample", type=int, default=0, help="dry run on N rows per set")
    w = sub.add_parser("rewrite")
    w.add_argument("--aoi", required=True)
    u = sub.add_parser("upload")
    u.add_argument("--aoi", required=True)
    m = sub.add_parser("manifest", help="the atlas's link to the uploaded file")
    m.add_argument("--aoi", required=True)
    m.add_argument("--path", type=Path, default=MANIFEST)
    a = ap.parse_args()
    if a.cmd in ("upload", "manifest"):
        from earthpv import atlas_config
        atlas_config.refuse_if_publish_cells_only([a.aoi], "ground-mount outlines")
    if a.cmd == "build":
        build(a.aoi, a.workers, a.sample)
    elif a.cmd == "rewrite":
        rewrite(a.aoi)
    elif a.cmd == "upload":
        upload(a.aoi)
    elif a.cmd == "manifest":
        manifest(a.aoi, a.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

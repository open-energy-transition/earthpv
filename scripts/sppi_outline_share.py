#!/usr/bin/env python
"""Can SPPI price a segmentation outline by the array inside it? (open question 17)

A matched rooftop outline of 400 m2 or more covers about 2.4 times the mapped array it found
(`scripts/candidate_area_bias.py`), and every judged roof lead is priced at a constant
1/2.5 of its outline (`capacity_calibration.LEAD_ROOF_OUTLINE_RATIO`). This asks whether
the pixels inside each outline can say how much of it is panel, so a lead is priced by its
own content instead of a constant measured in one country.

Two stages, both resumable:

``extract``  Re-polygonizes the model's probability rasters (the candidate files keep only
the swapped-in OSM outline, so the model outlines must be rebuilt), 4-connected exactly as
`postprocess.polygonize_chips` does, in the cells that hold mapped PV. Per outline it keeps
the pixels' probability and five-band SPPI (`sppi.compute_sppi`, raw composite DN, the
project's convention), and the SPPI of a 30 m ring outside it, for the background.

``evaluate``  Matches outlines to the dissolved OSM installations (each installation to the
outline overlapping it most, as `candidate_area_bias.py` does) and prices every matched
outline's array area out of fold (spatial folds of 0.5 degree blocks) by:

- ``const``: outline / one ratio (the owner's 1/2.5 rule, re-fitted on the training folds)
- ``size_bins``: outline / a ratio per outline-size class
- ``prob_cut``: area of pixels at or above a stricter probability, scaled
- ``sppi_cut``: area of pixels at or above an absolute SPPI, scaled
- ``sppi_rel``: area of pixels whose SPPI exceeds the ring's median by d, scaled
- ``ridge_*``: log(array / outline) regressed on size, probability and/or SPPI features

Thresholds and scales are chosen on the training folds only. Reported per size class with
a paired cluster bootstrap (by cell) of the median absolute log2 error against ``size_bins``.

    python scripts/sppi_outline_share.py extract --aoi pakistan \\
        --prob-dir /home/tobi/earthpv_data/predictions_v28/pakistan/prob \\
        --composites /home/tobi/earthpv_composites/pakistan/composites \\
        --osm-solar data/labels/pakistan_overpass_solar.parquet
    python scripts/sppi_outline_share.py evaluate --aoi pakistan \\
        --osm-solar data/labels/pakistan_overpass_solar.parquet \\
        --candidates /home/tobi/earthpv_data/predictions_v28/pakistan/candidates.parquet
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.warp
import shapely
from rasterio import features as rio_features
from scipy import ndimage
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

EQUAL_AREA = "EPSG:6933"
THRESHOLD = 0.3
RING_PX = 3
MIN_PX = 4                      # 400 m2 at 10 m
BAND_ORDER = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]
SIZE_EDGES = [400, 1000, 5000, 10000, 50000]
SIZE_LABELS = ["400-1k", "1k-5k", "5k-10k", "10k-50k", ">50k"]
PROB_GRID = np.round(np.arange(0.30, 0.99, 0.02), 2)
SPPI_GRID = np.round(np.arange(-0.20, 0.081, 0.005), 3)
REL_GRID = np.round(np.arange(0.0, 0.201, 0.005), 3)
N_BOOT = 1000


# --------------------------------------------------------------------------------------
# extract
# --------------------------------------------------------------------------------------

def _cell_outlines(args: tuple) -> pd.DataFrame | None:
    from earthpv.sppi import compute_sppi

    cell, prob_path, comp_path, threshold = args
    with rasterio.open(prob_path) as src:
        prob = src.read(1).astype("float32") / 255.0
        transform, crs = src.transform, src.crs
    with rasterio.open(comp_path) as src:
        if src.transform != transform or src.shape != prob.shape:
            return None
        b = {n: src.read(i + 1).astype("float32") for i, n in enumerate(BAND_ORDER)
             if n in ("B02", "B03", "B04", "B08", "B8A", "B11", "B12")}
    valid = (b["B03"] > 0) & (b["B11"] > 0)
    sppi = compute_sppi(b["B02"], b["B03"], b["B08"], b["B11"], b["B12"]).astype("float32")
    bright = ((b["B08"] + b["B8A"] + b["B11"] + b["B12"]) / 4.0).astype("float32")
    hot = prob >= threshold
    lab, n = ndimage.label(hot)          # 4-connected, as rasterio.features.shapes
    if n == 0:
        return None
    H, W = hot.shape
    rows = []
    objs = ndimage.find_objects(lab)
    polys: dict[int, list] = {}
    for geom, val in rio_features.shapes(lab.astype("int32"), mask=lab > 0, transform=transform):
        polys.setdefault(int(val), []).append(shape(geom))
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        r0, r1, c0, c1 = sl[0].start, sl[0].stop, sl[1].start, sl[1].stop
        if r0 == 0 or c0 == 0 or r1 == H or c1 == W:
            continue                      # cut by the raster edge: the neighbour holds it whole
        R0, R1 = max(r0 - RING_PX, 0), min(r1 + RING_PX, H)
        C0, C1 = max(c0 - RING_PX, 0), min(c1 + RING_PX, W)
        comp = lab[R0:R1, C0:C1] == i
        npx = int(comp.sum())
        if npx < MIN_PX:
            continue
        ring = ndimage.binary_dilation(comp, iterations=RING_PX) & ~hot[R0:R1, C0:C1]
        v = valid[R0:R1, C0:C1]
        sp = sppi[R0:R1, C0:C1]
        pr = prob[R0:R1, C0:C1]
        br = bright[R0:R1, C0:C1]
        in_ok = comp & v
        ring_ok = ring & v
        geom = shapely.union_all(polys.get(i, []))
        rows.append({
            "cell": cell, "comp": i, "n_px": npx, "n_valid": int(in_ok.sum()),
            "prob_px": pr[comp].round(3).tolist(),
            "sppi_px": sp[in_ok].round(4).tolist(),
            "ring_sppi": sp[ring_ok].round(4).tolist(),
            "bright_in": float(np.median(br[in_ok])) if in_ok.any() else np.nan,
            "bright_ring": float(np.median(br[ring_ok])) if ring_ok.any() else np.nan,
            "geometry": geom,
        })
    if not rows:
        return None
    g = gpd.GeoDataFrame(rows, geometry="geometry", crs=crs).to_crs(4326)
    return pd.DataFrame(g.assign(geometry=g.geometry.to_wkb()))


def cmd_extract(a) -> int:
    from earthpv.labels import dissolve_overlapping

    out = a.out or Path("data/sppi_tests/outline") / f"{a.aoi}_outline_pixels.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    osm = gpd.read_parquet(a.osm_solar)
    osm = osm[osm.geom_type.isin(("Polygon", "MultiPolygon"))]
    osm = dissolve_overlapping(osm, group_col=None)
    cells = []
    for tif in sorted(Path(a.prob_dir).glob("*.tif")):
        comp = Path(a.composites) / tif.stem / "composite_0.tif"
        if comp.exists():
            with rasterio.open(tif) as src:
                bb = rasterio.warp.transform_bounds(src.crs, "EPSG:4326", *src.bounds)
            cells.append({"cell": tif.stem, "prob": str(tif), "comp": str(comp),
                          "geometry": shapely.box(*bb)})
    cg = gpd.GeoDataFrame(cells, crs=4326)
    hit = gpd.sjoin(cg, osm[["geometry"]], predicate="intersects")
    sel = cg[cg.index.isin(hit.index)]
    if a.limit:
        sel = sel.head(a.limit)
    print(f"{len(sel)} of {len(cg)} cells hold mapped PV", flush=True)
    jobs = [(c, p, q, a.threshold) for c, p, q in zip(sel["cell"], sel["prob"], sel["comp"])]
    parts = []
    with ProcessPoolExecutor(a.workers) as ex:
        for k, df in enumerate(ex.map(_cell_outlines, jobs, chunksize=4), start=1):
            if df is not None:
                parts.append(df)
            if k % 100 == 0:
                print(f"  {k}/{len(jobs)} cells", flush=True)
    df = pd.concat(parts, ignore_index=True)
    g = gpd.GeoDataFrame(df.drop(columns="geometry"),
                         geometry=gpd.GeoSeries.from_wkb(df["geometry"]), crs=4326)
    # Cells overlap at their edges: keep one copy of an outline held whole by two cells.
    e = g.to_crs(EQUAL_AREA)
    pairs = gpd.sjoin(e[["geometry", "cell", "n_px"]], e[["geometry", "cell", "n_px"]],
                      predicate="intersects")
    pairs = pairs[(pairs.index < pairs["index_right"]) & (pairs["cell_left"] != pairs["cell_right"])]
    drop = set()
    if len(pairs):
        li, ri = pairs.index.to_numpy(), pairs["index_right"].to_numpy()
        inter = shapely.area(shapely.intersection(e.geometry.to_numpy()[li], e.geometry.to_numpy()[ri]))
        union = shapely.area(shapely.union(e.geometry.to_numpy()[li], e.geometry.to_numpy()[ri]))
        dup = inter / np.maximum(union, 1) > 0.5
        for l, r in zip(li[dup], ri[dup]):
            drop.add(r if e.at[l, "n_px"] >= e.at[r, "n_px"] else l)
    g = g.drop(index=list(drop)).reset_index(drop=True)
    g.to_parquet(out)
    print(f"wrote {out}: {len(g)} outlines ({len(drop)} cross-cell duplicates dropped)")
    return 0


# --------------------------------------------------------------------------------------
# evaluate
# --------------------------------------------------------------------------------------

def _match(g: gpd.GeoDataFrame, osm_path: Path) -> gpd.GeoDataFrame:
    from earthpv.labels import dissolve_overlapping

    osm = gpd.read_parquet(osm_path)
    osm = osm[osm.geom_type.isin(("Polygon", "MultiPolygon"))]
    osm = dissolve_overlapping(osm, group_col=None)
    c = g.to_crs(EQUAL_AREA).reset_index(drop=True)
    o = osm.to_crs(EQUAL_AREA).reset_index(drop=True)
    c["geometry"] = shapely.make_valid(c.geometry.to_numpy())
    o["geometry"] = shapely.make_valid(o.geometry.to_numpy())
    pairs = gpd.sjoin(c[["geometry"]], o[["geometry"]], predicate="intersects")
    li, ri = pairs.index.to_numpy(), pairs["index_right"].to_numpy()
    inter = shapely.area(shapely.intersection(c.geometry.to_numpy()[li], o.geometry.to_numpy()[ri]))
    p = pd.DataFrame({"cand": li, "osm": ri, "inter": inter})
    p = p[p["inter"] > 0]
    best = p.sort_values("inter").groupby("osm").tail(1)
    o_area = shapely.area(o.geometry.to_numpy())
    g = g.reset_index(drop=True).copy()
    g["cand_m2"] = shapely.area(c.geometry.to_numpy())
    g["true_m2"] = best.assign(a=o_area[best["osm"]]).groupby("cand")["a"].sum().reindex(g.index, fill_value=0)
    g["covered_m2"] = best.groupby("cand")["inter"].sum().reindex(g.index, fill_value=0)
    g["inside_m2"] = p.groupby("cand")["inter"].sum().reindex(g.index, fill_value=0)
    return g


def _placement(g: gpd.GeoDataFrame, cand_path: Path) -> pd.Series:
    """Placement of the pipeline's own candidate overlapping each outline most."""
    cands = gpd.read_parquet(cand_path)[["geometry", "placement"]].to_crs(EQUAL_AREA)
    e = g.to_crs(EQUAL_AREA)
    pairs = gpd.sjoin(e[["geometry"]], cands, predicate="intersects")
    li, ri = pairs.index.to_numpy(), pairs["index_right"].to_numpy()
    inter = shapely.area(shapely.intersection(e.geometry.to_numpy()[li], cands.geometry.to_numpy()[ri]))
    p = pd.DataFrame({"g": li, "pl": cands["placement"].to_numpy()[ri], "inter": inter})
    best = p.sort_values("inter").groupby("g").tail(1).set_index("g")["pl"]
    return best.reindex(g.index).fillna("unknown")


def _features(g: pd.DataFrame) -> pd.DataFrame:
    """Per-outline summaries of its pixels (one row per outline)."""
    out = {}
    pr = [np.asarray(x, float) for x in g["prob_px"]]
    sp = [np.asarray(x, float) for x in g["sppi_px"]]
    rg = [np.asarray(x, float) for x in g["ring_sppi"]]
    ring_med = np.array([np.median(r) if len(r) else np.nan for r in rg])
    out["log_npx"] = np.log(g["n_px"].to_numpy(float))
    out["prob_mean"] = [x.mean() for x in pr]
    out["prob_max"] = [x.max() for x in pr]
    for t in (0.5, 0.7, 0.9):
        out[f"prob_f{int(t * 100)}"] = [(x >= t).mean() for x in pr]
    out["sppi_mean"] = [x.mean() if len(x) else np.nan for x in sp]
    for q in (10, 50, 90):
        out[f"sppi_p{q}"] = [np.percentile(x, q) if len(x) else np.nan for x in sp]
    out["ring_med"] = ring_med
    out["rel_p50"] = np.array(out["sppi_p50"]) - ring_med
    out["rel_p90"] = np.array(out["sppi_p90"]) - ring_med
    for d in (0.02, 0.05):
        out[f"rel_f{int(d * 100)}"] = [((x - m) >= d).mean() if len(x) and m == m else np.nan
                                      for x, m in zip(sp, ring_med)]
    for s in (-0.05, -0.02, 0.0):
        out[f"sppi_f{s}"] = [(x >= s).mean() if len(x) else np.nan for x in sp]
    out["log_bright_in"] = np.log(g["bright_in"].to_numpy(float))
    out["bright_ratio"] = g["bright_in"].to_numpy(float) / g["bright_ring"].to_numpy(float)
    return pd.DataFrame(out, index=g.index)


def _count_grid(vals: list[np.ndarray], grid: np.ndarray, offset=None) -> np.ndarray:
    """(n_outline, n_grid) pixel counts at or above each grid value."""
    m = np.zeros((len(vals), len(grid)))
    for i, x in enumerate(vals):
        if len(x) == 0:
            continue
        y = x - (offset[i] if offset is not None else 0.0)
        m[i] = (y[:, None] >= grid[None, :]).sum(0)
    return m


def _fit_cut(counts: np.ndarray, true: np.ndarray, cls: np.ndarray,
             tr: np.ndarray) -> tuple[int, np.ndarray]:
    """Grid index and scale minimizing training median |log| error, scale set so the
    training sum is unbiased."""
    best = (None, None, np.inf)
    for j in range(counts.shape[1]):
        if (counts[tr, j] > 0).mean() < 0.9:     # a cut that empties outlines cannot price them
            continue
        raw = _cut_area(counts[:, j])
        sc = _class_scales(raw, true, cls, tr)
        err = np.median(np.abs(np.log2(raw[tr] * sc[cls[tr]] / true[tr])))
        if err < best[2]:
            best = (j, sc, err)
    return best[0], best[1]


def _cut_area(count: np.ndarray) -> np.ndarray:
    """Pixel area above a cut; an outline with none keeps half a pixel, not zero."""
    return np.maximum(count, 0.5) * 100.0


def _class_scales(raw: np.ndarray, true: np.ndarray, cls: np.ndarray, tr: np.ndarray) -> np.ndarray:
    """Sum-unbiased scale per outline-size class on the training rows (pooled where a class
    has fewer than 10), so every estimator is calibrated the way `size_bins` is and any gain
    over it comes from what is inside the outline, not from its size."""
    pooled = true[tr].sum() / raw[tr].sum()
    out = np.full(len(SIZE_LABELS), pooled)
    for k in range(len(SIZE_LABELS)):
        m = tr & (cls == k)
        if m.sum() >= 10:
            out[k] = true[m].sum() / raw[m].sum()
    return out


def _evaluate(d: pd.DataFrame, X: pd.DataFrame, folds: np.ndarray,
              test_folds: list | None = None) -> pd.DataFrame:
    """Out-of-fold estimates; `test_folds` limits which folds are held out (a transfer test
    holds out only the target country, so everything is fitted on the source)."""
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    true = d["true_m2"].to_numpy(float)
    cand = d["cand_m2"].to_numpy(float)
    size_cls = np.clip(np.searchsorted(SIZE_EDGES, cand, side="right") - 1, 0, len(SIZE_LABELS) - 1)
    prob_vals = [np.asarray(x, float) for x in d["prob_px"]]
    sppi_vals = [np.asarray(x, float) for x in d["sppi_px"]]
    ring_med = X["ring_med"].to_numpy(float)
    grids = {
        "prob_cut": _count_grid(prob_vals, PROB_GRID),
        "sppi_cut": _count_grid(sppi_vals, SPPI_GRID),
        "sppi_rel": _count_grid(sppi_vals, REL_GRID, offset=np.nan_to_num(ring_med, nan=0.0)),
    }
    feats = {
        "ridge_size": ["log_npx"],
        "ridge_prob": ["log_npx", "prob_mean", "prob_max", "prob_f50", "prob_f70", "prob_f90"],
        "ridge_sppi": ["log_npx", "sppi_mean", "sppi_p10", "sppi_p50", "sppi_p90", "ring_med",
                       "rel_p50", "rel_p90", "rel_f2", "rel_f5", "sppi_f-0.05", "sppi_f-0.02",
                       "sppi_f0.0", "log_bright_in", "bright_ratio"],
    }
    feats["ridge_prob_sppi"] = feats["ridge_prob"] + feats["ridge_sppi"][1:]
    est = {k: np.full(len(d), np.nan) for k in
           ["const", "size_bins", *grids, *feats]}
    chosen: dict[str, list] = {k: [] for k in grids}
    Xf = X.fillna(X.median(numeric_only=True))
    y = np.log(true / cand)
    for f in (np.unique(folds) if test_folds is None else test_folds):
        te, tr = folds == f, folds != f
        est["const"][te] = cand[te] * true[tr].sum() / cand[tr].sum()     # the owner's rule
        sc = _class_scales(cand, true, size_cls, tr)
        est["size_bins"][te] = cand[te] * sc[size_cls[te]]
        for name, counts in grids.items():
            j, sc = _fit_cut(counts, true, size_cls, tr)
            est[name][te] = _cut_area(counts[te, j]) * sc[size_cls[te]]
            chosen[name].append(float((PROB_GRID if name == "prob_cut" else
                                       SPPI_GRID if name == "sppi_cut" else REL_GRID)[j]))
        for name, cols in feats.items():
            mdl = make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-2, 3, 12)))
            mdl.fit(Xf.loc[tr, cols], y[tr])
            raw = np.exp(mdl.predict(Xf[cols])) * cand
            sc = _class_scales(raw, true, size_cls, tr)
            est[name][te] = raw[te] * sc[size_cls[te]]
    res = pd.DataFrame(est, index=d.index)
    res.attrs["chosen"] = chosen
    return res


def _metrics(true: np.ndarray, est: np.ndarray) -> dict:
    from scipy.stats import spearmanr

    l2 = np.log2(est / true)
    return {"n": int(len(true)), "median_abs_log2": round(float(np.median(np.abs(l2))), 3),
            "mean_log2": round(float(np.mean(l2)), 3),
            "sum_ratio": round(float(est.sum() / true.sum()), 3),
            "within_1.5x": round(float((np.abs(l2) <= np.log2(1.5)).mean()), 3),
            "spearman": round(float(spearmanr(est, true).statistic), 3)}


def _paired_boot(true, a, b, groups, rng) -> list[float]:
    """90% interval of median|log2 err|(a) - median|log2 err|(b), resampling cells."""
    ea, eb = np.abs(np.log2(a / true)), np.abs(np.log2(b / true))
    ug = np.unique(groups)
    idx = {gname: np.where(groups == gname)[0] for gname in ug}
    out = []
    for _ in range(N_BOOT):
        pick = np.concatenate([idx[x] for x in rng.choice(ug, len(ug))])
        out.append(np.median(ea[pick]) - np.median(eb[pick]))
    return [round(float(x), 3) for x in np.percentile(out, [5, 95])]


def _prepare(aoi: str, pixels: Path | None, osm_solar: Path, candidates: Path) -> gpd.GeoDataFrame:
    src = pixels or Path("data/sppi_tests/outline") / f"{aoi}_outline_pixels.parquet"
    g = gpd.read_parquet(src)
    g = _match(g, osm_solar)
    g["placement"] = _placement(g, candidates)
    g["size_cls"] = pd.Categorical(
        np.array(SIZE_LABELS)[np.clip(np.searchsorted(SIZE_EDGES, g["cand_m2"], side="right") - 1, 0, 4)],
        categories=SIZE_LABELS, ordered=True)
    in_q = np.zeros(len(g), bool)
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("cab", ROOT / "scripts/candidate_area_bias.py")
        cab = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cab)
        labels_dir = Path("data/labels") if aoi == "pakistan" else Path("data/labels") / aoi
        _, quads = cab.rule1_areas(aoi, labels_dir)
        in_q = g.geometry.representative_point().within(quads).to_numpy()
    except Exception as exc:  # noqa: BLE001 -- a country without Rule-1 areas reports national only
        print(f"no Rule-1 areas: {exc}")
    g["in_rule1"] = in_q
    cx = g.geometry.representative_point().x.to_numpy()
    cy = g.geometry.representative_point().y.to_numpy()
    block = (np.floor(cx / 0.5).astype(int) * 1000 + np.floor(cy / 0.5).astype(int))
    rng = np.random.default_rng(20261204)
    ub = np.unique(block)
    fold_of = dict(zip(ub, rng.permutation(len(ub)) % 5))
    g["fold"] = [fold_of[b] for b in block]
    return g


def _select(g: gpd.GeoDataFrame, placement: str) -> gpd.GeoDataFrame:
    sel = g["placement"].eq("rooftop") if placement == "rooftop" else g["placement"].isin(
        ("ground_adjacent", "no_building"))
    return g[sel & (g["true_m2"] > 0) & (g["cand_m2"] >= 400) & (g["n_valid"] >= 2)].copy()


def cmd_evaluate(a) -> int:
    if a.transfer_from:
        return cmd_transfer(a)
    g = _prepare(a.aoi, a.pixels, a.osm_solar, a.candidates)
    rng = np.random.default_rng(20261204)
    summary = {"aoi": a.aoi, "osm_solar": str(a.osm_solar),
               "candidates": str(a.candidates), "n_outlines": int(len(g)), "results": {}}
    for placement in ("rooftop", "ground"):
        d = _select(g, placement)
        if len(d) < 50:
            continue
        X = _features(d)
        est = _evaluate(d, X, d["fold"].to_numpy())
        true = d["true_m2"].to_numpy(float)
        rows, boots = [], {}
        for scope, m in [("all", np.ones(len(d), bool)), ("rule1", d["in_rule1"].to_numpy())] + [
                (lab, (d["size_cls"] == lab).to_numpy()) for lab in SIZE_LABELS] + [
                (">=10k", (d["cand_m2"] >= 10000).to_numpy())]:
            if m.sum() < 15:
                continue
            for name in est.columns:
                rows.append({"scope": scope, "estimator": name,
                             **_metrics(true[m], est[name].to_numpy()[m])})
            for name in ("sppi_cut", "sppi_rel", "ridge_sppi", "ridge_prob_sppi", "prob_cut",
                         "ridge_prob"):
                boots[f"{scope}:{name}-size_bins"] = _paired_boot(
                    true[m], est[name].to_numpy()[m], est["size_bins"].to_numpy()[m],
                    d["cell"].to_numpy()[m], rng)
            boots[f"{scope}:ridge_prob_sppi-ridge_prob"] = _paired_boot(
                true[m], est["ridge_prob_sppi"].to_numpy()[m], est["ridge_prob"].to_numpy()[m],
                d["cell"].to_numpy()[m], rng)
        res = pd.DataFrame(rows)
        summary["results"][placement] = {
            "n_matched": int(len(d)), "outline_over_array": round(float(d["cand_m2"].sum() / true.sum()), 3),
            "chosen_cuts_per_fold": est.attrs["chosen"], "rows": res.to_dict("records"),
            "paired_boot_ci90_delta_median_abs_log2": boots}
        pd.set_option("display.width", 200)
        print(f"\n== {placement}: {len(d)} matched outlines, outline/array "
              f"{summary['results'][placement]['outline_over_array']}")
        print(res.pivot_table(index="estimator", columns="scope", values="median_abs_log2",
                              sort=False).to_string())
        print("sum ratio:")
        print(res.pivot_table(index="estimator", columns="scope", values="sum_ratio",
                              sort=False).to_string())
        print("chosen cuts:", est.attrs["chosen"])
        for k, v in boots.items():
            print(f"  {k}: {v}")
        keep = d[["cell", "comp", "placement", "size_cls", "in_rule1", "fold", "cand_m2",
                  "true_m2", "covered_m2", "inside_m2"]].join(X).join(est.add_prefix("est_"))
        keep.to_parquet(Path("data/sppi_tests/outline") / f"{a.aoi}_{placement}_estimates.parquet")
    out = a.out or Path("results/sppi_tests") / f"{a.aoi}_outline_share.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(f"wrote {out}")
    return 0


def cmd_transfer(a) -> int:
    """Fit every estimator on the source country, score the target's matched outlines, and
    put the target's own out-of-fold estimates beside them as the bound a local fit reaches."""
    tgt = _prepare(a.aoi, a.pixels, a.osm_solar, a.candidates)
    srcg = _prepare(a.transfer_from, a.transfer_pixels, a.transfer_osm, a.transfer_candidates)
    rng = np.random.default_rng(20261204)
    summary = {"aoi": a.aoi, "transfer_from": a.transfer_from, "results": {}}
    for placement in ("rooftop", "ground"):
        dt, ds = _select(tgt, placement), _select(srcg, placement)
        if len(dt) < 30 or len(ds) < 50:
            continue
        d = pd.concat([ds.assign(fold=-1), dt.assign(fold=0)], ignore_index=True)
        X = _features(d)
        est = _evaluate(d, X, d["fold"].to_numpy(), test_folds=[0])
        tmask = d["fold"].to_numpy() == 0
        est = est[tmask].reset_index(drop=True)
        own = _evaluate(dt.reset_index(drop=True), _features(dt.reset_index(drop=True)),
                        dt["fold"].to_numpy()).add_prefix("own_")
        est = est.join(own)
        dt = dt.reset_index(drop=True)
        true = dt["true_m2"].to_numpy(float)
        rows, boots = [], {}
        for scope, m in [("all", np.ones(len(dt), bool))] + [
                (lab, (dt["size_cls"] == lab).to_numpy()) for lab in SIZE_LABELS] + [
                (">=10k", (dt["cand_m2"] >= 10000).to_numpy())]:
            if m.sum() < 15:
                continue
            for name in est.columns:
                rows.append({"scope": scope, "estimator": name,
                             **_metrics(true[m], est[name].to_numpy()[m])})
            for name in ("sppi_cut", "sppi_rel", "ridge_sppi", "size_bins"):
                boots[f"{scope}:{name}-const"] = _paired_boot(
                    true[m], est[name].to_numpy()[m], est["const"].to_numpy()[m],
                    dt["cell"].to_numpy()[m], rng)
            for name in ("sppi_cut", "sppi_rel", "ridge_sppi"):
                boots[f"{scope}:{name}-size_bins"] = _paired_boot(
                    true[m], est[name].to_numpy()[m], est["size_bins"].to_numpy()[m],
                    dt["cell"].to_numpy()[m], rng)
        res = pd.DataFrame(rows)
        summary["results"][placement] = {
            "n_target": int(len(dt)), "n_source": int(len(ds)),
            "target_outline_over_array": round(float(dt["cand_m2"].sum() / true.sum()), 3),
            "source_outline_over_array": round(float(ds["cand_m2"].sum() / ds["true_m2"].sum()), 3),
            "rows": res.to_dict("records"), "paired_boot_ci90_delta_median_abs_log2": boots}
        pd.set_option("display.width", 220)
        r = summary["results"][placement]
        print(f"\n== {placement}: {a.transfer_from} ({len(ds)}, outline/array "
              f"{r['source_outline_over_array']}) -> {a.aoi} ({len(dt)}, outline/array "
              f"{r['target_outline_over_array']})")
        for val in ("median_abs_log2", "sum_ratio"):
            print(val)
            print(res.pivot_table(index="estimator", columns="scope", values=val,
                                  sort=False).to_string())
        for k, v in boots.items():
            print(f"  {k}: {v}")
    out = a.out or Path("results/sppi_tests") / f"{a.aoi}_outline_share_from_{a.transfer_from}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(f"wrote {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--aoi", required=True)
    e.add_argument("--prob-dir", type=Path, required=True)
    e.add_argument("--composites", type=Path, required=True,
                   help="<dir>/<cell>/composite_0.tif on the probability rasters' grid")
    e.add_argument("--osm-solar", type=Path, required=True)
    e.add_argument("--threshold", type=float, default=THRESHOLD,
                   help="the run's shipped probability threshold (its decide/pick marker)")
    e.add_argument("--workers", type=int, default=4)
    e.add_argument("--limit", type=int, default=0)
    e.add_argument("--out", type=Path, default=None)
    v = sub.add_parser("evaluate")
    v.add_argument("--aoi", required=True)
    v.add_argument("--osm-solar", type=Path, required=True)
    v.add_argument("--candidates", type=Path, required=True,
                   help="the run's candidates.parquet, for placement")
    v.add_argument("--pixels", type=Path, default=None)
    v.add_argument("--out", type=Path, default=None)
    v.add_argument("--transfer-from", default=None,
                   help="fit on this AOI's matched outlines and score --aoi's (a transfer test)")
    v.add_argument("--transfer-osm", type=Path, default=None)
    v.add_argument("--transfer-candidates", type=Path, default=None)
    v.add_argument("--transfer-pixels", type=Path, default=None)
    a = ap.parse_args()
    return cmd_extract(a) if a.cmd == "extract" else cmd_evaluate(a)


if __name__ == "__main__":
    sys.exit(main())

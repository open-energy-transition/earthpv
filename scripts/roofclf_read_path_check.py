"""What is left of the stack-vs-composite "path effect", and can a read-side change have it?

docs/experiments.md, "The composite reducer is the biggest lever in this register
(2026-09-20)": roofclf built from the MEDIAN of the saved per-quadrat scene stack
(`building_table(..., preprocess="tmedian")`) scored +0.0098 AUC within size band over the
shipped composite FILE (also a median), 21 of 30 folds, p = 0.024. Both are meant to be
the same estimator, so the difference is in how the pixels reach the model. The grid-snap
read fix (`local_source._snap_bounds`) was later measured at +0.0032 (18 of 29, p = 0.27).
This script measures what remains, offline, on the 30 Pakistani quadrats that have stacks.

    pixels   per quadrat x band: the shipped read (`read_window`) against the stack median on
             one grid -- grid offset, tile choice, mean difference, correlation, sub-pixel
             shift, 2x2 block constancy of the 20 m bands, fill, valid-observation counts,
             and the share of 10 m pixels where the two medians agree EXACTLY (the
             scene-set identity test: same scenes + same radiometry => bit-identical).
    scenes   which subset of the stack's scenes the composite is the median of (exact
             reproduction of the 10 m bands), i.e. the composite's real per-pixel scene count
    tables   roofclf tables for each read variant (cached under
             results/roofclf_read_path_check/tables/<variant>/buildings.parquet).
    compare  paired leave-one-quadrat-out against the shipped path, within size band, and
             recall at precision 0.500 on pooled out-of-fold scores
             (the `run_dispersion_ablation.py` / `run_deployment_metrics.py` metrics).

Variants (all area-weighted, parcel label, MODEL_FEATURES, i.e. production settings):

    baseline        `preprocess=None`: the shipped composite read
    tmedian         nanmedian of the saved stack: THE PATH CONTROL
    interp20        the shipped read with the block-replicated 20 m bands taken back to their
                    true 20 m grid and bilinearly upsampled (`preprocess.sharpen_20m`,
                    "interp") -- the candidate read-side fix
    tmedian_near20  the stack median with its (bilinear) 20 m bands re-blocked to nearest on
                    the composite's 20 m phase: isolates the resampling half of the path
                    inside the stack arm, so tmedian - tmedian_near20 is resampling and
                    tmedian_near20 - baseline is everything else (scene set, radiometry,
                    read mechanics). CAVEAT, measured: a block mean of bilinear values is
                    smoother than true nearest, and on the 12 quadrats whose composite and
                    stack share every scene it scores BELOW the composite (-0.0042, 4 of
                    12), so it is not a faithful emulation and overstates the resampling
                    term; read the identical-scene subgroup instead
    direct_snap     the composite's own pixels, from the tiles the shipped read mosaics (same
                    precedence), on the stack's geobox (200 m margin): no `read_window`, no
                    `rasterio.merge`. Separates "window extent / tile choice / read mechanics" from
                    "pixel values"

    pixi run python scripts/roofclf_read_path_check.py pixels
    pixi run python scripts/roofclf_read_path_check.py tables --variants baseline,tmedian
    pixi run python scripts/roofclf_read_path_check.py compare

Measurement only: nothing here changes a default, a fit or a composite.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger("read_path_check")

EXCLUDE = "kalat_rural_calib_3km"   # see CLAUDE.md's "Calibration quadrats"
OUT = Path("results/roofclf_read_path_check")
COMPOSITES = Path("data/composites/pakistan")
LABELS = Path("data/labels")
BANDS = ("B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12")
NATIVE_20M = (3, 4, 5, 7, 8, 9)


# ------------------------------------------------------------------------------ helpers

def _quadrats() -> list[str]:
    from earthpv.roofclf import discover_quadrats

    have = {p.stem for p in (COMPOSITES / "stacks").glob("*.npz")}
    return [q for q in sorted(discover_quadrats(LABELS)) if q != EXCLUDE and q in have]


def _phase_shift(ref: np.ndarray, img: np.ndarray) -> tuple[float, float]:
    """Sub-pixel (dy, dx) of `img` relative to `ref` by phase correlation (parabolic peak).

    Same estimator as scripts/pv_step_signal.py::_phase_shift, copied so this script does
    not import another script.
    """
    a = np.nan_to_num(ref - np.nanmean(ref))
    b = np.nan_to_num(img - np.nanmean(img))
    win = np.hanning(a.shape[0])[:, None] * np.hanning(a.shape[1])[None, :]
    A, B = np.fft.rfft2(a * win), np.fft.rfft2(b * win)
    cross = A * np.conj(B)
    den = np.abs(cross)
    cross = np.where(den > 0, cross / np.maximum(den, 1e-12), 0)
    corr = np.fft.irfft2(cross, s=a.shape)
    peak = np.unravel_index(np.argmax(corr), corr.shape)
    out = []
    for axis, p in enumerate(peak):
        n = corr.shape[axis]
        p0 = p - n if p > n // 2 else p
        idx = [list(peak), list(peak), list(peak)]
        idx[0][axis] = (p - 1) % n
        idx[2][axis] = (p + 1) % n
        y0, y1, y2 = (corr[tuple(i)] for i in idx)
        d2 = y0 - 2 * y1 + y2
        delta = 0.5 * (y0 - y2) / d2 if d2 != 0 else 0.0
        out.append(p0 + float(np.clip(delta, -1, 1)))
    # Phase correlation of A against B peaks at the shift that maps img onto ref; report
    # the shift OF img relative to ref, positive = img content sits further down/right.
    return -out[0], -out[1]


def _block_constancy(band: np.ndarray) -> tuple[float, tuple[int, int]]:
    """Best share of 2x2 blocks that are constant, over the four phases, and that phase."""
    best, off = 0.0, (0, 0)
    for oy in (0, 1):
        for ox in (0, 1):
            a = band[oy:, ox:]
            h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
            if h < 2 or w < 2:
                continue
            b = a[:h, :w].reshape(h // 2, 2, w // 2, 2)
            ok = np.isfinite(b).all(axis=(1, 3))
            if not ok.any():
                continue
            bb = b.transpose(0, 2, 1, 3)[ok]          # (n_blocks, 2, 2), all finite
            eq = bb.max(axis=(1, 2)) == bb.min(axis=(1, 2))
            frac = float(eq.mean())
            if frac > best:
                best, off = frac, (oy, ox)
    return best, off


def reblock_nearest(arr: np.ndarray, phase: tuple[int, int]) -> np.ndarray:
    """Re-block the 20 m bands of a (10, H, W) array to 2x2-constant at `phase`.

    Each 2x2 block takes the mean of its four (bilinear) values: the nearest-replicated
    raster the same scenes would have given, up to the extra smoothing bilinear already
    applied. Rows/columns outside a whole block keep their value.
    """
    out = np.array(arr, dtype="float32", copy=True)
    oy, ox = phase
    for bi in NATIVE_20M:
        a = out[bi, oy:, ox:]
        h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
        blk = a[:h, :w].reshape(h // 2, 2, w // 2, 2)
        with np.errstate(invalid="ignore"):
            m = np.nanmean(blk, axis=(1, 3))
        a[:h, :w] = np.repeat(np.repeat(m, 2, axis=0), 2, axis=1)
    return out


def _shipped_tile(idx, bbox) -> list[str]:
    """The tile(s) `CompositeIndex.read_window` mosaics for `bbox`, in its own order."""
    from shapely.geometry import box

    hits = idx.index[idx.index.intersects(box(*bbox))]
    full = hits[hits.covers(box(*bbox))]
    return [full.iloc[0].path] if not full.empty else list(hits.path)


def _stack_tile(idx, bbox) -> str:
    """The tile `compose.quadrat_geobox` snapped the stack onto (first intersecting)."""
    from shapely.geometry import box

    return idx.index[idx.index.intersects(box(*bbox))].iloc[0].path


def _composite_on_grid(path: str, transform, shape, crs) -> np.ndarray | None:
    """`path`'s pixels on an exact (transform, shape) grid; 0 outside the tile.

    Pure index arithmetic when the grids share CRS and origin phase (a copy, no
    resampling); returns None otherwise.
    """
    import rasterio
    from rasterio.windows import Window

    from rasterio.crs import CRS

    with rasterio.open(path) as src:
        if CRS.from_user_input(crs) != src.crs:
            return None
        fx = (transform.c - src.transform.c) / src.transform.a
        fy = (transform.f - src.transform.f) / src.transform.e
        if abs(fx - round(fx)) > 1e-6 or abs(fy - round(fy)) > 1e-6:
            return None
        win = Window(int(round(fx)), int(round(fy)), shape[1], shape[0])
        return src.read(window=win, boundless=True, fill_value=0)


# ------------------------------------------------------------------------------- pixels

def cmd_pixels(args) -> None:
    from earthpv.local_source import composite_index
    from earthpv.preprocess import load_scene_stack, sharpen_20m
    from earthpv.roofclf import load_quadrat

    idx = composite_index(str(COMPOSITES), layers=1)
    rows, qrows = [], []
    for stem in _quadrats():
        t0 = time.time()
        boundary, _ = load_quadrat(stem, LABELS)
        bbox = boundary.bounds
        ship_paths = _shipped_tile(idx, bbox)
        stack_path = _stack_tile(idx, bbox)
        comp, tr_c, crs_c = idx.read_window(bbox)
        comp = comp.astype("float32")
        st, tr_s, crs_s = load_scene_stack(COMPOSITES, stem)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(st, axis=0)
        nobs = np.isfinite(st).sum(axis=0)          # (bands, H, W)

        from rasterio.crs import CRS

        same_crs = CRS.from_user_input(crs_c) == CRS.from_user_input(crs_s)
        fx = (tr_c.c - tr_s.c) / 10.0
        fy = (tr_s.f - tr_c.f) / 10.0
        frac_off = (round(fx - np.floor(fx), 4), round(fy - np.floor(fy), 4))
        q = {"quadrat": stem, "ship_tiles": "|".join(Path(p).parent.name for p in ship_paths),
             "n_ship_tiles": len(ship_paths), "stack_tile": Path(stack_path).parent.name,
             "same_tile": len(ship_paths) == 1 and ship_paths[0] == stack_path,
             "same_crs": same_crs, "crs": str(crs_c), "stack_crs": str(crs_s),
             "grid_frac_off_x": frac_off[0], "grid_frac_off_y": frac_off[1],
             "comp_shape": list(comp.shape[1:]), "stack_shape": list(st.shape[2:]),
             "n_scenes": int(st.shape[0]),
             "comp_fill_frac": float(np.all(comp == 0, axis=0).mean())}
        if not same_crs or not all(f < 1e-6 or abs(f - 1) < 1e-6 for f in frac_off):
            log.warning("%s: grids differ (crs %s/%s, frac %s) -- comparing on overlap only "
                        "after rounding", stem, crs_c, crs_s, frac_off)
        # Composite and stack on the stack's grid: crop the overlap by integer offsets.
        ox, oy = int(round(fx)), int(round(fy))     # comp origin in stack pixel coords
        H, W = med.shape[1:]
        r0, c0 = max(0, oy), max(0, ox)
        r1, c1 = min(H, oy + comp.shape[1]), min(W, ox + comp.shape[2])
        s = (slice(None), slice(r0, r1), slice(c0, c1))
        cs = (slice(None), slice(r0 - oy, r1 - oy), slice(c0 - ox, c1 - ox))
        A, B = comp[cs], med[s]
        nb = nobs[s]
        valid = (~np.all(A == 0, axis=0)) & np.isfinite(B).all(axis=0)
        q["overlap_px"] = int(valid.sum())
        q["stack_allnan_frac"] = float((~np.isfinite(med)).all(axis=0).mean())
        q["nobs_b08_median"] = float(np.median(nobs[6]))
        q["nobs_b08_min"] = int(nobs[6].min())
        q["nobs_b11_median"] = float(np.median(nobs[8]))
        # Same-tile direct read: the composite's own tile on the stack's geobox.
        direct = _composite_on_grid(stack_path, tr_s, med.shape[1:], crs_s)
        q["direct_read_ok"] = direct is not None
        if direct is not None:
            dv = (~np.all(direct == 0, axis=0))
            q["direct_fill_frac"] = float((~dv).mean())
            D = direct[s].astype("float32")
            both = valid & ~np.all(D == 0, axis=0)
            # Is the shipped read a pure copy of the stack tile's pixels? (differs only
            # where read_window mosaicked or picked another tile)
            q["direct_vs_ship_identical_share"] = float(
                np.all(D[:, both] == A[:, both], axis=0).mean())
        # Interp fix applied to the shipped window, on the same crop, and the other
        # direction: the stack re-blocked to nearest on the composite's 20 m phase.
        Ai = sharpen_20m(A / 10000.0, method="interp") * 10000.0
        _, ph11 = _block_constancy(np.where(valid, A[8], np.nan))
        Brb = reblock_nearest(B, ph11)
        for b, name in enumerate(BANDS):
            a, m = A[b][valid], B[b][valid]
            d = m - a
            bc_c, ph_c = _block_constancy(np.where(valid, A[b], np.nan))
            bc_s, ph_s = _block_constancy(np.where(valid, B[b], np.nan))
            dy, dx = _phase_shift(np.where(valid, A[b], np.nan), np.where(valid, B[b], np.nan))
            r = {"quadrat": stem, "band": name, "native_20m": b in NATIVE_20M,
                 "comp_mean": float(a.mean()), "stack_mean": float(m.mean()),
                 "mean_diff": float(d.mean()), "median_diff": float(np.median(d)),
                 "mad": float(np.median(np.abs(d))), "rel_diff": float(d.mean() / a.mean()),
                 "corr": float(np.corrcoef(a, m)[0, 1]),
                 # Medians of identical integer samples agree to the half-DN rounding.
                 "exact_share": float(np.mean(np.abs(d) <= 0.5)),
                 "block_const_comp": bc_c, "block_phase_comp": f"{ph_c[0]}{ph_c[1]}",
                 "block_const_stack": bc_s, "block_phase_stack": f"{ph_s[0]}{ph_s[1]}",
                 "shift_dy": dy, "shift_dx": dx,
                 "nobs_median": float(np.median(nb[b][valid]))}
            if b in NATIVE_20M:
                ai = Ai[b][valid]
                r["corr_interp"] = float(np.corrcoef(ai, m)[0, 1])
                r["mad_interp"] = float(np.median(np.abs(m - ai)))
                # The other direction: re-block the stack and compare with the composite.
                rb = Brb[b][valid]
                r["corr_reblock"] = float(np.corrcoef(a, rb)[0, 1])
                r["mad_reblock"] = float(np.median(np.abs(rb - a)))
            rows.append(r)
        qrows.append(q)
        log.info("%-34s tile %s/%s crs %s off %s exact(B08) %.3f  corr(B11) %.4f  %.1fs",
                 stem, q["ship_tiles"], q["stack_tile"], same_crs, frac_off,
                 rows[-4]["exact_share"], rows[-2]["corr"], time.time() - t0)
    OUT.mkdir(parents=True, exist_ok=True)
    px = pd.DataFrame(rows)
    qd = pd.DataFrame(qrows)
    same = set(px[(px.band == "B08") & (px.exact_share > 0.99)].quadrat)
    px["scene_set"] = np.where(px.quadrat.isin(same), "identical", "different")
    qd["scene_set"] = np.where(qd.quadrat.isin(same), "identical", "different")
    px.to_csv(OUT / "pixels_by_band.csv", index=False)
    qd.to_csv(OUT / "pixels_by_quadrat.csv", index=False)
    summ = (px.groupby(["scene_set", "band"], sort=False)
            .agg(mean_diff=("mean_diff", "median"), rel_diff=("rel_diff", "median"),
                 corr=("corr", "median"), exact_share=("exact_share", "median"),
                 block_const_comp=("block_const_comp", "median"),
                 block_const_stack=("block_const_stack", "median"),
                 shift_dy=("shift_dy", "median"), shift_dx=("shift_dx", "median"),
                 corr_interp=("corr_interp", "median"), corr_reblock=("corr_reblock", "median"))
            .round(4))
    print(summ.to_string())
    print(qd.drop(columns=["crs", "stack_crs"]).to_string())


# ------------------------------------------------------------------------------- scenes

def cmd_scenes(args) -> None:
    """Which of the stack's scenes is the composite the median OF, per quadrat?

    On the 10 m bands both paths are nearest reads of the same Sentinel-2 L2A DNs (bit-
    identical where the scene sets agree, see `pixels`), and the composite is
    `floor(median)` of its scenes (`annual_composite` as of 2026-07 cast the float median
    straight to uint16). So try every subset of the stack's scenes and keep the one whose
    floor(nanmedian) reproduces the composite's B04 and B08 exactly on the most pixels (3,000
    sampled). A best match near 1.0 means the composite was reduced from that subset of the
    stack's scenes, so its per-pixel observation count is known; a poor best match means it
    used scenes the stack does not have.
    """
    import itertools

    from earthpv.local_source import composite_index
    from earthpv.preprocess import load_scene_stack
    from earthpv.roofclf import load_quadrat

    idx = composite_index(str(COMPOSITES), layers=1)
    rng = np.random.default_rng(0)
    rows = []
    for stem in _quadrats():
        boundary, _ = load_quadrat(stem, LABELS)
        comp, tr_c, _ = idx.read_window(boundary.bounds)
        st, tr_s, _ = load_scene_stack(COMPOSITES, stem)
        dates = [str(d) for d in np.load(COMPOSITES / "stacks" / f"{stem}.npz")["dates"]]
        ox = int(round((tr_c.c - tr_s.c) / 10))
        oy = int(round((tr_s.f - tr_c.f) / 10))
        H, W = comp.shape[1:]
        sv = st[:, [2, 6], oy:oy + H, ox:ox + W].reshape(st.shape[0], 2, -1)
        cv = comp[[2, 6]].reshape(2, -1).astype("float64")
        ok = np.flatnonzero((cv > 0).all(0))
        pick = rng.choice(ok, min(3000, ok.size), replace=False)
        cv, sv = cv[:, pick], sv[:, :, pick]
        T = sv.shape[0]
        best, best_sub = 0.0, ()
        for k in range(1, T + 1):
            for sub in itertools.combinations(range(T), k):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    med = np.nanmedian(sv[list(sub)], axis=0)
                match = float(np.mean(np.all(np.floor(np.nan_to_num(med)) == cv, axis=0)))
                if match > best:
                    best, best_sub = match, sub
        nval_stack = np.isfinite(sv[:, 1]).sum(0)
        nval_comp = np.isfinite(sv[list(best_sub), 1]).sum(0)
        rows.append({"quadrat": stem, "stack_days": T, "best_match": round(best, 4),
                     "composite_days_in_stack": len(best_sub),
                     "stack_nobs_median": float(np.median(nval_stack)),
                     "composite_nobs_median_if_matched": (float(np.median(nval_comp))
                                                          if best > 0.9 else np.nan),
                     "stack_dates": " ".join(dates),
                     "composite_dates_if_matched": (" ".join(dates[i] for i in best_sub)
                                                    if best > 0.9 else "")})
        log.info("%-34s stack %2d days, best subset %2d days matches %.3f", stem, T,
                 len(best_sub), best)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(OUT / "scenes_by_quadrat.csv", index=False)
    print(pd.DataFrame(rows).drop(columns=["stack_dates", "composite_dates_if_matched"])
          .to_string())


# ------------------------------------------------------------------------------- tables

def _variant_table(stem: str, variant: str, iso3: str, con):
    """One quadrat's roofclf table under `variant` (see module docstring)."""
    from earthpv import preprocess as pp
    from earthpv import roofclf as rc

    if variant == "baseline":
        return rc.building_table(stem, iso3, COMPOSITES, None, None, LABELS, con,
                                 parcel_label=True)
    if variant == "tmedian":
        return rc.building_table(stem, iso3, COMPOSITES, None, None, LABELS, con,
                                 parcel_label=True, preprocess="tmedian")
    if variant == "interp20":
        return rc.building_table(stem, iso3, COMPOSITES, None, None, LABELS, con,
                                 parcel_label=True, preprocess="sharpen20_interp")
    # The remaining variants rewrite the stack median before `building_table` sees it, by
    # standing in for `load_scene_stack` with a one-frame "stack" whose nanmedian is the
    # array we want. building_table's tmedian branch then does the rest unchanged.
    st, tr_s, crs_s = pp.load_scene_stack(COMPOSITES, stem)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(st, axis=0)
    from earthpv.local_source import composite_index
    from earthpv.roofclf import load_quadrat

    idx = composite_index(str(COMPOSITES), layers=1)
    boundary, _ = load_quadrat(stem, LABELS)
    # The tiles the shipped read mosaics, in its own precedence (first valid wins), put on
    # the stack's geobox. Not the stack's own tile: `quadrat_geobox` takes the first
    # intersecting tile, which in nasirabad covers 14% of the window.
    direct = None
    for path in _shipped_tile(idx, boundary.bounds):
        part = _composite_on_grid(path, tr_s, med.shape[1:], crs_s)
        if part is None:
            continue
        if direct is None:
            direct = part
        else:
            empty = np.all(direct == 0, axis=0)
            direct = np.where(empty[None], part, direct)
    if direct is None:
        log.warning("%s: stack grid is not the composite tile's grid -- skipped", stem)
        return pd.DataFrame()
    direct = direct.astype("float32")
    if variant == "tmedian_near20":
        # Composite's 20 m block phase on this grid (from B11, fall back to (0, 0)).
        bc, ph = _block_constancy(np.where(np.all(direct == 0, axis=0), np.nan, direct[8]))
        arr = reblock_nearest(med, ph if bc > 0.9 else (0, 0))
    elif variant == "direct_snap":
        # The composite's own tile on the stack's geobox (200 m margin, the stack's tile
        # choice), nothing from the stack. Fill stays 0 in all ten bands, which
        # `zonal_mean_max(nodata=COMPOSITE_FILL)` masks exactly as on the shipped read.
        arr = direct
    else:
        raise ValueError(variant)
    orig = pp.load_scene_stack
    pp.load_scene_stack = lambda *a, **k: (arr[None].astype("float32"), tr_s, crs_s)
    try:
        return rc.building_table(stem, iso3, COMPOSITES, None, None, LABELS, con,
                                 parcel_label=True, preprocess="tmedian")
    finally:
        pp.load_scene_stack = orig


def cmd_tables(args) -> None:
    import geopandas as gpd

    from earthpv import overture
    from earthpv.buildings import _iso3_for
    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi

    _, cfg = resolve_aoi("pakistan", Settings.load())
    iso3 = _iso3_for(cfg)
    con = overture.connect()
    quads = _quadrats()
    for variant in args.variants.split(","):
        dst = OUT / "tables" / variant / "buildings.parquet"
        if dst.exists():
            log.info("%s: exists, reusing %s", variant, dst)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        parts = [_variant_table(q, variant, iso3, con) for q in quads]
        tab = gpd.GeoDataFrame(pd.concat([p for p in parts if not p.empty], ignore_index=True),
                               geometry="geometry", crs="EPSG:4326")
        from earthpv.roofclf import MODEL_FEATURES
        keep = ["quadrat", "geometry", "roof_area_m2", "bf_confidence", "has_pv",
                "pv_area_true_m2", "px_log_count"] + [c for c in MODEL_FEATURES if c != "log_roof_area"]
        tab[[c for c in keep if c in tab.columns]].to_parquet(dst)
        log.info("%s: %d rows, %d quadrats, %.0fs -> %s", variant, len(tab),
                 tab.quadrat.nunique(), time.time() - t0, dst)


# ------------------------------------------------------------------------------ compare

def _key(t: pd.DataFrame) -> pd.Series:
    c = t.geometry.representative_point()
    return (t.quadrat.astype(str) + "|" + c.x.round(6).astype(str) + "|"
            + c.y.round(6).astype(str))


def _folds_and_oof(t: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    from earthpv.roofclf import (L2, MODEL_FEATURES, _subset_matrix, auc, auc_within_size,
                                 fit_logistic, predict_proba)

    rows = []
    oof = np.full(len(t), np.nan)
    for name in sorted(t.quadrat.unique()):
        te = (t.quadrat == name).to_numpy()
        tr = ~te
        if t.loc[tr, "has_pv"].nunique() < 2:
            continue
        m = fit_logistic(_subset_matrix(t[tr], MODEL_FEATURES),
                         t.loc[tr, "has_pv"].to_numpy(float), L2)
        p = predict_proba(m, _subset_matrix(t[te], MODEL_FEATURES))
        oof[te] = p
        y = t.loc[te, "has_pv"].to_numpy()
        roof = t.loc[te, "roof_area_m2"].to_numpy()
        if len(np.unique(y)) < 2:
            continue
        rows.append({"quadrat": name, "n": int(te.sum()), "n_pv": int(y.sum()),
                     "auc": auc(y, p), "auc_ws": auc_within_size(y, p, roof)[0]})
    return pd.DataFrame(rows), oof


def _deploy(y: np.ndarray, s: np.ndarray) -> dict:
    from earthpv.roofclf import auc
    from earthpv.sppi import _precision_threshold

    ok = np.isfinite(s)
    y, s = y[ok].astype(bool), s[ok]
    thr = _precision_threshold(y, s, min_precision=0.5)
    pred = s >= thr
    tp, fp = int((pred & y).sum()), int((pred & ~y).sum())
    return {"n": int(ok.sum()), "pooled_auc": round(float(auc(y.astype(int), s)), 4),
            "threshold": round(float(thr), 4), "n_flagged": int(pred.sum()),
            "precision": round(tp / max(tp + fp, 1), 4),
            "recall": round(tp / max(int(y.sum()), 1), 4)}


def _recall_ci(oofs: pd.DataFrame, a: str, b: str, n_boot: int) -> list[float] | None:
    """90% interval of recall(a) - recall(b) at precision 0.500, resampling QUADRATS.

    Each replicate redraws the quadrats with replacement, re-picks each arm's own
    precision-0.500 threshold on the pooled out-of-fold scores of that draw, and takes the
    recall difference: the same unit of replication as the coverage-ratio bootstrap.
    """
    if not n_boot:
        return None
    rng = np.random.default_rng(20261210)
    qs = oofs.quadrat.unique()
    by_q = {q: np.flatnonzero((oofs.quadrat == q).to_numpy()) for q in qs}
    y_all = oofs.has_pv.to_numpy()
    d = []
    for _ in range(n_boot):
        rows = np.concatenate([by_q[q] for q in rng.choice(qs, len(qs), replace=True)])
        y = y_all[rows]
        d.append(_deploy(y, oofs[a].to_numpy()[rows])["recall"]
                 - _deploy(y, oofs[b].to_numpy()[rows])["recall"])
    return [round(float(np.quantile(d, 0.05)), 4), round(float(np.quantile(d, 0.95)), 4)]


def cmd_compare(args) -> None:
    import geopandas as gpd
    from scipy import stats

    from earthpv.roofclf import MODEL_FEATURES, _subset_matrix

    tabs = {}
    arms = set(args.arms.split(",")) if args.arms else None
    for p in sorted((OUT / "tables").glob("*/buildings.parquet")):
        if arms is not None and p.parent.name not in arms:
            continue
        t = gpd.read_parquet(p)
        if "bf_confidence" not in t.columns:
            t["bf_confidence"] = np.nan        # `_with_derived` wants it; not a feature
        t["_k"] = _key(t)
        t = t[np.isfinite(_subset_matrix(t, MODEL_FEATURES)).all(axis=1)]
        tabs[p.parent.name] = t.drop_duplicates("_k")
    ref = args.reference
    if ref not in tabs:
        raise SystemExit(f"no {ref} table; build it first")
    # ONE common row set across every variant, so no arm wins on rows.
    common = set.intersection(*(set(t._k) for t in tabs.values()))
    log.info("%d rows common to %s", len(common), sorted(tabs))
    res, folds, oofs = {}, {}, None
    for name, t in tabs.items():
        t = t[t._k.isin(common)].sort_values("_k").reset_index(drop=True)
        f, oof = _folds_and_oof(t)
        folds[name] = f.set_index("quadrat")
        res[name] = {"median_fold_auc": round(float(f.auc.median()), 4),
                     "median_fold_auc_ws": round(float(f.auc_ws.median()), 4),
                     **_deploy(t.has_pv.to_numpy(), oof)}
        if oofs is None:
            oofs = pd.DataFrame({"_k": t._k, "quadrat": t.quadrat, "has_pv": t.has_pv})
        oofs[name] = oof
    oofs.to_parquet(OUT / f"oof_{args.out}.parquet", index=False)
    pairs = [p.split(":") for p in args.pairs.split(",")] if args.pairs else \
        [(v, ref) for v in tabs if v != ref]
    out_pairs = {}
    for a, b in pairs:
        if a not in folds or b not in folds:
            continue
        d = folds[a].join(folds[b], lsuffix="_a", rsuffix="_b", how="inner")
        row = {}
        for lab, col in (("auc", "auc"), ("ws", "auc_ws")):
            delta = d[f"{col}_a"] - d[f"{col}_b"]
            better, worse = int((delta > 0).sum()), int((delta < 0).sum())
            row[f"d_{lab}_median"] = round(float(delta.median()), 4)
            row[f"{lab}_folds_better"] = f"{better} of {better + worse}"
            row[f"{lab}_sign_p"] = round(float(stats.binomtest(
                better, max(better + worse, 1), 0.5).pvalue), 4)
            row[f"{lab}_wilcoxon_p"] = round(float(stats.wilcoxon(
                d[f"{col}_a"], d[f"{col}_b"]).pvalue), 4)
        row["d_recall_at_p050"] = round(res[a]["recall"] - res[b]["recall"], 4)
        row["d_recall_at_p050_ci90"] = _recall_ci(oofs, a, b, args.boot)
        # Split by whether the composite and the stack were reduced from the same scenes
        # (10 m bands bit-identical; `pixels`), so resampling and scene set separate.
        grp_path = OUT / "pixels_by_quadrat.csv"
        if grp_path.exists():
            from earthpv.roofclf import quadrat_label

            grp = pd.read_csv(grp_path)
            grp = grp.set_index(grp.quadrat.map(quadrat_label))["scene_set"]
            dd = d.assign(scene_set=grp.reindex(d.index).to_numpy(),
                          delta=d["auc_ws_a"] - d["auc_ws_b"])
            for g, sub in dd.groupby("scene_set"):
                bt, wt = int((sub.delta > 0).sum()), int((sub.delta < 0).sum())
                row[f"ws_{g}_scenes"] = {
                    "n": int(len(sub)), "d_median": round(float(sub.delta.median()), 4),
                    "folds_better": f"{bt} of {bt + wt}",
                    "sign_p": round(float(stats.binomtest(bt, max(bt + wt, 1), 0.5).pvalue), 4)}
        out_pairs[f"{a} vs {b}"] = row
        d[["auc_ws_a", "auc_ws_b"]].rename(
            columns={"auc_ws_a": a, "auc_ws_b": b}).to_csv(
            OUT / f"folds_{a}_vs_{b}.csv")
    summary = {"n_rows_common": len(common), "n_quadrats": int(len(folds[ref])),
               "arms": res, "paired": out_pairs}
    (OUT / f"{args.out}.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pixels")
    sub.add_parser("scenes")
    t = sub.add_parser("tables")
    t.add_argument("--variants", default="baseline,tmedian,interp20,tmedian_near20,"
                                         "direct_snap")
    c = sub.add_parser("compare")
    c.add_argument("--reference", default="baseline")
    c.add_argument("--pairs", default="",
                   help="comma-separated a:b pairs; default every variant against reference")
    c.add_argument("--arms", default="", help="comma-separated tables to load (default all)")
    c.add_argument("--boot", type=int, default=0,
                   help="quadrat-bootstrap replicates for the recall-difference interval")
    c.add_argument("--out", default="compare", help="writes <out>.json and oof_<out>.parquet")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    {"pixels": cmd_pixels, "scenes": cmd_scenes, "tables": cmd_tables,
     "compare": cmd_compare}[args.cmd](args)


if __name__ == "__main__":
    main()

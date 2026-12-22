"""CPU-only evaluation of the completed Italy v28 inference-fusion screen.

The five raster variants are evaluated on the same probability threshold grid over all
screen cells, the holdout24 cells, and the derived away-from-training cells (screen minus
holdout24). In addition to the threshold curves, each variant is matched to mean_uint8 at
0.3 by the nearest mapped-pixel precision proxy within each subset.

This is a small model-comparison screen, not a production shipping decision. OSM mapping is
incomplete, so flagged_on_mapped is a lower-bound precision proxy and objects touching no
OSM polygon are only "unmapped", not confirmed false positives. No network, GPU, training,
or commercial imagery is used.

Run with the default (CPU) pixi environment:
    .pixi/envs/default/bin/python scripts/evaluate_inference_fusion.py
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from earthpv.chips import _newest_overpass_path, _overpass_labels  # noqa: E402
from earthpv.labels import dissolve_overlapping, geodesic_area_m2  # noqa: E402
from sheet_scan import _objects, _outline_windows, _touching  # noqa: E402

DEFAULT_EXP = Path(
    "/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/italy_resnet_experiments"
)
DEFAULT_PROB = DEFAULT_EXP / "prob" / "v28_screen"
DEFAULT_CELLS = DEFAULT_EXP / "cells"
DEFAULT_OUT = REPO / "results" / "italy_resnet_experiments" / "v28_screen"

# Expected semantics are checked against both dtype and GeoTIFF tags; names alone are not
# trusted. log_odds is transformed with a sigmoid, probability rasters are not.
VARIANTS = {
    "mean_uint8": {"dtype": "uint8", "space": "probability", "transform": "uint8_div_255"},
    "mean_float": {"dtype": "float32", "space": "probability", "transform": "none"},
    "logit_mean_float": {"dtype": "float32", "space": "log_odds", "transform": "sigmoid"},
    "max_float": {"dtype": "float32", "space": "probability", "transform": "none"},
    "noisy_or_float": {"dtype": "float32", "space": "probability", "transform": "none"},
}
REQUIRED_THRESHOLDS = [
    0.004, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5,
    0.6, 0.7, 0.8, 0.9, 0.95, 0.97, 0.98,
]
MIN_PX = 4
BASELINE_VARIANT = "mean_uint8"
BASELINE_THRESHOLD = 0.3
SUBSETS = ("screen", "holdout_only", "away_from_training_only")
SIZE_BINS = (
    ("400_1000", 400.0, 1_000.0),
    ("1000_5000", 1_000.0, 5_000.0),
    ("ge5000", 5_000.0, float("inf")),
)


def threshold_grid() -> np.ndarray:
    """Shared grid: dense at low probabilities and around the 0.3 reference point."""
    values = np.concatenate([
        np.asarray(REQUIRED_THRESHOLDS, dtype=float),
        np.arange(0.004, 0.1001, 0.004),
        np.arange(0.11, 0.3001, 0.01),
        np.arange(0.32, 0.9901, 0.02),
        np.asarray([0.99]),
    ])
    return np.unique(np.round(values, 6))


def read_cells(path: Path) -> list[str]:
    cells = path.read_text().split()
    if len(cells) != len(set(cells)):
        raise ValueError(f"{path}: duplicate cells")
    return cells


def load_membership(cells_dir: Path) -> tuple[dict[str, list[str]], dict]:
    screen = read_cells(cells_dir / "screen48.txt")
    holdout = read_cells(cells_dir / "holdout24.txt")
    whole = read_cells(cells_dir / "wholecell150.txt")
    if len(screen) != 47 or len(holdout) != 24:
        raise ValueError(f"Expected 47 screen and 24 holdout cells, got {len(screen)} and {len(holdout)}")
    first24 = whole[:24]
    overlap = sorted(set(holdout) & set(first24))
    if len(overlap) != 1:
        raise ValueError(f"Expected one holdout/first24 overlap, got {overlap}")
    if set(screen) != set(holdout) | set(first24):
        raise ValueError("screen48 is not holdout24 union the first 24 wholecell150 cells")
    if not set(holdout) <= set(screen):
        raise ValueError("holdout24 is not a subset of screen48")
    away = [c for c in screen if c not in set(holdout)]
    subsets = {
        "screen": screen,
        "holdout_only": holdout,
        "away_from_training_only": away,
    }
    sample_path = cells_dir / "sample.json"
    sample = json.loads(sample_path.read_text())
    if set(sample.get("screen48", [])) != set(screen):
        raise ValueError("sample.json screen48 membership differs from screen48.txt")
    info = {
        "cells_dir": str(cells_dir),
        "sample_json": str(sample_path),
        "sample_seed": sample.get("seed"),
        "screen_n": len(screen),
        "holdout_n": len(holdout),
        "away_n": len(away),
        "wholecell150_n": len(whole),
        "first24_wholecell": first24,
        "holdout_first24_overlap": overlap,
        "away_definition": "screen48 minus holdout24",
        "holdout_definition": "all holdout24 cells, including the one first24 overlap",
        "holdout_selection": sample.get("holdout24"),
        "wholecell_selection": sample.get("wholecell150"),
        "subsets": {k: v for k, v in subsets.items()},
    }
    return subsets, info


def load_labels(labels_path: Path) -> tuple[pd.DataFrame, dict]:
    """Normalize, dissolve overlapping references, and return feature-level installations."""
    import geopandas as gpd

    raw = _overpass_labels(labels_path).reset_index(drop=True)
    raw_counts = raw.placement.value_counts().to_dict()
    osm = dissolve_overlapping(raw, group_col="placement").reset_index(drop=True)
    # Area is geodesic everywhere, including representatives whose geometry was not merged.
    osm["area_m2"] = [geodesic_area_m2(g) for g in osm.geometry]
    osm["inst_area_m2"] = osm["area_m2"]
    if osm.crs is None:
        raise ValueError("OSM labels have no CRS")
    osm = osm.to_crs("EPSG:4326")
    eval_mask = osm.placement.isin(["rooftop", "ground"]) & (osm.area_m2 >= 400.0)
    info = {
        "path": str(labels_path),
        "normalization": "earthpv.chips._overpass_labels(default min_area_m2=400, no row clustering)",
        "dissolve": "earthpv.labels.dissolve_overlapping(group_col='placement')",
        "raw_features": int(len(raw)),
        "dissolved_features": int(len(osm)),
        "features_removed_by_dissolve": int(len(raw) - len(osm)),
        "multi_feature_dissolved_clusters": int((osm.n_dissolved > 1).sum()),
        "raw_placement_counts": {str(k): int(v) for k, v in raw_counts.items()},
        "dissolved_placement_counts": {
            str(k): int(v) for k, v in osm.placement.value_counts().to_dict().items()
        },
        "evaluation_population": "dissolved rooftop/ground polygons >=400 m2; small polygons remain in mapped mask",
        "evaluation_features_national": int(eval_mask.sum()),
        "size_basis": "geodesic area of each dissolved feature; [400,1000), [1000,5000), >=5000 m2",
        "recall_rule": "any raster pixel >= threshold inside an all_touched outline; max across cells in subset",
    }
    return osm, info


def probability_from_raw(raw: np.ndarray, variant: str) -> np.ndarray:
    spec = VARIANTS[variant]
    if spec["transform"] == "uint8_div_255":
        return raw.astype(np.float32) / np.float32(255.0)
    if spec["transform"] == "sigmoid":
        from scipy.special import expit

        # expit is stable for the observed large positive and negative log-odds.
        return np.asarray(expit(raw), dtype=np.float32)
    return np.asarray(raw, dtype=np.float32)


def preflight(prob_root: Path, cells: list[str]) -> tuple[list[dict], dict[tuple[str, str], dict]]:
    """Verify existence, dtype, output-space tags, and a common grid for every cell."""
    import rasterio

    rows: list[dict] = []
    grids: dict[tuple[str, str], dict] = {}
    reference: dict[str, dict] = {}
    for variant, spec in VARIANTS.items():
        directory = prob_root / variant
        present = {p.stem for p in directory.glob("*.tif")}
        missing = sorted(set(cells) - present)
        if missing:
            raise FileNotFoundError(f"{variant}: missing {len(missing)} rasters: {missing}")
        extra = sorted(present - set(cells))
        for cell in cells:
            path = directory / f"{cell}.tif"
            with rasterio.open(path) as r:
                tags = r.tags()
                dtype = r.dtypes[0]
                if r.count != 1:
                    raise ValueError(f"{path}: expected one band, got {r.count}")
                if dtype != spec["dtype"]:
                    raise ValueError(f"{path}: dtype {dtype}, expected {spec['dtype']}")
                if tags.get("earthpv_fusion") != variant:
                    raise ValueError(f"{path}: earthpv_fusion tag {tags.get('earthpv_fusion')!r}")
                if tags.get("earthpv_output_space") != spec["space"]:
                    raise ValueError(
                        f"{path}: output space {tags.get('earthpv_output_space')!r}, "
                        f"expected {spec['space']!r}"
                    )
                if r.nodata is not None:
                    raise ValueError(f"{path}: unexpected nodata value {r.nodata}")
                if not r.crs.is_projected:
                    raise ValueError(f"{path}: expected a projected metre grid, got {r.crs}")
                unit_factor = float(r.crs.linear_units_factor[1])
                tr = r.transform
                px_m2 = abs(tr.a * tr.e - tr.b * tr.d) * unit_factor**2
                grid = {
                    "shape": r.shape,
                    "crs": str(r.crs),
                    "transform": tuple(tr)[:6],
                    "px_m2": px_m2,
                }
                if variant == BASELINE_VARIANT:
                    reference[cell] = grid
                elif any(grid[k] != reference[cell][k] for k in ("shape", "crs", "transform")):
                    raise ValueError(f"{path}: grid differs from mean_uint8 for {cell}")
                grids[(variant, cell)] = grid
                rows.append({
                    "variant": variant,
                    "cell": cell,
                    "path": str(path),
                    "file_bytes": path.stat().st_size,
                    "dtype": dtype,
                    "expected_dtype": spec["dtype"],
                    "output_space_tag": tags.get("earthpv_output_space"),
                    "expected_output_space": spec["space"],
                    "fusion_tag": tags.get("earthpv_fusion"),
                    "transform_applied": spec["transform"],
                    "shape": f"{r.shape[0]}x{r.shape[1]}",
                    "crs": str(r.crs),
                    "transform": json.dumps(grid["transform"]),
                    "pixel_area_m2": px_m2,
                    "nodata": r.nodata,
                    "tags_json": json.dumps(tags, sort_keys=True),
                    "extra_screen_rasters_in_variant_dir": ",".join(extra),
                    "raw_min": np.nan,
                    "raw_max": np.nan,
                    "probability_min": np.nan,
                    "probability_max": np.nan,
                    "nonfinite_px": 0,
                    "outside_0_1_px": 0,
                })
    return rows, grids


def quantization_check(
    cell: str, u: np.ndarray, f: np.ndarray, u_prob: np.ndarray, f_prob: np.ndarray
) -> list[dict]:
    """Compare masks at every k/255 threshold, k=0..255.

    The observed writer uses floor(float_probability * 255). When that identity holds for
    every pixel, only uint8 values k-1 and k can disagree at threshold k/255 (including
    floating-point roundoff), so the direct mask comparison is restricted to that boundary.
    If the identity or [0,1] range fails, all pixels are compared directly instead.
    """
    floor_mismatch = int((u.astype(np.int16) != np.floor(f.astype(np.float64) * 255.0)).sum())
    in_range = bool(f.min() >= 0.0 and f.max() <= 1.0)
    optimized = floor_mismatch == 0 and in_range
    u_hist = np.bincount(u.ravel(), minlength=256)
    sorted_f = np.sort(f.ravel()) if optimized else None
    max_abs_diff = float(np.max(np.abs(u_prob.astype(np.float64) - f_prob.astype(np.float64))))
    rows = []
    for k in range(256):
        t = np.float32(k) / np.float32(255.0)
        if optimized:
            u_on = int(u_hist[k:].sum())
            f_on = int(f.size - np.searchsorted(sorted_f, t, side="left"))
            boundary = (u == max(0, k - 1)) | (u == k)
            disagree = int(((u_prob[boundary] >= t) != (f_prob[boundary] >= t)).sum())
        else:
            a, b = u_prob >= t, f_prob >= t
            u_on, f_on = int(a.sum()), int(b.sum())
            disagree = int((a != b).sum())
        rows.append({
            "cell": cell,
            "uint8_threshold_k": k,
            "threshold": float(t),
            "uint8_flagged_px": u_on,
            "float_flagged_px": f_on,
            "flagged_count_difference_float_minus_uint8": f_on - u_on,
            "disagreeing_px": disagree,
            "floor_quantization_mismatch_px": floor_mismatch,
            "max_abs_probability_difference": max_abs_diff,
            "comparison_method": "boundary_after_exact_floor_check" if optimized else "full_mask",
        })
    return rows


def group_masks(osm: pd.DataFrame, imaged: np.ndarray) -> dict[str, np.ndarray]:
    base = (
        imaged
        & osm.placement.isin(["rooftop", "ground"]).to_numpy()
        & (osm.area_m2.to_numpy() >= 400.0)
    )
    area = osm.area_m2.to_numpy()
    placement = osm.placement.to_numpy()
    groups = {"overall": base, "rooftop": base & (placement == "rooftop"),
              "ground": base & (placement == "ground")}
    for name, lo, hi in SIZE_BINS:
        groups[name] = base & (area >= lo) & (area < hi)
    for p in ("rooftop", "ground"):
        for name, lo, hi in SIZE_BINS:
            groups[f"{p}_{name}"] = groups[p] & (area >= lo) & (area < hi)
    return groups


def size_class(area: float) -> str:
    for name, lo, hi in SIZE_BINS:
        if lo <= area < hi:
            return name
    return "below_400"


def json_safe(value):
    """Convert numpy/pandas scalars and non-finite floats to strict JSON values."""
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, np.ndarray):
        return json_safe(value.tolist())
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if value is pd.NA:
        return None
    return value


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(json_safe(value), indent=2, allow_nan=False) + "\n")


def fmt(value, digits=4) -> str:
    if value is None or not math.isfinite(float(value)):
        return "NA"
    return f"{float(value):.{digits}f}"


def evaluate(args: argparse.Namespace) -> dict:
    import rasterio
    import rasterio.warp
    from rasterio import features as rio_features

    started = time.time()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    grid = threshold_grid()
    grid32 = grid.astype(np.float32)
    subsets, membership = load_membership(args.cells_dir)
    screen = subsets["screen"]
    labels_path = args.labels or _newest_overpass_path("italy", REPO / "data" / "labels")
    if not labels_path.exists():
        raise FileNotFoundError(labels_path)
    osm, label_info = load_labels(labels_path)
    validation_rows, grids = preflight(args.prob_root, screen)
    validation_by_key = {(r["variant"], r["cell"]): r for r in validation_rows}

    n_labels = len(osm)
    nt = len(grid)
    acc = {
        subset: {
            variant: {
                "flagged_px": np.zeros(nt, dtype=np.int64),
                "on_known_px": np.zeros(nt, dtype=np.int64),
                "flagged_area_m2": np.zeros(nt, dtype=np.float64),
                "unmapped_objects": np.zeros(nt, dtype=np.int64),
                "unmapped_area_m2": np.zeros(nt, dtype=np.float64),
                "maxp": np.full(n_labels, -np.inf, dtype=np.float32),
            }
            for variant in VARIANTS
        }
        for subset in SUBSETS
    }
    area_km2 = {subset: 0.0 for subset in SUBSETS}
    cell_rows = []
    quant_rows = []
    logit_check = {
        "variant": "logit_mean_float",
        "output_space_tag_required": "log_odds",
        "transform": "scipy.special.expit(raw_log_odds), then probability thresholds",
        "probability_variants_transform": "none except mean_uint8 division by 255",
        "raw_flagged_px_at_0_3": 0,
        "sigmoid_flagged_px_at_0_3": 0,
        "raw_vs_sigmoid_mask_disagreement_px_at_0_3": 0,
        "raw_min": float("inf"),
        "raw_max": float("-inf"),
        "sigmoid_min": float("inf"),
        "sigmoid_max": float("-inf"),
    }
    baseline_uint8_mask_disagreement = 0
    cell_subset = {
        cell: [s for s in SUBSETS if cell in set(subsets[s])]
        for cell in screen
    }
    eval_national = (
        osm.placement.isin(["rooftop", "ground"]).to_numpy()
        & (osm.area_m2.to_numpy() >= 400.0)
    )
    eval_indices = set(np.flatnonzero(eval_national).tolist())

    for i, cell in enumerate(screen):
        t0 = time.time()
        first_grid = grids[(BASELINE_VARIANT, cell)]
        shape = first_grid["shape"]
        px_m2 = first_grid["px_m2"]
        active_subsets = cell_subset[cell]
        for subset in active_subsets:
            area_km2[subset] += shape[0] * shape[1] * px_m2 / 1e6

        raw_keep, probs = {}, {}
        for variant in VARIANTS:
            path = args.prob_root / variant / f"{cell}.tif"
            with rasterio.open(path) as r:
                raw = r.read(1)
                tr, crs = r.transform, r.crs
            if raw.shape != shape:
                raise ValueError(f"{variant} {cell}: shape changed after preflight")
            if not np.isfinite(raw).all():
                raise ValueError(f"{variant} {cell}: non-finite raster pixels")
            prob = probability_from_raw(raw, variant)
            probs[variant] = prob
            if variant in (BASELINE_VARIANT, "mean_float", "logit_mean_float"):
                raw_keep[variant] = raw
            vr = validation_by_key[(variant, cell)]
            vr.update({
                "raw_min": float(raw.min()),
                "raw_max": float(raw.max()),
                "probability_min": float(prob.min()),
                "probability_max": float(prob.max()),
                "nonfinite_px": int((~np.isfinite(prob)).sum()),
                "outside_0_1_px": int(((prob < 0) | (prob > 1)).sum()),
            })
            if variant != "logit_mean_float" and (prob.min() < -0.01 or prob.max() > 1.01):
                raise ValueError(f"{variant} {cell}: probability range {prob.min()}..{prob.max()}")

        # Exhaustive uint8-representable threshold check, independent of the shared grid.
        quant_rows.extend(quantization_check(
            cell,
            raw_keep[BASELINE_VARIANT],
            raw_keep["mean_float"],
            probs[BASELINE_VARIANT],
            probs["mean_float"],
        ))
        baseline_uint8_mask_disagreement += int(
            ((probs[BASELINE_VARIANT] >= np.float32(BASELINE_THRESHOLD))
             != (raw_keep[BASELINE_VARIANT] >= 77)).sum()
        )
        raw_logit = raw_keep["logit_mean_float"]
        logit_prob = probs["logit_mean_float"]
        raw_on = raw_logit >= np.float32(BASELINE_THRESHOLD)
        sig_on = logit_prob >= np.float32(BASELINE_THRESHOLD)
        logit_check["raw_flagged_px_at_0_3"] += int(raw_on.sum())
        logit_check["sigmoid_flagged_px_at_0_3"] += int(sig_on.sum())
        logit_check["raw_vs_sigmoid_mask_disagreement_px_at_0_3"] += int((raw_on != sig_on).sum())
        logit_check["raw_min"] = min(logit_check["raw_min"], float(raw_logit.min()))
        logit_check["raw_max"] = max(logit_check["raw_max"], float(raw_logit.max()))
        logit_check["sigmoid_min"] = min(logit_check["sigmoid_min"], float(logit_prob.min()))
        logit_check["sigmoid_max"] = max(logit_check["sigmoid_max"], float(logit_prob.max()))

        with rasterio.open(args.prob_root / BASELINE_VARIANT / f"{cell}.tif") as r:
            tr, crs = r.transform, r.crs
            bounds = rasterio.warp.transform_bounds(crs, "EPSG:4326", *r.bounds)
        hits = osm.iloc[list(osm.sindex.intersection(bounds))]
        known = np.zeros(shape, dtype=bool)
        outlines = []
        if len(hits):
            geoms = hits.geometry.to_crs(crs)
            known = rio_features.rasterize(
                [(g, 1) for g in geoms], out_shape=shape, transform=tr, all_touched=True
            ).astype(bool)
            eval_hits = hits[[idx in eval_indices for idx in hits.index]]
            eval_geoms = eval_hits.geometry.to_crs(crs)
            outlines = _outline_windows(zip(eval_hits.index, eval_geoms), tr, shape)

        cell_rows.append({
            "cell": cell,
            "in_holdout24": cell in set(subsets["holdout_only"]),
            "in_first24_wholecell": cell in set(membership["first24_wholecell"]),
            "active_subsets": ";".join(active_subsets),
            "rows": shape[0],
            "cols": shape[1],
            "pixel_area_m2": px_m2,
            "area_km2": shape[0] * shape[1] * px_m2 / 1e6,
            "mapped_dissolved_features_touching": int(len(hits)),
            "evaluation_outlines_touching": int(len(outlines)),
        })

        for variant, prob in probs.items():
            if outlines:
                ids = np.asarray([o[0] for o in outlines], dtype=np.int64)
                values = np.asarray([
                    prob[r0:r1, c0:c1][o].max()
                    for _, r0, r1, c0, c1, o in outlines
                ], dtype=np.float32)
                for subset in active_subsets:
                    np.maximum.at(acc[subset][variant]["maxp"], ids, values)
            for j, t in enumerate(grid32):
                on = prob >= t
                flagged_px = int(on.sum())
                on_known_px = int((on & known).sum())
                unmapped_objects = 0
                unmapped_px = 0
                if flagged_px:
                    lab, n, sizes = _objects(on)
                    if n:
                        touching = _touching(lab, n, known)
                        unmapped = (sizes[1:] >= MIN_PX) & ~touching[1:]
                        unmapped_objects = int(unmapped.sum())
                        unmapped_px = int(sizes[1:][unmapped].sum())
                for subset in active_subsets:
                    a = acc[subset][variant]
                    a["flagged_px"][j] += flagged_px
                    a["on_known_px"][j] += on_known_px
                    a["flagged_area_m2"][j] += flagged_px * px_m2
                    a["unmapped_objects"][j] += unmapped_objects
                    a["unmapped_area_m2"][j] += unmapped_px * px_m2
        if i % args.log_every == 0 or i + 1 == len(screen):
            print(f"{i + 1}/{len(screen)} {cell} ({time.time() - t0:.1f}s)", flush=True)

    metrics = []
    recall_long = []
    installation_rows = []
    group_counts = {}
    for subset in SUBSETS:
        group_counts[subset] = {}
        for variant in VARIANTS:
            a = acc[subset][variant]
            imaged = np.isfinite(a["maxp"])
            groups = group_masks(osm, imaged)
            group_counts[subset][variant] = {g: int(m.sum()) for g, m in groups.items()}
            maxp = a["maxp"]
            for j, t in enumerate(grid):
                flagged_px = int(a["flagged_px"][j])
                row = {
                    "variant": variant,
                    "subset": subset,
                    "threshold": float(t),
                    "cells": len(subsets[subset]),
                    "area_km2": area_km2[subset],
                    "flagged_px": flagged_px,
                    "flagged_area_m2": float(a["flagged_area_m2"][j]),
                    "flagged_km2": float(a["flagged_area_m2"][j] / 1e6),
                    "flagged_on_mapped_px": int(a["on_known_px"][j]),
                    "flagged_on_mapped": (
                        float(a["on_known_px"][j] / flagged_px) if flagged_px else float("nan")
                    ),
                    "unmapped_objects_ge4px": int(a["unmapped_objects"][j]),
                    "unmapped_objects_per_1000km2": float(
                        a["unmapped_objects"][j] * 1000.0 / area_km2[subset]
                    ),
                    "unmapped_area_m2": float(a["unmapped_area_m2"][j]),
                    "unmapped_km2": float(a["unmapped_area_m2"][j] / 1e6),
                    "mapped_installations_n": int(groups["overall"].sum()),
                }
                for group, mask in groups.items():
                    n = int(mask.sum())
                    hits = int((maxp[mask] >= grid32[j]).sum()) if n else 0
                    recall = float(hits / n) if n else float("nan")
                    row[f"n_{group}"] = n
                    row[f"recall_{group}"] = recall
                    recall_long.append({
                        "variant": variant, "subset": subset, "threshold": float(t),
                        "group": group, "n": n, "hits": hits, "recall": recall,
                    })
                metrics.append(row)
            if variant == BASELINE_VARIANT:
                # Grids are shared, so this imaged population applies to every variant.
                for idx in np.flatnonzero(groups["overall"]):
                    installation_rows.append({
                        "subset": subset,
                        "label_index": int(idx),
                        "osm_id": str(osm.at[idx, "osm_id"]),
                        "placement": osm.at[idx, "placement"],
                        "area_m2": float(osm.at[idx, "area_m2"]),
                        "size_class": size_class(float(osm.at[idx, "area_m2"])),
                        "n_dissolved": int(osm.at[idx, "n_dissolved"]),
                        **{
                            f"max_probability_{v}": (
                                float(acc[subset][v]["maxp"][idx])
                                if np.isfinite(acc[subset][v]["maxp"][idx]) else float("nan")
                            )
                            for v in VARIANTS
                        },
                    })

    metrics_df = pd.DataFrame(metrics)
    recall_df = pd.DataFrame(recall_long)
    matched = match_operating_points(metrics_df)
    matched_df = pd.DataFrame(matched)

    metrics_df.to_csv(out / "metrics.csv", index=False)
    recall_df.to_csv(out / "recall_by_group.csv", index=False)
    matched_df.to_csv(out / "matched_operating_points.csv", index=False)
    pd.DataFrame(installation_rows).to_csv(out / "installation_scores.csv", index=False)
    pd.DataFrame(validation_rows).to_csv(out / "raster_validation.csv", index=False)
    pd.DataFrame(cell_rows).to_csv(out / "cells.csv", index=False)
    quant_df = pd.DataFrame(quant_rows)
    quant_df.to_csv(out / "uint8_float_agreement.csv", index=False)
    write_json(out / "metrics.json", metrics)

    quant_summary = {
        "thresholds_tested_per_cell": 256,
        "threshold_definition": "k/255 for every integer k=0..255, using float32 probability semantics",
        "cells": len(screen),
        "floor_quantization_mismatch_px": int(quant_df.groupby("cell").floor_quantization_mismatch_px.first().sum()),
        "max_abs_probability_difference": float(quant_df.max_abs_probability_difference.max()),
        "thresholds_with_any_disagreement": int((quant_df.disagreeing_px > 0).sum()),
        "total_disagreeing_pixel_threshold_cases": int(quant_df.disagreeing_px.sum()),
        "max_disagreeing_px_at_one_cell_threshold": int(quant_df.disagreeing_px.max()),
        "all_cell_threshold_masks_exactly_equal": bool((quant_df.disagreeing_px == 0).all()),
        "mean_uint8_at_0_3_equivalent_integer_threshold": 77,
        "mean_uint8_at_0_3_vs_uint8_ge77_disagreeing_px": int(baseline_uint8_mask_disagreement),
        "note": "Small floating-point mask differences are reported, not hidden or treated as failures.",
    }
    logit_check["raw_and_sigmoid_masks_differ_at_0_3"] = bool(
        logit_check["raw_vs_sigmoid_mask_disagreement_px_at_0_3"] > 0
    )
    validation_summary = {
        "variants": VARIANTS,
        "rasters_per_variant": len(screen),
        "all_dtype_fusion_and_output_space_tags_passed": True,
        "all_grids_match_mean_uint8_per_cell": True,
        "logit_check": logit_check,
        "uint8_float_agreement": quant_summary,
        "probability_range_note": "Probability rasters are not clipped; max_float/noisy_or_float can slightly exceed 1 from floating arithmetic.",
    }
    config = {
        "created_unix": time.time(),
        "elapsed_seconds_before_summary": time.time() - started,
        "mode": "CPU only; numpy/scipy/rasterio; no torch, network, training, or commercial imagery",
        "prob_root": str(args.prob_root),
        "out_dir": str(out),
        "labels": label_info,
        "membership": membership,
        "thresholds": grid.tolist(),
        "required_thresholds": REQUIRED_THRESHOLDS,
        "minimum_unmapped_object_px": MIN_PX,
        "connectivity": "4-connected scipy.ndimage.label, matching sheet_scan",
        "mapped_mask": "all dissolved OSM solar polygons, including sub-400 m2 small features; all_touched=True",
        "unmapped_definition": ">=4-pixel flagged component touching no mapped OSM polygon; not a confirmed false positive",
        "precision_proxy": "flagged_on_mapped = flagged pixels on mapped OSM / all flagged pixels; lower bound because OSM is incomplete",
        "area_definition": "sum of full raster footprint areas; not clipped to Italy or de-duplicated across cell edges",
        "matching_rule": (
            "within each subset, minimize absolute difference from mean_uint8@0.3 flagged_on_mapped "
            "on the shared grid; ties choose the higher threshold; mean_uint8 remains fixed at 0.3"
        ),
        "validation": validation_summary,
        "area_km2": area_km2,
        "group_counts": group_counts,
        "limitations": [
            "Only 47 cells; holdout24 is enriched for validation PV and away is only the first 24 of wholecell150 minus overlap, not the full random 150.",
            "OSM labels are incomplete and selected; flagged_on_mapped is a lower-bound precision proxy and unmapped objects are not confirmed false positives.",
            "All_touched rasterization and any-pixel recall are sensitive to outline rasterization and small/edge installations.",
            "Full raster footprints are summed without Italy clipping or cross-cell edge de-duplication; objects can be truncated at cell edges.",
            "Dissolved OSM features are the installation unit; no row clustering is configured for Italy.",
            "This small screen does not establish a production winner or national false-alarm rate.",
        ],
    }
    summary = make_summary(config, matched, metrics_df)
    config["matched_operating_points"] = matched
    config["elapsed_seconds"] = time.time() - started
    write_json(out / "summary.json", config)
    (out / "summary.md").write_text(summary + "\n")
    print(summary, flush=True)
    return config


def match_operating_points(metrics: pd.DataFrame) -> list[dict]:
    rows = []
    for subset in SUBSETS:
        sub = metrics[metrics.subset == subset]
        baseline = sub[
            (sub.variant == BASELINE_VARIANT)
            & np.isclose(sub.threshold, BASELINE_THRESHOLD, atol=1e-8)
        ]
        if len(baseline) != 1:
            raise ValueError(f"{subset}: missing unique mean_uint8@0.3 baseline")
        baseline = baseline.iloc[0]
        target = float(baseline.flagged_on_mapped)
        for variant in VARIANTS:
            candidates = sub[sub.variant == variant].copy()
            if variant == BASELINE_VARIANT:
                chosen = baseline
                rule = "reference_fixed_at_0.3"
            else:
                valid = candidates[np.isfinite(candidates.flagged_on_mapped)].copy()
                if valid.empty or not math.isfinite(target):
                    raise ValueError(f"{subset} {variant}: cannot match undefined precision")
                valid["precision_abs_diff"] = (valid.flagged_on_mapped - target).abs()
                best_diff = valid.precision_abs_diff.min()
                # Deterministic tie break: higher threshold, then threshold closest to 0.3.
                valid = valid[np.isclose(valid.precision_abs_diff, best_diff, atol=1e-12, rtol=0)]
                valid["distance_to_0_3"] = (valid.threshold - BASELINE_THRESHOLD).abs()
                chosen = valid.sort_values(["threshold", "distance_to_0_3"], ascending=[False, True]).iloc[0]
                rule = "nearest_flagged_on_mapped_on_shared_grid_ties_higher_threshold"
            row = chosen.to_dict()
            row.update({
                "baseline_variant": BASELINE_VARIANT,
                "baseline_threshold": BASELINE_THRESHOLD,
                "baseline_flagged_on_mapped": target,
                "matched_threshold": float(chosen.threshold),
                "matched_flagged_on_mapped": float(chosen.flagged_on_mapped),
                "precision_signed_difference": float(chosen.flagged_on_mapped - target),
                "precision_abs_difference": abs(float(chosen.flagged_on_mapped - target)),
                "match_rule": rule,
            })
            rows.append(row)
    return rows


def make_summary(config: dict, matched: list[dict], metrics: pd.DataFrame) -> str:
    lines = [
        "# Italy v28 inference-fusion screen: CPU evaluation",
        "",
        f"Evaluated **{config['membership']['screen_n']} screen cells** "
        f"({config['area_km2']['screen']:.1f} km²), **{config['membership']['holdout_n']} holdout cells** "
        f"({config['area_km2']['holdout_only']:.1f} km²), and **{config['membership']['away_n']} "
        f"derived away cells** ({config['area_km2']['away_from_training_only']:.1f} km²). "
        f"The single holdout/first24 overlap is `{', '.join(config['membership']['holdout_first24_overlap'])}`.",
        "",
        f"OSM: `{config['labels']['path']}`; {config['labels']['raw_features']:,} normalized features "
        f"became {config['labels']['dissolved_features']:,} after overlap dissolution. "
        "All mapped polygons inform the mapped mask; recall uses dissolved rooftop/ground features ≥400 m².",
        "",
        "## Precision-matched operating points",
        "",
        "Each non-reference variant uses the shared-grid threshold nearest to mean_uint8@0.3 "
        "`flagged_on_mapped` **within the same subset**. Δprecision is matched minus baseline.",
        "",
        "| subset | variant | threshold | precision | Δprecision | recall overall | rooftop | ground | unmapped/1000 km² | unmapped km² | flagged km² |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in matched:
        lines.append(
            f"| {r['subset']} | {r['variant']} | {r['matched_threshold']:.3f} | "
            f"{fmt(r['matched_flagged_on_mapped'])} | {fmt(r['precision_signed_difference'])} | "
            f"{fmt(r['recall_overall'])} | {fmt(r['recall_rooftop'])} | {fmt(r['recall_ground'])} | "
            f"{fmt(r['unmapped_objects_per_1000km2'], 3)} | {fmt(r['unmapped_km2'], 3)} | "
            f"{fmt(r['flagged_km2'], 3)} |"
        )
    q = config["validation"]["uint8_float_agreement"]
    logit = config["validation"]["logit_check"]
    lines += [
        "",
        "## Validation and interpretation",
        "",
        f"- All 235 rasters passed dtype, fusion-tag, output-space-tag, and per-cell grid checks. "
        f"`logit_mean_float` raw range {logit['raw_min']:.3f}..{logit['raw_max']:.3f} was sigmoid-transformed; "
        f"raw versus sigmoid masks differ at 0.3 on {logit['raw_vs_sigmoid_mask_disagreement_px_at_0_3']:,} pixels.",
        f"- mean_uint8 versus mean_float was checked at all 256 uint8-representable thresholds per cell: "
        f"floor-quantization mismatches {q['floor_quantization_mismatch_px']:,}; "
        f"cell/threshold combinations with any mask disagreement {q['thresholds_with_any_disagreement']:,}; "
        f"maximum disagreement at one cell/threshold {q['max_disagreeing_px_at_one_cell_threshold']:,} px; "
        f"maximum absolute probability difference {q['max_abs_probability_difference']:.6g}.",
        "- `flagged_on_mapped` is a **lower-bound OSM precision proxy**, not true precision. "
        "Unmapped objects are ≥4-pixel, 4-connected components touching no OSM solar polygon; they are not confirmed false positives.",
        "- Full size/placement recall curves and counts are in `metrics.csv` and `recall_by_group.csv`; "
        "empty groups are NA, never zero. No production winner is declared from this small, selected screen.",
        "",
        "Limitations: holdout is PV-enriched; away is only 23 cells derived from the first 24 of 150; "
        "OSM is incomplete; full raster areas are not Italy-clipped or edge-de-duplicated; cell-edge objects "
        "can be truncated. No network, GPU, training, new label pull, or commercial imagery was used.",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prob-root", type=Path, default=DEFAULT_PROB)
    ap.add_argument("--cells-dir", type=Path, default=DEFAULT_CELLS)
    ap.add_argument("--labels", type=Path, help="default: newest Italy Overpass pull via earthpv.chips")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--log-every", type=int, default=1)
    args = ap.parse_args()
    evaluate(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

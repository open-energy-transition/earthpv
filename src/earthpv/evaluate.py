"""Evaluate a trained model on held-out chips.

Reports pixel IoU/F1 and, more importantly for the >= 500 m2 goal, per-installation
recall bucketed by array size: an installation counts as detected if any predicted
positive pixel overlaps its polygon (recall-first, matching the OSM-validation use).
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.warp
from rasterio import features as rio_features
from shapely.geometry import box

from earthpv.config import Settings
from earthpv.labels import geodesic_area_m2, resolve_aoi
from earthpv.local_source import load_solar_labels

log = logging.getLogger(__name__)

SIZE_BUCKETS = [(1000, np.inf), (500, 1000), (250, 500), (0, 250)]


def _bucket(area: float) -> str:
    for lo, hi in SIZE_BUCKETS:
        if lo <= area < hi:
            return f"{lo}-{'inf' if hi == np.inf else int(hi)}"
    return "0-250"


# A false alarm is a connected group of predicted pixels (8-connected) of at least this many
# 10 m pixels, i.e. 400 m2 like the training floor, touching no mapped PV and no ignore pixel.
FALSE_ALARM_MIN_PX = 4


def _false_alarm_objects(pred: np.ndarray, known: np.ndarray) -> int:
    """Predicted objects of >= FALSE_ALARM_MIN_PX pixels that touch no `known` pixel."""
    from scipy import ndimage

    if not pred.any():
        return 0
    lab, n = ndimage.label(pred, structure=np.ones((3, 3), bool))
    size = np.bincount(lab.ravel(), minlength=n + 1)
    touch = np.bincount(lab.ravel(), weights=known.ravel(), minlength=n + 1)
    k = np.arange(1, n + 1)
    return int(((size[k] >= FALSE_ALARM_MIN_PX) & (touch[k] == 0)).sum())


def evaluate(
    aoi: str, checkpoint: Path, chips_dir: Path, threshold: float = 0.3,
    task_type: str = "auto", chips_name: str | None = None, labels_dir: Path = Path("data/labels"),
    extra_thresholds: tuple[float, ...] = (), chip_stats: bool = False,
) -> pd.DataFrame:
    """`extra_thresholds` scores more operating points from the same inference pass, into
    `report.attrs["by_threshold"][t]` = {tp, fp, fn, hits}, `hits` aligned with
    `report.attrs["installations"]`. The report itself is always `threshold`'s.

    `chip_stats` adds `report.attrs["chips"]`, one row per (val chip, threshold) with the chip's
    `kind` (positive / near_negative / background / hard_negative), its pixel tp/fp/fn and its
    false-alarm objects (`_false_alarm_objects`), so a caller can split the holdout by chip and
    count false alarms where no PV is mapped."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import torch

    from earthpv.chips import _newest_overpass_path, _overpass_labels
    from earthpv.infer import _sniff_task_type, load_model

    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    # Prefer a fresh Overpass pull over the aoi's source_region cache, exactly like
    # chips.py::build_chips (chips.py:277-284) -- AOIs trained off live OSM (no
    # rooftopsenti dataset for their true training labels, e.g. pakistan's
    # source_region pakistan_500 is a stale/geographically-different cache) must be
    # evaluated against the SAME labels they were trained on, not that cache.
    # `_newest_overpass_path`, not the bare `<aoi>_overpass_solar.parquet`, for the same
    # reason: a dated variant is how this project supersedes a pull (a fresher re-pull, or
    # Zambia's hand-audited screen of unbuilt `power=plant` perimeters), `chips` trains
    # against whichever one that picks, and scoring the result against the superseded file
    # measures recall over installations the model was never shown.
    overpass_path = _newest_overpass_path(aoi, Path(labels_dir))
    # Rows mapped one way each are one installation where the AOI says so
    # (`osm_row_cluster_m`, labels.group_installations): recall counts installations, not rows.
    from earthpv.labels import installation_grouping, row_cluster_m

    rows_m = row_cluster_m(aoi) if overpass_path.exists() else None
    grouping = installation_grouping(rows_m)
    if overpass_path.exists():
        labels = _overpass_labels(overpass_path, row_cluster_m=rows_m)
        log.info("Using Overpass labels from %s (installations: %s)", overpass_path, grouping)
    else:
        region_dir = Path(settings.raw["local_root"]) / cfg["source_region"]
        labels = load_solar_labels(region_dir)
    if task_type == "auto":
        task_type = _sniff_task_type(checkpoint)
    placements = ["rooftop", "ground", "small"] if task_type == "regression" else \
        ["rooftop", "ground"]
    labels = labels[labels.placement.isin(placements)].reset_index(drop=True)

    index = pd.read_parquet(Path(chips_dir) / (chips_name or aoi) / "index.parquet")
    val = index[index.split == "val"]
    if val.empty:
        val = index.sample(frac=0.2, random_state=42)
    log.info("Evaluating on %d val chips", len(val))

    task, device, task_type = load_model(checkpoint, task_type=task_type)
    # Chips carry the model's full input (10 bands, or 20 for a two-season stack);
    # feed all of them rather than truncating to the single-season band count.

    tp = fp = fn = 0
    detected, missed = [], []  # areas of GT installations
    records = []  # one row per (val chip, installation): lets two checkpoints be paired
    pred_sums, gt_sums = [], []  # chip-level Σ predicted / true PV area (m2), regression only
    sq_err_sum = abs_err_sum = n_valid_px = 0.0
    by_thr = {float(t): dict(tp=0, fp=0, fn=0, hits=[]) for t in extra_thresholds}
    chip_rows = []
    for _, row in val.iterrows():
        with rasterio.open(row["image"]) as src:
            arr = src.read().astype("float32")
            transform, crs, shape = src.transform, src.crs, (src.height, src.width)
            chip_geo = box(*rasterio.warp.transform_bounds(crs, "EPSG:4326", *src.bounds))
        x = torch.from_numpy(arr / 10000.0)[None].to(device)
        with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
            out = task(x)
            logits = out.output if hasattr(out, "output") else out
            if task_type == "regression":
                frac = logits[0] if logits.ndim == 3 else logits[0, 0]
                frac = frac.clamp(0, 1).cpu().numpy()
            else:
                frac = torch.softmax(logits, 1)[0, 1].cpu().numpy()
        pred = frac >= threshold

        with rasterio.open(row["mask"]) as src:
            gt_raw = src.read(1).astype("float32")
        valid = gt_raw != -1
        if task_type == "regression":
            err = frac[valid] - gt_raw[valid]
            sq_err_sum += float((err**2).sum())
            abs_err_sum += float(np.abs(err).sum())
            n_valid_px += int(valid.sum())
            pred_sums.append(float(frac[valid].sum()) * 100.0)
            gt_sums.append(float(gt_raw[valid].sum()) * 100.0)
            gt_binary = gt_raw > 0
        else:
            gt_binary = gt_raw == 1
        tp += int((pred & gt_binary & valid).sum())
        fp += int((pred & ~gt_binary & valid).sum())
        fn += int((~pred & gt_binary & valid).sum())
        preds_extra = {t: frac >= t for t in by_thr}
        for t, pe in preds_extra.items():
            by_thr[t]["tp"] += int((pe & gt_binary & valid).sum())
            by_thr[t]["fp"] += int((pe & ~gt_binary & valid).sum())
            by_thr[t]["fn"] += int((~pe & gt_binary & valid).sum())
        if chip_stats:
            known = gt_binary | ~valid  # mapped PV, or a small array burned as ignore
            for t, pe in {threshold: pred, **preds_extra}.items():
                chip_rows.append(dict(
                    chip_id=row["chip_id"], kind=row.get("kind"), thr=float(t),
                    tp=int((pe & gt_binary & valid).sum()),
                    fp=int((pe & ~gt_binary & valid).sum()),
                    fn=int((~pe & gt_binary & valid).sum()),
                    false_alarms=_false_alarm_objects(pe, known)))

        # Per-installation recall
        gt_here = labels[labels.geometry.intersects(chip_geo)]
        if gt_here.empty:
            continue
        if rows_m:
            # One record per installation, sized by the whole installation, keyed (label_idx)
            # by its installation id so paired comparisons still line up.
            for inst_id, members in gt_here.groupby("installation", sort=True):
                area = float(members["inst_area_m2"].iloc[0])
                polys = members.geometry.to_crs(crs)
                inst_mask = rio_features.rasterize(
                    [(p, 1) for p in polys], out_shape=shape, transform=transform,
                    all_touched=True, dtype="uint8").astype(bool)
                if not inst_mask.any():
                    continue
                hit = bool((pred & inst_mask).any())
                (detected if hit else missed).append(area)
                records.append(dict(chip_id=row["chip_id"], label_idx=int(inst_id), area_m2=area,
                                    placement=members["placement"].iloc[0], detected=hit))
                for t, pe in preds_extra.items():
                    by_thr[t]["hits"].append(bool((pe & inst_mask).any()))
            continue
        for label_idx, inst in gt_here.iterrows():
            area = inst.area_m2 if inst.area_m2 > 0 else geodesic_area_m2(inst.geometry)
            poly = gpd.GeoSeries([inst.geometry], crs="EPSG:4326").to_crs(crs).iloc[0]
            inst_mask = rio_features.rasterize(
                [(poly, 1)], out_shape=shape, transform=transform, all_touched=True, dtype="uint8"
            ).astype(bool)
            if not inst_mask.any():
                continue
            hit = bool((pred & inst_mask).any())
            (detected if hit else missed).append(area)
            records.append(dict(chip_id=row["chip_id"], label_idx=int(label_idx),
                                area_m2=float(area), placement=inst.placement, detected=hit))
            for t, pe in preds_extra.items():
                by_thr[t]["hits"].append(bool((pe & inst_mask).any()))

    iou = tp / max(tp + fp + fn, 1)
    f1 = 2 * tp / max(2 * tp + fp + fn, 1)
    log.info("Pixel IoU=%.3f F1=%.3f (tp=%d fp=%d fn=%d)", iou, f1, tp, fp, fn)

    rows = []
    det = pd.Series(detected, dtype=float)
    mis = pd.Series(missed, dtype=float)
    for lo, hi in SIZE_BUCKETS:
        name = f"{lo}-{'inf' if hi == np.inf else int(hi)}"
        nd = int(((det >= lo) & (det < hi)).sum())
        nm = int(((mis >= lo) & (mis < hi)).sum())
        tot = nd + nm
        rows.append(dict(bucket=name, installations=tot, detected=nd,
                         recall=round(nd / tot, 3) if tot else float("nan")))
    report = pd.DataFrame(rows)
    report.attrs["pixel_iou"] = iou
    report.attrs["pixel_f1"] = f1
    report.attrs["pixel_counts"] = dict(tp=tp, fp=fp, fn=fn)
    # A list, not a DataFrame: pandas compares attrs with == when it propagates them, which
    # a DataFrame cannot answer. pd.DataFrame(report.attrs["installations"]) to analyse.
    report.attrs["installations"] = records
    report.attrs["by_threshold"] = by_thr
    report.attrs["installation_grouping"] = grouping
    if chip_stats:
        report.attrs["chips"] = chip_rows

    if task_type == "regression":
        rmse = (sq_err_sum / max(n_valid_px, 1)) ** 0.5
        mae = abs_err_sum / max(n_valid_px, 1)
        pred_s, gt_s = np.array(pred_sums), np.array(gt_sums)
        bias = float((pred_s - gt_s).mean()) if len(pred_s) else float("nan")
        if len(pred_s) > 1 and gt_s.std() > 0 and pred_s.std() > 0:
            r2 = float(np.corrcoef(pred_s, gt_s)[0, 1] ** 2)
            slope = float(np.sum(pred_s * gt_s) / max(float(np.sum(gt_s**2)), 1e-9))
        else:
            r2 = slope = float("nan")
        report.attrs.update(pixel_rmse=rmse, pixel_mae=mae, chip_sum_r2=r2,
                            chip_sum_slope=slope, chip_sum_bias_m2=bias)
        log.info(
            "Pixel RMSE=%.4f MAE=%.4f | chip-sum R2=%.3f slope=%.3f bias=%.1f m2 (n=%d chips)",
            rmse, mae, r2, slope, bias, len(pred_s),
        )
    log.info("Per-installation recall by size (m2):\n%s", report.to_string(index=False))
    return report


if __name__ == "__main__":
    import sys

    import rasterio.warp  # noqa: F401

    ckpt = sys.argv[1] if len(sys.argv) > 1 else sorted(Path("data/models").glob("*.ckpt"))[-1]
    evaluate("germany", Path(ckpt), Path("data/chips"))

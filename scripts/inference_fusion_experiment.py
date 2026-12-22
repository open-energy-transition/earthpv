"""Paired experimental inference precision and window-fusion variants.

This is an experiment driver, not a replacement for `earthpv infer`. It computes every
requested variant from the SAME model forward passes and writes them below separate
`<out-dir>/<variant>/` directories. Production inference and published rasters are unchanged.

Variants:
- mean_uint8: the current Hann-weighted probability mean, quantized to uint8.
- mean_float: the same probability mean written as float32.
- logit_mean_float: Hann-weighted mean of binary log-odds (logit PV - logit background),
  written as float32. This is a different fusion space, not just a different file dtype.
  Invalid pixels carry -30 log-odds (sigmoid approximately zero), never log-odds zero.
- max_float: per-pixel maximum of probability * Hann weight; views with weight < 0.05
  are excluded as an edge-artefact safeguard.
- noisy_or_float: 1 - product(1 - probability * Hann weight), with the same edge safeguard.
  Overlapping views are correlated, so this can saturate and must pass whole-cell guards.

Example:
    TMPDIR=/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/italy_resnet_experiments/tmp \
    .pixi/envs/ml/bin/python scripts/inference_fusion_experiment.py \
        --aoi italy --checkpoint <ckpt> --cells-file <cells.txt> \
        --out-dir /run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/italy_resnet_experiments/prob/<name>

Float32 log-odds can be converted to probability with sigmoid(x). All other float variants
already contain probability. No commercial imagery or new human verdicts are used.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window
from tqdm import tqdm

from earthpv.config import CHIP_SIZE, MODEL_BANDS, Settings
from earthpv.infer import load_model, token_patch_px, window_stride, _model_args
from earthpv.labels import resolve_aoi
from earthpv.local_source import CompositeIndex

VARIANTS = ("mean_uint8", "mean_float", "logit_mean_float", "max_float", "noisy_or_float")
EDGE_MIN_WEIGHT = 0.05
NODATA_LOG_ODDS = -30.0  # finite so GeoTIFF/readers need no inf handling; sigmoid ~= 0


def _composite_index(aoi: str) -> CompositeIndex:
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    composed = Path("data/composites") / aoi
    if composed.exists() and any(composed.glob("composites/*/composite_0.tif")):
        return CompositeIndex(composed)
    source_region = cfg.get("source_region")
    if not source_region:
        raise NotImplementedError(f"AOI {aoi!r} has no local composites or source_region")
    return CompositeIndex(Path(settings.raw["local_root"]) / source_region)


def _write_variant(path: Path, array: np.ndarray, src, variant: str, checkpoint: Path,
                   stride: int) -> None:
    is_logit = variant == "logit_mean_float"
    dtype = "uint8" if variant == "mean_uint8" else "float32"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tif.tmp")
    tags = dict(src.tags())
    tags.update(
        earthpv_experiment="inference_fusion_v2",
        earthpv_fusion=variant,
        earthpv_output_space="log_odds" if is_logit else "probability",
        earthpv_nodata_log_odds=str(NODATA_LOG_ODDS) if is_logit else "",
        earthpv_checkpoint=str(checkpoint.resolve()),
        earthpv_stride=str(stride),
    )
    with rasterio.open(
        tmp, "w", driver="GTiff", width=src.width, height=src.height, count=1,
        dtype=dtype, crs=src.crs, transform=src.transform, compress="deflate",
        predictor=2 if dtype == "uint8" else 3,
    ) as dst:
        dst.write(np.ascontiguousarray(array), 1)
        dst.descriptions = ("pv_log_odds" if is_logit else "pv_probability",)
        dst.update_tags(**tags)
    tmp.rename(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aoi", default="italy")
    ap.add_argument("--checkpoint", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--cells-file", type=Path)
    ap.add_argument("--tiles", help="comma-separated cell names; overrides --cells-file")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    args = ap.parse_args()

    import torch

    comp_idx = _composite_index(args.aoi)
    tile_paths = list(comp_idx.index.path)
    if args.tiles:
        wanted = set(args.tiles.split(","))
        tile_paths = [p for p in tile_paths if Path(p).parent.name in wanted]
    elif args.cells_file:
        wanted = set(args.cells_file.read_text().split())
        tile_paths = [p for p in tile_paths if Path(p).parent.name in wanted]
    if args.limit:
        tile_paths = tile_paths[: args.limit]
    if not tile_paths:
        raise SystemExit("no composite cells selected")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "aoi": args.aoi,
        "checkpoint": str(args.checkpoint.resolve()),
        "variants": args.variants,
        "cells": [Path(p).parent.name for p in tile_paths],
        "edge_min_weight": EDGE_MIN_WEIGHT,
        "nodata_log_odds": NODATA_LOG_ODDS,
        "pid": os.getpid(),
    }
    (args.out_dir / f"run_{os.getpid()}.json").write_text(json.dumps(metadata, indent=2))

    task, device, task_type = load_model(args.checkpoint, task_type="auto")
    if task_type != "segmentation":
        raise SystemExit("this experiment supports segmentation checkpoints only")
    stride = window_stride(token_patch_px(_model_args(args.checkpoint)))
    hann = np.outer(np.hanning(CHIP_SIZE), np.hanning(CHIP_SIZE)).astype("float32") + 1e-3
    n_bands = len(MODEL_BANDS)
    print(f"Loaded {args.checkpoint} on {device}; stride {stride}; {len(tile_paths)} cells", flush=True)

    for tile_path in tqdm(tile_paths, desc="cells"):
        tile = Path(tile_path).parent.name
        outputs = {v: args.out_dir / v / f"{tile}.tif" for v in args.variants}
        if all(p.exists() for p in outputs.values()):
            continue
        with rasterio.open(tile_path) as src:
            H, W = src.height, src.width
            acc = np.zeros((H, W), dtype="float32")
            logacc = np.zeros((H, W), dtype="float32")
            wacc = np.zeros((H, W), dtype="float32")
            maxp = np.zeros((H, W), dtype="float32")
            noisy_remain = np.ones((H, W), dtype="float32")
            valid_any = np.zeros((H, W), dtype=bool)
            valid_edge = np.zeros((H, W), dtype=bool)
            rows = sorted(set(list(range(0, max(H - CHIP_SIZE, 0) + 1, stride))
                              + [max(H - CHIP_SIZE, 0)]))
            cols = sorted(set(list(range(0, max(W - CHIP_SIZE, 0) + 1, stride))
                              + [max(W - CHIP_SIZE, 0)]))
            for r in rows:
                for c in cols:
                    win = Window(c, r, CHIP_SIZE, CHIP_SIZE)
                    arr = src.read(window=win, boundless=True, fill_value=0)[:n_bands]
                    h, w = min(CHIP_SIZE, H - r), min(CHIP_SIZE, W - c)
                    if (arr[:, :h, :w] > 0).mean() < 0.2:
                        continue
                    x = torch.from_numpy(arr.astype("float32") / 10000.0)[None].to(device)
                    with torch.no_grad(), torch.autocast(
                        device_type=device, enabled=device == "cuda"
                    ):
                        out = task(x)
                        logits = out.output if hasattr(out, "output") else out
                        prob = torch.softmax(logits, dim=1)[0, 1].float().cpu().numpy()
                        logodds = (logits[0, 1] - logits[0, 0]).float().cpu().numpy()
                    weight = hann[:h, :w]
                    valid = (arr[:, :h, :w] > 0).any(axis=0)
                    sl = np.s_[r : r + h, c : c + w]
                    acc[sl] += prob[:h, :w] * weight
                    logacc[sl] += logodds[:h, :w] * weight
                    wacc[sl] += weight
                    valid_any[sl] |= valid
                    edge = valid & (weight >= EDGE_MIN_WEIGHT)
                    valid_edge[sl] |= edge
                    maxp[sl] = np.maximum(maxp[sl], prob[:h, :w] * weight * edge)
                    noisy_remain[sl] *= 1.0 - prob[:h, :w] * weight * edge

            mean = np.where(wacc > 0, acc / np.maximum(wacc, 1e-6), 0.0)
            mean[~valid_any] = 0.0
            logmean = np.where(wacc > 0, logacc / np.maximum(wacc, 1e-6), NODATA_LOG_ODDS)
            logmean[~valid_any] = NODATA_LOG_ODDS
            maxp[~valid_edge] = 0.0
            noisy = 1.0 - noisy_remain
            noisy[~valid_edge] = 0.0
            arrays = {
                "mean_uint8": (np.clip(mean, 0, 1) * 255).astype("uint8"),
                "mean_float": mean.astype("float32"),
                "logit_mean_float": logmean.astype("float32"),
                "max_float": np.clip(maxp, 0, 1).astype("float32"),
                "noisy_or_float": np.clip(noisy, 0, 1).astype("float32"),
            }
            for variant, path in outputs.items():
                _write_variant(path, arrays[variant], src, variant, args.checkpoint, stride)

    print(f"Wrote {len(tile_paths)} cells x {len(args.variants)} variants -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

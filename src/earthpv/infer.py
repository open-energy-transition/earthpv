"""Tiled inference over an AOI using the local Sentinel-2 composites.

For each composite cell, slides a 224 px window across its native UTM grid and
overlap-adds the predictions with a 2D Hann taper into a single seamless probability
raster (uint8, 0-255) per cell. The Hann blending and a patch-size-coprime stride
suppress the window-seam / patch-grid artefacts that a naive per-window write produces.
Building ROI screening happens at the `compose`/postprocess stages, not here.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window
from tqdm import tqdm

from earthpv.config import CHIP_SIZE, MODEL_BANDS, Settings
from earthpv.labels import resolve_aoi
from earthpv.local_source import CompositeIndex

log = logging.getLogger(__name__)


def _allow_custom_losses() -> None:
    """Allowlist our custom loss classes for torch.load(weights_only=True) (PyTorch 2.6+):
    checkpoints pickle their criterion into hparams, and it must be a known-safe global."""
    import torch

    from earthpv.losses import SizeWeightedTversky, TargetWeightedMSE

    globals_ = [TargetWeightedMSE, SizeWeightedTversky]
    try:
        import segmentation_models_pytorch as smp

        globals_.append(smp.losses.TverskyLoss)
    except Exception:  # noqa: BLE001 - best-effort; dice/ce checkpoints don't need it
        pass
    torch.serialization.add_safe_globals(globals_)


def _sniff_task_type(checkpoint: Path) -> str:
    """Segmentation configs carry model_args.num_classes; regression configs don't
    (RegressionHead defaults to 1 output). Used by both infer and evaluate."""
    import torch

    _allow_custom_losses()
    ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
    model_args = ckpt.get("hyper_parameters", {}).get("model_args", {})
    return "regression" if "num_classes" not in model_args else "segmentation"


def _model_args(checkpoint: Path) -> dict:
    import torch

    _allow_custom_losses()
    ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
    return ckpt.get("hyper_parameters", {}).get("model_args", {})


def token_patch_px(model_args: dict) -> int:
    """Side of one ViT token in pixels at 10 m. TerraMind's is fixed at 16; THOR's is the
    configured `backbone_patch_sizes` (for its 10 m band group)."""
    ps = model_args.get("backbone_patch_sizes")
    if isinstance(ps, int):
        return ps
    if isinstance(ps, list) and len(ps) == 1:
        return int(ps[0])
    return 16


def window_stride(patch_px: int) -> int:
    """The sliding-window stride, which must NOT be a multiple of the token size: offsetting
    the patch grid between neighbouring windows is what decorrelates patch-edge artefacts
    instead of stacking them on a lattice (CLAUDE.md, tiling invariants). 104 for TerraMind's
    16 px tokens, unchanged; 104 is a multiple of 8 and 4, so finer tokens get 102."""
    return 104 if 104 % patch_px else 102


def load_model(checkpoint: Path, task_type: str = "auto"):
    import torch

    _allow_custom_losses()
    from earthpv import attention, fullres, terramind_backbone, thor_backbone

    model_args = _model_args(checkpoint)
    thor = thor_backbone.uses_thor(model_args)
    # TerraMind keeps PyTorch's kernel here, so published rasters reproduce byte for byte.
    attention.configure(prefer_math=thor)
    if thor:
        thor_backbone.register()
    if terramind_backbone.uses_standardized_terramind(model_args):
        terramind_backbone.register()
    if fullres.uses_fullres(model_args):
        fullres.register()
    if task_type == "auto":
        task_type = _sniff_task_type(checkpoint)
    if task_type == "regression":
        from terratorch.tasks import PixelwiseRegressionTask

        task = PixelwiseRegressionTask.load_from_checkpoint(checkpoint, map_location="cpu")
    else:
        from terratorch.tasks import SemanticSegmentationTask

        task = SemanticSegmentationTask.load_from_checkpoint(checkpoint, map_location="cpu")
    task.eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    return task.to(device), device, task_type


def predict_window(arr: np.ndarray, task, device: str, task_type: str) -> np.ndarray:
    """Run the model on one (bands, H, W) window; returns the PV-probability map."""
    import torch

    x = torch.from_numpy(arr.astype("float32") / 10000.0)[None].to(device)
    with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
        out = task(x)
        logits = out.output if hasattr(out, "output") else out
        if task_type == "regression":
            # Sigmoid already applied by the head (head_final_act); output
            # is (B, H, W) after PixelWiseModel squeezes the single channel.
            pred = logits[0] if logits.ndim == 3 else logits[0, 0]
            return pred.clamp(0, 1).float().cpu().numpy()
        return torch.softmax(logits, dim=1)[0, 1].float().cpu().numpy()


def run_inference(
    aoi: str, checkpoint: Path, out_dir: Path, only_built: bool = True, limit: int = 0,
    task_type: str = "auto", tiles: list[str] | None = None, index: int = 0,
    resume: bool = True,
) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    # Prefer composites built by the `compose` stage for this AOI (e.g. Punjab, which
    # has no local composites); fall back to the rooftopsenti source_region.
    composed = Path("data/composites") / aoi
    if composed.exists() and any(composed.glob("composites/*/composite_0.tif")):
        comp_idx = CompositeIndex(composed)
    else:
        source_region = cfg.get("source_region")
        if not source_region:
            raise NotImplementedError(f"AOI '{aoi}' has no source_region for local inference.")
        comp_idx = CompositeIndex(Path(settings.raw["local_root"]) / source_region)
    # `only_built` is retained for CLI compatibility; composited cells are already
    # building-populated, and rooftop/ground attribution happens in postprocess.
    log.info("Inference on %s: %d composite cells", aoi, len(comp_idx.index))

    # Two-season stack: model input is [composite_0 bands, composite_1 bands]; every
    # cell must have the contrast layer (built by `compose --index 1`).
    stacked = bool(cfg.get("stack_window"))
    if stacked:
        missing = [p for p in comp_idx.index.path
                   if not (Path(p).parent / "composite_1.tif").exists()]
        if missing:
            raise FileNotFoundError(
                f"{len(missing)} cells missing composite_1.tif (e.g. {missing[:3]}); "
                "run compose --index 1 --window <contrast season> first"
            )
    out_dir = Path(out_dir) / aoi / "prob"
    out_dir.mkdir(parents=True, exist_ok=True)
    task, device, task_type = load_model(checkpoint, task_type=task_type)
    log.info("Loaded %s checkpoint %s", task_type, checkpoint)
    n_bands = len(MODEL_BANDS)
    # Stride deliberately NOT a multiple of the ViT patch size: this offsets the patch grid
    # between neighbouring windows so patch-edge artefacts decorrelate and average out
    # instead of recurring on a regular lattice. 104 for 16 px tokens (see window_stride).
    stride = window_stride(token_patch_px(_model_args(checkpoint)))
    log.info("Window stride %d px", stride)
    # 2D Hann taper: each window's contribution fades to ~0 at its own edges, so window
    # seams blend smoothly (overlap-add) and border artefacts get near-zero weight.
    hann = np.outer(np.hanning(CHIP_SIZE), np.hanning(CHIP_SIZE)).astype("float32") + 1e-3

    tile_paths = list(comp_idx.index.path)
    if tiles:
        wanted = set(tiles)
        tile_paths = [p for p in tile_paths if Path(p).parent.name in wanted]
    # Resume before `limit`, so `--limit N` on a resumed run means N *remaining* cells.
    # A country-scale pass is hours of GPU time and gets interrupted; without this,
    # re-running silently recomputes everything already on disk. Rasters are written
    # atomically below, so an existing file is always a complete one.
    if resume:
        done = {p.stem for p in out_dir.glob("*.tif")}
        n_before = len(tile_paths)
        tile_paths = [p for p in tile_paths if Path(p).parent.name not in done]
        if n_before != len(tile_paths):
            log.info(
                "Resume: %d/%d cells already written in %s, %d to go (pass --no-resume to "
                "recompute all)", n_before - len(tile_paths), n_before, out_dir, len(tile_paths),
            )
    if limit:
        tile_paths = tile_paths[:limit]
    if not tile_paths:
        log.info("Nothing to do: every requested cell already has a raster in %s", out_dir)
        return out_dir
    windows_run = 0
    for tile_path in tqdm(tile_paths, desc="cells"):
        tile = Path(tile_path).parent.name
        # `index` picks an alternate layer (e.g. a pre-boom epoch composited by
        # `compose --index 1 --window ...`) as the primary inference input; layer 0
        # (the default) is `tile_path` itself. Cells missing the requested layer are
        # skipped rather than raising, since a contrast epoch may cover fewer cells.
        primary_path = Path(tile_path).parent / f"composite_{index}.tif" if index else Path(tile_path)
        if not primary_path.exists():
            log.warning("cell %s: no composite_%d.tif, skipping", tile, index)
            continue
        src1 = rasterio.open(Path(tile_path).parent / "composite_1.tif") if stacked else None
        with rasterio.open(primary_path) as src:
            H, W = src.height, src.width
            transform, crs = src.transform, src.crs
            acc = np.zeros((H, W), dtype="float32")
            wacc = np.zeros((H, W), dtype="float32")
            valid_any = np.zeros((H, W), dtype=bool)
            # Window origins, clamped to the tile and always including the far edge so
            # coverage reaches the borders without reading out of bounds.
            rows = sorted(set(list(range(0, max(H - CHIP_SIZE, 0) + 1, stride)) + [max(H - CHIP_SIZE, 0)]))
            cols = sorted(set(list(range(0, max(W - CHIP_SIZE, 0) + 1, stride)) + [max(W - CHIP_SIZE, 0)]))
            for r in rows:
                for c in cols:
                    win = Window(c, r, CHIP_SIZE, CHIP_SIZE)
                    arr = src.read(window=win, boundless=True, fill_value=0)[:n_bands]
                    h, w = min(CHIP_SIZE, H - r), min(CHIP_SIZE, W - c)
                    if (arr[:, :h, :w] > 0).mean() < 0.2:  # skip mostly-nodata windows
                        continue
                    if src1 is not None:
                        arr = np.concatenate(
                            [arr, src1.read(window=win, boundless=True, fill_value=0)[:n_bands]],
                            axis=0,
                        )
                    prob = predict_window(arr, task, device, task_type)
                    acc[r : r + h, c : c + w] += prob[:h, :w] * hann[:h, :w]
                    wacc[r : r + h, c : c + w] += hann[:h, :w]
                    valid_any[r : r + h, c : c + w] |= (arr[:, :h, :w] > 0).any(axis=0)
                    windows_run += 1
        # Weighted average; zero where no window contributed or the composite had no data.
        prob_full = np.where(wacc > 0, acc / np.maximum(wacc, 1e-6), 0.0)
        prob_full[~valid_any] = 0.0
        # Write to .tmp then rename: an interrupted run must not leave a truncated raster
        # that `resume` would then treat as finished.
        out_tif = out_dir / f"{tile}.tif"
        tmp_tif = out_tif.with_suffix(".tif.tmp")
        with rasterio.open(
            tmp_tif, "w", driver="GTiff", width=W, height=H, count=1, dtype="uint8",
            crs=crs, transform=transform, compress="deflate", predictor=2,
        ) as dst:
            dst.write((np.clip(prob_full, 0, 1) * 255).astype("uint8"), 1)
        tmp_tif.rename(out_tif)
        if src1 is not None:
            src1.close()
    log.info("Inference wrote %d seamless cell rasters (%d windows) -> %s",
             len(tile_paths), windows_run, out_dir)
    return out_dir

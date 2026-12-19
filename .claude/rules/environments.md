---
paths:
  - "pixi.toml"
  - "pixi.lock"
  - "scripts/gpu_check.py"
  - "docs/contribute/new-atlas.md"
---

# pixi environments

Detail on the pixi environments, including the CPU and ROCm stacks, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

Managed with **pixi**:
- `default` -- the data pipeline (DuckDB, geopandas, rasterio, odc-stac). No PyTorch.
- `ml` -- adds `torch`/`torchvision` (**cu126 wheels**) and `terratorch`; shares `default`'s
  solve-group.
- `docs` -- mkdocs-material only (`no-default-feature`), so a docs edit never waits on a solve.
- `ml-cpu` / `ml-rocm` -- the `ml` stack on PyTorch's CPU-only or ROCm 6.3 wheels, for people
  without an NVIDIA card (`docs/contribute/new-atlas.md`, "No NVIDIA card?"). Each has its own
  solve-group (`+cpu`/`+rocm6.3` wheels cannot share one with `+cu126`), so their data libraries
  resolve newer than `default`'s; the model stack (terratorch, lightning, timm,
  segmentation-models-pytorch, huggingface-hub, kornia) is pinned to `ml`'s locked versions:
  **move those pins whenever `ml` re-locks**. `pytorch-triton-rocm` must name the ROCm index
  itself or the solve fails. No code switch: `infer`/`train`/`evaluate` take the GPU whenever
  `torch.cuda.is_available()`, which a ROCm build reports for an AMD card. `ml-rocm` has never
  run on an AMD card. CPU inference matches the 1060's to rounding (no pixel crosses 0.3) at ~3x
  the time; CPU training is impractical (Lightning turns `16-mixed` into `bf16-mixed`, ~40 s per
  ResNet-50 batch).

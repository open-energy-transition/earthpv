"""Say which device EarthPV's `infer`, `train` and `evaluate` will run on.

    pixi run -e ml gpu-check        # NVIDIA (CUDA 12.6 wheels)
    pixi run -e ml-rocm gpu-check   # AMD (ROCm 6.3 wheels)
    pixi run -e ml-cpu gpu-check    # no graphics card

They use the GPU whenever `torch.cuda.is_available()`, which is how PyTorch presents an
NVIDIA card in a CUDA build and an AMD card in a ROCm build, and the CPU otherwise. A
machine with no usable card is a valid setup, not an error: detection runs on the CPU
(docs/contribute/new-atlas.md, "No NVIDIA card"), so this always exits 0.
"""
from __future__ import annotations

import torch

hip = getattr(torch.version, "hip", None)
build = f"ROCm {hip}" if hip else f"CUDA {torch.version.cuda}" if torch.version.cuda else "CPU-only"
print(f"PyTorch {torch.__version__}, {build} build")
if torch.cuda.is_available():
    for i in range(torch.cuda.device_count()):
        p = torch.cuda.get_device_properties(i)
        arch = getattr(p, "gcnArchName", "") if hip else f"sm_{p.major}{p.minor}"
        print(f"GPU {i}: {p.name} ({arch}), {p.total_memory / 2**30:.1f} GiB")
    print("infer, train and evaluate will run on GPU 0.")
else:
    print(f"No GPU visible: infer, train and evaluate will run on the CPU "
          f"({torch.get_num_threads()} threads).")
    if hip:
        print("An AMD card needs the amdgpu driver and your user in the 'render' and 'video' "
              "groups; a card ROCm does not list may need HSA_OVERRIDE_GFX_VERSION "
              "(10.3.0 for RX 6000, 11.0.0 for RX 7000).")
    elif torch.version.cuda:
        print("An NVIDIA card needs its driver (check nvidia-smi). Without a card, the "
              "ml-cpu environment is a much smaller download.")

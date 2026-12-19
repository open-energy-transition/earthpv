"""Generate a v28-initialized fine-tuning config for a localized segmentation run."""

from __future__ import annotations

import argparse
import copy
import math
import sys
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def make_config(
    source_config: Path,
    index_path: Path,
    run_dir: Path,
    v28_checkpoint: Path,
    out: Path,
    v28_config: Path | None = None,
    epochs: int = 6,
    lr: float = 3.0e-5,
    ema_decay: float = 0.999,
) -> Path:
    source = yaml.safe_load(Path(source_config).read_text())
    v28_path = Path(v28_config) if v28_config else REPO / "configs/terramind_pv_v28_resnet50_south_africa.yaml"
    base = yaml.safe_load(v28_path.read_text())
    cfg = copy.deepcopy(base)
    cfg["data"] = {**base.get("data", {}), **source.get("data", {})}
    cfg["data"]["index_path"] = str(index_path)
    cfg["task"] = copy.deepcopy(base["task"])
    cfg["task"]["model_args"]["backbone_pretrained"] = False
    source_task = source.get("task", {})
    for key in ("loss", "tversky_args", "class_weights", "ignore_index"):
        if key in source_task:
            cfg["task"][key] = copy.deepcopy(source_task[key])
    cfg["task"]["lr"] = lr
    cfg["trainer"] = {**base.get("trainer", {}), **source.get("trainer", {})}
    cfg["trainer"]["max_epochs"] = epochs
    cfg["checkpoint_dir"] = str(run_dir)
    cfg["init_from"] = str(v28_checkpoint)
    cfg["resume"] = True
    cfg["early_stopping"] = False
    cfg["ema"] = {"decay": ema_decay}
    cfg["snapshots"] = {"keep_last": 12}
    cfg["seed"] = source.get("seed", base.get("seed", 1))
    index = pd.read_parquet(index_path)
    n_train = int((index.split == "train").sum())
    if not n_train:
        raise ValueError(f"{index_path}: no training rows")
    batch = int(cfg["data"].get("batch_size", 8))
    accumulation = int(cfg["trainer"].get("accumulate_grad_batches", 1))
    samples = int(cfg["data"].get("samples_per_epoch") or n_train)
    steps_per_epoch = max(1, math.ceil(samples / batch / accumulation))
    total_steps = steps_per_epoch * epochs
    warmup = min(300, max(1, total_steps // 10))
    cfg["task"]["scheduler"] = "SequentialLR"
    cfg["task"]["scheduler_hparams"] = {
        "interval": "step",
        "schedulers": {
            "LinearLR": {"start_factor": 0.1, "end_factor": 1.0, "total_iters": warmup},
            "CosineAnnealingLR": {
                "T_max": max(1, total_steps - warmup), "eta_min": 1.0e-6
            },
        },
        "milestones": [warmup],
    }
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--index", type=Path, required=True)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--v28", type=Path, required=True)
    ap.add_argument("--v28-config", type=Path)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--lr", type=float, default=3.0e-5)
    ap.add_argument("--ema-decay", type=float, default=0.999)
    a = ap.parse_args()
    out = make_config(
        a.config, a.index, a.run_dir, a.v28, a.out, a.v28_config,
        epochs=a.epochs, lr=a.lr, ema_decay=a.ema_decay,
    )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

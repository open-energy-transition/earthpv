"""Train a PV segmentation model via TerraTorch's SemanticSegmentationTask.

The backbone comes from the config: a ResNet-50 for every new atlas since 2026-11-19 (owner),
TerraMind and THOR in older runs.
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml

log = logging.getLogger(__name__)


def checkpoint_prefix(cfg: dict) -> str:
    """Filename prefix of the top-k checkpoints: `<prefix>-epoch=NN-step=M.ckpt`.

    A config's `checkpoint_prefix` wins (the THOR runs set theirs). Otherwise a ResNet backbone
    names its own family (`resnet50-pv`, owner 2026-11-26: every ResNet run from v28 to v61r was
    saved as `terramind-pv-*`, which read as TerraMind) and anything else keeps `terramind-pv`,
    so re-running an old TerraMind config reproduces its file names. Every picker globs
    `*-epoch=*.ckpt` or `snapshots/epoch=*.ckpt`, so the prefix never decides what is found.
    """
    import re

    if cfg.get("checkpoint_prefix"):
        return str(cfg["checkpoint_prefix"])
    backbone = str(cfg.get("task", {}).get("model_args", {}).get("backbone", ""))
    m = re.search(r"resnet\d+", backbone)
    return f"{m.group(0)}-pv" if m else "terramind-pv"


def run_training(config: Path, smoke: bool = False) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import torch
    from lightning import Trainer
    from lightning.pytorch.callbacks import EarlyStopping, ModelCheckpoint
    from terratorch.tasks import SemanticSegmentationTask

    from earthpv.datamodule import PVDataModule

    cfg = yaml.safe_load(Path(config).read_text())
    torch.set_float32_matmul_precision("medium")
    from earthpv import attention

    attention.configure(prefer_math=True)  # the GTX 1060 trains TerraMind ~2.8x faster on it

    dm = PVDataModule(**cfg["data"])
    task_args = dict(cfg["task"])
    from earthpv import terramind_backbone, thor_backbone

    if thor_backbone.uses_thor(task_args.get("model_args", {})):
        thor_backbone.register()
    if terramind_backbone.uses_standardized_terramind(task_args.get("model_args", {})):
        terramind_backbone.register()
    task_type = cfg.get("task_type", "segmentation")
    if task_type == "regression":
        from terratorch.tasks import PixelwiseRegressionTask

        if task_args.get("loss") == "weighted_mse":
            # Counters the zero-inflation of a fraction target; see earthpv.losses. Like
            # the tversky branch below, PixelwiseRegressionTask accepts a loss nn.Module.
            from earthpv.losses import TargetWeightedMSE

            wa = task_args.pop("weighted_mse_args", None) or {}
            task_args["loss"] = TargetWeightedMSE(
                k=wa.get("k", 10.0), ignore_index=task_args.get("ignore_index", -1)
            )
        task = PixelwiseRegressionTask(**task_args)
    else:
        if task_args.get("loss") == "tversky":
            # TerraTorch has no built-in Tversky loss, but SemanticSegmentationTask accepts a
            # loss nn.Module. Tversky with beta>alpha penalises false negatives (missed PV)
            # harder than false positives -> recall-first. With a module loss the task's
            # class_weights is inactive (alpha/beta do the class weighting), so drop it.
            import segmentation_models_pytorch as smp

            ta = task_args.pop("tversky_args", None) or {}
            task_args.pop("class_weights", None)
            task_args["loss"] = smp.losses.TverskyLoss(
                mode="multiclass",
                ignore_index=task_args.get("ignore_index", -1),
                alpha=ta.get("alpha", 0.3),
                beta=ta.get("beta", 0.7),
                gamma=ta.get("gamma", 1.0),
            )
        task = SemanticSegmentationTask(**task_args)

    ckpt_dir = Path(cfg.get("checkpoint_dir", "data/models"))
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    # Recall-first: monitor balanced (macro) recall = val/Accuracy (MulticlassAccuracy
    # macro is mean per-class recall) instead of mIoU. Overridable via config.
    monitor = cfg.get("monitor", "val/mIoU")
    mode = cfg.get("monitor_mode", "max")
    callbacks = [
        # Metric keys contain '/', which Lightning can't substitute into a filename
        # template, so keep the filename on epoch/step only.
        ModelCheckpoint(
            dirpath=ckpt_dir, filename=checkpoint_prefix(cfg) + "-{epoch:02d}-{step}",
            monitor=monitor, save_top_k=2, mode=mode, save_last=True,
        ),
        EarlyStopping(monitor=monitor, patience=cfg.get("patience", 8), mode=mode),
    ]
    trainer_kwargs = dict(cfg.get("trainer", {}))
    if smoke:
        trainer_kwargs.update(max_steps=50, val_check_interval=25, limit_val_batches=4,
                              max_epochs=None)
    trainer = Trainer(
        accelerator="gpu" if torch.cuda.is_available() else "cpu",
        precision="16-mixed",
        callbacks=callbacks,
        log_every_n_steps=5,
        default_root_dir="logs",
        **trainer_kwargs,
    )
    # Opt-in resume (config `resume: true`): continue from the run's own last.ckpt, which
    # restores optimizer, epoch, ModelCheckpoint and EarlyStopping state, so a run killed by
    # systemd-oomd loses at most one epoch. Off by default, so a production config never picks
    # up a stale run's state from a reused directory.
    ckpt_path = None
    if cfg.get("resume") and not smoke and (ckpt_dir / "last.ckpt").exists():
        ckpt_path = str(ckpt_dir / "last.ckpt")
        log.info("Resuming from %s", ckpt_path)
        from earthpv.infer import _allow_custom_losses

        _allow_custom_losses()  # the pickled loss module must be allowlisted to load
    trainer.fit(task, datamodule=dm, ckpt_path=ckpt_path)
    best = callbacks[0].best_model_path or str(ckpt_dir / "last.ckpt")
    log.info("Best checkpoint: %s", best)
    return Path(best)

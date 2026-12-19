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
    if cfg.get("seed") is not None:  # unset (every run up to v21): an unseeded run
        from lightning import seed_everything

        seed_everything(int(cfg["seed"]), workers=True)
    torch.set_float32_matmul_precision("medium")
    from earthpv import attention

    attention.configure(prefer_math=True)  # the GTX 1060 trains TerraMind ~2.8x faster on it

    dm = PVDataModule(**cfg["data"])
    task_args = dict(cfg["task"])
    from earthpv import fullres, terramind_backbone, thor_backbone

    if thor_backbone.uses_thor(task_args.get("model_args", {})):
        thor_backbone.register()
    if terramind_backbone.uses_standardized_terramind(task_args.get("model_args", {})):
        terramind_backbone.register()
    if fullres.uses_fullres(task_args.get("model_args", {})):
        fullres.register()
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
        elif task_args.get("loss") == "size_weighted_tversky":
            # The same Tversky with each PV array's pixels weighted by its size^-power, so
            # small (mostly rooftop) arrays are not drowned out by parks; see earthpv.losses.
            from earthpv.losses import SizeWeightedTversky

            ta = task_args.pop("tversky_args", None) or {}
            task_args.pop("class_weights", None)
            task_args["loss"] = SizeWeightedTversky(
                alpha=ta.get("alpha", 0.3), beta=ta.get("beta", 0.7),
                gamma=ta.get("gamma", 1.0), power=ta.get("size_power", 0.5),
                ignore_index=task_args.get("ignore_index", -1),
            )
        task = SemanticSegmentationTask(**task_args)

    if cfg.get("init_from"):
        # Fine-tune another run's model (config `init_from: <ckpt>`): its state_dict, which for
        # an EMA run is the averaged model it validated, with a fresh optimizer, schedule and
        # step count. The architecture must match exactly. A `resume` of this run's own
        # last.ckpt still wins (trainer.fit restores it over these weights).
        import torch

        from earthpv.infer import _allow_custom_losses

        _allow_custom_losses()
        sd = torch.load(cfg["init_from"], map_location="cpu", weights_only=False)["state_dict"]
        missing, unexpected = task.load_state_dict(sd, strict=False)
        bad = [k for k in missing if k.startswith("model.")] + list(unexpected)
        if bad:
            raise ValueError(f"init_from {cfg['init_from']} does not match the model: {bad[:5]}")
        log.info("Initialised from %s (%d tensors)", cfg["init_from"], len(sd))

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
    ]
    # `early_stopping: false` trains to a fixed budget (max_epochs/max_steps), for a schedule
    # that decays to its end; every run up to v21 stopped after `patience` epochs instead.
    if cfg.get("early_stopping", True):
        callbacks.append(EarlyStopping(monitor=monitor, patience=cfg.get("patience", 8), mode=mode))
    if cfg.get("ema"):
        # Exponential moving average of the weights. Validation runs on the average and every
        # checkpoint's state_dict holds it (the raw weights ride along as
        # `current_model_state`), so infer/evaluate load the averaged model unchanged, and a
        # resumed run restores both.
        from lightning.pytorch.callbacks import EMAWeightAveraging

        callbacks.append(EMAWeightAveraging(decay=float(cfg["ema"].get("decay", 0.999))))
    if cfg.get("snapshots") and not smoke:
        # Opt-in: a slim checkpoint of every epoch's validated model, the last `keep_last` kept,
        # for scripts/pick_checkpoint_by_recall.py. val/mIoU is a poor selector of installation
        # recall (v14's epoch 49 beat the monitor's pick, epoch 41, at matched precision).
        snap = cfg["snapshots"]
        callbacks.append(_epoch_snapshots(ckpt_dir / "snapshots", int(snap.get("keep_last", 12)),
                                          int(snap.get("every", 1))))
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
    if not cfg.get("early_stopping", True) and not smoke and not trainer.interrupted:
        # A fixed-budget run's model is its final state, so write it here. Lightning 2.6's
        # ModelCheckpoint refreshes last.ckpt only at a step where it also saved a top-k
        # checkpoint, and skips its train-end save once a last.ckpt exists: v22 seed 1's final
        # epoch missed the top 2 and its last.ckpt was left at epoch 40 (2026-10-31).
        trainer.save_checkpoint(ckpt_dir / "last.ckpt")
    best = callbacks[0].best_model_path or str(ckpt_dir / "last.ckpt")
    log.info("Best checkpoint: %s", best)
    return Path(best)


# What a snapshot keeps: the weights and what loading needs (as scripts/slim_checkpoint.py).
SNAPSHOT_KEEP = ["epoch", "global_step", "pytorch-lightning_version", "state_dict",
                 "hparams_name", "hyper_parameters"]


def _epoch_snapshots(dirpath: Path, keep_last: int, every: int):
    """A callback writing `dirpath/epoch=NN.ckpt` after each validation, slimmed to
    SNAPSHOT_KEEP (33 MB for TerraMind-Tiny), and deleting all but the newest `keep_last`.

    It saves a FULL checkpoint first and slims it after: Lightning calls the callbacks'
    on_save_checkpoint only when weights_only is False, and that is where EMAWeightAveraging
    puts the averaged weights into state_dict. A weights-only save would store the raw weights
    of an EMA run, i.e. not the model that was validated."""
    import torch
    from lightning.pytorch.callbacks import Callback

    class EpochSnapshots(Callback):
        def on_validation_end(self, trainer, pl_module):
            epoch = trainer.current_epoch
            if trainer.sanity_checking or epoch % every:
                return
            dirpath.mkdir(parents=True, exist_ok=True)
            path = dirpath / f"epoch={epoch:02d}.ckpt"
            tmp = dirpath / f".epoch={epoch:02d}.full.tmp"
            trainer.save_checkpoint(tmp, weights_only=False)
            ck = torch.load(tmp, map_location="cpu", weights_only=False)
            slim = {k: ck[k] for k in SNAPSHOT_KEEP if k in ck}
            # the state_dict overwrites every pretrained weight, so loading needs no download
            if "model_args" in slim.get("hyper_parameters", {}):
                slim["hyper_parameters"]["model_args"]["backbone_pretrained"] = False
            torch.save(slim, dirpath / f".epoch={epoch:02d}.tmp")
            (dirpath / f".epoch={epoch:02d}.tmp").rename(path)
            tmp.unlink()
            snaps = sorted(dirpath.glob("epoch=*.ckpt"), key=lambda p: int(p.stem.split("=")[1]))
            for old in snaps[:-keep_last]:
                old.unlink()

    return EpochSnapshots()

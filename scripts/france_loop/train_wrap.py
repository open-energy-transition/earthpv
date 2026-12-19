"""`earthpv.train.run_training` with one addition: `init_from: <ckpt>` in the config starts the
model from that checkpoint's weights (v28's state_dict holds its EMA weights) instead of the
backbone's pretraining. A resumed run (its own last.ckpt) ignores it: Lightning restores the
run's state. Kept out of train.py so the shared trainer other runs use is untouched."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
log = logging.getLogger("train_wrap")


def main(config: str) -> None:
    import lightning
    import torch

    from earthpv.infer import _allow_custom_losses
    from earthpv.train import run_training

    cfg = yaml.safe_load(Path(config).read_text())
    init = cfg.get("init_from")
    orig_fit = lightning.Trainer.fit

    def fit(self, model, *args, ckpt_path=None, **kw):
        if init and ckpt_path is None:
            _allow_custom_losses()
            sd = torch.load(init, map_location="cpu", weights_only=False)["state_dict"]
            sd = {k: v for k, v in sd.items() if k.startswith("model.")}
            missing, unexpected = model.load_state_dict(sd, strict=False)
            missing = [k for k in missing if k.startswith("model.")]
            if missing or unexpected:
                raise SystemExit(f"init_from {init}: missing {missing[:5]}, unexpected "
                                 f"{unexpected[:5]}")
            logging.getLogger().info("initialised %d tensors from %s", len(sd), init)
        return orig_fit(self, model, *args, ckpt_path=ckpt_path, **kw)

    lightning.Trainer.fit = fit
    best = run_training(Path(config))
    print(f"TRAIN_DONE {best}")


if __name__ == "__main__":
    main(sys.argv[1])

"""Average the weights of several checkpoints of ONE training run into a single model.

Epoch selection is noise as large as a backbone change (v14's epoch 49 finds 0.598 of rooftop
arrays of 400-5,000 m2 against epoch 41's 0.573 at matched precision; THOR ps8's later epoch was
worse than its earlier one), and a logit ensemble of two epochs beats either one but doubles
inference. Averaging the weights instead (stochastic weight averaging, after the fact) keeps
inference at one forward pass. It only makes sense for checkpoints on one trajectory: two seeds
or two recipes sit in different basins, and their average is a different, usually broken, model.

Float tensors are averaged (optionally weighted); integer buffers (BatchNorm's
`num_batches_tracked`) come from the last checkpoint. BatchNorm running statistics are averaged
like weights, which is an approximation: `--bn-recalibrate N` recomputes them from N training
chips of `--chips` (forward passes in train mode, no gradient), as SWA prescribes.

The output is a release-style checkpoint (`slim_checkpoint.KEEP`, `backbone_pretrained: false`,
33 MB for TerraMind-Tiny). With ONE input it is just a slimmed copy at a new path, which gives
`fair_score.py` (whose cache is keyed by path) a second cache, e.g. for a CPU pass.

    .pixi/envs/ml/bin/python scripts/average_checkpoints.py \\
        data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt \\
        data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt \\
        --out data/models/v14_weight_average/v14_avg_e41_e49.ckpt
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from slim_checkpoint import KEEP  # noqa: E402


def average_state_dicts(state_dicts: list[dict], weights: list[float]) -> dict:
    keys = list(state_dicts[0])
    for i, sd in enumerate(state_dicts[1:], 1):
        if list(sd) != keys:
            raise SystemExit(f"checkpoint {i} has different parameters: not one architecture")
    total = float(sum(weights))
    out = {}
    for k in keys:
        if state_dicts[0][k].is_floating_point():
            acc = sum(w * sd[k].double() for w, sd in zip(weights, state_dicts))
            out[k] = (acc / total).to(state_dicts[0][k].dtype)
        else:
            out[k] = state_dicts[-1][k].clone()
    return out


def recalibrate_bn(ckpt_path: Path, chips: str, n: int, seed: int = 0) -> dict:
    """Recompute every BatchNorm's running statistics from `n` training chips (cumulative
    average, momentum None), the way torch.optim.swa_utils.update_bn does."""
    import numpy as np
    import pandas as pd
    import rasterio
    import torch

    from earthpv.infer import load_model

    task, device, _ = load_model(ckpt_path, task_type="segmentation")
    bns = [m for m in task.modules() if isinstance(m, torch.nn.modules.batchnorm._BatchNorm)]
    if not bns:
        return task.state_dict()
    idx = pd.read_parquet(REPO / "data" / "chips" / chips / "index.parquet")
    train = idx[idx.split == "train"].sample(n=min(n, (idx.split == "train").sum()),
                                             random_state=seed)
    momenta = {m: m.momentum for m in bns}
    for m in bns:
        m.reset_running_stats()
        m.momentum = None
    task.train()
    batch = []
    with torch.no_grad():
        for i, row in enumerate(train.itertuples(index=False)):
            with rasterio.open(row.image) as src:
                batch.append(src.read().astype("float32") / 10000.0)
            if len(batch) == 8 or i == len(train) - 1:
                task(torch.from_numpy(np.stack(batch)).to(device))
                batch = []
    for m in bns:
        m.momentum = momenta[m]
    task.eval()
    return {k: v.cpu() for k, v in task.state_dict().items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ckpts", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--weights", type=float, nargs="*", help="one per checkpoint (default equal)")
    ap.add_argument("--bn-recalibrate", type=int, default=0, metavar="N",
                    help="recompute BatchNorm statistics from N training chips (0 = average them)")
    ap.add_argument("--chips", default="combined_south_africa",
                    help="chip set under data/chips/ whose train split --bn-recalibrate reads")
    args = ap.parse_args()

    import torch

    from earthpv import infer

    infer._allow_custom_losses()
    weights = args.weights or [1.0] * len(args.ckpts)
    if len(weights) != len(args.ckpts):
        raise SystemExit("--weights needs one value per checkpoint")
    cks = [torch.load(p, map_location="cpu", weights_only=False) for p in args.ckpts]
    hp = [c["hyper_parameters"].get("model_args") for c in cks]
    if any(h != hp[0] for h in hp[1:]):
        raise SystemExit("checkpoints differ in model_args: not one run")
    slim = {k: cks[-1][k] for k in KEEP if k in cks[-1]}
    slim["state_dict"] = average_state_dicts([c["state_dict"] for c in cks], weights)
    slim["hyper_parameters"]["model_args"]["backbone_pretrained"] = False
    slim["averaged_from"] = [str(p.resolve()) for p in args.ckpts]
    slim["averaging_weights"] = weights
    args.out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(slim, args.out)
    if args.bn_recalibrate:
        sd = recalibrate_bn(args.out, args.chips, args.bn_recalibrate)
        slim["state_dict"] = {k: sd[k] for k in slim["state_dict"]}
        slim["bn_recalibrated"] = {"chips": args.chips, "n": args.bn_recalibrate}
        torch.save(slim, args.out)
    print(f"{len(args.ckpts)} checkpoint(s) -> {args.out} ({args.out.stat().st_size / 1e6:.1f} MB)"
          + (f", BatchNorm recalibrated on {args.bn_recalibrate} chips" if args.bn_recalibrate
             else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

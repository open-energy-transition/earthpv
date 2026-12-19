# France improvement loop (2026-11-25 → 2026-11-28)

Owner, 2026-11-25: "create a training loop to improve the France model, improving your own
training data and the model configuration. Run it for the next 3 days."

**The bar is v28, not France's shipped v5.** France's atlas runs on `v5_combined_france`
(TerraMind-Tiny). On France's holdout, the released v28 ResNet-50, whose corpus already holds
France's 17,059 training chips, finds 0.790 of installations against v5's 0.479 at matched
precision (`results/fair_score/local_vs_v28/france`). So the localized ResNet the owner's rule
asks for is v28's corpus, and the loop searches for a v28 fine-tune that beats v28 itself.

Nothing here publishes, uploads, commits or changes a shipped checkpoint.

## Holdout: two halves, one sealed

France's holdout (Centre-Val de Loire, carved out before v5 trained; v28 never trained on it)
is split at the median longitude of its installations (lon 1.3221): **sel** (755 chips, 1,103
installations >= 400 m2) takes every decision; **test** (763 chips, 1,114 installations) is
read once, by `final.py`, after the candidate is fixed. The trainer's own validation reads sel
only (the fixed-budget recipe never picks an epoch by it).

## Score

`score.py`: as `fair_score.py`. v28 at 0.3 sets the pooled pixel precision on the half
(0.6642 on sel); a model is read at the lowest threshold reaching it; an installation counts
as found if any pixel of its outline reaches that threshold. "roof_ignore" leaves predicted
pixels on unlabelled VIDA roofs out of the false positives, guarded by the roof firing rate.

## Search

Every run fine-tunes v28's weights (EMA state of `v28_resnet50_south_africa/last.ckpt`) with a
fixed budget, warmup + cosine, EMA 0.999, v28's jitter, weighted sampling.

- Control: spec `SPEC0` in `loop.py` (lr 3e-5, 4 epochs x 16,000 samples, v28's corpus and
  labels), seeds 1 and 2. |s1 - s2| is the seed noise.
- Arms, in order, each on top of the current best (`loop.ARMS`): mined blobs as ignore on roofs
  / everywhere, hard-negative upweighting, France share 0.8, lr 1e-4, glint labels, double
  budget, size-weighted Tversky, beta 0.8, 8 epochs, lr 1e-5, no jitter.

### Decision rule (fixed before the first run)

An arm runs seeds 1 and 2 and is compared seed by seed with the current best's seeds 1 and 2.
It is **accepted** if mean delta in recall (all) >= max(0.005, seed noise), both seeds' deltas
> 0, and rooftop 400-5k and ground each lose no more than 0.01 on average. A data arm may
instead pass on roof-ignore recall by the same test, if its standard mean delta is >= -0.003
and its roof firing rate is at most 1.3x the best's (label fixes teach unmapped roof PV, which
standard precision charges as false). Borderline (mean >= half the threshold): a third seed for
arm and best, then mean >= 0.8 x threshold with 2 of 3 seeds positive.

## Data

- `prep.py mine`: v28 over every France training chip; 9,242 blobs (p >= 0.5, >= 4 px) that
  touch no label or ignore pixel, though v28 trained on these chips as background. Only 1-2 in
  46 sampled touch any OSM solar feature, old or new pull.
- Glint (`run_glint.sh`, unit `earthpv-france-loop-glint`): a sample of mined blobs >= 1,000 m2
  and priority-1 leads >= 1,000 m2 outside the holdout, window 2023-10-01..2024-09-30 (the
  chips are 2024 summer composites), 4 workers beside the UK compose. **Strict rule**: >= 3
  spikes agreeing on one pose within 3 deg AND spikes on >= half the clear scenes that pose
  predicts. Confirmed blobs become PV in their chip, confirmed leads become new chips.

## GPU courtesy

`common.gpu()` takes `data/.gpu.lock` without ever queueing ahead of a waiting `flock`, never
from the UK atlas's `compose_done` until its `infer` marker, and never beside a foreign process
over 1 GB.

## Files

`data/france_loop/` (-> /home): `state.json`, `loop.log`, `REPORT.md`, `runs/<run>/`
(config, train.log, model.ckpt for the best and control only), `probs/<run>/` (det arrays,
eval json), `variants/<key>/`, `mine/`, `holdout/`, `cells/` (whole-cell scan).

**2026-11-26 ~22:00, owner:** continue the loop without glint. The glint unit is stopped and the
`glint` arm is removed from `ARMS` in `loop.py`; no glint data enters any variant.

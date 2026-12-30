# Better detection from incomplete labels: a plan, 2026-12-30

!!! note "PROPOSED, NOT APPROVED (2026-12-30)"

    Nothing here has been run or changed except read-only checks on 2026-12-29 and 30.

## The case in brief

The aim is to find more of the PV that is not yet mapped, without drawing more false shapes.
The next significant step is likely in the training labels and in how models are judged, not in
another architecture. More calibration mapping for `roofclf` is a separate need and is not
covered here.

1. **The labels teach unmapped roofs as background.** Of the registered rooftop units of 72 kWp
   or more that fall inside the German national chips, 83% sit on background pixels
   (`scripts/label_audit.py`). In Vietnam's chips there are about 10 unmapped rooftop arrays per
   mapped one.
2. **Scores on mapped labels hide the result.** On the German holdout at threshold 0.3
   (`scripts/fair_score.py`), v28 finds 39% of 336 unmapped registered units of 72 kWp or more.
   The five TerraMind models in the same run, and a weight average of one of them, find 10 to
   13%. On the 59 mapped units all of them, v28 included, find 66 to 73%.
3. **The whole-cell count reads real unmapped PV as false alarms** (next section).
4. **Many leads fail review.** People rejected 37% of large leads and 43% of blobs.

### The Germany check

150 cells of Germany's whole-cell test of 2026-12-19, 12,263 km², threshold 0.3. "Unmapped"
means an object of 400 m² or more that touches no OSM solar polygon. v4 has no training chip in
these cells; v28 has some in 2 of them.

| | v4 (published) | v28 |
|---|---|---|
| Unmapped objects per 1,000 km² | 50 | 182 |
| Unmapped area, km² | 27.6 | 10.4 |
| Unmapped objects of 1 ha or more per 1,000 km² | 27 | 13 |
| Unmapped objects within 20 m of a registered 30 to 72 kWp rooftop unit | 10% | 13% |
| The same by chance (register points moved 500 m) | 2% | 1% |

For v28, unmapped objects on a mapped building hold a registered unit 13% of the time, against
5% for unflagged roofs of the same size. Those away from any mapped building hold one 14% of
the time, against 0.5% by chance. Only the 30 to 72 kWp extract of the register is on disk for
the whole country, so the real share is likely higher.

## Work, in order

| Step | What it settles | Cost | Needs |
|---|---|---|---|
| 1. Score the masked fine-tune of 2026-12-19 | Whether masking labels lifts unmapped recall | Inference on 141 chips | nothing |
| 2. Judge false alarms better | Whether the count gate is sound | No GPU; a person's review | decision 1 to change the gate |
| 3. Build fixed test cells | A yardstick for every later model | Inference per model; a person's review | decision 2 for precision |
| 4. Train with incomplete labels | The expected gain | About 3.5 GPU hours a pair | steps 1 and 3 |
| 5. Cheap model tests | Resolution and pooling | About 2 to 12 GPU hours each | better after step 3 |
| 6. Second-stage verifier | Precision of the lead files | Not yet sized | step 3, decision 2 |

### 1. Score the masked fine-tune that already exists

On 2026-12-19, v28 was fine-tuned for six epochs on a corpus with v23's label treatment:
unlabelled building footprints burned as ignore in the German, Vietnamese, Indian and Nigerian
chips, and discs at register positions in the German ones (config
`data/germany_ft28_register_test.yaml`, checkpoints
`~/earthpv_data/models/germany_ft28_register_test/`). It was compared with v4 on chips, and with
v4 and v28 on whole cells. No register-recall score for it was found, and it is not in the
[experiment register](../experiments.md). Germany's queued retrain (the page stays Bronze until
the model is retrained on its checked leads) needs this answer too.

```bash
CK=$HOME/earthpv_data/models/germany_ft28_register_test/resnet50-pv-epoch=03-step=7616.ckpt
V28=data/models/v28_resnet50_south_africa/last.ckpt
flock data/.gpu.lock .pixi/envs/ml/bin/python scripts/fair_score.py infer \
  --ckpt v28=$V28 --ckpt masked=$CK --aois germany
pixi run python scripts/fair_score.py score --name germany_masked_ft28 \
  --ckpt v28=$V28 --ckpt masked=$CK --aois germany
```

Read unmapped-register recall at v28's roof-ignore precision, and the roof firing rate beside it.

**Caveat.** The run also added eleven sources v28 never saw and reweighted the draws, so a gain
could not yet be credited to masking. v23 (TerraMind, same treatment) gained nothing, with the
same confound.

### 2. Judge false alarms better

**2a. Add area to the whole-cell record.** `scripts/sheet_scan.py` already stores `unmapped_km2`
beside the object count; add the count of unmapped objects of 1 ha or more. Replaying the 1.5
times limit on area instead of count (with no floor) over 22 stored comparisons changes 8
verdicts, in both directions:

| Changes to | Comparisons (unmapped area, km², candidate / alternative) |
|---|---|
| pass (failed on count) | Italy ft28 (10.1 / 7.9), Malaysia (5.5 / 4.8), North Macedonia (9.4 / 7.8) |
| fail (passed on count) | Japan (23.8 / 15.8), Myanmar (2.7 / 1.3), Oregon (10.2 / 0.3), Washington (13.5 / 1.5), Spain test (11.1 / 6.0) |

So area is not a looser gate. It catches large shapes that the count lets through. **Look at the
Oregon and Washington shapes on Sentinel-2 before changing anything**: they may be false sheets
or unmapped parks. The proposal is to gate on unmapped area, with a small floor as the count has,
and to keep the small-object count only if 2b supports it.

**2b. Sample the small unmapped objects.** Draw 200 of the objects under 1 ha that v28 draws and
v4 does not on the German cells, and write them as a JOSM layer. A person traces the real ones
into OpenStreetMap. The share traced is a lower bound on the real share (about ±7 points at
200).

Proposed pass mark, to be agreed before looking: **at one third or more, stop gating on the
small-object count.** At that share a model's real finds alone can break a 1.5 times limit
against a model with as many false objects and no real ones. Below it the result is open,
because "not traced" is not "not PV".

**Italy.** The fine-tune ft28 was rejected on the count (115 against 43 per 1,000 km²), with 77%
recall on the holdout against v34's 66%. Re-open it only if 2b and decision 1 change the gate.

### 3. Build fixed test cells

For Germany first, then Italy:

- Draw 40 cells that hold no training chip of any model under test. Start with 10.
- Pool the objects of all candidate models. A person traces the real ones into OSM.
- Save the cell list, the OSM pull used and the traced objects. Truth is the pull plus the
  traced objects.
- Keep these cells out of every later chip build (`chips.py` needs an exclusion list).

For scale: 40 German cells hold about 650 unmapped objects from v4 and v28 together at 0.3. This
gives recall relative to what any model drew. **Precision needs "not PV" calls, which waits on
decision 2.** Report unmapped recall (register and pooled) in every comparison, beside the
mapped-label scores.

### 4. Train as if the labels are incomplete

In this order, each against a control that differs in nothing else:

- **4a. Mask.** If step 1 shows a gain, train two runs on the 2026-12-19 corpus that differ only
  in the German masks, six epochs each (about 1 h 40 min each on the GTX 1060, the time of that
  run). If it shows none, go to 4b.
- **4b. Online correction.** After a warm-up, let the EMA copy already kept in training mark
  confident PV on unlabelled pixels as ignore. This needs code in `train.py`, and no new data.
  [AIO2](https://arxiv.org/html/2403.01641v1) does something close for missing building labels
  on 1 m and 3 m imagery; its tests do not include 10 m. Risk: the teacher's own false alarms
  stop being penalised, so watch precision.
- **4c. Learn from high-resolution labels** (decision 3). Google's
  [Sentinel-2 student of a 50 cm building model](https://arxiv.org/html/2310.11622v3) reached
  79.0 against 85.5 mIoU; part of that came from stacking many dates, which has not helped PV
  here. This could also tighten outlines, which are now about 2.4 times the array. Two open
  label sets:
    - [KIT](https://radar.kit.edu/radar/de/dataset/ggptxqgmqqczjp7v): 0.2 m masks for Hesse and
      parts of North Rhine-Westphalia, partly automatic, CC BY-SA 4.0. The imagery comes from
      the state portals.
    - [OpenPVMapper](https://arxiv.org/pdf/2607.25153): France, CC BY, about 75% precise. Its
      image detector stops at 36 kWp (about 200 m²), so it helps to mask small roofs, not to
      teach arrays.

**Adoption rule (proposed).** Unmapped-register recall rises by at least 5 points (about the
noise between epochs) at matched roof-ignore precision, mapped recall falls by no more than
that, and the whole-cell guard passes. New atlases still train a ResNet-50 on the country's own
labels.

### 5. Cheap model tests

Independent of the labels, one at a time:

- **A 10 m path on the ResNet** (`configs/italy_resnet_experiments/fullres_ft28.yaml`, written,
  never trained). On TerraMind the same idea (v27) lifted rooftop recall from 0.57 to 0.72 on
  the training-country holdouts and from 0.78 to 0.83 outside them, but not on unmapped register
  units.
- **A ResNet trained in full on every country's labels.** v28 was already trained on chips from
  South Africa, France, Germany, Pakistan and Gujarat; the wider pools were TerraMind (v18, v23)
  or a six-epoch fine-tune. About 12 GPU hours at 42 epochs of the same length.

### 6. Second-stage verifier

A small classifier over the model's candidates, to order or filter the lead files. It needs "not
PV" examples that may be used for training. Most of today's blob and large-lead verdicts were
read beside Esri imagery and may not be used.
[TransitionZero](https://blog.transitionzero.org/hubfs/Data%20Products/TZ-SAM/tz-sam-scientific-methodology-Q12024.pdf)
starts from the same ResNet-50 weights and still checks its polygons by hand or against existing
datasets. Size this after step 3.

## Decisions for the owner

1. **The whole-cell gate.** Add unmapped area as a gate, and drop or keep the small-object count
   after 2b?
2. **What a "not PV" call may rest on** for comparing models. Sentinel-2 cannot judge objects of
   a few pixels, and editor imagery may be used only for tracing into OSM. Would openly licensed
   state orthophotos be allowed? Without them, small objects give lower bounds only.
3. **Third-party labels made from high-resolution imagery** (KIT, OpenPVMapper) in a training
   set?
4. **Italy:** re-run the choice if the gate changes?

## Not to repeat

No gain shown so far (see the [register](../experiments.md)): two-season and boom-window
stacking, Sentinel-1, super-resolution, temporal statistics, L1C, context features, AlphaEarth,
OlmoEarth, THOR, larger or re-standardised TerraMind, training below the 400 m² floor, other
window fusions, a fraction head for capacity, test-time augmentation and the size-weighted loss.
Weight averaging and ensembles add only 1 to 2 points.

## Limits

- **Pixel size stays.** v28 finds 31 to 46% of isolated rooftop arrays of 400 to 700 m², and 56
  to 69% of those of 700 to 1,000 m² (at 0.3, South Africa and Pakistan).
- **Below 400 m²** stays with `roofclf` and registers. Its level needs a register or a random
  sample of mapped roofs ("roofrank", built for Germany but not yet merged or mapped); a better
  ranking barely narrows its uncertainty.
- **National totals will likely move little.** About 78% of published Best is in installations
  of 5,000 m² or more (the share below 400 m² is measured in only five atlases). Expect better
  leads and mid-size rooftop coverage.

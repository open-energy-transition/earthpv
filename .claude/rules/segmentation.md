---
paths:
  - "src/earthpv/train.py"
  - "src/earthpv/infer.py"
  - "src/earthpv/evaluate.py"
  - "src/earthpv/chips.py"
  - "src/earthpv/datamodule.py"
  - "src/earthpv/config.py"
  - "src/earthpv/terramind_backbone.py"
  - "src/earthpv/thor_backbone.py"
  - "src/earthpv/attention.py"
  - "configs/terramind_pv*.yaml"
  - "scripts/fetch_model.py"
  - "scripts/slim_checkpoint.py"
  - "scripts/compare_backbones.py"
  - "scripts/average_checkpoints.py"
  - "scripts/sheet_scan.py"
  - "scripts/zero_shot_suite.py"
  - "scripts/run_baseline_checks.sh"
  - "scripts/pick_best_checkpoint.py"
  - "scripts/pick_checkpoint_by_recall.py"
  - "scripts/wholecell_guard.py"
  - "scripts/compare_local_vs_v5.py"
  - "scripts/build_hybrid_prob.py"
  - "docs/pretrained-model.md"
---

# Segmentation models

Detail on bands, backbones, training, checkpoint selection and the released model, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Bands & the segmentation models

Local composites are **10-band** (B02–B12 minus the 60 m bands B01/B09). TerraMind's pretrained
S2L2A patch-embed is 12-band; `configs/terramind_pv.yaml` passes `backbone_bands: {S2L2A: [10
names]}` so TerraTorch **subsets the patch-embed** to those bands (`config.py` holds
`LOCAL_BANDS` / `MODEL_BANDS` and the mapping). Country checkpoints use `terramind_v1_tiny` (fits
a 6 GB GPU), a plain ViT, so the UNet decoder needs the neck stack `SelectIndices →
ReshapeTokensToImage → LearnedInterpolateToPyramidal`. Training (`train.py`) is a TerraTorch
`SemanticSegmentationTask` via Lightning; checkpoints monitor `val/mIoU`.

- **Compare checkpoints on installation recall at matched pixel precision, never on one
  val/mIoU or one fixed threshold.** val/mIoU is dominated by large ground plants and
  epoch-selection noise is as large as a backbone change; a fixed threshold rewards whichever
  checkpoint fires most. `scripts/compare_backbones.py` (paired McNemar per installation over
  every AOI's holdout) and `evaluate(extra_thresholds=...)` do this. Probabilities saturate, so
  matching often needs a threshold of 0.95-0.97.
- **Averaging an epoch pair's weights beats picking either epoch**
  (`scripts/average_checkpoints.py`, in-corpus and zero-shot; recomputing BatchNorm statistics does
  not help). But a threshold matched on holdout chips measures outline width, not false objects:
  over whole cells an average at its matched ~0.97 loses arrays to the baseline at 0.3, while at 0.3
  it finds more and adds a few smooth false sheets over plain farmland. **Chip-level holdouts cannot
  measure large false sheets**; `scripts/sheet_scan.py` (`curve`, `blobs`) compares whole cells.
- **Every country run checks whole cells after the ship rule (2026-12-10).**
  `scripts/wholecell_guard.py` (step `wholecell` in `run_country_compute.sh`, before `infer`;
  `WHOLECELL_GUARD=0` skips) infers both checkpoints over 150 seeded cells holding none of the
  country's train/buffer chips; if the shipped one draws more than 1.5x the other's unmapped
  objects per 1,000 km² plus 1, each at its own threshold, the other ships
  (`results/<aoi>_wholecell_guard.json`, which `quality._model` reads). Indonesia's v48r would
  have failed it (21.5 against v28's 8.0). The picker ships a chosen candidate at 0.3 where its
  chip false alarms pass the guard there (`--ship-matched-threshold` for the old rule); over
  whole cells a lower threshold of one model always finds more and draws more, so re-thresholding
  a published atlas is a trade for the owner (`results/threshold_check_20261210/`).
- **Judge a candidate baseline (released) model zero-shot.** `scripts/zero_shot_suite.py build`
  makes `data/chips/zs_<aoi>` from whole chip sets of 10 countries outside
  `combined_south_africa` (5 km exclusion around corpus chips), scored with fair_score as
  `zs_<aoi>@<aoi>` and pooled by `zero_shot_suite.py report`; valid only for models trained on
  that corpus. `scripts/run_baseline_checks.sh` runs it and the sheet scan.
- **TerraTorch's TerraMind backbone does not standardise its input**, so stock checkpoints see
  DN / 10000. `backbone: earthpv_terramind` with `backbone_variant: terramind_v1_*`
  (`terramind_backbone.py`) applies TerraMind's own statistics (existing checkpoints load
  unchanged), but it gave no gain after full fine-tuning (v21, register). TiM variants cannot
  take our 10 bands.
- **On the GTX 1060 `train` uses PyTorch's math SDPA kernel** (`earthpv.attention`, pre-Volta
  only): the default kernel is ~3x slower for TerraMind training. **Inference deliberately keeps
  the default kernel**: the kernels agree only to rounding, so switching would break
  byte-for-byte reproduction of published rasters. `EARTHPV_SDPA=default|math` overrides.
- **Training is protected against systemd-oomd.** `datamodule` drops each chip from the page
  cache after reading it (a ~20 GB corpus cannot be cached inside a unit's MemoryMax).
  `resume: true` is opt-in and continues from the run's own `last.ckpt`; pair it with
  `systemd-run -p Restart=on-abnormal`.
- `src/earthpv/thor_backbone.py` (reads the gitignored `third_party/` checkout) is tooling from
  a backbone comparison that was not adopted.
**The released segmentation model is v28 (owner, 2026-11-12)**, fetched with `pixi run
fetch-model`: `scripts/fetch_model.py` downloads `earthpv_segmentation_v28.ckpt` from release
`segmentation-model-v28-2026-11-12` into `data/models/release/` and checks its SHA-256;
`new_region.py plan` and the setup docs take the file name from its `RELEASE` (the default
entry of `RELEASES`). **v14, the TerraMind released 2026-10-23, stays released as the
alternative (owner, 2026-11-20)**: `pixi run fetch-model -- --model terramind` (Apache-2.0,
33 MB, threshold 0.3), for deserts, dark open ground and very large parks; before choosing
in a country of large parks, compare both runs' OSM ground screens by park size.
`scripts/build_hybrid_prob.py` combines two runs by outline size (one model everywhere, the
other inside its own outlines above a size; California's test in
`docs/results/california.md#a-size-hybrid-2026-11-20`). It is
`v28_resnet50_south_africa/last.ckpt` (ResNet-50 from SSL4EO-S12 on v14's corpus, EMA weights
after a fixed 42-epoch budget) put through `scripts/slim_checkpoint.py` (139 MB, identical
predictions), run at threshold 0.3 (`results/release_model_benchmark_v28.csv`,
`docs/pretrained-model.md`). **Every published atlas runs on its own country's checkpoint; the
release changes no published number.** To release a newer model: slim it, upload it with
`SHA256SUMS`, `MODEL_CARD.md`, `LICENSE`, `NOTICE`, its config and benchmark to a new tag,
update its entry in `RELEASES`, and redo the page's tables. **The weights are CC BY 4.0** (the SSL4EO-S12
licence; `NOTICE` carries the SSL4EO-S12, OpenStreetMap and Copernicus attributions); detections
stay ODbL like every data output. The config's recipe (`ema`, `jitter`, the warmup-cosine
`scheduler`) needs `train.py` options that are not on main yet.

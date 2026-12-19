#!/usr/bin/env bash
# Ireland initialisation test (set up 2026-12-10, owner): does a country model gain from v28's
# training RECIPE, from v28's WEIGHTS as the start, or neither?
#
# Indonesia's v61r (v28 fine-tuned) beat both v28 and the localized v48r on every whole-cell
# measure, but changed three things at once (start, recipe, hard negatives) and its control was
# stopped. Every country run since trains from the SSL4EO-S12 weights on the localized-ResNet
# recipe. Three arms on the SAME corpus, data/chips/combined_ireland (v28's base plus Ireland's
# chips, as run_country_compute.sh merged it), v28 zero-shot as reference:
#
#   v72r  the chain's own model (earthpv-ireland-compute): SSL4EO start, constant lr 1e-4,
#         patience 8, unseeded. Its checkpoint and threshold come from the chain's pick marker.
#   v79r  SSL4EO start, v28's recipe: warmup-cosine over 42 epochs, EMA 0.9999, jitter, seed 1
#         (configs/terramind_pv_v79r_resnet50_ireland_recipe28.yaml)
#   v80r  v28's weights, v61r's fine-tuning scale: 6 epochs to 3e-5, EMA 0.999, jitter, seed 1
#         (configs/terramind_pv_v80r_resnet50_ireland_ft28.yaml)
#
# v79r and v80r are picked as the chain picks (pick_checkpoint_by_recall.py --average-best-last).
#
# THE RULE, fixed before any result (applied by `scripts/ireland_init_test.py verdict`):
#   Samples (`ireland_init_test.py sample`, seed 20261210): HOLDOUT = all 92 val_tiles cells
#   (708 mapped OSM features >= 400 m2 on the 2026-12-10 labels: 690 ground, 18 rooftop);
#   RANDOM = 300 cells drawn from those no Irish chip touches, outside the holdout.
#   Each model is inferred over both. `sheet_scan.py curve` counts, per threshold, unmapped
#   objects (>= 4 px, touching no OSM solar) per 1,000 km2 over RANDOM, and recall of mapped
#   installations over HOLDOUT (any pixel >= threshold on the outline).
#   1. Matched false alarms: reference = v72r's RANDOM unmapped-object rate at its own picked
#      threshold. Each other model runs at the lowest curve threshold whose RANDOM rate is at or
#      below it (marked CANNOT MATCH if none).
#   2. At those thresholds, paired per installation over HOLDOUT (exact McNemar, p < 0.05):
#      A beats B if A finds more ground arrays >= 400 m2 with p < 0.05 and is not significantly
#      worse on rooftop 400-5,000 m2 (n = 18, so rooftop can veto, not decide); the mirror makes
#      B beat A; anything else is a tie.
#        recipe            = v79r vs v72r
#        starting weights  = v80r vs v79r
#        country-run change = v80r vs v72r
#   3. A winning arm is a candidate default for new countries only if it would also pass the
#      chain's ship rule against v28 on Ireland's val chips (compare_local_vs_v5.py at matched
#      pixel precision, winner "local").
#   Reported, not deciding: each model's RANDOM objects at its own picked threshold, RANDOM-cell
#   recall, each arm against v28. Seed spread is not in the McNemar test (v22's two seeds differ
#   by about half a point), so a significant difference under one point is read as a tie.
#   Nothing ships: Ireland's atlas keeps what the chain's ship rule chose; changing the default
#   for new countries, or re-running Ireland on a winner, is the owner's decision.
#
# Waits for the GPU lock like every GPU job, and for the chain's pick marker before scoring.
# Launch (not started at set-up):
#   systemd-run --user --unit=earthpv-ireland-init-test -p Restart=on-failure -p MemoryMax=14G \
#     --working-directory=/run/media/tobi/aidisc/earthpv bash scripts/run_ireland_init_test.sh
# Resumable: markers data/ireland_init_test_markers/, log data/ireland_init_test.log, results
# results/ireland_init_test/ (verdict.txt at the end). GPU time about 13 h (v79r about 10 h,
# v80r 1.5 h, four inferences over about 390 cells), plus waiting for the lock.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=ireland
LOG=data/ireland_init_test.log
MARK=data/ireland_init_test_markers
OUT=results/ireland_init_test
SCAN=data/sheet_scan/ireland
V28=data/models/v28_resnet50_south_africa/last.ckpt
CHAIN_PICK=data/ireland_pipeline_markers/pick
HOME_MODELS=/home/tobi/earthpv_data/models
CFG_v79r=configs/terramind_pv_v79r_resnet50_ireland_recipe28.yaml
CFG_v80r=configs/terramind_pv_v80r_resnet50_ireland_ft28.yaml
TAG_v79r=v79r_resnet50_ireland_recipe28
TAG_v80r=v80r_resnet50_ireland_ft28
mkdir -p "$MARK" "$OUT"

say() { echo "$(date '+%F %T') IE-INIT: $*" | tee -a "$LOG"; }
step() {
  local name=$1; shift
  [ -f "$MARK/$name" ] && { say "skip $name (done)"; return 0; }
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1; local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $name rc=$rc"; exit $rc; fi
  touch "$MARK/$name"; say "done $name"
}
gpu() { flock data/.gpu.lock "$@"; }

[ -s data/chips/combined_$AOI/index.parquet ] || { say "no corpus data/chips/combined_$AOI"; exit 1; }
[ -f "$V28" ] || { say "no v28 checkpoint at $V28"; exit 1; }

# Checkpoints off aidisc (the binding constraint), linked back as the configs expect.
for tag in $TAG_v79r $TAG_v80r; do
  [ -e data/models/$tag ] || { mkdir -p $HOME_MODELS/$tag && ln -s $HOME_MODELS/$tag data/models/$tag; }
done

# ---- train ---------------------------------------------------------------------------------
step schedule $PY scripts/ireland_init_test.py check-schedule $CFG_v79r $CFG_v80r
step train_v80r gpu $MLPY -m earthpv.cli train --config $CFG_v80r
step train_v79r gpu $MLPY -m earthpv.cli train --config $CFG_v79r

# ---- picks ---------------------------------------------------------------------------------
until [ -s "$CHAIN_PICK" ]; do say "waiting for the chain's v72r pick ($CHAIN_PICK)"; sleep 1800; done
[ -s "$MARK/pick_v72r" ] || { cp "$CHAIN_PICK" "$MARK/pick_v72r"; say "v72r: $(tr '\n' ' ' < "$MARK/pick_v72r")"; }
pick_arm() {
  local arm=$1 tag=$2
  [ -s "$MARK/pick_$arm" ] && return 0
  say "start pick_$arm"
  local picked
  picked=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI --run-dir data/models/$tag \
             --average-best-last --out $OUT/${arm}_checkpoint_pick.json 2>>"$LOG" | tail -2)
  [ -f "$(echo "$picked" | sed -n 1p)" ] || { say "FAILED pick_$arm"; exit 1; }
  echo "$picked" > "$MARK/pick_$arm"; say "picked $arm: $(echo "$picked" | tr '\n' ' ')"
}
pick_arm v80r $TAG_v80r
pick_arm v79r $TAG_v79r

# ---- whole cells ---------------------------------------------------------------------------
step sample $PY scripts/ireland_init_test.py sample --n 300 --seed 20261210
CELLS=$(cat $SCAN/init_cells_all.csv)
step infer_v28  gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$V28" --out-dir $SCAN/ie_v28 --tiles "$CELLS"
for arm in v72r v79r v80r; do
  step infer_$arm gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$(sed -n 1p "$MARK/pick_$arm")" \
    --out-dir $SCAN/ie_$arm --tiles "$CELLS"
done
curve() {  # sheet_scan names its output after the models, so move each run's files aside
  local which=$1
  $PY scripts/sheet_scan.py curve --aoi $AOI --model ie_v72r --model ie_v79r --model ie_v80r \
      --model ie_v28 --cells-file $SCAN/init_cells_$which.txt || return 1
  mkdir -p $OUT/curve_$which && mv $SCAN/curve_ie_v72r_ie_v79r_ie_v80r_ie_v28* $OUT/curve_$which/
}
step curve_random curve random
step curve_holdout curve holdout

# ---- the chain's ship score against v28, per arm (Ireland's val chips) ------------------------
for arm in v72r v79r v80r; do
  thr=$(sed -n 2p "$MARK/pick_$arm"); thr=${thr:-0.3}
  step m1_$arm gpu $MLPY scripts/compare_local_vs_v5.py --aoi $AOI --local "$(sed -n 1p "$MARK/pick_$arm")" \
    --local-threshold "$thr" --v5 "$V28" --out $OUT/m1_$arm.json
done

step verdict $PY scripts/ireland_init_test.py verdict
say "IRELAND INIT TEST DONE: $OUT/verdict.txt"

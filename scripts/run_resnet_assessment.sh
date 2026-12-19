#!/usr/bin/env bash
# Should the ResNet-50 of v28 replace TerraMind? (owner, 2026-11-08: "a comprehensive assessment
# if we should use this instead of TerraMind. Please also check against larger terramind models.
# ... please pause the subdetect training currently ongoing on the GPU and continue it afterwards.")
#
# Stage 1, v28 where it has not been tested:
#   whole-cell false sheets, curves and the owner's solar farm verdicts over South Africa's 1,000
#   sampled cells (the steps run_baseline_checks.sh had not reached when oomd killed it, under its
#   own markers), the same curve over Turkey's 300 cells (zero-shot for v28), and v28 against each
#   country's own localized TerraMind on that country's holdout, at that country's pixel precision.
# Stage 2, larger TerraMind: v35 (Small) and v36 (Base), v22's recipe and corpus, scored on every
#   holdout and the zero-shot suite. TerraMind Large does not fit a 6 GB card under this recipe
#   (304.6M parameters: weights + AdamW + EMA are 4.5 GiB; out of memory at batch 8 and 4).
#
# Decision rules, fixed before any v35/v36 result:
#   - Primary metric: zero-shot suite, recall of rooftop 400-5,000 m2 and ground >= 400 m2, each
#     model at the matched pixel precision, paired McNemar.
#   - A larger TerraMind is preferred to v28 only if it reaches v28's rooftop recall + 0.02 with
#     ground no more than 0.01 below. It enters the whole-cell scans if it is within 0.03 of
#     v28's rooftop recall.
#   - v28 is recommended only if it also draws no more false sheets than v14 over whole cells
#     (unmapped objects per 1,000 km2, >= 100,000 m2 sheets) and keeps the judged parks.
#
# GPU: every step queues on data/.gpu.lock like any other job. Stage 1 ran with subdetect-v17-filt
# frozen, until systemd-oomd killed the frozen trainer (2026-11-08 20:05), which released the lock
# and left that unit stuck (systemd will neither thaw an inactive unit nor restart a frozen one),
# so freezing was dropped. A killed unit restarts (Restart=on-abnormal) and resumes from the
# markers and each training run's last.ckpt. Log data/resnet_assessment.log, markers
# data/resnet_assessment_markers/, final line "ASSESSMENT DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/resnet_assessment.log
MARK=data/resnet_assessment_markers
BMARK=data/baseline_check_markers
GPU_LOCK=data/.gpu.lock
mkdir -p "$MARK" "$BMARK"
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python

M=data/models
V14=$M/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
AVG=$M/v14_weight_average/v14_avg_e41_e49.ckpt
V22S1=$M/v22_recipe_south_africa/last.ckpt
V22S2=$M/v22_recipe_south_africa_seed2/last.ckpt
V27=$M/v27_fullres_south_africa/last.ckpt
V28=$M/v28_resnet50_south_africa/last.ckpt
V35=$M/v35_small_south_africa/last.ckpt
V36=$M/v36_base_south_africa/last.ckpt
PLAN=results/fair_score/model_plan_v27_v28_vs_v14/summary.json
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"
ZS=""
for a in turkiye poland vietnam india morocco egypt namibia zambia nigeria yemen; do ZS="$ZS zs_$a@$a"; done
SCAN=data/sheet_scan/south_africa
TURK=data/sheet_scan/turkiye
REF=data/predictions/south_africa/prob  # v14 epoch 41's published rasters

say() { echo "$(date '+%F %T') ASSESS: $*" >> "$LOG"; }
trap 'exit 143' TERM INT

gpu() { flock "$GPU_LOCK" "$@"; }  # every GPU step queues on the shared lock, like every other job
step_in() {  # step_in <marker dir> <name> <cmd...>: run once, marker on success
  local dir=$1 name=$2; shift 2
  if [ -e "$dir/$name" ]; then say "skip $name (done)"; return 0; fi
  say "start $name"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  say "done $name rc=$rc"
  [ $rc -eq 0 ] && touch "$dir/$name"
  return $rc
}
step() { step_in "$MARK" "$@"; }
bstep() { step_in "$BMARK" "$@"; }  # a step of run_baseline_checks.sh
matched_thr() {  # matched ("standard") threshold of a checkpoint in a fair_score summary
  $PY -c "import json; print(json.load(open('$1'))['operating_points']['$2']['standard']['thr'])"
}
infer_sa() {  # infer_sa <ckpt> <run name> <cells file>
  gpu $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint "$1" --out-dir "$SCAN/$2" \
    --tiles "$(cat "$3")"
}
infer_tr() {  # infer_tr <ckpt> <run name>
  gpu $MLPY -m earthpv.cli infer --aoi turkiye --checkpoint "$1" --out-dir "$TURK/$2" \
    --tiles "$(cat "$TURK/cells.csv")"
}

# ---- stage 1: v28 over whole cells ------------------------------------------------------------
T27=$(matched_thr $PLAN v27); T28=$(matched_thr $PLAN v28)
bstep blobs_infer_v27 infer_sa $V27 v27 $SCAN/blobs/cells.csv || exit 1
bstep scan_infer_v28 infer_sa $V28 v28 $SCAN/cells.csv || exit 1
bstep blobs_infer_v28 infer_sa $V28 v28 $SCAN/blobs/cells.csv || exit 1
for m in v27 v28; do
  THR=$T27; [ $m = v28 ] && THR=$T28
  bstep scan_$m $PY scripts/sheet_scan.py compare --aoi south_africa --name $m --cand-threshold $THR
  bstep scan_${m}03 $PY scripts/sheet_scan.py compare --aoi south_africa --name $m \
    --cand-threshold 0.3 --out-name ${m}03 --quicklooks 12
done
bstep curve_b $PY scripts/sheet_scan.py curve --aoi south_africa --model v14=$REF --model avg \
  --model v27 --model v28 --paired v14@0.3 avg@0.3 v27@0.3 v28@0.3 v27@$T27 v28@$T28
bstep blobs_b $PY scripts/sheet_scan.py blobs --aoi south_africa --model v14=$REF --model avg \
  --model v27 --model v28 --threshold 0.3 $T27 $T28
step turkey_infer_v28 infer_tr $V28 v28 || exit 1
step turkey_infer_v27 infer_tr $V27 v27 || exit 1
step turkey_curve $PY scripts/sheet_scan.py curve --aoi turkiye --model v14 --model avg \
  --model v19=data/predictions/turkiye/prob --model v27 --model v28 \
  --paired v14@0.3 v19@0.3 avg@0.3 v27@0.3 v28@0.3 v27@$T27 v28@$T28

# ---- stage 1: v28 (never saw these countries, or South Africa's holdout) against each country's
# shipped localized TerraMind on that country's own holdout, at that country's pixel precision.
# The local epochs were picked on these same holdouts, which favours them.
declare -A LOCAL=(
  [south_africa]=$V14
  [france]=$M/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
  [germany]=$M/v4_combined_all/terramind-pv-epoch=41-step=16590.ckpt
  [pakistan]=$M/v16_combined_pakistan/terramind-pv-epoch=30-step=65348.ckpt
  [punjab]=$M/v16_combined_pakistan/terramind-pv-epoch=30-step=65348.ckpt
  [gujarat]=$M/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
  [india]=$M/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
  [poland]=$M/v15_combined_poland/terramind-pv-epoch=27-step=54320.ckpt
  [vietnam]=$M/v9_combined_vietnam/terramind-pv-epoch=36-step=70115.ckpt
  [morocco]=$M/v11_combined_morocco/terramind-pv-epoch=24-step=37125.ckpt
  [egypt]=$M/v12_combined_egypt/terramind-pv-epoch=16-step=25755.ckpt
  [namibia]=$M/v17_combined_namibia/terramind-pv-epoch=24-step=43550.ckpt
  [turkiye]=$M/v19_combined_turkiye/terramind-pv-epoch=12-step=22880.ckpt
  [spain]=$M/v26_combined_spain/terramind-pv-epoch=21-step=38720.ckpt
)
step local_prep $PY scripts/fair_score.py prep --aois turkiye spain || exit 1
step local_infer_shared gpu $MLPY scripts/fair_score.py infer --ckpt v28=$V28 --ckpt v27=$V27 \
  --ckpt v22s1=$V22S1 --aois turkiye spain || exit 1
for a in "${!LOCAL[@]}"; do
  step local_infer_$a gpu $MLPY scripts/fair_score.py infer --ckpt "local=${LOCAL[$a]}" --aois $a || exit 1
  step local_score_$a $PY scripts/fair_score.py score --mean logit --name local_vs_v28/$a \
    --ckpt "local=${LOCAL[$a]}" --ckpt v22s1=$V22S1 --ckpt v27=$V27 --ckpt v28=$V28 \
    --aois $a --match-aois $a
done
say "STAGE 1 DONE"

# ---- stage 2: TerraMind Small and Base ---------------------------------------------------------
step train_v35 gpu $MLPY -m earthpv.cli train --config configs/terramind_pv_v35_small_south_africa.yaml || exit 1
step infer_v35 gpu $MLPY scripts/fair_score.py infer --ckpt v35=$V35 --aois $AOIS $ZS || exit 1
step train_v36 gpu $MLPY -m earthpv.cli train --config configs/terramind_pv_v36_base_south_africa.yaml || exit 1
step infer_v36 gpu $MLPY scripts/fair_score.py infer --ckpt v36=$V36 --aois $AOIS $ZS || exit 1
HOLD=resnet_vs_terramind_sizes; ZSN=zeroshot_resnet_vs_terramind_sizes
step score_holdouts $PY scripts/fair_score.py score --mean logit --name $HOLD \
  --ckpt v14=$V14 --ckpt v22s1=$V22S1 --ckpt v22s2=$V22S2 --ckpt v27=$V27 --ckpt v28=$V28 \
  --ckpt v35=$V35 --ckpt v36=$V36 --aois $AOIS --match-aois $MATCH || exit 1
step score_zs $PY scripts/fair_score.py score --mean logit --name $ZSN \
  --ckpt v14=$V14 --ckpt avg=$AVG --ckpt v22s1=$V22S1 --ckpt v27=$V27 --ckpt v28=$V28 \
  --ckpt v35=$V35 --ckpt v36=$V36 --aois $MATCH $ZS --match-aois $MATCH || exit 1
step report_zs $PY scripts/zero_shot_suite.py report --name $ZSN || exit 1

# Whole cells for a larger TerraMind within 0.03 of v28's zero-shot rooftop recall (rule above).
near() {
  $PY -c "
import json; c=json.load(open('results/fair_score/$ZSN/zero_shot_report.json'))['checkpoints']
print(int(c['$1']['rooftop_400_5000']['recall'] >= c['v28']['rooftop_400_5000']['recall'] - 0.03))"
}
EXTRA_M=""; EXTRA_P=""; EXTRA_T=""
for m in v35 v36; do
  CK=$V35; [ $m = v36 ] && CK=$V36
  if [ "$(near $m)" != 1 ]; then say "$m: not within 0.03 of v28's zero-shot rooftop recall; no whole-cell scan"; continue; fi
  THR=$(matched_thr results/fair_score/$HOLD/summary.json $m)
  step scan_infer_$m infer_sa $CK $m $SCAN/cells.csv || exit 1
  step blobs_infer_$m infer_sa $CK $m $SCAN/blobs/cells.csv || exit 1
  step turkey_infer_$m infer_tr $CK $m || exit 1
  step scan_$m $PY scripts/sheet_scan.py compare --aoi south_africa --name $m --cand-threshold $THR
  step scan_${m}03 $PY scripts/sheet_scan.py compare --aoi south_africa --name $m \
    --cand-threshold 0.3 --out-name ${m}03 --quicklooks 12
  EXTRA_M="$EXTRA_M --model $m"; EXTRA_P="$EXTRA_P $m@0.3 $m@$THR"; EXTRA_T="$EXTRA_T $THR"
done
if [ -n "$EXTRA_M" ]; then
  step curve_large $PY scripts/sheet_scan.py curve --aoi south_africa --model v14=$REF --model v28 \
    $EXTRA_M --paired v14@0.3 v28@0.3 v28@$T28 $EXTRA_P
  step blobs_large $PY scripts/sheet_scan.py blobs --aoi south_africa --model v14=$REF --model v28 \
    $EXTRA_M --threshold 0.3 $T28 $EXTRA_T
  step turkey_curve_large $PY scripts/sheet_scan.py curve --aoi turkiye --model v14 \
    --model v19=data/predictions/turkiye/prob --model v28 $EXTRA_M \
    --paired v14@0.3 v19@0.3 v28@0.3 v28@$T28 $EXTRA_P
fi
say "ASSESSMENT DONE: results/fair_score/$HOLD, results/fair_score/$ZSN, results/fair_score/local_vs_v28/, $SCAN, $TURK"

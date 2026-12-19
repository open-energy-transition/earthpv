#!/usr/bin/env bash
# Two checks for choosing the next baseline (released) model, owner 2026-11-06:
#   1. a zero-shot suite: chips from 10 countries v14's corpus never saw (scripts/zero_shot_suite.py),
#      where the released model is used, because the holdouts outside the corpus hold only 270
#      rooftop arrays;
#   2. a whole-cell false-sheet scan over 1,000 random South African cells against the published
#      v14 raster (scripts/sheet_scan.py), because chip-level holdouts cannot see large sheets.
# Each model is also scanned at v14's own 0.3, scored as a whole-cell curve (sheet_scan.py curve)
# and checked against the owner's South African solar farm review verdicts (sheet_scan.py blobs).
# Phase A (now, CPU, niced): v14 and its epoch-41+49 weight average. Phase B (once
# run_model_plan.sh logs "MODEL PLAN DONE"): v27 and v28 on the GPU, under data/.gpu.lock.
# Unit earthpv-baseline-checks, log data/baseline_checks.log, markers data/baseline_check_markers/,
# "BASELINE CHECKS DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/baseline_checks.log
MARK=data/baseline_check_markers
GPU_LOCK=data/.gpu.lock
FOREIGN_MIB=${FOREIGN_MIB:-1024}
mkdir -p "$MARK"
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
AVG=data/models/v14_weight_average/v14_avg_e41_e49.ckpt
V22S1=data/models/v22_recipe_south_africa/last.ckpt
V27=data/models/v27_fullres_south_africa/last.ckpt
V28=data/models/v28_resnet50_south_africa/last.ckpt
PLAN=results/fair_score/model_plan_v27_v28_vs_v14/summary.json
MATCH="south_africa france germany pakistan punjab gujarat"
ZS=""
for a in turkiye poland vietnam india morocco egypt namibia zambia nigeria yemen; do ZS="$ZS zs_$a@$a"; done
SCAN=data/sheet_scan/south_africa
REF=data/predictions/south_africa/prob  # v14 epoch 41's published rasters
CPU_ENV="env CUDA_VISIBLE_DEVICES= OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 nice -n 10"
say() { echo "$(date '+%F %T') BASELINE: $*" >> "$LOG"; }
gpu() {  # same lock and foreign-job test as run_model_plan.sh
  flock "$GPU_LOCK" bash -c '
    while nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>/dev/null \
          | awk -v t="'"$FOREIGN_MIB"'" "\$1 > t {f=1} END {exit !f}"; do
      echo "$(date "+%F %T") GPU busy with a foreign job; waiting" >&2; sleep 300
    done
    exec "$@"' _ "$@"
}
step() {  # step <name> <cmd...>: run once, marker on success
  local name=$1; shift
  if [ -e "$MARK/$name" ]; then say "skip $name (done)"; return 0; fi
  say "start $name"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  say "done $name rc=$rc"
  [ $rc -eq 0 ] && touch "$MARK/$name"
  return $rc
}
matched_thr() {  # matched ("standard") threshold of a checkpoint in a fair_score summary
  $PY -c "import json; print(json.load(open('$1'))['operating_points']['$2']['standard']['thr'])"
}

# ---- phase A: v14 and the weight average, CPU ------------------------------------------------
[ -e data/chips/zs_turkiye/index.parquet ] || step build $PY scripts/zero_shot_suite.py build
step prep $PY scripts/fair_score.py prep --aois $ZS || exit 1
step infer_a $CPU_ENV $MLPY scripts/fair_score.py infer --ckpt v14=$V14 --ckpt avg=$AVG --aois $ZS || exit 1
step score_a $PY scripts/fair_score.py score --mean logit --name zeroshot_v14_avg \
  --ckpt v14=$V14 --ckpt avg=$AVG --aois $MATCH $ZS --match-aois $MATCH || exit 1
step report_a $PY scripts/zero_shot_suite.py report --name zeroshot_v14_avg
[ -s $SCAN/cells.txt ] || step sample $PY scripts/sheet_scan.py sample --aoi south_africa --n 1000
step scan_infer_avg $CPU_ENV $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint $AVG \
  --out-dir $SCAN/avg --tiles "$(cat $SCAN/cells.csv)" || exit 1
step scan_avg $PY scripts/sheet_scan.py compare --aoi south_africa --name avg --cand-threshold 0.97
# The matched 0.97 came from holdout chips; over whole cells the same threshold as v14 is the
# fair one (2026-11-06), so every model is also scanned at 0.3, scored as a whole-cell curve,
# and checked against the owner's solar farm review verdicts (blob cells inferred apart).
step scan_avg03 $PY scripts/sheet_scan.py compare --aoi south_africa --name avg --cand-threshold 0.3 \
  --out-name avg03 --quicklooks 12
step curve_a $PY scripts/sheet_scan.py curve --aoi south_africa --model v14=$REF --model avg \
  --paired v14@0.3 avg@0.3 avg@0.4 avg@0.97
[ -s $SCAN/blobs/cells.csv ] || $PY scripts/sheet_scan.py blobs --aoi south_africa >> "$LOG" 2>&1
step blobs_infer_avg $CPU_ENV $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint $AVG \
  --out-dir $SCAN/avg --tiles "$(cat $SCAN/blobs/cells.csv)" || exit 1
step blobs_a $PY scripts/sheet_scan.py blobs --aoi south_africa --model v14=$REF --model avg \
  --threshold 0.3 0.97
say "phase A done: results/fair_score/zeroshot_v14_avg/zero_shot_report.txt, $SCAN/avg/summary.txt"

# ---- phase B: v27 and v28, once the model plan has scored them --------------------------------
until grep -q "MODEL PLAN DONE" data/model_plan.log 2>/dev/null; do
  if ! systemctl --user is-active --quiet earthpv-model-plan; then
    say "earthpv-model-plan ended without MODEL PLAN DONE; phase B not run"; exit 1
  fi
  sleep 600
done
step infer_b gpu $MLPY scripts/fair_score.py infer --ckpt v27=$V27 --ckpt v28=$V28 \
  --ckpt v22s1=$V22S1 --aois $ZS || exit 1
step score_b $PY scripts/fair_score.py score --mean logit --name zeroshot_model_plan \
  --ckpt v14=$V14 --ckpt avg=$AVG --ckpt v22s1=$V22S1 --ckpt v27=$V27 --ckpt v28=$V28 \
  --aois $MATCH $ZS --match-aois $MATCH || exit 1
step report_b $PY scripts/zero_shot_suite.py report --name zeroshot_model_plan
for m in v27 v28; do
  CK=$V27; [ $m = v28 ] && CK=$V28
  step scan_infer_$m gpu $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint $CK \
    --out-dir $SCAN/$m --tiles "$(cat $SCAN/cells.csv)" || exit 1
  step blobs_infer_$m gpu $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint $CK \
    --out-dir $SCAN/$m --tiles "$(cat $SCAN/blobs/cells.csv)" || exit 1
  THR=$(matched_thr $PLAN $m)
  step scan_$m $PY scripts/sheet_scan.py compare --aoi south_africa --name $m --cand-threshold $THR
  step scan_${m}03 $PY scripts/sheet_scan.py compare --aoi south_africa --name $m \
    --cand-threshold 0.3 --out-name ${m}03 --quicklooks 12
done
T27=$(matched_thr $PLAN v27); T28=$(matched_thr $PLAN v28)
step curve_b $PY scripts/sheet_scan.py curve --aoi south_africa --model v14=$REF --model avg \
  --model v27 --model v28 --paired v14@0.3 avg@0.3 v27@0.3 v28@0.3 v27@$T27 v28@$T28
step blobs_b $PY scripts/sheet_scan.py blobs --aoi south_africa --model v14=$REF --model avg \
  --model v27 --model v28 --threshold 0.3 $T27 $T28
say "BASELINE CHECKS DONE: results/fair_score/zeroshot_model_plan/zero_shot_report.txt, $SCAN/{avg,v27,v28}{,03}/summary.txt, $SCAN/curve_v14_avg_v27_v28.txt, blobs in data/baseline_checks.log"

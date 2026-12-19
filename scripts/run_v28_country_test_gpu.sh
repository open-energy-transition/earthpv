#!/usr/bin/env bash
# v28 ResNet-50 over all of Pakistan and Germany (owner, 2026-11-08: "Please test it for Pakistan
# and Germany this night and rebuild the atlas with this. If this works well we can make it the
# new default. Pause the current processed and run this directly.").
#
# The GPU half only: one flock around both countries, so no queued job slips in between. Same
# cells as each country's published rasters, into data/predictions_v28 (-> /home), which keeps
# every published output untouched. infer skips finished cells, so a restart resumes. Jobs waiting
# on data/.gpu.lock (subdetect v18's retry loop, Belgium, the v35 assessment step) carry on by
# themselves when this exits. Log data/v28_country_test.log, markers
# data/v28_country_test_markers/, final line "V28 GPU DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
GPU_LOCK=data/.gpu.lock
if [ "${1:-}" != locked ]; then exec flock "$GPU_LOCK" /usr/bin/bash "$0" locked; fi

LOG=data/v28_country_test.log
MARK=data/v28_country_test_markers
PRED=data/predictions_v28
CK=data/models/v28_resnet50_south_africa/last.ckpt
MLPY=.pixi/envs/ml/bin/python
mkdir -p "$MARK"
say() { echo "$(date '+%F %T') V28TEST: $*" >> "$LOG"; }

infer() {
  local a=$1 cells rc
  if [ -e "$MARK/infer_$a" ]; then say "skip infer_$a (done)"; return 0; fi
  cells=$(find "data/predictions/$a/prob/" -maxdepth 1 -name '*.tif' -printf '%f\n' \
    | sed 's/\.tif$//' | sort | paste -sd, -)
  say "start infer_$a ($(echo "$cells" | tr ',' '\n' | wc -l) cells)"
  $MLPY -m earthpv.cli infer --aoi "$a" --checkpoint "$CK" --out-dir "$PRED" --tiles "$cells" \
    >> "$LOG" 2>&1
  rc=$?
  say "done infer_$a rc=$rc"
  [ $rc -eq 0 ] && touch "$MARK/infer_$a"
  return $rc
}

infer pakistan; r1=$?
infer germany; r2=$?
say "V28 GPU DONE (pakistan rc=$r1, germany rc=$r2)"
exit $(( r1 || r2 ))

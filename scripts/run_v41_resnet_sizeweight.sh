#!/usr/bin/env bash
# v41: v28's ResNet-50 with v29's size-weighted Tversky loss
# (configs/terramind_pv_v41_resnet50_sizeweight_south_africa.yaml). Do the two gains stack?
# (owner, 2026-11-11, after TerraMind Small and Base did not come near v28.)
#
#   1. train (v22's fixed budget, the model is last.ckpt);
#   2. holdout chips and the zero-shot suite, v41 against v14, v22 seed 1, v28 and v29, each
#      at v14's pixel precision (v29 had no zero-shot score, so it is inferred there too);
#   3. whole cells at 0.3, where v29's wider firing would show: South Africa's 1,000 sampled
#      cells (unmapped objects, false sheets), the owner's judged outlines, Turkey's 300 cells.
#
# Reading it, fixed before any result:
#   - v41 replaces v28 as the model to continue with if, on the zero-shot suite at matched
#     precision, rooftop 400-5,000 m2 recall is at least v28's + 0.02 with ground no more than
#     0.01 below, AND over whole cells at 0.3 it draws no more unmapped objects per 1,000 km2
#     and no more new sheets of 100,000 m2 and up than v28, and keeps the judged parks.
#   - Better on chips but worse over whole cells means the loss widens outlines or adds
#     objects on a CNN as it did on TerraMind: keep v28.
#
#   systemd-run --user --collect --unit=earthpv-v41-resnet-sizeweight \
#     -p WorkingDirectory="$PWD" -p LimitNOFILE=65536:65536 -p MemoryMax=20G \
#     -p Restart=on-abnormal bash scripts/run_v41_resnet_sizeweight.sh
#
# Every GPU step queues on data/.gpu.lock (shared with the country pipeline and subdetect; the
# lock is not first come first served). Resumable: markers in data/v41_markers/, training
# continues from its own last.ckpt. Log data/v41_resnet_sizeweight.log, final line "V41 DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/v41_resnet_sizeweight.log
MARK=data/v41_markers
GPU_LOCK=data/.gpu.lock
CONFIG=configs/terramind_pv_v41_resnet50_sizeweight_south_africa.yaml
RUN=v41_resnet50_sizeweight_south_africa
BUDGET=79968
MLPY=.pixi/envs/ml/bin/python
PY=.pixi/envs/default/bin/python
M=data/models
V14=$M/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V22S1=$M/v22_recipe_south_africa/last.ckpt
V28=$M/v28_resnet50_south_africa/last.ckpt
V29=$M/v29_sizeweight_south_africa/last.ckpt
V41=$M/$RUN/last.ckpt
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"
ZS=""
for a in turkiye poland vietnam india morocco egypt namibia zambia nigeria yemen; do ZS="$ZS zs_$a@$a"; done
SCAN=data/sheet_scan/south_africa
TURK=data/sheet_scan/turkiye
REF=data/predictions/south_africa/prob  # v14 epoch 41's published rasters
HOLD=v41_resnet_sizeweight; ZSN=zeroshot_v41_resnet_sizeweight
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1
export GDAL_CACHEMAX=128

say() { echo "$(date '+%F %T') V41: $*" >> "$LOG"; }
trap 'exit 143' TERM INT
gpu() { flock "$GPU_LOCK" "$@"; }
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
infer_sa() { gpu $MLPY -m earthpv.cli infer --aoi south_africa --checkpoint "$1" --out-dir "$SCAN/$2" --tiles "$(cat "$3")"; }
infer_tr() { gpu $MLPY -m earthpv.cli infer --aoi turkiye --checkpoint "$1" --out-dir "$TURK/$2" --tiles "$(cat "$TURK/cells.csv")"; }

mkdir -p "/home/tobi/earthpv_data/models/$RUN"
[ -e "$M/$RUN" ] || ln -s "/home/tobi/earthpv_data/models/$RUN" "$M/$RUN"

# ---- 1. train ---------------------------------------------------------------------------------
if [ ! -e "$MARK/train" ]; then
  for attempt in 1 2 3 4 5; do
    say "start train (attempt $attempt)"
    gpu $MLPY -m earthpv.cli train --config $CONFIG >> "$LOG" 2>&1 && { touch "$MARK/train"; break; }
    say "train attempt $attempt failed rc=$?"; sleep 120
  done
  [ -e "$MARK/train" ] || { say "FAILED train after 5 attempts"; exit 1; }
  say "done train"
fi
step check_final $MLPY -c "
import sys, torch
ck = torch.load('$V41', map_location='cpu', weights_only=False)
sys.exit(0 if ck['global_step'] == $BUDGET else f'last.ckpt at step {ck[\"global_step\"]}, expected $BUDGET')" \
  || exit 1

# ---- 2. chips: holdouts and the zero-shot suite ------------------------------------------------
step infer_v41 gpu $MLPY scripts/fair_score.py infer --ckpt v41=$V41 --aois $AOIS $ZS || exit 1
step infer_v29_zs gpu $MLPY scripts/fair_score.py infer --ckpt v29=$V29 --aois $ZS || exit 1
step score_holdouts $PY scripts/fair_score.py score --mean logit --name $HOLD \
  --ckpt v14=$V14 --ckpt v22s1=$V22S1 --ckpt v28=$V28 --ckpt v29=$V29 --ckpt v41=$V41 \
  --aois $AOIS --match-aois $MATCH || exit 1
step score_zs $PY scripts/fair_score.py score --mean logit --name $ZSN \
  --ckpt v14=$V14 --ckpt v22s1=$V22S1 --ckpt v28=$V28 --ckpt v29=$V29 --ckpt v41=$V41 \
  --aois $MATCH $ZS --match-aois $MATCH || exit 1
step report_zs $PY scripts/zero_shot_suite.py report --name $ZSN || exit 1

# ---- 3. whole cells at 0.3 (and at the matched threshold, for the record) ----------------------
T28=$($PY -c "import json; print(json.load(open('results/fair_score/$HOLD/summary.json'))['operating_points']['v28']['standard']['thr'])")
T41=$($PY -c "import json; print(json.load(open('results/fair_score/$HOLD/summary.json'))['operating_points']['v41']['standard']['thr'])")
step scan_infer infer_sa $V41 v41 $SCAN/cells.csv || exit 1
step blobs_infer infer_sa $V41 v41 $SCAN/blobs/cells.csv || exit 1
step turkey_infer infer_tr $V41 v41 || exit 1
step scan03 $PY scripts/sheet_scan.py compare --aoi south_africa --name v41 \
  --cand-threshold 0.3 --out-name v4103 --quicklooks 12
step curve $PY scripts/sheet_scan.py curve --aoi south_africa --model v14=$REF --model v28 \
  --model v41 --paired v14@0.3 v28@0.3 v41@0.3 v28@$T28 v41@$T41
step blobs $PY scripts/sheet_scan.py blobs --aoi south_africa --model v14=$REF --model v28 \
  --model v41 --threshold 0.3 $T28 $T41
step turkey_curve $PY scripts/sheet_scan.py curve --aoi turkiye --model v14 \
  --model v19=data/predictions/turkiye/prob --model v28 --model v41 \
  --paired v14@0.3 v19@0.3 v28@0.3 v41@0.3 v28@$T28 v41@$T41
say "V41 DONE: results/fair_score/$HOLD, results/fair_score/$ZSN, $SCAN, $TURK"

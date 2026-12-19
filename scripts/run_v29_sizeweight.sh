#!/usr/bin/env bash
# v29: v22's recipe and corpus with each PV array weighted by size^-0.5 in the Tversky loss
# (configs/terramind_pv_v29_sizeweight_south_africa.yaml), then scored with fair_score.py
# against v14, v14 epoch 49 and v22's two seeds at matched standard precision. Asks whether
# rooftop recall rises with ground holding (one model stays enough) or only at ground's
# expense (the case for a separate rooftop model).
#
#   systemd-run --user --collect --unit=earthpv-v29-sizeweight -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_v29_sizeweight.sh
#
# Queued behind the model plan (unit earthpv-model-plan: v27, v28 and their scoring), then
# takes data/.gpu.lock like every GPU job here (shared with subdetect). Resumable: every step
# leaves a marker in data/v29_markers/, training continues from its own last.ckpt.
# Log data/v29_sizeweight.log, "V29 DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/v29_sizeweight.log
MARK=data/v29_markers
GPU_LOCK=data/.gpu.lock
FOREIGN_MIB=${FOREIGN_MIB:-1024}
CONFIG=configs/terramind_pv_v29_sizeweight_south_africa.yaml
RUN=v29_sizeweight_south_africa
BUDGET=79968
MLPY=.pixi/envs/ml/bin/python
PY=.pixi/envs/default/bin/python
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V14E49=data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt
V22S1=data/models/v22_recipe_south_africa/last.ckpt
V22S2=data/models/v22_recipe_south_africa_seed2/last.ckpt
V29=data/models/$RUN/last.ckpt
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1
export GDAL_CACHEMAX=128

say() { echo "$(date '+%F %T') V29: $*" >> "$LOG"; }
gpu() {  # same lock and foreign-job test as run_country_compute.sh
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
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  say "done $name rc=$rc"
  [ $rc -eq 0 ] && touch "$MARK/$name"
  return $rc
}

say "queued behind earthpv-model-plan"
while systemctl --user is-active --quiet earthpv-model-plan; do sleep 300; done

mkdir -p "/home/tobi/earthpv_data/models/$RUN"
[ -e "data/models/$RUN" ] || ln -s "/home/tobi/earthpv_data/models/$RUN" "data/models/$RUN"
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
ck = torch.load('$V29', map_location='cpu', weights_only=False)
sys.exit(0 if ck['global_step'] == $BUDGET else f'last.ckpt at step {ck[\"global_step\"]}, expected $BUDGET')" \
  || exit 1
step infer gpu $MLPY scripts/fair_score.py infer --ckpt v29=$V29 --aois $AOIS || exit 1
step score $PY scripts/fair_score.py score --mean logit --name v29_sizeweight_vs_v14 \
  --ckpt v14=$V14 --ckpt v14e49=$V14E49 --ckpt v22s1=$V22S1 --ckpt v22s2=$V22S2 \
  --ckpt v29=$V29 --aois $AOIS --match-aois $MATCH || exit 1
say "V29 DONE: results/fair_score/v29_sizeweight_vs_v14/"

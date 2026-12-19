#!/usr/bin/env bash
# Step 2 of the 2026-11-05 model plan (after v23): two architecture runs on v22's recipe and
# corpus, then scored against v14, v22's seeds and the checkpoint ensembles.
#   v27  TerraMind Tiny + a 10 m / 20 m conv stem into the decoder (src/earthpv/fullres.py)
#   v28  ResNet-50 (SSL4EO-S12 MoCo) + UNet, the register's first CNN
# Each step holds data/.gpu.lock (shared with run_country_compute.sh and subdetect) and leaves a
# marker in data/model_plan_markers/, so a restarted unit resumes; training itself resumes from
# its own last.ckpt (`resume: true`). Unit earthpv-model-plan, log data/model_plan.log,
# "MODEL PLAN DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/model_plan.log
MARK=data/model_plan_markers
GPU_LOCK=data/.gpu.lock
FOREIGN_MIB=${FOREIGN_MIB:-1024}
mkdir -p "$MARK"
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V14E49=data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt
V22S1=data/models/v22_recipe_south_africa/last.ckpt
V22S2=data/models/v22_recipe_south_africa_seed2/last.ckpt
V27=data/models/v27_fullres_south_africa/last.ckpt
V28=data/models/v28_resnet50_south_africa/last.ckpt
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"

say() { echo "$(date '+%F %T') PLAN: $*" >> "$LOG"; }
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

# Step 1 (the ensemble / TTA test, unit earthpv-ensemble-tta) goes first on the card.
while systemctl --user is-active --quiet earthpv-ensemble-tta; do sleep 300; done
step train_v27 gpu .pixi/envs/ml/bin/python -m earthpv.cli train \
  --config configs/terramind_pv_v27_fullres_south_africa.yaml || exit 1
step train_v28 gpu .pixi/envs/ml/bin/python -m earthpv.cli train \
  --config configs/terramind_pv_v28_resnet50_south_africa.yaml || exit 1
step infer gpu .pixi/envs/ml/bin/python scripts/fair_score.py infer \
  --ckpt v27=$V27 --ckpt v28=$V28 --aois $AOIS || exit 1
step score .pixi/envs/default/bin/python scripts/fair_score.py score --mean logit \
  --name model_plan_v27_v28_vs_v14 \
  --ckpt v14=$V14 --ckpt v22s1=$V22S1 --ckpt v22s2=$V22S2 --ckpt v27=$V27 --ckpt v28=$V28 \
  --ckpt ens_v22seeds="$V22S1+$V22S2" \
  --ckpt ens4="$V14+$V14E49+$V22S1+$V22S2" \
  --ckpt ens_arch="$V22S1+$V27+$V28" \
  --aois $AOIS --match-aois $MATCH || exit 1
say "MODEL PLAN DONE: results/fair_score/model_plan_v27_v28_vs_v14/"

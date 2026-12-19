#!/usr/bin/env bash
# Step 1 of the 2026-11-05 model plan: test-time augmentation (8 rotations x flips) for the
# four checkpoints the ensemble test averages, cached by fair_score.py infer, then scored.
# Unit earthpv-ensemble-tta, log data/ensemble_tta.log, "ENSEMBLE TTA DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/ensemble_tta.log
GPU_LOCK=data/.gpu.lock
FOREIGN_MIB=${FOREIGN_MIB:-1024}   # subdetect (~570 MiB) may share the card
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V14E49=data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt
V22S1=data/models/v22_recipe_south_africa/last.ckpt
V22S2=data/models/v22_recipe_south_africa_seed2/last.ckpt
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"
say() { echo "$(date '+%F %T') ENS: $*" >> "$LOG"; }
gpu() {
  flock "$GPU_LOCK" bash -c '
    while nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>/dev/null \
          | awk -v t="'"$FOREIGN_MIB"'" "\$1 > t {f=1} END {exit !f}"; do
      echo "$(date "+%F %T") GPU busy with a foreign job; waiting" >&2; sleep 300
    done
    exec "$@"' _ "$@"
}
say "start tta infer"
# One locked call for all four, so the passes are not spread between other projects' jobs.
gpu .pixi/envs/ml/bin/python scripts/fair_score.py infer --ckpt "v14=$V14#d4" \
  --ckpt "v14e49=$V14E49#d4" --ckpt "v22s1=$V22S1#d4" --ckpt "v22s2=$V22S2#d4" \
  --aois $AOIS >> "$LOG" 2>&1
say "done tta infer rc=$?"
say "start score"
.pixi/envs/default/bin/python scripts/fair_score.py score --mean logit --name ensemble_tta_vs_v14 \
  --ckpt v14=$V14 \
  --ckpt v14_d4="$V14#d4" \
  --ckpt v22s1_d4="$V22S1#d4" \
  --ckpt ens_v14pair="$V14+$V14E49" \
  --ckpt ens_v22seeds="$V22S1+$V22S2" \
  --ckpt ens4="$V14+$V14E49+$V22S1+$V22S2" \
  --ckpt ens_v14pair_d4="$V14#d4+$V14E49#d4" \
  --ckpt ens_v22seeds_d4="$V22S1#d4+$V22S2#d4" \
  --ckpt ens4_d4="$V14#d4+$V14E49#d4+$V22S1#d4+$V22S2#d4" \
  --aois $AOIS --match-aois $MATCH >> "$LOG" 2>&1
say "done score rc=$?"
say "ENSEMBLE TTA DONE: results/fair_score/ensemble_tta_vs_v14/"

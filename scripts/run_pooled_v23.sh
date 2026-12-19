#!/usr/bin/env bash
# v23: every country's chips pooled with their label defects treated (scripts/build_corpus_v2.py),
# trained with v22's recipe, scored against v14, v18 and v22 both ways: compare_backbones.py
# (matched standard precision, the verdict) and scripts/fair_score.py (roof-ignore precision,
# roof firing rate, and Germany against the register). See configs/terramind_pv_v23_pooled_v2.yaml.
#
#   systemd-run --user --collect --unit=earthpv-v23-pooled -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_pooled_v23.sh
#
# Resumable: every step leaves a marker in data/pooled_v23_markers/, train continues from its own
# last.ckpt. GPU steps take the same lock as run_country_compute.sh. The fair re-scoring of the
# existing checkpoints runs first (it needs v22 seed 2's final model), so whether the fairer
# scoring changes an earlier verdict is known before v23 finishes.
set -u
cd "$(dirname "$0")/.."

PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
MARK=data/pooled_v23_markers
LOG=data/pooled_v23.log
GPU_LOCK=data/.gpu.lock
CONFIG=configs/terramind_pv_v23_pooled_v2.yaml
RUN=v23_pooled_v2
BUDGET=79968
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V14E49=data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt
V18=data/models/v18_pooled/terramind-pv-epoch=18-step=77159.ckpt
V22S1=data/models/v22_recipe_south_africa/last.ckpt
V22S2=data/models/v22_recipe_south_africa_seed2/last.ckpt
V23=data/models/$RUN/last.ckpt
AOIS="south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt namibia"
FAIR_AOIS="$AOIS egypt_hard_neg@egypt"
MATCH="south_africa france germany pakistan punjab gujarat"
SOURCES="france south_africa germany gujarat pakistan_fresh punjab germany_national poland india
  vietnam yemen nigeria egypt egypt_hard_neg morocco zambia namibia"
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1
export GDAL_CACHEMAX=128

say() { echo "$(date '+%F %T') V23: $*" | tee -a "$LOG"; }
# A foreign process above FOREIGN_MIB holds the GPU steps back (run_country_compute.sh uses
# 1024). Launched 2026-11-04 with 256 so a small foreign training (subdetect's, 562 MiB) is
# waited for rather than shared; desktop processes stay well below it.
export FOREIGN_MIB=${FOREIGN_MIB:-1024}
gpu() {  # same lock and foreign-job test as run_country_compute.sh
  flock "$GPU_LOCK" bash -c '
    while nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>/dev/null \
          | awk -v t="$FOREIGN_MIB" "\$1 > t {f=1} END {exit !f}"; do
      echo "$(date "+%F %T") GPU busy with a foreign job; waiting" >&2; sleep 300
    done
    exec "$@"' _ "$@"
}
step() {  # step <marker> <command...>
  local m="$MARK/$1"; shift
  if [ -f "$m" ]; then say "skip $(basename "$m") (done)"; return 0; fi
  say "start $(basename "$m"): $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $(basename "$m") rc=$rc"; exit $rc; fi
  say "done $(basename "$m") rc=$rc"; echo "$rc" > "$m"
}
ckpts() {  # ckpts <label=path>...: repeated --ckpt flags
  for c in "$@"; do printf -- '--ckpt %s ' "$c"; done
}

# 1. Corpus (CPU).
step thermal $PY scripts/build_corpus_v2.py thermal
for s in $SOURCES; do step "masks_$s" $PY scripts/build_corpus_v2.py masks --source "$s"; done
step merge $PY scripts/build_corpus_v2.py merge

# 2. The fairer scoring of the checkpoints already scored, once v22 seed 2 has its final model.
step fair_prep $PY scripts/fair_score.py prep --aois $FAIR_AOIS
until [ -f data/recipe_v22_markers/train_seed2 ]; do sleep 300; done
EXIST="v14=$V14 v14e49=$V14E49 v18=$V18 v22s1=$V22S1 v22s2=$V22S2"
step fair_infer_existing gpu $MLPY scripts/fair_score.py infer $(ckpts $EXIST) --aois $FAIR_AOIS
step fair_score_existing $PY scripts/fair_score.py score --name existing_vs_v14 $(ckpts $EXIST) \
  --aois $FAIR_AOIS --match-aois $MATCH

# 3. Train v23 to its fixed budget; an oomd kill or a crash resumes from last.ckpt.
mkdir -p "/home/tobi/earthpv_data/models/$RUN"
[ -e "data/models/$RUN" ] || ln -s "/home/tobi/earthpv_data/models/$RUN" "data/models/$RUN"
if [ ! -f "$MARK/train" ]; then
  for attempt in 1 2 3 4 5; do
    say "start train (attempt $attempt)"
    gpu $MLPY -m earthpv.cli train --config $CONFIG >> "$LOG" 2>&1 && { echo 0 > "$MARK/train"; break; }
    say "train attempt $attempt failed rc=$?"; sleep 120
  done
  [ -f "$MARK/train" ] || { say "FAILED train after 5 attempts"; exit 1; }
  say "done train"
fi
step check_final $MLPY -c "
import sys, torch
ck = torch.load('$V23', map_location='cpu', weights_only=False)
sys.exit(0 if ck['global_step'] == $BUDGET else f'last.ckpt at step {ck[\"global_step\"]}, expected $BUDGET')"

# 4. Score v23 both ways.
ALL="v14=$V14 v14e49=$V14E49 v18=$V18 v22s1=$V22S1 v22s2=$V22S2 v23=$V23"
step fair_infer_v23 gpu $MLPY scripts/fair_score.py infer --ckpt "v23=$V23" --aois $FAIR_AOIS
step fair_score_v23 $PY scripts/fair_score.py score --name v23_vs_v14 $(ckpts $ALL) \
  --aois $FAIR_AOIS --match-aois $MATCH
# Thresholds reach far below 0.3 because a less precise model matches v14 only there (v18
# needed 0.01).
step compare gpu $MLPY scripts/compare_backbones.py --name v23_pooled_vs_v14 \
  $(ckpts "v14=$V14" "v14e49=$V14E49" "v18=$V18" "v22s1=$V22S1" "v23=$V23") \
  --aois $AOIS --match-aois $MATCH \
  --thresholds 0.0003 0.001 0.003 0.01 0.03 0.05 0.1 0.15 0.2 0.25 0.3 0.4 0.5 0.6 0.7 0.8

say "V23 DONE: results/backbone_compare/v23_pooled_vs_v14/, results/fair_score/v23_vs_v14/"

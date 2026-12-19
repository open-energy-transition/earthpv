#!/usr/bin/env bash
# v22: v14's corpus and model under a new training recipe (fixed budget, warmup + cosine decay,
# weight EMA, radiometric jitter), two seeds, scored against v14 on the 11 holdouts the THOR and
# v21 comparisons used. See configs/terramind_pv_v22_recipe_south_africa.yaml.
#
#   systemd-run --user --collect --unit=earthpv-v22-recipe -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_recipe_v22.sh
#
# Resumable: every step leaves a marker in data/recipe_v22_markers/, and train continues from
# its own last.ckpt (`resume: true`). GPU steps take the same lock as run_country_compute.sh.
#
# Each run's model is its FINAL averaged weights (the last*.ckpt at the full 79,968 steps), never
# an epoch picked on val/mIoU. Its best val/mIoU epoch is scored beside it, so the comparison also
# shows how much epoch choice still moves under the new recipe. v14 epochs 41 (shipped; the
# precision target) and 49 give the old recipe's epoch noise. Seed 1 is scored alone as soon as it
# finishes; the full comparison follows seed 2.
set -u
cd "$(dirname "$0")/.."

MLPY=.pixi/envs/ml/bin/python
MARK=data/recipe_v22_markers
LOG=data/recipe_v22.log
GPU_LOCK=data/.gpu.lock
V14=data/models/v14_combined_south_africa/terramind-pv-epoch=41-step=79968.ckpt
V14E49=data/models/v14_combined_south_africa/terramind-pv-epoch=49-step=95200.ckpt
BUDGET=79968
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1
export GDAL_CACHEMAX=128  # see run_backbone_compare.sh: the per-process default got a unit oomd-killed

say() { echo "$(date '+%F %T') V22: $*" | tee -a "$LOG"; }
gpu() {  # same lock and foreign-job test as run_country_compute.sh
  flock "$GPU_LOCK" bash -c '
    while nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>/dev/null \
          | awk "\$1 > 1024 {f=1} END {exit !f}"; do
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
train() {  # train <marker> <config> <run name>; checkpoints live on /home (aidisc is the constraint)
  local marker=$1 config=$2 name=$3
  mkdir -p "/home/tobi/earthpv_data/models/$name"
  [ -e "data/models/$name" ] || ln -s "/home/tobi/earthpv_data/models/$name" "data/models/$name"
  [ -f "$MARK/$marker" ] && { say "skip $marker (done)"; return 0; }
  # An oomd kill or a crash resumes from last.ckpt; a run that fails five times stops here.
  for attempt in 1 2 3 4 5; do
    say "start $marker (attempt $attempt)"
    gpu $MLPY -m earthpv.cli train --config "$config" >> "$LOG" 2>&1 && { echo 0 > "$MARK/$marker"; break; }
    say "$marker attempt $attempt failed rc=$?"; sleep 120
  done
  [ -f "$MARK/$marker" ] || { say "FAILED $marker after 5 attempts"; exit 1; }
  say "done $marker"
}
pick() {  # pick <run dir>: prints the final checkpoint, then the best val/mIoU epoch
  $MLPY - "$1" "$BUDGET" 2>>"$LOG" <<'EOF'
import glob, os, sys, torch
run, budget = sys.argv[1], int(sys.argv[2])
final, scores = None, {}
for last in glob.glob(os.path.join(run, "last*.ckpt")):  # never by mtime
    ck = torch.load(last, map_location="cpu", weights_only=False)
    if final is None or ck["global_step"] > final[1]:
        final = (last, ck["global_step"])
    for key, state in ck.get("callbacks", {}).items():
        if key.startswith("ModelCheckpoint"):
            for path, score in state.get("best_k_models", {}).items():
                if os.path.exists(path):
                    scores[path] = float(score)
if final is None or final[1] != budget:
    sys.exit(f"{run}: final checkpoint at step {final and final[1]}, expected {budget}")
best = max(scores, key=scores.get)
print(final[0]); print(best)
print(f"{run}: final {os.path.basename(final[0])} step {final[1]}; best val/mIoU "
      f"{os.path.basename(best)} {scores[best]:.4f}", file=sys.stderr)
EOF
}
compare() {  # compare <marker> <name> <--ckpt args...>
  local marker=$1 name=$2; shift 2
  # Thresholds reach far below 0.3 because a more precise model matches v14's pixel precision
  # only there (v18 needed 0.0003), and above it for a less precise one.
  step "$marker" gpu $MLPY scripts/compare_backbones.py --name "$name" "$@" \
    --aois south_africa france germany pakistan punjab gujarat poland vietnam india morocco egypt \
    --match-aois south_africa france germany pakistan punjab gujarat \
    --thresholds 0.0003 0.001 0.003 0.01 0.03 0.05 0.1 0.15 0.2 0.25 0.3 0.4 0.5 0.6 0.7 0.8
}

train train_seed1 configs/terramind_pv_v22_recipe_south_africa.yaml v22_recipe_south_africa
mapfile -t A < <(pick data/models/v22_recipe_south_africa)
[ "${#A[@]}" -eq 2 ] || { say "FAILED pick seed 1"; exit 1; }
say "seed 1: final ${A[0]}, best val/mIoU ${A[1]}"
compare compare_seed1 v22_recipe_seed1_vs_v14 --ckpt v14=$V14 --ckpt v14e49=$V14E49 \
  --ckpt "v22s1=${A[0]}" --ckpt "v22s1best=${A[1]}"

train train_seed2 configs/terramind_pv_v22_recipe_south_africa_seed2.yaml v22_recipe_south_africa_seed2
mapfile -t B < <(pick data/models/v22_recipe_south_africa_seed2)
[ "${#B[@]}" -eq 2 ] || { say "FAILED pick seed 2"; exit 1; }
say "seed 2: final ${B[0]}, best val/mIoU ${B[1]}"
compare compare_all v22_recipe_vs_v14 --ckpt v14=$V14 --ckpt v14e49=$V14E49 \
  --ckpt "v22s1=${A[0]}" --ckpt "v22s2=${B[0]}" --ckpt "v22s1best=${A[1]}" --ckpt "v22s2best=${B[1]}"

say "V22 DONE: results/backbone_compare/v22_recipe_vs_v14/"

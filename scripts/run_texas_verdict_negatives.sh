#!/usr/bin/env bash
# v47: do the review's NOT-SOLAR verdicts, as training negatives, cut Texas's false alarms
# without costing recall? (scripts/verdict_hard_negatives.py holds the design and the
# decision rule, fixed before the runs.) Two retrains of v39's recipe with one seed:
#   v47c  v39's corpus alone (the control: every verdict outline was drawn by v39, so any
#         retrain misses some by chance);
#   v47   the same plus the train half of the verdict negatives, at a Texas chip's weight.
# Each is picked as Texas's own model was (pick_checkpoint_by_recall.py --average-best-last,
# records in results/verdict_negatives/texas/, never results/texas_checkpoint_pick.json),
# then scored three ways:
#   1. compare_backbones.py on every corpus AOI's holdout: installation recall at matched
#      pixel precision, paired (do the negatives cost recall?), plus the held-out verdict
#      chips' false-positive pixels;
#   2. verdict_hard_negatives.py score: per held-out not-solar outline and per judged-solar
#      outline, detected or not at matched precision, and the decision.
# Nothing here touches Texas's published outputs. Bulk outputs go to moreaidata (/home is full).
#
#   systemd-run --user --collect --unit=earthpv-texas-v47 -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_texas_verdict_negatives.sh
#
# Resumable: every step leaves a marker in data/texas_v47_markers/, and training continues
# from its own last.ckpt (`resume: true`). GPU steps take run_country_compute.sh's lock.
set -u
cd "$(dirname "$0")/.."

PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
MARK=data/texas_v47_markers
LOG=data/texas_v47.log
GPU_LOCK=data/.gpu.lock
STORE=/run/media/tobi/moreaidata/earthpv
V39=/home/tobi/earthpv_data/models/v39_combined_texas/terramind-pv-epoch=36-step=67451.ckpt
OUT=results/verdict_negatives/texas
mkdir -p "$MARK" "$OUT"

say() { echo "$(date '+%F %T') V47: $*" | tee -a "$LOG"; }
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

for tag in v47c_texas_control v47_texas_verdictneg; do
  mkdir -p "$STORE/models/$tag"
  [ -e "data/models/$tag" ] || ln -s "$STORE/models/$tag" "data/models/$tag"
done

# The verdict chips (CPU; scripts/verdict_hard_negatives.py chips), if not cut yet.
[ -s data/chips/texas_verdict_neg/index.parquet ] && [ ! -f "$MARK/chips" ] && echo 0 > "$MARK/chips"
step chips $PY scripts/verdict_hard_negatives.py chips --aoi texas --store "$STORE/chips"

# v39's corpus file as trained, plus the train half at a Texas chip's repetition; the rest
# of the verdict chips -> test.
step corpus $PY - <<'EOF'
from pathlib import Path
import pandas as pd
base = pd.read_parquet("data/chips/combined_texas/index.parquet")
tx = base[(base.aoi == "texas") & (base.split == "train")]
rep = max(1, round(len(tx) / tx.chip_id.nunique()))
vn = pd.read_parquet("data/chips/texas_verdict_neg/index.parquet").assign(aoi="texas_verdict_neg")
train = vn[vn.split == "train"]
test = vn[vn.split != "train"].assign(split="test")
out = pd.concat([base, *([train] * rep), test], ignore_index=True)
dest = Path("data/chips/combined_texas_verdictneg/index.parquet")
dest.parent.mkdir(parents=True, exist_ok=True)
out.to_parquet(dest)
print(f"Texas chips repeat {rep}x in v39's corpus; verdict negatives: {len(train)} chips x {rep}")
print(out.groupby(["aoi", "split"]).size().to_string())
EOF

train() {  # train <tag>: an oomd kill or a crash resumes from last.ckpt; five tries
  local tag=$1
  [ -f "$MARK/train_$tag" ] && { say "skip train_$tag (done)"; return 0; }
  for attempt in 1 2 3 4 5; do
    say "start train $tag (attempt $attempt)"
    gpu $MLPY -m earthpv.cli train --config "configs/terramind_pv_$tag.yaml" >> "$LOG" 2>&1 \
      && { echo 0 > "$MARK/train_$tag"; say "done train $tag"; return 0; }
    say "train $tag attempt $attempt failed rc=$?"; sleep 120
  done
  say "FAILED train $tag after 5 attempts"; exit 1
}
pick() {  # pick <tag>: Texas's own rule, its record kept apart from the country's
  local tag=$1
  if [ ! -s "$MARK/pick_$tag" ]; then
    local picked
    picked=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi texas --run-dir "data/models/$tag" \
               --average-best-last --out "$OUT/${tag}_pick.json" 2>>"$LOG" | tail -2)
    if [ ! -f "$(echo "$picked" | sed -n 1p)" ]; then
      say "pick_checkpoint_by_recall.py failed for $tag; falling back to the val/mIoU pick" >&2
      picked="$($MLPY scripts/pick_best_checkpoint.py "data/models/$tag" 2>>"$LOG" | head -1)
0.3"
    fi
    echo "$picked" > "$MARK/pick_$tag"; say "pick $tag: $(echo "$picked" | tr '\n' ' ')" >&2
  fi
  sed -n 1p "$MARK/pick_$tag"
}

train v47c_texas_control
train v47_texas_verdictneg
CONTROL=$(pick v47c_texas_control)
TREATED=$(pick v47_texas_verdictneg)

step compare gpu $MLPY scripts/compare_backbones.py --name texas_v47_verdictneg \
  --ckpt v47c=$CONTROL --ckpt v47=$TREATED --ckpt v39=$V39 \
  --aois texas texas_verdict_neg@texas france germany pakistan punjab gujarat \
  --match-aois texas france germany pakistan punjab gujarat \
  --thresholds 0.2 0.3 0.4 0.5 0.6 0.7 0.8 0.9 0.95 0.97

step score gpu $MLPY scripts/verdict_hard_negatives.py score --aoi texas \
  --compare results/backbone_compare/texas_v47_verdictneg/summary.json \
  --ckpt v47c=$CONTROL --ckpt v47=$TREATED --ckpt v39=$V39
say "V47 DONE: $OUT/decision.json, results/backbone_compare/texas_v47_verdictneg/summary.json"

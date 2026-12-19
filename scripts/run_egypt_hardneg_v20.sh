#!/usr/bin/env bash
# v20: v12's Egypt corpus plus Egypt's OSM swimming-pool and wastewater hard negatives
# (open question 19), scored against v12 three ways:
#   1. compare_backbones.py on every corpus AOI's holdout: installation recall at matched
#      pixel precision, paired per installation (do the negatives cost recall?);
#   2. the same script on the 175 hard-negative chips inside the Cairo holdout, which this
#      corpus marks `test` so they neither train nor pick the epoch (false-positive pixels);
#   3. a national inference into data/predictions_v20_egypt, exported like the published run,
#      and the leads each OSM class still explains (osm-hard-negatives' summary).
# Nothing here touches Egypt's published outputs.
#
#   systemd-run --user --collect --unit=earthpv-egypt-v20 -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_egypt_hardneg_v20.sh
#
# Resumable: every step leaves a marker in data/egypt_v20_markers/, and train continues from
# its own last.ckpt (`resume: true`). GPU steps take run_country_compute.sh's lock, and the
# run first lets Namibia's chain (another session's) finish its GPU steps.
set -u
cd "$(dirname "$0")/.."

PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
MARK=data/egypt_v20_markers
LOG=data/egypt_v20.log
GPU_LOCK=data/.gpu.lock
CONFIG=configs/terramind_pv_v20_egypt_hardneg.yaml
MODELS=data/models/v20_combined_egypt_hardneg
V12=data/models/v12_combined_egypt/terramind-pv-epoch=16-step=25755.ckpt
PRED=data/predictions_v20_egypt
PBF=/home/tobi/earthpv_data/geofabrik/egypt/egypt-261028.osm.pbf
WAIT_FOR_UNIT=earthpv-namibia-compute
WAIT_FOR_MARKER=data/namibia_pipeline_markers/infer_other
WAIT_MAX_S=172800
mkdir -p "$MARK"

say() { echo "$(date '+%F %T') V20: $*" | tee -a "$LOG"; }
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

# Bulk outputs on /home (CLAUDE.md), symlinked back like the other runs.
for d in "$MODELS:/home/tobi/earthpv_data/models/v20_combined_egypt_hardneg" \
         "$PRED:/home/tobi/earthpv_data/predictions_v20_egypt"; do
  link=${d%%:*}; target=${d#*:}
  mkdir -p "$target"; [ -e "$link" ] || ln -s "$target" "$link"
done

# v12's corpus file as trained, plus the hard negatives at 1x; their holdout chips -> test.
step corpus $PY - <<'EOF'
from pathlib import Path
import pandas as pd
base = pd.read_parquet("data/chips/combined_egypt/index.parquet")
hn = pd.read_parquet("data/chips/egypt_hard_neg/index.parquet").assign(aoi="egypt_hard_neg")
hn.loc[hn.split == "val", "split"] = "test"
out = pd.concat([base, hn], ignore_index=True)
dest = Path("data/chips/combined_egypt_hardneg/index.parquet")
dest.parent.mkdir(parents=True, exist_ok=True)
out.to_parquet(dest)
print(out.groupby(["aoi", "split"]).size().to_string())
EOF

if [ ! -f "$MARK/waited" ]; then
  waited=0
  while systemctl --user is-active --quiet "$WAIT_FOR_UNIT" && [ ! -f "$WAIT_FOR_MARKER" ] \
        && [ "$waited" -lt "$WAIT_MAX_S" ]; do
    say "waiting for $WAIT_FOR_UNIT to pass its GPU steps (${waited}s so far)"
    sleep 900; waited=$((waited + 900))
  done
  echo "$waited" > "$MARK/waited"
fi

# An oomd kill or a crash resumes from last.ckpt; a run that fails five times stops here.
if [ ! -f "$MARK/train" ]; then
  for attempt in 1 2 3 4 5; do
    say "start train (attempt $attempt)"
    gpu $MLPY -m earthpv.cli train --config $CONFIG >> "$LOG" 2>&1 && { echo 0 > "$MARK/train"; break; }
    say "train attempt $attempt failed rc=$?"; sleep 120
  done
  [ -f "$MARK/train" ] || { say "FAILED train after 5 attempts"; exit 1; }
  say "done train"
fi

if [ ! -s "$MARK/pick" ]; then
  BEST=$($MLPY scripts/pick_best_checkpoint.py $MODELS 2>>"$LOG" | head -1)
  [ -f "$BEST" ] || { say "FAILED pick: no checkpoint in $MODELS"; exit 1; }
  echo "$BEST" > "$MARK/pick"; say "best checkpoint: $BEST"
fi
BEST=$(cat "$MARK/pick")

step compare gpu $MLPY scripts/compare_backbones.py --name egypt_v20_hardneg_vs_v12 \
  --ckpt v12=$V12 --ckpt v20=$BEST \
  --aois egypt egypt_hard_neg@egypt france germany pakistan punjab gujarat \
  --match-aois egypt france germany pakistan punjab gujarat

step infer gpu $MLPY -m earthpv.cli infer --aoi egypt --checkpoint "$BEST" --out-dir $PRED
step postprocess $PY -m earthpv.cli postprocess --aoi egypt --pred-dir $PRED --threshold 0.3 \
  --building-buffer-m 500 --stream-buildings
step export $PY -m earthpv.cli export --aoi egypt --pred-dir $PRED --exclude-mapped \
  --min-distance-m 100
step leads_by_class $PY -m earthpv.cli osm-hard-negatives --aoi egypt --pbf $PBF \
  --pred-dir $PRED --out-dir $PRED
say "V20 DONE: results/backbone_compare/egypt_v20_hardneg_vs_v12/summary.json, $PRED/egypt/"

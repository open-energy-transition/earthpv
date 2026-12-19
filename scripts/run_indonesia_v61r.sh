#!/usr/bin/env bash
# Indonesia: v28 fine-tuned on v60r's corpus (v61r, 2026-11-26). See the config's header:
# the whole-cell comparison found the localized v48r worse than v28 everywhere, so this run
# starts from v28's weights instead of v48r's recipe. Uses the corpus scripts/run_indonesia_v60r.sh
# merged (data/chips/combined_indonesia_v60r). Train, pick by installation recall as the
# compute chain does, then infer the pick over the whole-cell sample for
# scripts/sheet_scan.py curve. Stops there: shipping changes a published atlas (owner's call).
# Markers data/indonesia_v61r_markers/, log data/indonesia_v61r.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=indonesia
LOG=data/indonesia_v61r.log
MARK=data/indonesia_v61r_markers
SCAN=data/sheet_scan/indonesia
CONFIG=configs/terramind_pv_v61r_resnet50_indonesia_ft28.yaml
MODEL_TAG=v61r_resnet50_indonesia_ft28
mkdir -p "$MARK"

say() { echo "$(date '+%F %T') V61R: $*" | tee -a "$LOG"; }
step() {
  local name=$1; shift
  [ -f "$MARK/$name" ] && { say "skip $name (done)"; return 0; }
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1; local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $name rc=$rc"; exit $rc; fi
  touch "$MARK/$name"; say "done $name"
}
gpu() { flock data/.gpu.lock "$@"; }

[ -s data/chips/combined_indonesia_v60r/index.parquet ] || { say "no corpus: run run_indonesia_v60r.sh to merge first"; exit 1; }
# The cosine must end with the sixth epoch (past T_max it climbs again): size it to the corpus.
step schedule $PY - "$CONFIG" <<'EOF'
import math, re, sys
import pandas as pd
cfg = sys.argv[1]
n = int((pd.read_parquet("data/chips/combined_indonesia_v60r/index.parquet").split == "train").sum())
per = math.ceil(n / 8) // 2  # batch 8, accumulate 2
s = open(cfg).read()
epochs = int(re.search(r"max_epochs: (\d+)", s).group(1))
warm = int(re.search(r"milestones: \[(\d+)\]", s).group(1))
s = re.sub(r"T_max: \d+", f"T_max: {epochs * per - warm}", s)
s = re.sub(r"# Stepped per optimizer step: .*", f"# Stepped per optimizer step: {n:,} train rows / batch 8 / accumulation 2 = {per:,} an epoch.", s)
s = re.sub(r"epochs \(\d[\d,]* optimizer steps an epoch\)", f"epochs ({per:,} optimizer steps an epoch)", s)
open(cfg, "w").write(s)
print(f"{n} train rows, {per} steps an epoch, T_max {epochs * per - warm}")
EOF
step train gpu $MLPY -m earthpv.cli train --config $CONFIG
if [ ! -s "$MARK/pick" ]; then
  say "start pick"
  PICKED=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI --run-dir data/models/$MODEL_TAG \
             --average-best-last --out results/indonesia_v61r_checkpoint_pick.json 2>>"$LOG" | tail -2)
  [ -f "$(echo "$PICKED" | sed -n 1p)" ] || { say "FAILED pick"; exit 1; }
  echo "$PICKED" > "$MARK/pick"; say "picked $(echo "$PICKED" | tr '\n' ' ')"
fi
PICK=$(sed -n 1p "$MARK/pick")
step sample_cells bash -c "sort -u $SCAN/cells.txt $SCAN/cells_newmapped.txt > $SCAN/cells_all.txt && paste -sd, $SCAN/cells_all.txt > $SCAN/cells_all.csv"
step infer gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$PICK" --out-dir $SCAN/v61r \
  --tiles "$(cat $SCAN/cells_all.csv)"
# v28 itself was never run on the 16 extra cells of the new mappings (the sample used its
# published rasters); its published rasters cover every cell, so nothing to do for it.
say "V61R DONE: $PICK at $(sed -n 2p "$MARK/pick")"

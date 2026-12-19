#!/usr/bin/env bash
# Does a ResNet find arrays below 400 m2 better when it is trained on them? (owner, 2026-11-12)
#
# v24 asked this of TerraMind and the answer was no: at v16's pixel precision it found no
# more of Pakistan's small rooftop arrays. v28 (ResNet-50 from SSL4EO-S12, a UNet from the
# 20 m stem) finds arrays of 400-1,000 m2 that TerraMind misses, so the question is asked again
# of the ResNet, on the same corpus, recipe and splits, as a 2 x 2:
#
#                  arrays < 400 m2 ignore              arrays of 100-400 m2 trained as PV
#   TerraMind Tiny v16 (shipped for Pakistan)           v24 (rejected 2026-11-01)
#   ResNet-50      v42 (configs/..._v42_resnet50_...)    v43 (configs/..._v43_..._floor100)
#
# v42 and v43 differ only in their masks (scripts/lower_floor_corpus.py: Pakistan's 4,048
# mapped train arrays of 100-400 m2 burned as PV; below 100 m2, and every array touching a
# calibration area, stay ignore, so the areas are a clean test for all four). Each run keeps
# its two best val/mIoU epochs: the best (v42, v43) is the one a country run would ship, the
# second (v42b, v43b) shows how far epoch choice alone moves the result, as in v24.
#
# RULE, fixed before any result: the ResNet trained on small arrays is better below 400 m2
# when v43, at v42's pixel precision in the calibration areas (small_array_eval.py's matched
# threshold), finds more rooftop arrays of 100-400 m2 there (exact McNemar p < 0.05), does not
# find fewer on the holdout chips at v42's precision there, and keeps its small-object
# precision in the areas within 0.05 of v42's. Reported beside it, outside the rule: the same
# against v16 and v24 at v16's precision (is the ResNet better than TerraMind down there at
# all), recall below 100 m2, recall of ISOLATED arrays by size (scripts/isolated_small_recall.py)
# and arrays of 400 m2 and up on Pakistan's holdouts (scripts/compare_backbones.py).
# v28 (zero-shot for Pakistan's fresh chips; trained on the July Pakistan chips) is read too.
#
#   systemd-run --user --collect --unit=earthpv-resnet-floor100 -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=20G -p Restart=on-abnormal \
#     bash scripts/run_resnet_floor100.sh
#
# Resumable: markers in data/resnet_floor100_markers/, log data/resnet_floor100.log, last line
# "RESNET FLOOR100 DONE". GPU steps queue on data/.gpu.lock (not first come first served).
# Checkpoints and rasters on /run/media/tobi/moreaidata (data/models/v4{2,3}_* link there).
set -uo pipefail
cd "$(dirname "$0")/.."

MLPY=.pixi/envs/ml/bin/python
PY=.pixi/envs/default/bin/python
MARK=data/resnet_floor100_markers
LOG=data/resnet_floor100.log
GPU_LOCK=data/.gpu.lock
E=/home/tobi/earthpv_data/small_array_eval          # v24's cache: chip set, area cells, v16/v24
R=/run/media/tobi/moreaidata/earthpv/small_array_eval_resnet
V16=/home/tobi/earthpv_data/models/v16_combined_pakistan/terramind-pv-epoch=30-step=65348.ckpt
V16_RASTERS=/home/tobi/earthpv_data/seg_v16_pakistan/pakistan/prob
V24=$(cat data/v24_floor100_markers/v24_best 2>/dev/null)
V24_RASTERS=$E/rasters/v24/pakistan/prob
V28=data/models/v28_resnet50_south_africa/last.ckpt
V28_RASTERS=/home/tobi/earthpv_data/predictions_v28/pakistan/prob
CFG42=configs/terramind_pv_v42_resnet50_pakistan.yaml
CFG43=configs/terramind_pv_v43_resnet50_pakistan_floor100.yaml
mkdir -p "$MARK" "$R"
export PYTHONUNBUFFERED=1
export GDAL_CACHEMAX=128

say() { echo "$(date '+%F %T') FLOOR100: $*" >> "$LOG"; }
trap 'exit 143' TERM INT
gpu() { flock "$GPU_LOCK" "$@"; }
step() {  # step <marker> <command...>
  local m="$MARK/$1"; shift
  if [ -f "$m" ]; then say "skip $(basename "$m") (done)"; return 0; fi
  say "start $(basename "$m"): $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $(basename "$m") rc=$rc"; exit $rc; fi
  say "done $(basename "$m")"; echo "$rc" > "$m"
}
pick() {  # pick <run dir> <out var prefix>: best val/mIoU epoch, then the other saved one
  local best other
  best=$($MLPY scripts/pick_best_checkpoint.py "$1" 2>/dev/null | tail -1)
  [ -f "$best" ] || { say "pick_best_checkpoint gave no file for $1: $best"; exit 1; }
  other=$(ls -t "$1"/*-epoch=*.ckpt | grep -vF "$(basename "$best")" | head -1)
  [ -f "$other" ] || { say "no second checkpoint in $1"; exit 1; }
  printf '%s\n%s\n' "$best" "$other"
}

if [ ! -f "$V24" ]; then  # v24's eval recorded its picks only in its log
  V24=$(grep -o 'v24 best [^,]*' /home/tobi/earthpv_data/models/v24_eval.log | tail -1 \
        | sed 's/^v24 best //')
fi
[ -f "$V24" ] || { say "cannot find v24's checkpoint"; exit 1; }
[ -d "$V24_RASTERS" ] && [ -d "$V16_RASTERS" ] && [ -d "$V28_RASTERS" ] \
  || { say "missing reference rasters"; exit 1; }
say "start (v16 $V16, v24 $V24, v28 $V28)"

# v43 first: the arm the question is about.
step train_v43 gpu $MLPY -m earthpv.cli train --config "$CFG43"
step train_v42 gpu $MLPY -m earthpv.cli train --config "$CFG42"
mapfile -t P43 < <(pick data/models/v43_resnet50_pakistan_floor100)
mapfile -t P42 < <(pick data/models/v42_resnet50_pakistan)
say "v43 ${P43[0]} / ${P43[1]}; v42 ${P42[0]} / ${P42[1]}"
printf '%s\n' "${P43[@]}" > "$MARK/v43_picks.txt"
printf '%s\n' "${P42[@]}" > "$MARK/v42_picks.txt"

step chip_infer gpu $MLPY scripts/small_array_eval.py chip-infer \
  --ckpt "v42=${P42[0]}" --ckpt "v42b=${P42[1]}" --ckpt "v43=${P43[0]}" --ckpt "v43b=${P43[1]}" \
  --ckpt "v28=$V28"
CELLS=$(paste -sd, "$E/area_cells.txt")
for tag in v42 v42b v43 v43b; do
  case $tag in v42) ck=${P42[0]};; v42b) ck=${P42[1]};; v43) ck=${P43[0]};; v43b) ck=${P43[1]};; esac
  step "infer_$tag" gpu $MLPY -m earthpv.cli infer --aoi pakistan --checkpoint "$ck" \
    --out-dir "$R/rasters/$tag" --tiles "$CELLS"
done
RAS=(--rasters "v42=$R/rasters/v42/pakistan/prob" --rasters "v42b=$R/rasters/v42b/pakistan/prob"
     --rasters "v43=$R/rasters/v43/pakistan/prob" --rasters "v43b=$R/rasters/v43b/pakistan/prob"
     --rasters "v16=$V16_RASTERS" --rasters "v24=$V24_RASTERS" --rasters "v28=$V28_RASTERS")
# The rule: v43 against v42, at v42's precision.
step score_vs_v42 $PY scripts/small_array_eval.py score --name resnet_floor100_v43_vs_v42 \
  --ckpt "v42=${P42[0]}" --ckpt "v42b=${P42[1]}" --ckpt "v43=${P43[0]}" --ckpt "v43b=${P43[1]}" \
  "${RAS[@]}"
# Beside it: both ResNets against TerraMind, at v16's precision.
step score_vs_v16 $PY scripts/small_array_eval.py score --name resnet_floor100_vs_v16 \
  --ckpt "v16=$V16" --ckpt "v24=$V24" --ckpt "v42=${P42[0]}" --ckpt "v43=${P43[0]}" \
  --ckpt "v28=$V28" "${RAS[@]}"
# Isolated arrays, every model at the production 0.3 and at its matched threshold vs v42.
THR=$($PY - <<'PYEOF'
import json
s = json.load(open("results/small_array_eval/resnet_floor100_v43_vs_v42/summary.json"))
ops = s["sets"]["areas"]["operating_points"]
print(" ".join(f"--threshold {k}={v['thr']}" for k, v in ops.items()))
PYEOF
)
step isolated_03 $PY scripts/isolated_small_recall.py areas --name isolated_resnet_floor100 \
  --rasters "v42=$R/rasters/v42/pakistan/prob" --rasters "v43=$R/rasters/v43/pakistan/prob" \
  --rasters "v42b=$R/rasters/v42b/pakistan/prob" --rasters "v43b=$R/rasters/v43b/pakistan/prob" \
  --rasters "v16=$V16_RASTERS" --rasters "v24=$V24_RASTERS" --rasters "v28=$V28_RASTERS"
# shellcheck disable=SC2086
step isolated_matched $PY scripts/isolated_small_recall.py areas \
  --name isolated_resnet_floor100_matched_v42 \
  --rasters "v42=$R/rasters/v42/pakistan/prob" --rasters "v43=$R/rasters/v43/pakistan/prob" \
  --rasters "v42b=$R/rasters/v42b/pakistan/prob" --rasters "v43b=$R/rasters/v43b/pakistan/prob" \
  $THR
# Arrays of 400 m2 and up on Pakistan's holdouts, as v16 was shipped and v24 was read.
step compare gpu $MLPY scripts/compare_backbones.py --name resnet_floor100_vs_v16 \
  --ckpt "v16=$V16" --ckpt "v24=$V24" --ckpt "v42=${P42[0]}" --ckpt "v42b=${P42[1]}" \
  --ckpt "v43=${P43[0]}" --ckpt "v43b=${P43[1]}" \
  --aois pakistan_fresh@pakistan pakistan punjab --match-aois pakistan_fresh pakistan punjab
say "RESNET FLOOR100 DONE: results/small_array_eval/{resnet_floor100_v43_vs_v42,resnet_floor100_vs_v16,isolated_resnet_floor100*}/ results/backbone_compare/resnet_floor100_vs_v16/"

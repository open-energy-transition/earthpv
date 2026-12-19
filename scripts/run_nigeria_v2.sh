#!/usr/bin/env bash
# Nigeria v2 (owner, 2026-11-14: "do a fresh Nigeria run, trying to fill the significant gap
# compared to the Ember import data"). The published page (v5_combined_france zero-shot,
# Verified 90.2 / Best 157.3 MWp) was drawn in September from labels pulled 2026-09-15/23 by a
# checkpoint that never saw Nigeria. Since then v28 (ResNet-50) became the released model and a
# ResNet localized on a country's own labels beat both localized TerraMind and v28 zero-shot
# in Denmark, California and Texas (results/fair_score/resnet_local/). This run:
#
#   1. a fresh national Overpass pull (data/labels/nigeria_20261114/, staged), solar thermal
#      dropped, installed as data/labels/nigeria_overpass_solar_pull20261114.parquet: the
#      suffix sorts after nigeria_overpass_solar_FROZEN_20260915_eval.parquet, so chips,
#      evaluate and fair_score (chips._newest_overpass_path) read the new pull. The undated
#      September file and the frozen file are left untouched, so the published page's inputs
#      do not move.
#   2. a geographic holdout from the new label map (scripts/pick_val_region.py --labels).
#   3. chips (the September chip set copied to data/chips/nigeria_PRE_20261114; its masks
#      removed first, because chips reuse an existing image+mask pair and the old masks were
#      burned from the old labels), the one-cell val buffer, merge onto v28's corpus
#      (v5's + South Africa) with Nigeria repeated to ~a quarter.
#   4. a localized ResNet-50 (v45r_resnet50_nigeria): Texas's localized-ResNet config with
#      Nigeria's corpus, so the recipe is the one that won three of three side-car tests.
#   5. pick by installation recall at matched precision; the owner's ship rule against the
#      published v5 (compare_local_vs_v5.py, tie to the localized model); fair_score of
#      localized ResNet, v28 zero-shot and v5 on the holdout at v5's precision (report).
#   6. national inference with the winner into data/predictions_nigeria_20261114 (moreaidata),
#      postprocess, export. Stops there ("SEG DONE"): verdict porting, the review pages,
#      calibration, density and the atlas are done by hand in staging (nothing is published).
#
#   systemd-run --user --collect --unit=earthpv-nigeria-v2 -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=16G -p Restart=on-abnormal \
#     bash scripts/run_nigeria_v2.sh
#
# Markers data/nigeria_v2_markers/, log data/nigeria_v2.log. GPU steps take data/.gpu.lock.
set -uo pipefail
cd "$(dirname "$0")/.."
AOI=nigeria
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
MARK=data/nigeria_v2_markers
LOG=data/nigeria_v2.log
GPU_LOCK=data/.gpu.lock
STAGE=data/labels/nigeria_20261114
LABELS=data/labels/nigeria_overpass_solar_pull20261114.parquet
TAG=v45r_resnet50_nigeria
CONFIG=configs/terramind_pv_$TAG.yaml
SRC_CONFIG=configs/terramind_pv_v39r_resnet50_texas.yaml
V28=data/models/v28_resnet50_south_africa/last.ckpt
V5=data/models/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
BULK=/run/media/tobi/moreaidata/earthpv
PRED=data/predictions_nigeria_20261114
OUT=results/nigeria_v2
BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
mkdir -p "$MARK" "$OUT"
export PYTHONUNBUFFERED=1 GDAL_CACHEMAX=128

say() { echo "$(date '+%F %T') NIGERIA-V2: $*" | tee -a "$LOG"; }
trap 'exit 143' TERM INT
gpu() { flock "$GPU_LOCK" "$@"; }
step() {  # step <marker> <command...>: once, marker on success, stop the run on failure
  local name=$1; shift
  if [ -e "$MARK/$name" ]; then return 0; fi
  say "start $name"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $name rc=$rc"; exit 1; fi
  touch "$MARK/$name"; say "done $name"
}

# ---- 1. labels ------------------------------------------------------------------------------
if [ ! -e "$MARK/labels" ]; then
  while systemctl --user is-active --quiet earthpv-nigeria-labels-v2; do sleep 300; done
  [ -s "$STAGE/nigeria_overpass_solar.parquet" ] || { say "FAILED labels: no staged pull in $STAGE (see $STAGE/pull.log)"; exit 1; }
  touch "$MARK/labels"; say "staged pull present: $STAGE/nigeria_overpass_solar.parquet"
fi
if [ ! -e "$MARK/thermal_labels" ]; then
  ok=0
  for i in 1 2 3 4; do
    if $PY scripts/drop_solar_thermal.py --aoi $AOI --labels-dir "$STAGE" >> "$LOG" 2>&1; then ok=1; break; fi
    say "solar-thermal check attempt $i failed (Overpass?); retrying in 10 min"; sleep 600
  done
  [ $ok = 1 ] || say "solar-thermal check never succeeded: labels kept as pulled (Nigeria held no thermal in September)"
  touch "$MARK/thermal_labels"
fi
if [ ! -e "$MARK/install_labels" ]; then
  cp -p "$STAGE/nigeria_overpass_solar.parquet" "$LABELS"
  picked=$($PY -c "
from pathlib import Path
from earthpv.chips import _newest_overpass_path
print(_newest_overpass_path('$AOI', Path('data/labels')))")
  [ "$(realpath "$picked")" = "$(realpath "$LABELS")" ] || { say "FAILED install_labels: chips would read $picked"; exit 1; }
  $PY -c "
import geopandas as gpd
o = gpd.read_parquet('data/labels/nigeria_overpass_solar.parquet'); n = gpd.read_parquet('$LABELS')
print(f'labels: September {len(o)} features ({(o.area_m2 >= 400).sum()} >= 400 m2), now {len(n)} ({(n.area_m2 >= 400).sum()} >= 400 m2)')" | tee -a "$LOG"
  touch "$MARK/install_labels"
fi

# ---- 2. holdout -----------------------------------------------------------------------------
if ! $PY -c "
from earthpv.config import Settings
import sys; sys.exit(0 if Settings.load().aois['$AOI'].get('val_tiles') else 1)"; then
  step val_pick $PY scripts/pick_val_region.py --aoi $AOI --labels "$LABELS" --write
fi

# ---- 3. chips -------------------------------------------------------------------------------
if [ ! -e "$MARK/chips_aside" ]; then
  if [ -d data/chips/$AOI ] && [ ! -e data/chips/${AOI}_PRE_20261114 ]; then
    cp -a data/chips/$AOI data/chips/${AOI}_PRE_20261114 || { say "FAILED chips_aside"; exit 1; }
  fi
  rm -rf data/chips/$AOI/masks
  touch "$MARK/chips_aside"; say "September chips kept in data/chips/${AOI}_PRE_20261114; old masks removed"
fi
step chips $PY -m earthpv.cli chips --aoi $AOI
step val_buffer $PY scripts/mark_val_buffer.py --aoi $AOI
if [ ! -f "$MARK/chips_checked" ]; then
  read -r NTRAIN NVAL NPOS < <($PY -c "
import pandas as pd
d = pd.read_parquet('data/chips/$AOI/index.parquet')
print(int((d.split=='train').sum()), int((d.split=='val').sum()), int((d.pv_pixels>0).sum()))")
  say "chips: $NTRAIN train, $NVAL val, $NPOS with PV"
  if [ "${NVAL:-0}" -lt 8 ] || [ "${NTRAIN:-0}" -lt 50 ]; then
    say "FAILED chips_checked: too few chips to train/score (train $NTRAIN, val $NVAL)"; exit 1
  fi
  echo "$NTRAIN $NVAL $NPOS" > "$MARK/chips_checked"
fi
read -r NTRAIN NVAL NPOS < "$MARK/chips_checked"
REPEAT=$($PY -c "print(max(1, min(8, round(7000 / max(1, $NTRAIN)))))")
step merge $PY scripts/merge_chip_index.py --out data/chips/combined_$AOI/index.parquet \
  $BASE_CORPUS $AOI:$REPEAT

# ---- 4. localized ResNet --------------------------------------------------------------------
if [ ! -f "$CONFIG" ]; then
  $PY - "$SRC_CONFIG" "$CONFIG" "$TAG" "$REPEAT" "$BASE_CORPUS" <<'PYEOF' >> "$LOG" 2>&1 || { say "FAILED: could not write $CONFIG"; exit 1; }
import sys, yaml
src, out, tag, rep, base = sys.argv[1:]
cfg = yaml.safe_load(open(src))
cfg["data"]["index_path"] = "data/chips/combined_nigeria/index.parquet"
cfg["checkpoint_dir"] = f"data/models/{tag}"
cfg["resume"] = True
head = f"""# Nigeria v2 (2026-11-14, scripts/run_nigeria_v2.sh): the localized-ResNet recipe of
# {src} (ResNet-50 pretrained on SSL4EO-S12 by MoCo, plain UNet over all five stages,
# constant lr 1e-4, patience 8, snapshots), which beat localized TerraMind and v28 zero-shot in
# Denmark, California and Texas. Corpus = v28's ({base}) plus Nigeria's own
# chips from the 2026-11-14 pull, train rows x{rep}. Holdout: Nigeria's val_tiles (configs/aoi.yaml).
"""
open(out, "w").write(head + yaml.safe_dump(cfg, sort_keys=False))
PYEOF
  say "wrote $CONFIG"
fi
mkdir -p "$BULK/models/$TAG"
[ -e data/models/$TAG ] || ln -s "$BULK/models/$TAG" data/models/$TAG
step train gpu $MLPY -m earthpv.cli train --config "$CONFIG"

# ---- 5. pick, decide, report ----------------------------------------------------------------
if [ ! -s "$MARK/pick" ]; then
  say "start pick"
  PICKED=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI --run-dir data/models/$TAG \
             --average-best-last --out "$OUT/checkpoint_pick.json" 2>>"$LOG" | tail -2)
  if [ ! -f "$(echo "$PICKED" | sed -n 1p)" ]; then
    say "pick_checkpoint_by_recall.py failed; falling back to the val/mIoU pick at 0.3"
    PICKED="$($MLPY scripts/pick_best_checkpoint.py data/models/$TAG 2>>"$LOG" | head -1)
0.3"
  fi
  [ -f "$(echo "$PICKED" | sed -n 1p)" ] || { say "FAILED pick: no checkpoint in data/models/$TAG"; exit 1; }
  echo "$PICKED" > "$MARK/pick"; say "picked $(echo "$PICKED" | sed -n 1p) at $(echo "$PICKED" | sed -n 2p)"
fi
LOCAL=$(sed -n 1p "$MARK/pick"); LTHR=$(sed -n 2p "$MARK/pick"); LTHR=${LTHR:-0.3}

if [ ! -s "$MARK/decide" ]; then
  say "start decide: $LOCAL vs v5 on the Nigeria holdout (owner's ship rule)"
  DECIDED=$(gpu $MLPY scripts/compare_local_vs_v5.py --aoi $AOI --local "$LOCAL" \
              --local-threshold "$LTHR" --v5 "$V5" --out "$OUT/checkpoint_decision.json" \
              2>>"$LOG" | tee -a "$LOG" | tail -2)
  CHOSEN=$(echo "$DECIDED" | sed -n 1p)
  [ -f "$CHOSEN" ] || { say "FAILED decide: no checkpoint returned"; exit 1; }
  echo "$DECIDED" > "$MARK/decide"; say "decide: $CHOSEN at $(echo "$DECIDED" | sed -n 2p)"
fi
CHOSEN=$(sed -n 1p "$MARK/decide"); THR=$(sed -n 2p "$MARK/decide"); THR=${THR:-0.3}

# The three-way table (report only): v5 first, so precision is matched to the published model.
CK=(--ckpt "v5=$V5" --ckpt "resnet_local=$LOCAL" --ckpt "v28=$V28")
if [ ! -e "$MARK/fair_score" ]; then
  if $PY scripts/fair_score.py prep --aois $AOI >> "$LOG" 2>&1 \
     && gpu $MLPY scripts/fair_score.py infer "${CK[@]}" --aois $AOI >> "$LOG" 2>&1 \
     && $PY scripts/fair_score.py score --mean logit --name nigeria_v2 "${CK[@]}" \
          --aois $AOI --match-aois $AOI --threshold 0.3 >> "$LOG" 2>&1; then
    touch "$MARK/fair_score"; say "fair_score: results/fair_score/nigeria_v2/"
  else
    say "fair_score failed (report only, non-fatal)"
  fi
fi

# ---- 6. national inference and the segmentation outputs -------------------------------------
mkdir -p "$BULK/predictions/nigeria_20261114"
[ -e "$PRED" ] || ln -s "$BULK/predictions/nigeria_20261114" "$PRED"
step infer gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CHOSEN" --out-dir "$PRED"
step postprocess $PY -m earthpv.cli postprocess --aoi $AOI --pred-dir "$PRED" --threshold "$THR" \
  --building-buffer-m 500 --stream-buildings
step export $PY -m earthpv.cli export --aoi $AOI --pred-dir "$PRED" --exclude-mapped --min-distance-m 100
say "SEG DONE: chosen $CHOSEN at $THR; outputs in $PRED/$AOI (next: verdict porting, review pages, calibration, density, atlas in staging)"

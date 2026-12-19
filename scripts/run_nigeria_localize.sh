#!/usr/bin/env bash
# Nigeria localisation: fresh labels -> chips -> hard negatives -> retrain -> re-infer.
#
# Run detached, as its own unit so nothing else's OOM can take it with it:
#   systemd-run --user --collect --unit=earthpv-nigeria-localize \
#     -p WorkingDirectory="$PWD" -p LimitNOFILE=65536:65536 -p MemoryMax=20G \
#     bash scripts/run_nigeria_localize.sh
#
# WHAT THIS IS, STATED HONESTLY. The v6 France experiment measured a 3,201-chip in-domain
# retrain landing worse than zero-shot, and Nigeria cannot reach v5's 17,059. This runs on
# the owner's explicit instruction with the evaluation built to DETECT that outcome: the
# pre-mapping OSM snapshot is frozen as the clean reference, because the fresh pull contains
# features mapped from v5's own leads and would flatter any successor of v5.
#
# The hard-negative half is the part that is not just "more positives". Nigeria's measured
# failure mode is precision (69.1% of v5 candidate area is above the merge cap), and
# `earthpv hard-negatives` is Pakistan's method: large VIDA buildings with no OSM solar
# nearby, confirmed by the model seeing nothing in BOTH the current composite and a 2022
# one, so a building that quietly gained PV since is excluded rather than taught as a
# negative.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=nigeria
V5=data/models/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
CONFIG=configs/terramind_pv_v8_nigeria.yaml
# PC PATIENCE. `hard-negatives` builds a 2022 composite per candidate cell, which is the
# same bandwidth-bound STAC work `compose` does, so it enters the SAME death spiral: the
# 60 s default is a single-cell number, every cell trips it, and each hand-off downloads
# the cell twice while the abandoned Planetary Computer attempt keeps reading. Measured
# here 2026-09-23: 378 cells at ~70 s/it with hand-offs already appearing, projecting 7+
# hours and degrading. See CLAUDE.md, "A restart loop's own watchdogs can LIVELOCK".
# Exported rather than passed per-step so a future edit cannot drop it.
export EARTHPV_PC_TIMEOUT_S=600

MARK=data/nigeria_localize_markers
LOG=data/nigeria_localize.log
mkdir -p "$MARK"
say() { echo "$(date '+%F %T') LOCALIZE: $*" | tee -a "$LOG"; }
step() {
  local name=$1; shift
  if [ -f "$MARK/$name" ]; then say "skip $name (done)"; return 0; fi
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  say "done $name rc=$rc"
  [ $rc -eq 0 ] || { say "FAILED at $name"; exit $rc; }
  touch "$MARK/$name"
}

# ---- 1. wait for the fresh label pull ------------------------------------------------
while systemctl --user is-active --quiet earthpv-nigeria-labels; do
  say "waiting for the Overpass pull"; sleep 120
done
[ -s data/labels/${AOI}_overpass_solar.parquet ] || { say "FAILED: no labels"; exit 1; }
[ -s data/labels/${AOI}_overpass_solar_FROZEN_20260915_eval.parquet ] || {
  say "FAILED: the frozen pre-mapping reference is missing -- without it this retrain"
  say "cannot be evaluated against anything the owner's own mapping did not touch."
  exit 1; }
$PY - <<'PYEOF' >> "$LOG" 2>&1
import geopandas as gpd
from earthpv.labels import geodesic_area_m2
for tag, p in (("frozen 2026-09-15", "data/labels/nigeria_overpass_solar_FROZEN_20260915_eval.parquet"),
               ("fresh", "data/labels/nigeria_overpass_solar.parquet")):
    d = gpd.read_parquet(p)
    poly = d[d.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    a = poly.geometry.map(geodesic_area_m2)
    print(f"{tag}: {len(d)} features, {len(poly)} polygons, "
          f"{(a >= 400).sum()} at or above 400 m2, median {a.median():.0f} m2")
PYEOF
say "label counts logged"

# ---- 2. chips from the fresh labels --------------------------------------------------
step chips $PY -m earthpv.cli chips --aoi $AOI

# ---- 3. hard negatives, Pakistan's method --------------------------------------------
# --limit 2000 rather than the 300 default: Pakistan's 300 produced 148 candidates and 105
# confirmed, and Nigeria needs a hard-negative block comparable to its positive block for
# the precision half to matter at all. The bi-temporal confirmation is what keeps this
# honest, and it costs a 2022 composite per candidate cell (network-bound).
step hardneg $MLPY -m earthpv.cli hard-negatives --aoi $AOI --checkpoint "$V5" \
    --compare-year 2022 --limit 2000 --workers 4
step hardneg_chips $PY -m earthpv.cli hard-negative-chips --aoi $AOI \
    --centers data/predictions/$AOI/hard_negatives_confirmed.parquet

# ---- 4. val holdout, then the merged corpus ------------------------------------------
step holdout $PY scripts/nigeria_val_holdout.py
step corpus $PY scripts/nigeria_build_corpus.py

# ---- 5. train ------------------------------------------------------------------------
step train $MLPY -m earthpv.cli train --config "$CONFIG"

BEST=$($MLPY scripts/pick_best_checkpoint.py data/models/v8_combined_nigeria 2>/dev/null | tail -1)
if [ -z "$BEST" ] || [ ! -f "$BEST" ]; then
  say "FAILED: pick_best_checkpoint found nothing in data/models/v8_combined_nigeria."
  say "Do NOT fall back to \`ls -t | head -1\`: save_top_k=2 means that returns the"
  say "SECOND-best checkpoint whenever the last improvement is not the argmax."
  exit 1
fi
say "best checkpoint: $BEST"

# ---- 6. re-infer, into its own tree so v5's predictions survive ----------------------
step infer_v8 $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$BEST" \
    --out-dir data/predictions_v8_nigeria
step postprocess_v8 $PY -m earthpv.cli postprocess --aoi $AOI \
    --pred-dir data/predictions_v8_nigeria --threshold 0.3

# ---- 7. score v5 against v8, on BOTH references --------------------------------------
# The frozen reference is the one that can falsify this retrain; the fresh one is reported
# beside it precisely so the gap between them is visible rather than averaged away.
for ref in FROZEN_20260915_eval ""; do
  if [ -z "$ref" ]; then
    labels=data/labels/${AOI}_overpass_solar.parquet; tag="fresh (contains lead-derived features)"
  else
    labels=data/labels/${AOI}_overpass_solar_${ref}.parquet; tag="frozen 2026-09-15 (clean)"
  fi
  say "scoring against $tag"
  $PY scripts/compare_checkpoints_vs_mapped.py --labels "$labels" \
    --model v5_combined_france:data/predictions_v5_nigeria/$AOI/candidates.parquet:data/predictions_v5_nigeria/$AOI/prob \
    --model v8_combined_nigeria:data/predictions_v8_nigeria/$AOI/candidates.parquet:data/predictions_v8_nigeria/$AOI/prob \
    >> "$LOG" 2>&1
done

say "ALL DONE -- v8 is NOT published. Read the frozen-reference table in $LOG first;"
say "if v8 does not beat v5 there, the v6 result has repeated and v5 stays production."

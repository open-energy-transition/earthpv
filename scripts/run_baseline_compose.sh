#!/usr/bin/env bash
# Step 3 of the 2026-11-05 model plan: an early-epoch layer (composite_3.tif, the same season
# about six years before composite_0, offset-harmonized) for the cells under the v14 corpus's
# chips, so a before/after segmentation model can be trained and scored against a single-epoch
# control on the same chips. Cell lists: scripts/baseline_epoch_cells.py.
# Jobs run in priority order: holdout cells, then Pakistan and South Africa training cells, then
# France's. One worker while Spain's compose holds the link, four once it is done. Each pass is
# capped by wall clock (compose degrades in long passes); a job ends when every listed cell has
# a composite_3, when compose walks its whole list, or after 3 passes without progress. Stops if
# /home falls under 40 GB free. Unit earthpv-baseline-compose, log data/baseline_compose.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
LOG=data/baseline_compose.log
CELLS=data/baseline_epoch/cells
ITER_S=${ITER_S:-3600}
say() { echo "$(date '+%F %T') BASE: $*" >> "$LOG"; }
window() {
  case $1 in
    south_africa) echo 2019-04-01:2019-09-30 ;;   # composite_0: 2026-04-01:2026-09-30
    france) echo 2018-05-01:2018-09-30 ;;         # composite_0: 2024-05-01:2024-09-30
    pakistan) echo 2019-11-01:2020-03-15 ;;       # composite_0: 2025-11-01:2026-03-15
  esac
}
n_done() { local n=0; while read -r c; do [ -e "data/composites/$1/composites/$c/composite_3.tif" ] && n=$((n+1)); done < "$2"; echo $n; }
JOBS="south_africa:val france:val pakistan:val pakistan:train south_africa:train france:train"
say "start jobs: $JOBS"
for job in $JOBS; do
  aoi=${job%%:*}; split=${job##*:}; f=$CELLS/${aoi}_${split}.txt
  total=$(grep -c . "$f"); prev=-1; stall=0
  while true; do
    free_gb=$(df --output=avail -BG /home | tail -1 | tr -dc 0-9)
    [ "$free_gb" -lt 5 ] && { say "STOP: /home has ${free_gb} GB free"; exit 1; }
    done_n=$(n_done "$aoi" "$f")
    say "$aoi $split: $done_n/$total cells (stall=$stall)"
    [ "$done_n" -ge "$total" ] && break
    if [ "$done_n" -le "$prev" ]; then stall=$((stall+1)); else stall=0; fi
    [ "$stall" -ge 3 ] && { say "$aoi $split: no progress 3 passes at $done_n, moving on"; break; }
    prev=$done_n
    if systemctl --user is-active --quiet earthpv-compose-spain; then w=1; else w=4; fi
    timeout -k 60 "$ITER_S" $PY -m earthpv.cli compose --aoi "$aoi" --index 3 \
      --window "$(window "$aoi")" --cells-file "$f" --harmonize-offset --min-buildings 1 \
      --workers "$w" >> "$LOG" 2>&1
    rc=$?
    say "$aoi $split: pass exit rc=$rc (workers $w)"
    [ "$rc" -eq 0 ] && break   # compose walked the whole list; the rest have no scenes
    sleep 15
  done
done
say "BASELINE COMPOSE DONE"

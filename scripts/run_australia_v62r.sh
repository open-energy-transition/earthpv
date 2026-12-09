#!/usr/bin/env bash
# Australia, run again (v62r, 2026-11-26; owner: "implement this fix you have suggested and rerun
# Australia. I also have mapped lots of new installations for Australia with the existing leads").
# Two things changed since the v46r/v28 run of 2026-11-22:
#   * the map: the owner mapped from that run's leads (changesets "#mapyourgrid EarthPV", the
#     latest closed 2026-11-26 12:00 UTC);
#   * panel rows mapped one way each are one installation (`osm_row_cluster_m: 5` in
#     configs/aoi.yaml, labels.group_installations): chips train them as PV, the ship rule counts
#     installations instead of rows, and ground rows are priced as panels (labels.row_traced).
#     Re-scoring the 2026-11-22 decision that way alone flips it: v46r ties v28 on recall >= 500 m2
#     (0.568 vs 0.552 of 259 installations, against 3,791 rows) and wins on pixel IoU.
#
# Labels come from Geofabrik's latest Australian extract (two days behind on 2026-11-26), brought
# up to CUTOFF with the planet's hourly diffs (osmium apply-changes), then scripts/labels_from_pbf.py:
# a 25 h Overpass pull with every mirror failing was the alternative. Then the compute chain of
# scripts/run_country_compute.sh with a new localized ResNet (v62r, v46r's recipe), up to and
# including the atlas. It STOPS before the lead and polygon release uploads (outward-facing; run
# them by hand once the page is checked: see the end of this file).
#
# Every Australian artifact this overwrites is kept in $B first. Markers data/australia_v62r_markers/,
# log data/australia_v62r.log.
#
#   systemd-run --user --collect --unit=earthpv-australia-v62r -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_australia_v62r.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=australia
MARK=data/australia_v62r_markers
LOG=data/australia_v62r.log
STAMP=20261126
B=/home/tobi/earthpv_data/australia_PRE_v62r_$STAMP
GF=/home/tobi/earthpv_data/geofabrik/australia_$STAMP
CUTOFF=${CUTOFF:-2026-11-26T13:00:00Z}   # apply hourly diffs up to at least this time
BBOX=112.9,-43.8,159.2,-9.1
OSMIUM=$(realpath ../subdetect/.pixi/envs/default/bin/osmium)
UA="earthpv-label-pull/0.1"
REPL=https://planet.openstreetmap.org/replication/hour
LABELS=data/labels/${AOI}_overpass_solar.parquet
OSM=data/labels/${AOI}_national_osm_solar.parquet
MODEL_TAG=v62r_resnet50_australia
CONFIG=configs/terramind_pv_v62r_resnet50_australia.yaml
BASELINE=data/models/v28_resnet50_south_africa/last.ckpt
BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
DATE_RANGE="Sep 2025 - Mar 2026"
GPU_LOCK=data/.gpu.lock
mkdir -p "$MARK"

say() { echo "$(date '+%F %T') V62R[$AOI]: $*" | tee -a "$LOG"; }
step() {  # step <marker> <command...>
  local m="$MARK/$1"; shift
  if [ -f "$m" ]; then say "skip $(basename "$m") (done)"; return 0; fi
  say "start $(basename "$m"): $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ] && [ "$(basename "$m")" != "check_density" ]; then
    say "FAILED $(basename "$m") rc=$rc"; exit $rc
  fi
  say "done $(basename "$m") rc=$rc"; echo "$rc" > "$m"
}
# As run_country_compute.sh's gpu(): honours scripts/gpu_priority.py's handshake
# (`gpu_priority.py --aoi australia --preempt --until-marker data/australia_v62r_markers/infer`),
# else one GPU job at a time (flock) and none while a foreign job holds over 1 GB of the card.
gpu() {
  local prio="data/.gpu_priority_${AOI}"
  if [ -e "$prio" ]; then
    : > "$prio.wants"
    while [ ! -e "$prio.go" ] && [ -e "$prio" ]; do sleep 5; done
    if [ -e "$prio.go" ]; then "$@"; local rc=$?; rm -f "$prio.wants"; return $rc; fi
    rm -f "$prio.wants"
  fi
  flock "$GPU_LOCK" bash -c '
    while nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>/dev/null \
          | awk "\$1 > 1024 {f=1} END {exit !f}"; do
      echo "$(date "+%F %T") GPU busy with a foreign job; waiting" >&2; sleep 300
    done
    exec "$@"' _ "$@"
}

# ---- 0. keep what this run overwrites ----------------------------------------------------------
backup() (
  set -e
  mkdir -p "$B/labels" "$B/results" "$B/configs"
  # Copies where the new file replaces the old one atomically; the thermal backup and record move,
  # because labels_from_pbf.py keeps an existing backup and merges into an existing record.
  cp -p data/labels/${AOI}_overpass_solar.parquet data/labels/${AOI}_national_osm_solar*.parquet \
        data/labels/${AOI}_csp_plants.parquet "$B/labels/"
  mv data/labels/${AOI}_solar_labels_with_thermal.parquet data/labels/${AOI}_solar_thermal_dropped.json "$B/labels/"
  cp -p results/${AOI}_checkpoint_decision.json results/${AOI}_checkpoint_pick.json \
        results/${AOI}_pv_evidence_atlas.html results/${AOI}_pv_evidence_atlas_capacity_by_cell.parquet "$B/results/"
  cp -rp results/${AOI}_oversize_review results/${AOI}_large_review results/${AOI}_osm_ground_screen "$B/results/"
  cp -p configs/calibration/${AOI}_candidate_precision.yaml "$B/configs/"
  cp -p data/large_review/${AOI}/${AOI}_large_review.osm "$B/"
  # Bulky outputs move aside on /home (a rename): infer resumes per cell, so it needs an empty dir.
  mv /home/tobi/earthpv_data/predictions/${AOI} "$B/predictions_${AOI}"
  mkdir /home/tobi/earthpv_data/predictions/${AOI}
  mv /home/tobi/earthpv_data/chips/${AOI} "$B/chips_${AOI}"
  mkdir /home/tobi/earthpv_data/chips/${AOI}
  ls -la "$B"
)

# ---- 1. labels: Geofabrik extract + the planet's hourly diffs ----------------------------------
pbf_base() (
  set -e
  mkdir -p "$GF"
  # Geofabrik redirects <region>-latest to a dated file and publishes the .md5 beside that name.
  url=$(curl -sSfIL -A "$UA" -o /dev/null -w '%{url_effective}' \
          https://download.geofabrik.de/australia-oceania/australia-latest.osm.pbf)
  f=$GF/$(basename "$url")
  curl -sSfL -A "$UA" --retry 5 --retry-all-errors -o "$f.md5" "$url.md5"
  # Geofabrik drops long transfers on a busy link (2026-11-26: SSL unexpected EOF at 45 MB,
  # curl rc 56, which plain --retry does not cover): resume until the md5 holds.
  for i in $(seq 1 30); do
    if (cd "$GF" && md5sum -c --status "$(basename "$f").md5"); then break; fi
    curl -sSfL -A "$UA" --retry 10 --retry-all-errors --retry-delay 30 -C - -o "$f" "$url" \
      || { echo "$(date '+%F %T') download stopped (attempt $i, $(du -h "$f" | cut -f1)); resuming in 60 s"; sleep 60; }
  done
  (cd "$GF" && md5sum -c "$(basename "$f").md5")
  echo "$f" > "$GF/base.txt"
  echo "base extract $f, replicated to $("$OSMIUM" fileinfo -g header.option.osmosis_replication_timestamp "$f")"
)

pbf_update() (
  set -e
  base=$(cat "$GF/base.txt")
  base_ts=$("$OSMIUM" fileinfo -g header.option.osmosis_replication_timestamp "$base")
  while :; do
    st=$(curl -sSfL -A "$UA" "$REPL/state.txt" || true)
    cur=$(sed -n 's/^sequenceNumber=//p' <<<"$st"); ts=$(sed -n 's/^timestamp=//p' <<<"$st" | tr -d '\\')
    if [ -n "$cur" ] && [ "$(date -ud "$ts" +%s)" -ge "$(date -ud "$CUTOFF" +%s)" ]; then break; fi
    echo "$(date '+%F %T') waiting for the hourly diff ending $CUTOFF (latest ends ${ts:-?})"; sleep 600
  done
  # Hourly diffs end on the hour, one per hour: the first one ending after the extract's timestamp
  # is `hours` before the latest. An earlier one could put back versions the extract has replaced.
  hours=$(( ($(date -ud "$ts" +%s) - $(date -ud "$base_ts" +%s)) / 3600 ))
  first=$((cur - hours))
  path() { local p; p=$(printf "%09d" "$1"); echo "$REPL/${p:0:3}/${p:3:3}/${p:6:3}"; }
  fts=$(curl -sSfL -A "$UA" "$(path "$first").state.txt" | sed -n 's/^timestamp=//p' | tr -d '\\')
  pts=$(curl -sSfL -A "$UA" "$(path $((first - 1))).state.txt" | sed -n 's/^timestamp=//p' | tr -d '\\')
  echo "extract at $base_ts; diffs $first..$cur (ending $fts..$ts; the one before ends $pts)"
  [ "$(date -ud "$pts" +%s)" -le "$(date -ud "$base_ts" +%s)" ] && [ "$(date -ud "$fts" +%s)" -ge "$(date -ud "$base_ts" +%s)" ] \
    || { echo "diff range does not start at the extract"; exit 1; }
  mkdir -p "$GF/diffs"
  for ((s = first; s <= cur; s++)); do
    f=$GF/diffs/$(printf "%09d" "$s").osc.gz
    [ -s "$f" ] || { curl -sSfL -A "$UA" --retry 10 --retry-all-errors --retry-delay 30 \
                       -o "$f.part" "$(path "$s").osc.gz" && mv "$f.part" "$f"; }
  done
  "$OSMIUM" apply-changes --overwrite -o "$GF/merged.osm.pbf" "$base" "$GF"/diffs/*.osc.gz
  out=$GF/australia-$(date -ud "$ts" +%Y%m%dT%H%MZ).osm.pbf
  # The diffs are planet-wide: keep the country's box (labels_from_pbf.py clips to the border).
  "$OSMIUM" extract -b "$BBOX" --overwrite --output-header="osmosis_replication_timestamp=$ts" \
    -o "$out" "$GF/merged.osm.pbf"
  rm -f "$GF/merged.osm.pbf"
  echo "$out" > "$GF/updated.txt"
  echo "updated extract $out ($(du -h "$out" | cut -f1)), OSM as of $ts"
)

step backup     backup
step pbf_base   pbf_base
step pbf_update pbf_update
# The owner mapped more after the 13:00Z pull (2026-11-26 evening; training had begun on it and was
# restarted): bring the extract to the latest minute. Rerun by removing this marker and the ones
# from labels on.
step pbf_refresh bash -c "set -o pipefail; out=\$(bash scripts/osm_pbf_refresh.sh \$(cat $GF/updated.txt) $BBOX $GF/australia | tee /dev/stderr | tail -1) && [ -s \"\$out\" ] && echo \"\$out\" > $GF/updated.txt"
step labels     bash -c "$PY scripts/labels_from_pbf.py --aoi $AOI --iso3 AUS --pbf \$(cat $GF/updated.txt)"
if [ "${STOP_AFTER_LABELS:-0}" = 1 ]; then say "stopping after labels (STOP_AFTER_LABELS=1)"; exit 0; fi

# ---- 2. chips with rows grouped, the corpus, v62r --------------------------------------------
step chips      $PY -m earthpv.cli chips --aoi $AOI
step val_buffer $PY scripts/mark_val_buffer.py --aoi $AOI
if [ ! -f "$MARK/chips_checked" ]; then
  read -r NTRAIN NVAL NPOS < <($PY -c "
import pandas as pd
d = pd.read_parquet('data/chips/$AOI/index.parquet')
print(int((d.split=='train').sum()), int((d.split=='val').sum()), int((d.pv_pixels>0).sum()))")
  say "chips: $NTRAIN train, $NVAL val, $NPOS with PV"
  if [ "${NVAL:-0}" -lt 8 ] || [ "${NTRAIN:-0}" -lt 50 ]; then say "FAILED chips_checked"; exit 1; fi
  echo "$NTRAIN $NVAL $NPOS" > "$MARK/chips_checked"
fi
read -r NTRAIN NVAL NPOS < "$MARK/chips_checked"
REPEAT=$($PY -c "print(max(1, min(8, round(7000 / max(1, $NTRAIN)))))")
step merge $PY scripts/merge_chip_index.py --out data/chips/combined_${AOI}_v62r/index.parquet \
  $BASE_CORPUS $AOI:$REPEAT
step train gpu $MLPY -m earthpv.cli train --config $CONFIG

if [ ! -s "$MARK/pick" ]; then
  say "start pick: installation recall at matched precision over data/models/$MODEL_TAG"
  PICKED=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI \
             --run-dir data/models/$MODEL_TAG --average-best-last 2>>"$LOG" | tail -2)
  if [ ! -f "$(echo "$PICKED" | sed -n 1p)" ]; then
    say "pick_checkpoint_by_recall.py failed; falling back to the val/mIoU pick at 0.3"
    PICKED="$($MLPY scripts/pick_best_checkpoint.py data/models/$MODEL_TAG 2>>"$LOG" | head -1)
0.3"
  fi
  LOCAL=$(echo "$PICKED" | sed -n 1p)
  [ -f "$LOCAL" ] || { say "FAILED pick: no checkpoint in data/models/$MODEL_TAG"; exit 1; }
  echo "$PICKED" > "$MARK/pick"; say "picked checkpoint: $LOCAL at threshold $(echo "$PICKED" | sed -n 2p)"
fi
LOCAL=$(sed -n 1p "$MARK/pick"); LTHR=$(sed -n 2p "$MARK/pick"); LTHR=${LTHR:-0.3}

# The owner's ship rule, on installations (rows grouped) of the new labels' holdout.
if [ ! -s "$MARK/decide" ]; then
  say "start decide: $LOCAL vs $BASELINE on the $AOI val chips"
  DECIDED=$(gpu $MLPY scripts/compare_local_vs_v5.py --aoi $AOI --local "$LOCAL" \
              --local-threshold "$LTHR" --v5 "$BASELINE" 2>>"$LOG" | tee -a "$LOG" | tail -2)
  CHOSEN=$(echo "$DECIDED" | sed -n 1p)
  [ -f "$CHOSEN" ] || { say "FAILED decide: no checkpoint returned"; exit 1; }
  echo "$DECIDED" > "$MARK/decide"; say "done decide: shipping $CHOSEN at threshold $(echo "$DECIDED" | sed -n 2p)"
fi
CHOSEN=$(sed -n 1p "$MARK/decide"); THR=$(sed -n 2p "$MARK/decide"); THR=${THR:-0.3}

# ---- 3. the segmentation-only atlas chain (as run_country_compute.sh) ------------------------
step infer        gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CHOSEN"
step postprocess  $PY -m earthpv.cli postprocess --aoi $AOI --threshold $THR --building-buffer-m 500 --stream-buildings
step thermal      $PY scripts/drop_solar_thermal.py --aoi $AOI --candidates
step export       $PY -m earthpv.cli export --aoi $AOI --exclude-mapped --min-distance-m 100
# New candidates: both review layers start again (--redraw); nothing was judged on the old ones.
step oversize_review bash -c "$PY scripts/oversize_review.py draw --redraw --aoi $AOI --labels $LABELS \
                     || { sleep 120; $PY scripts/oversize_review.py draw --redraw --aoi $AOI --labels $LABELS; } \
                     || echo 'REVIEW PAGE MISSING (non-fatal): pixi run blob-review draw --redraw --aoi $AOI'"
step large_review bash -c "$PY scripts/oversize_review.py --kind large draw --redraw --aoi $AOI --labels $LABELS \
                     || { sleep 120; $PY scripts/oversize_review.py --kind large draw --redraw --aoi $AOI --labels $LABELS; } \
                     || echo 'REVIEW LAYER MISSING (non-fatal): pixi run large-review draw --redraw --aoi $AOI'"
step screen       $PY scripts/screen_osm_ground_perimeters.py --aoi $AOI --labels "$LABELS" \
                     --prob-dir data/predictions/$AOI/prob --min-area-m2 50000 --threshold $THR \
                     --out results/${AOI}_osm_ground_screen/screen_full.csv \
                     --png-dir results/${AOI}_osm_ground_screen
step calibrate    $PY -m earthpv.cli calibrate-candidates --aoi $AOI --recall-reference none
step density      $PY -m earthpv.cli density --aoi $AOI --districts --threshold $THR
step check_density $PY -m earthpv.cli check-density --aoi $AOI
step osm_solar    $PY scripts/prepare_national_osm_solar.py --aoi $AOI --labels "$LABELS" \
                     --keep-detected-screen results/${AOI}_osm_ground_screen/screen_full.csv
step csp          bash -c "$PY scripts/solar_thermal_plants.py --aoi $AOI --osm-solar $OSM --pbf \$(cat $GF/updated.txt) \
                     || echo 'solar thermal plants failed (non-fatal)'"
step atlas        $PY -m earthpv.cli atlas --aoi $AOI --osm-solar "$OSM" --include-offgrid-osm \
                     --imagery-date-range "$DATE_RANGE" \
                     --out results/${AOI}_pv_evidence_atlas.html
say "V62R ATLAS DONE (chosen $CHOSEN at $THR). Not run, outward-facing: scripts/release_leads.py --aoi $AOI --upload, then scripts/patch_atlas_leads.py; scripts/release_polygons.py --aoi $AOI --upload, then scripts/patch_atlas_polygons.py"

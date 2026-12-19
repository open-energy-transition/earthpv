#!/usr/bin/env bash
# v28 ResNet-50 rebuild of one country's atlas after its inference (run_v28_country_test_gpu.sh),
# usage: run_v28_country_test_cpu.sh pakistan|germany. Everything lands in data/predictions_v28
# (tables included); no published output, table or page is written. Same commands as the published
# chains (Pakistan: stage_wt_q41/run_chain.sh; Germany: run_de_fr_nofilter.sh and
# germany_sub400_topup.sh), so the only difference from the published atlas is the model. One
# exception, memory only: postprocess takes --stream-buildings at the published 2 km buffer. Holding
# Pakistan's national building table reached 20 GB and systemd-oomd killed it twice on 2026-11-09;
# Germany's cache is 1.5 GB on disk. Placement, overlap and rank prior are unchanged
# (postprocess._join_buildings_streamed).
#
# What counts as "works well", fixed 2026-11-08 before any national v28 result (owner: "If this
# works well we can make it the new default"). All at the production threshold 0.3, against the
# published model of that country (Pakistan v16, Germany v4):
#   Pakistan, in the 41 fully mapped calibration areas, candidates >= 400 m2, 100 m matching:
#     1. recall of mapped arrays >= 400 m2 at least v16's, rooftop and ground separately;
#     2. share of candidates that match a mapped array no more than 0.02 below v16's.
#   Germany, against the register:
#     3. the register-confirmed real unmapped candidates (n_real, sum over bins) at least v4's,
#        and rooftop p_unmapped no more than 0.02 below v4's in the 1k-5k and 5k-50k bins;
#     4. Spearman over Gemeinden of rooftop capacity above the floor no more than 0.01 below v4's.
#   Both:
#     5. no more unmapped outlines above the 100,000 m2 cap than the published model drew;
#     6. at least 90% of the area of the parks the owner judged solar still covered.
# Passing is a recommendation; making v28 the default stays the owner's decision. Best and its
# interval are reported, never a criterion: they are anchored to the mapped population.
#
# Markers data/v28_country_test_markers/<aoi>_<step>, log data/v28_country_test_<aoi>.log, final
# line "V28 CPU DONE".
set -uo pipefail
cd "$(dirname "$0")/.."
AOI=$1
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
PY=.pixi/envs/default/bin/python
PRED=data/predictions_v28
MARK=data/v28_country_test_markers
LOG=data/v28_country_test_$AOI.log
TAB=$PRED/$AOI/${AOI}_candidate_precision_v28.yaml
GPU_UNIT=earthpv-v28-test-gpu
mkdir -p "$MARK"
say() { echo "$(date '+%F %T') V28CPU $AOI: $*" >> "$LOG"; }
step() {  # step <name> <cmd...>: once, marker on success
  local m=$1 rc; shift
  if [ -e "$MARK/${AOI}_$m" ]; then say "skip $m (done)"; return 0; fi
  say "start $m"
  "$@" >> "$LOG" 2>&1
  rc=$?
  say "done $m rc=$rc"
  [ $rc -eq 0 ] && touch "$MARK/${AOI}_$m"
  return $rc
}

say "waiting for infer_$AOI"
until [ -e "$MARK/infer_$AOI" ]; do
  case "$(systemctl --user show -p ActiveState --value "$GPU_UNIT")" in
    active|activating) sleep 30 ;;
    *) [ -e "$MARK/infer_$AOI" ] || { sleep 30; [ -e "$MARK/infer_$AOI" ] || { say "GPU unit stopped without infer_$AOI"; exit 1; }; } ;;
  esac
done

D=$PRED/$AOI
atlas() { $PY -m earthpv.cli atlas --aoi "$AOI" --pred-dir "$PRED" --no-fetch-imagery-dates \
  --no-fetch-irradiance "$@" --out "$D/${AOI}_evidence_atlas_v28.html"; }

run_pakistan() {
  local OSM=data/labels/pakistan_overpass_solar.parquet
  local PROB=data/roofclf_national_with_sppi/pakistan/prob RO=$D/roofclf_density b s
  local BOXES=()
  # The 41 areas behind the published table: every registered area but the three random test
  # boxes and Jhang f2.
  for b in data/labels/*_calib_*_boundary.geojson; do
    s=$(basename "$b" _boundary.geojson)
    case $s in gujranwala_s8*|qilla_abdullah_s6*|sanghar_s2*|jhang_f2*) continue ;; esac
    BOXES+=(--calibration-box "data/labels/${s}_overpass_solar.parquet")
  done
  say "calibration boxes: $(( ${#BOXES[@]} / 2 ))"
  step post $PY -m earthpv.cli postprocess --aoi pakistan --pred-dir "$PRED" --threshold 0.3 \
    --stream-buildings || exit 1
  step export $PY -m earthpv.cli export --aoi pakistan --pred-dir "$PRED"
  step calib $PY -m earthpv.cli calibrate-candidates --aoi pakistan --pred-dir "$PRED" \
    "${BOXES[@]}" --out "$TAB" || exit 1
  step port $PY scripts/port_oversize_verdicts.py --aoi pakistan --pred-dir "$PRED" --table "$TAB" || exit 1
  step density $PY -m earthpv.cli density --aoi pakistan --pred-dir "$PRED" --districts --force \
    --calibration "$TAB" || exit 1
  step check $PY -m earthpv.cli check-density --aoi pakistan --pred-dir "$PRED"
  step ge400 $PY -m earthpv.cli ge400-roof-capacity --aoi pakistan --pred-dir "$PRED" \
    --osm-solar "$OSM" --roofclf-dir "$PROB" --calib-dir data/roofclf --out-dir "$RO" || exit 1
  step sub400 $PY -m earthpv.cli sub400-capacity --aoi pakistan --pred-dir "$PRED" \
    --osm-solar "$OSM" --roofclf-dir "$PROB" --calib-dir data/roofclf --out-dir "$RO" \
    --ge400-roof-cells "$RO/ge400_roof_incremental_buildings.parquet" || exit 1
  cp -n data/predictions/pakistan/density/irradiance_probes.csv "$D/density/"
  step atlas atlas --osm-solar "$OSM" \
    --sub400-central-cells "$RO/sub400_central_incremental_buildings.parquet" \
    --sub400-low-cells "$RO/sub400_low_incremental_buildings.parquet" \
    --ge400-roof-cells "$RO/ge400_roof_incremental_buildings.parquet" \
    --pose-summary-csv data/glint/country2000_summary.csv \
    --pose-history-note "(a 4x-larger, chunked-tile-batch re-run of the original 500-target study)" \
    --pose-data-note "(2000-target stratified country study, chunked tile-batch pull, Sentinel-2 imagery Jul 2024 to Jul 2026)" \
    --imagery-date-range "Oct 2025 - Jun 2026" || exit 1
}

run_germany() {
  local OSM=data/labels/germany_national_osm_solar.parquet SUB=$D/sub400
  step post $PY -m earthpv.cli postprocess --aoi germany --pred-dir "$PRED" --threshold 0.3 \
    --stream-buildings || exit 1
  step export $PY -m earthpv.cli export --aoi germany --pred-dir "$PRED"
  # The register's matched null samples the density grid's cells; a copy, because density --force
  # rewrites this path and a symlink would overwrite the published grid.
  mkdir -p "$D/density"
  [ -e "$D/density/grid.geoparquet" ] || cp data/predictions/germany/density/grid.geoparquet "$D/density/"
  step mastr $PY scripts/mastr_p_unmapped.py --aoi germany --pred-dir "$PRED" --no-split \
    --out "$D/germany_mastr_p_unmapped.csv" || exit 1
  step calib $PY -m earthpv.cli calibrate-candidates --aoi germany --pred-dir "$PRED" \
    --mastr-p-unmapped "$D/germany_mastr_p_unmapped.csv" --out "$TAB" || exit 1
  step port $PY scripts/port_oversize_verdicts.py --aoi germany --pred-dir "$PRED" --table "$TAB" || exit 1
  step density $PY -m earthpv.cli density --aoi germany --pred-dir "$PRED" --districts --force \
    --calibration "$TAB" || exit 1
  step check $PY -m earthpv.cli check-density --aoi germany --pred-dir "$PRED"
  step validate $PY -m earthpv.cli validate-mastr --aoi germany --density-dir "$D/density" \
    --skip-osm --out "$D/germany_mastr_validation.json"
  step sub400 $PY scripts/build_germany_sub400_atlas_inputs.py --method size_band \
    --kwp-per-m2 0.03493 --min-roof-m2 200 --max-roof-m2 400 \
    --candidates "$D/candidates.parquet" --out-dir "$SUB" || exit 1
  step atlas atlas --osm-solar "$OSM" \
    --sub400-central-cells "$SUB/sub400_central_incremental_buildings.parquet" \
    --sub400-low-cells "$SUB/sub400_low_incremental_buildings.parquet" \
    --include-offgrid-osm || exit 1
}

case $AOI in
  pakistan) run_pakistan ;;
  germany) run_germany ;;
  *) say "unknown AOI"; exit 2 ;;
esac
say "V28 CPU DONE"

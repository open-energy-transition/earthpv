#!/usr/bin/env bash
# Indonesia's atlas re-run on v61r (owner, 2026-11-26: "Yes" to shipping v28 fine-tuned with
# land-cover hard negatives; docs/experiments.md, "Indonesia's false leads").
#
# run_country_compute.sh's steps from `infer` on, with three differences:
#   - labels: the 2026-11-21 pull plus the owner's 13 changesets of 2026-11-25/26
#     (scripts/osm_changeset_labels.py), installed as data/labels/indonesia_overpass_solar.parquet
#     before this runs, so Verified counts that mapping and the leads leave it out;
#   - the review pages are drawn with --redraw (the candidates are new);
#   - leads and polygons are built locally WITHOUT --upload: the release and the published
#     page change only once the owner has seen the new totals (then rerun those two steps with
#     --upload, see the end of this file).
# The checkpoint and threshold come from data/indonesia_pipeline_markers/decide, as in the
# compute chain. v28's run is kept in /home/tobi/earthpv_data/predictions/indonesia_PRE_v61r_20261126
# and /home/tobi/earthpv_data/indonesia_PRE_v61r_20261126/.
#   systemd-run --user --collect --unit=earthpv-indonesia-v61r-atlas -p WorkingDirectory=$PWD \
#     -p MemoryMax=20G bash scripts/run_indonesia_v61r_atlas.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=indonesia
MARK=data/${AOI}_pipeline_markers
LOG=data/${AOI}_v61r_atlas.log
LABELS=data/labels/${AOI}_overpass_solar.parquet
OSM=data/labels/${AOI}_national_osm_solar.parquet
DATE_RANGE="Apr - Oct 2026"
CSP_ARGS="--pbf $(ls /home/tobi/earthpv_data/geofabrik/indonesia_*/indonesia-*.osm.pbf 2>/dev/null | tail -1)"

say() { echo "$(date '+%F %T') V61R-ATLAS[$AOI]: $*" | tee -a "$LOG"; }
step() {
  local name=$1; shift
  [ -f "$MARK/$name" ] && { say "skip $name (done)"; return 0; }
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1; local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $name rc=$rc"; exit $rc; fi
  touch "$MARK/$name"; say "done $name"
}
gpu() { flock data/.gpu.lock "$@"; }

CHOSEN=$(sed -n 1p "$MARK/decide"); THR=$(sed -n 2p "$MARK/decide"); THR=${THR:-0.3}
[ -f "$CHOSEN" ] || { say "no checkpoint in $MARK/decide"; exit 1; }
say "model $CHOSEN at $THR"

step infer        gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CHOSEN"
step postprocess  $PY -m earthpv.cli postprocess --aoi $AOI --threshold $THR --building-buffer-m 500 --stream-buildings
step thermal      $PY scripts/drop_solar_thermal.py --aoi $AOI --candidates
step export       $PY -m earthpv.cli export --aoi $AOI --exclude-mapped --min-distance-m 100
step oversize_review bash -c "$PY scripts/oversize_review.py draw --aoi $AOI --labels $LABELS --redraw \
                     || echo 'REVIEW PAGE MISSING: re-run pixi run blob-review draw --aoi $AOI --redraw'"
step large_review bash -c "$PY scripts/oversize_review.py --kind large draw --aoi $AOI --labels $LABELS --redraw \
                     || echo 'REVIEW PAGE MISSING: re-run pixi run large-review draw --aoi $AOI --redraw'"
step screen       $PY scripts/screen_osm_ground_perimeters.py --aoi $AOI --labels "$LABELS" \
                     --prob-dir data/predictions/$AOI/prob --min-area-m2 50000 --threshold $THR \
                     --out results/${AOI}_osm_ground_screen/screen_full.csv \
                     --png-dir results/${AOI}_osm_ground_screen
step calibrate    $PY -m earthpv.cli calibrate-candidates --aoi $AOI --recall-reference none
step density      $PY -m earthpv.cli density --aoi $AOI --districts --threshold $THR
step check_density bash -c "$PY -m earthpv.cli check-density --aoi $AOI; echo check-density rc=\$?"
step osm_solar    $PY scripts/prepare_national_osm_solar.py --aoi $AOI --labels "$LABELS" \
                     --keep-detected-screen results/${AOI}_osm_ground_screen/screen_full.csv
step csp          bash -c "$PY scripts/solar_thermal_plants.py --aoi $AOI --osm-solar $OSM ${CSP_ARGS} \
                     || echo 'solar thermal plants failed (non-fatal)'"
step atlas        $PY -m earthpv.cli atlas --aoi $AOI --osm-solar "$OSM" --include-offgrid-osm \
                     --imagery-date-range "$DATE_RANGE" \
                     --out results/${AOI}_pv_evidence_atlas.html
step leads        bash -c "$PY scripts/release_leads.py --aoi $AOI \
                     && $PY scripts/patch_atlas_leads.py results/${AOI}_pv_evidence_atlas.html \
                          --old-template src/earthpv/templates/pv_evidence_atlas.html"
step polygons     bash -c "$PY scripts/release_polygons.py --aoi $AOI \
                     && $PY scripts/patch_atlas_polygons.py results/${AOI}_pv_evidence_atlas.html \
                          --old-template src/earthpv/templates/pv_evidence_atlas.html"
say "V61R ATLAS DONE (not uploaded): results/${AOI}_pv_evidence_atlas.html"
# To publish after the owner's OK: release_leads.py --aoi indonesia --upload and
# release_polygons.py --aoi indonesia --upload (each followed by its patch_atlas_* call), then
# the docs sync and push as for any atlas.

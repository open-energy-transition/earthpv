#!/usr/bin/env bash
# Does a size hybrid of two localized models make sense? (owner, 2026-11-20: "find out if a
# hybrid would make sense at all"). California's ResNet (v38r) finds more small arrays than
# its TerraMind (v38) but misses much of the largest parks; the hybrid takes the ResNet's
# probability everywhere and the higher of the two inside every TerraMind outline of at least
# MIN_M2 (scripts/build_hybrid_prob.py), then runs the published pipeline on it into staging,
# with the owner's v38 verdicts carried over by overlap, exactly as the ResNet switch did
# (scripts/run_resnet_switch.sh). Nothing published is written.
#
#   systemd-run --user --collect --unit=earthpv-hybrid-eval -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=16G bash scripts/run_hybrid_eval.sh california 300000
#
# Markers data/hybrid_eval_markers/<aoi>_<step>, log data/hybrid_eval.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MARK=data/hybrid_eval_markers
LOG=data/hybrid_eval.log
PRED=data/predictions_hybrid_20261120
STAGE=hybrid
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1 GDAL_CACHEMAX=128
trap 'exit 143' TERM INT
AOI=$1; MIN_M2=$2

say() { echo "$(date '+%F %T') HYBRID[${AOI}]: $*" | tee -a "$LOG"; }
step() {
  local m="$MARK/${AOI}_$1"; shift
  if [ -f "$m" ]; then say "skip $(basename "$m") (done)"; return 0; fi
  say "start $(basename "$m"): $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ] && [[ "$m" != *_check_density ]]; then
    say "FAILED $(basename "$m") rc=$rc"; exit $rc
  fi
  say "done $(basename "$m") rc=$rc"; echo "$rc" > "$m"
}
has_verdicts() {
  $PY -c "import sys, pandas as pd; r = pd.read_csv(sys.argv[1]); \
sys.exit(0 if r['verdict'].fillna('').ne('').any() else 1)" "$1" 2>/dev/null
}

case $AOI in
  california) BASE=data/predictions_resnet_20261119; LARGE=data/predictions; THR=0.95
              FROM="v38 run (TerraMind)" ;;
  *) echo "no hybrid set up for $AOI"; exit 2 ;;
esac
LABELS=data/labels/${AOI}_overpass_solar.parquet
OSM=data/labels/${AOI}_national_osm_solar.parquet
OUT=results/${AOI}_$STAGE
TABLE=$OUT/${AOI}_${STAGE}_candidate_precision.yaml
P=$PRED/$AOI
mkdir -p "$OUT"
say "hybrid: $BASE everywhere, $LARGE inside its outlines >= $MIN_M2 m2, threshold $THR -> $P"

step build        $PY scripts/build_hybrid_prob.py --aoi $AOI --base-pred $BASE --large-pred $LARGE \
                     --min-area-m2 $MIN_M2 --threshold $THR --out-dir $PRED
step postprocess  $PY -m earthpv.cli postprocess --aoi $AOI --pred-dir $PRED --threshold $THR \
                     --building-buffer-m 500 --stream-buildings
step thermal      $PY scripts/drop_solar_thermal.py --aoi $AOI --candidates --pred-dir $PRED
step export       $PY -m earthpv.cli export --aoi $AOI --pred-dir $PRED --exclude-mapped \
                     --min-distance-m 100
step screen       $PY scripts/screen_osm_ground_perimeters.py --aoi $AOI --labels "$LABELS" \
                     --prob-dir $P/prob --min-area-m2 50000 --threshold $THR \
                     --out $OUT/osm_ground_screen/screen_full.csv
step calibrate    $PY -m earthpv.cli calibrate-candidates --aoi $AOI --pred-dir $PRED \
                     --recall-reference none --out $TABLE
step blob_draw    $PY scripts/oversize_review.py draw --aoi $AOI --labels $LABELS \
                     --stage $STAGE --pred $P
step large_draw   $PY scripts/oversize_review.py --kind large draw --aoi $AOI --labels $LABELS \
                     --stage $STAGE --pred $P
step carry        $PY scripts/carry_review_verdicts.py --aoi $AOI --stage $STAGE --pred $P \
                     --from-label "$FROM"
for KIND in blob large; do
  SUB=$([ $KIND = blob ] && echo oversize_review || echo large_review)
  REV=$OUT/$SUB/review.csv
  if [ -f "$REV" ] && has_verdicts "$REV"; then
    step ${KIND}_apply $PY scripts/oversize_review.py --kind $KIND apply --aoi $AOI \
                       --labels $LABELS --stage $STAGE --pred $P --table $TABLE \
                       --reviewer "owner, 2026-11-18; carried over by overlap from the $FROM to the hybrid, $(date +%F)"
    step ${KIND}_package $PY scripts/oversize_review.py --kind $KIND package --aoi $AOI \
                       --labels $LABELS --stage $STAGE --pred $P
  else
    say "$KIND review: no verdicts to apply"
  fi
done
step density      $PY -m earthpv.cli density --aoi $AOI --pred-dir $PRED --districts \
                     --threshold $THR --calibration $TABLE
step check_density $PY -m earthpv.cli check-density --aoi $AOI --pred-dir $PRED
step atlas        $PY -m earthpv.cli atlas --aoi $AOI --pred-dir $PRED --osm-solar "$OSM" \
                     --include-offgrid-osm --imagery-date-range "May - Sep 2026" \
                     --out $OUT/${AOI}_pv_evidence_atlas.html
say "HYBRID STAGED $AOI: $OUT/${AOI}_pv_evidence_atlas.html"

#!/usr/bin/env bash
# Denmark, California and Texas move to their localized ResNet-50 runs (owner, 2026-11-19:
# "switch for Denmark, California and Texas to the Resnet results in the atlas and build
# everything needed"). The side-car (scripts/run_resnet_local.sh, results/fair_score/
# resnet_local/<aoi>/) trained v37r/v38r/v39r and scored them on each country's holdout: at the
# published TerraMind model's own threshold each is at least as precise and finds more
# arrays, rooftop and ground (Denmark P 0.927 vs 0.894, California 0.619 vs 0.615, Texas 0.929
# vs 0.906), so each ships at that threshold (0.95, 0.95, 0.3).
#
# Per country, into a staging prediction directory (the published run and page are only read):
#   1. national inference with the ResNet checkpoint ON THE CPU (6 threads, nice 10: ~6-9 s per
#      composite cell, Denmark's 704 in ~70 min., about 8 hours for all three, while Mexico's v40
#      training keeps the GPU; a CPU run of the released v28 matched its GPU run), then
#      postprocess, the solar-thermal candidate filter, export (as run_country_compute.sh);
#   2. the OSM ground screen on the new rasters, and prepare_national_osm_solar.py into staging,
#      compared with the published national file (report only: the atlas keeps the published
#      file, whose CSP drop is already applied; a difference is read by hand before publishing);
#   3. calibrate-candidates into a staging table;
#   4. both review queues drawn for the staging run (oversize_review.py --stage resnet), the
#      published verdicts carried over by overlap (scripts/carry_review_verdicts.py, owner's
#      choice 2026-11-19), applied into the staging table, the pages re-packaged so only the
#      outlines nobody judged are left;
#   5. density with the staging table, check-density, the staging atlas page.
# Stops at "SWITCH STAGED <aoi>" per country and "ALL STAGED". Publishing (the table and the
# reviews under their published names, release_leads SOURCES, density + atlas from the
# published table, leads + polygons, docs, commit) is done by hand.
#
#   systemd-run --user --collect --unit=earthpv-resnet-switch -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=16G -p Restart=on-abnormal \
#     bash scripts/run_resnet_switch.sh denmark california texas
#
# Markers data/resnet_switch_markers/<aoi>_<step>, log data/resnet_switch.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
MARK=data/resnet_switch_markers
LOG=data/resnet_switch.log
PRED=data/predictions_resnet_20261119
STAGE=resnet
mkdir -p "$MARK"
export PYTHONUNBUFFERED=1 GDAL_CACHEMAX=128
trap 'exit 143' TERM INT

say() { echo "$(date '+%F %T') SWITCH[${AOI:-all}]: $*" | tee -a "$LOG"; }
cpu() { env CUDA_VISIBLE_DEVICES= OMP_NUM_THREADS=6 MKL_NUM_THREADS=6 nice -n 10 "$@"; }
step() {  # step <name> <command...>: once per country, marker on success, stop on failure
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
has_verdicts() {  # has_verdicts <review.csv>: any row judged
  $PY -c "import sys, pandas as pd; r = pd.read_csv(sys.argv[1]); \
sys.exit(0 if r['verdict'].fillna('').ne('').any() else 1)" "$1" 2>/dev/null
}

for AOI in "$@"; do
  case $AOI in
    denmark)    CKPT=data/models/v37r_resnet50_denmark/snapshots/epoch=10.ckpt; THR=0.95
                FROM="v37 run (TerraMind)" ;;
    california) CKPT=data/models/v38r_resnet50_california/terramind-pv-epoch=18-step=38703.ckpt
                THR=0.95; FROM="v38 run (TerraMind)" ;;
    texas)      CKPT=data/models/v39r_resnet50_texas/terramind-pv-epoch=18-step=34637.ckpt
                THR=0.3; FROM="v39 run (TerraMind)" ;;
    *) echo "unknown AOI $AOI"; exit 2 ;;
  esac
  DATE_RANGE="May - Sep 2026"
  LABELS=data/labels/${AOI}_overpass_solar.parquet
  OSM=data/labels/${AOI}_national_osm_solar.parquet
  OUT=results/${AOI}_$STAGE
  TABLE=$OUT/${AOI}_${STAGE}_candidate_precision.yaml
  P=$PRED/$AOI
  mkdir -p "$OUT"
  [ -f "$CKPT" ] || { say "FAILED: no checkpoint $CKPT"; exit 1; }
  say "ResNet run: $CKPT at $THR -> $P"

  # ---- 1. segmentation ---------------------------------------------------------------------
  step infer        cpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CKPT" --out-dir $PRED
  step postprocess  $PY -m earthpv.cli postprocess --aoi $AOI --pred-dir $PRED --threshold $THR \
                       --building-buffer-m 500 --stream-buildings
  step thermal      $PY scripts/drop_solar_thermal.py --aoi $AOI --candidates --pred-dir $PRED
  step export       $PY -m earthpv.cli export --aoi $AOI --pred-dir $PRED --exclude-mapped \
                       --min-distance-m 100

  # ---- 2. OSM ground screen + national OSM file (report only) ------------------------------
  step screen       $PY scripts/screen_osm_ground_perimeters.py --aoi $AOI --labels "$LABELS" \
                       --prob-dir $P/prob --min-area-m2 50000 --threshold $THR \
                       --out $OUT/osm_ground_screen/screen_full.csv --png-dir $OUT/osm_ground_screen
  step osm_solar    $PY scripts/prepare_national_osm_solar.py --aoi $AOI --labels "$LABELS" \
                       --keep-detected-screen $OUT/osm_ground_screen/screen_full.csv \
                       --out $OUT/${AOI}_national_osm_solar_resnet_screen.parquet
  step osm_compare  $PY -c "
import json, sys, geopandas as gpd
pub, new = gpd.read_parquet('$OSM'), gpd.read_parquet('$OUT/${AOI}_national_osm_solar_resnet_screen.parquet')
a, b = set(pub['id']), set(new['id'])
r = {'published': len(a), 'resnet_screen': len(b), 'only_published': sorted(a - b)[:200],
     'only_resnet_screen': sorted(b - a)[:200], 'n_only_published': len(a - b),
     'n_only_resnet_screen': len(b - a)}
if 'screen_credit' in pub and 'screen_credit' in new:
    m = pub.set_index('id')[['screen_credit']].join(new.set_index('id')[['screen_credit']],
                                                    rsuffix='_new', how='inner')
    d = m[m['screen_credit'].fillna(-1) != m['screen_credit_new'].fillna(-1)]
    r['n_screen_credit_changed'] = len(d)
    r['screen_credit_changed'] = d.reset_index().astype(str).to_dict('records')[:200]
json.dump(r, open('$OUT/osm_compare.json', 'w'), indent=1)
print(json.dumps({k: v for k, v in r.items() if k.startswith('n_') or k in ('published', 'resnet_screen')}))"

  # ---- 3. calibration table ------------------------------------------------------------------
  step calibrate    $PY -m earthpv.cli calibrate-candidates --aoi $AOI --pred-dir $PRED \
                       --recall-reference none --out $TABLE

  # ---- 4. review queues, verdicts carried over ------------------------------------------------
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
      PREV=$($PY -c "
import sys; sys.path.insert(0, 'src')
from earthpv import capacity_calibration as cc
t = cc.load_table(cc.default_table_path('$AOI')) or {}
print((t.get('$([ $KIND = blob ] && echo oversize_review || echo lead_review)') or {}).get('reviewer', ''))")
      step ${KIND}_apply $PY scripts/oversize_review.py --kind $KIND apply --aoi $AOI \
                         --labels $LABELS --stage $STAGE --pred $P --table $TABLE \
                         --reviewer "${PREV:-owner}; carried over by overlap (at least half of the new outline inside outlines judged) from the $FROM to the ResNet run, $(date +%F)"
      step ${KIND}_package $PY scripts/oversize_review.py --kind $KIND package --aoi $AOI \
                         --labels $LABELS --stage $STAGE --pred $P
    else
      say "$KIND review: no verdicts to apply"
    fi
  done

  # ---- 5. density and the staging atlas -------------------------------------------------------
  step density      $PY -m earthpv.cli density --aoi $AOI --pred-dir $PRED --districts \
                       --threshold $THR --calibration $TABLE
  step check_density $PY -m earthpv.cli check-density --aoi $AOI --pred-dir $PRED
  step atlas        $PY -m earthpv.cli atlas --aoi $AOI --pred-dir $PRED --osm-solar "$OSM" \
                       --include-offgrid-osm --imagery-date-range "$DATE_RANGE" \
                       --out $OUT/${AOI}_pv_evidence_atlas.html
  say "SWITCH STAGED $AOI: $OUT/${AOI}_pv_evidence_atlas.html"
done
AOI=""
say "ALL STAGED"

#!/usr/bin/env bash
# Everything downstream of compose for one new country, with a LOCALIZED segmentation
# checkpoint: chips -> merge -> train -> pick -> compare against v5 -> whole-cell guard ->
# infer with the winner -> the segmentation-only evidence-atlas chain. Behind marker files,
# so a killed run resumes at the step it stopped on.
#
# Generalises scripts/run_nigeria_pipeline.sh, adding the retrain the owner asked for on
# 2026-09-23 ("always localize the segmentation by training with local data labels").
# Compose is NOT here: scripts/run_vn_in_queue.sh owns the network lane and writes the
# markers this script waits on.
#
#   systemd-run --user --collect --unit=earthpv-<aoi>-compute -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=14G bash scripts/run_country_compute.sh <aoi>
#
# Per-country settings live in the `case` below. Two modes:
#   vietnam  chips/train once Vietnam's compose is finished, then the whole chain.
#   india    chips/train at a TRAINING MILESTONE (every label cell plus >= 3,000 density
#            cells composited, written by the queue), then inference runs INCREMENTALLY
#            every 6 h behind the still-running compose, and the downstream chain runs
#            once compose is finished. National India is weeks of compose on this link;
#            training does not need to wait for all of it, only for real background chips
#            (Zambia's v7 was built too early and had zero).
#
# ResNet only (owner, 2026-11-19): every new country trains a localized ResNet-50
# (`<vNN>r_resnet50_<aoi>`, the recipe of configs/terramind_pv_v39r_resnet50_texas.yaml that
# shipped Nigeria's v45r) on v28's corpus (v5's + South Africa) plus its own chips, and the
# ship rule compares it with v28 zero-shot (BASELINE) instead of v5, so whichever ships is a
# ResNet. The TerraMind cases above Mexico stay as they were, so their runs reproduce.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=${1:?usage: run_country_compute.sh <aoi>}
V5=data/models/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt
V28=data/models/v28_resnet50_south_africa/last.ckpt   # the released ResNet-50 (EMA weights)
# The queue that launched this run owns the markers it waits on: data/vn_in_queue_markers
# for Vietnam/India, data/country_queue_markers for the 2026-10-10 run
# (scripts/run_country_queue.sh passes QMARK).
QMARK=${QMARK:-data/vn_in_queue_markers}
MARK=data/${AOI}_pipeline_markers
LOG=data/${AOI}_pipeline.log
GPU_LOCK=data/.gpu.lock
LABELS=data/labels/${AOI}_overpass_solar.parquet
OSM=data/labels/${AOI}_national_osm_solar.parquet
mkdir -p "$MARK" "$QMARK" results

case "$AOI" in
  vietnam)
    MODEL_TAG=v9_combined_vietnam; CONFIG=configs/terramind_pv_v9_vietnam.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="Sep 2025 - Aug 2026"
    START_MARKER=$QMARK/vietnam_compose_done
    INCREMENTAL=0 ;;
  india)
    MODEL_TAG=v10_combined_india; CONFIG=configs/terramind_pv_v10_india.yaml
    # gujarat DROPPED: national India chips cover it (see configs/terramind_pv_v10_india.yaml)
    BASE_CORPUS="germany punjab pakistan france"
    DATE_RANGE="Nov 2025 - Mar 2026"
    START_MARKER=$QMARK/india_train_ready
    INCREMENTAL=1 ;;
  # The 2026-10-10 run (scripts/run_country_queue.sh): Vietnam's mode -- chips/train once
  # the country's compose is finished -- on v5's corpus plus the country's own chips.
  morocco)
    MODEL_TAG=v11_combined_morocco; CONFIG=configs/terramind_pv_v11_morocco.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="Apr - Sep 2026"
    START_MARKER=$QMARK/morocco_compose_done
    INCREMENTAL=0 ;;
  egypt)
    MODEL_TAG=v12_combined_egypt; CONFIG=configs/terramind_pv_v12_egypt.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="Apr - Sep 2026"
    START_MARKER=$QMARK/egypt_compose_done
    INCREMENTAL=0 ;;
  yemen)
    MODEL_TAG=v13_combined_yemen; CONFIG=configs/terramind_pv_v13_yemen.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="Oct 2025 - Mar 2026"
    START_MARKER=$QMARK/yemen_compose_done
    INCREMENTAL=0 ;;
  south_africa)
    MODEL_TAG=v14_combined_south_africa; CONFIG=configs/terramind_pv_v14_south_africa.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="Apr - Sep 2026"
    START_MARKER=$QMARK/south_africa_compose_done
    INCREMENTAL=0 ;;
  # 2026-10-19: Poland, added to the same queue on the owner's request.
  poland)
    MODEL_TAG=v15_combined_poland; CONFIG=configs/terramind_pv_v15_poland.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/poland_compose_done
    INCREMENTAL=0 ;;
  # 2026-10-28: Namibia, same queue. South Africa joins the base corpus at weight 1: the
  # nearest landscape with a large label set (configs/terramind_pv_v17_namibia.yaml).
  namibia)
    MODEL_TAG=v17_combined_namibia; CONFIG=configs/terramind_pv_v17_namibia.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/namibia_compose_done
    INCREMENTAL=0 ;;
  # 2026-10-29: Türkiye, same queue, v5's corpus (configs/terramind_pv_v19_turkiye.yaml).
  turkiye)
    MODEL_TAG=v19_combined_turkiye; CONFIG=configs/terramind_pv_v19_turkiye.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/turkiye_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-02: Spain, same queue, v5's corpus (configs/terramind_pv_v26_spain.yaml).
  spain)
    MODEL_TAG=v26_combined_spain; CONFIG=configs/terramind_pv_v26_spain.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/spain_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-07: Portugal, Belgium, the Netherlands, Luxembourg and Italy, same queue, same
  # recipe and window as Spain (configs/terramind_pv_v3[0-4]_<aoi>.yaml).
  portugal)
    MODEL_TAG=v30_combined_portugal; CONFIG=configs/terramind_pv_v30_portugal.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/portugal_compose_done
    INCREMENTAL=0 ;;
  belgium)
    MODEL_TAG=v31_combined_belgium; CONFIG=configs/terramind_pv_v31_belgium.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/belgium_compose_done
    INCREMENTAL=0 ;;
  netherlands)
    MODEL_TAG=v32_combined_netherlands; CONFIG=configs/terramind_pv_v32_netherlands.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/netherlands_compose_done
    INCREMENTAL=0 ;;
  luxembourg)
    MODEL_TAG=v33_combined_luxembourg; CONFIG=configs/terramind_pv_v33_luxembourg.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/luxembourg_compose_done
    INCREMENTAL=0 ;;
  italy)
    MODEL_TAG=v34_combined_italy; CONFIG=configs/terramind_pv_v34_italy.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/italy_compose_done
    INCREMENTAL=0 ;;
  denmark)
    MODEL_TAG=v37_combined_denmark; CONFIG=configs/terramind_pv_v37_denmark.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/denmark_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-10: California and Texas (US states run as AOIs of their own, counties as their
  # regions) and Mexico (its dry season), same queue and recipe
  # (configs/terramind_pv_v38_california.yaml, v39_texas, v40_mexico).
  california)
    MODEL_TAG=v38_combined_california; CONFIG=configs/terramind_pv_v38_california.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/california_compose_done
    INCREMENTAL=0 ;;
  texas)
    MODEL_TAG=v39_combined_texas; CONFIG=configs/terramind_pv_v39_texas.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france"
    DATE_RANGE="May - Sep 2026"
    START_MARKER=$QMARK/texas_compose_done
    INCREMENTAL=0 ;;
  # Mexico, Chile and Australia train a localized ResNet-50 (owner, 2026-11-19, header): Mexico's
  # TerraMind v40 was stopped after one epoch; v44 (Chile) and v46 (Australia) never trained.
  mexico)
    MODEL_TAG=v40r_resnet50_mexico; CONFIG=configs/terramind_pv_v40r_resnet50_mexico.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE="Nov 2025 - Apr 2026"
    START_MARKER=$QMARK/mexico_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-13 (owner): Chile, behind Mexico in the same queue, its southern summer.
  chile)
    MODEL_TAG=v44r_resnet50_chile; CONFIG=configs/terramind_pv_v44r_resnet50_chile.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE="Nov 2025 - Mar 2026"
    START_MARKER=$QMARK/chile_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-14 (owner): Australia, behind Chile in the same queue, its spring and summer.
  australia)
    MODEL_TAG=v46r_resnet50_australia; CONFIG=configs/terramind_pv_v46r_resnet50_australia.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE="Sep 2025 - Mar 2026"
    START_MARKER=$QMARK/australia_compose_done
    INCREMENTAL=0 ;;
  # 2026-11-20 (owner): Indonesia, behind Australia in the same queue, its 2026 dry season.
  indonesia)
    MODEL_TAG=v48r_resnet50_indonesia; CONFIG=configs/terramind_pv_v48r_resnet50_indonesia.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE="Apr - Oct 2026"
    START_MARKER=$QMARK/indonesia_compose_done
    # The CSP step reads the Geofabrik extract prepare_country_vida.sh fetched, not Overpass:
    # an area scan of a 46 x 17 degree bbox does not answer (Texas's 2026-11-13 precedent).
    CSP_ARGS="--pbf $(ls /home/tobi/earthpv_data/geofabrik/indonesia_*/indonesia-*.osm.pbf 2>/dev/null | tail -1)"
    INCREMENTAL=0 ;;
  # 2026-11-25 (owner: "Please create a PV atlas for UK"): the United Kingdom, its own queue
  # instance, March to October 2026.
  united_kingdom)
    MODEL_TAG=v49r_resnet50_united_kingdom; CONFIG=configs/terramind_pv_v49r_resnet50_united_kingdom.yaml
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE="Mar - Oct 2026"
    START_MARKER=$QMARK/united_kingdom_compose_done
    # CSP from the Geofabrik extract, as Indonesia: a 10 x 11 degree area scan is Chile's size.
    CSP_ARGS="--pbf $(ls /home/tobi/earthpv_data/geofabrik/united_kingdom_*/united-kingdom-*.osm.pbf 2>/dev/null | tail -1)"
    INCREMENTAL=0 ;;
  # Any other AOI (2026-11-25, EuropePV): a country set up by scripts/regional_atlas.py setup,
  # which writes the localized-ResNet config configs/terramind_pv_v<NN>r_resnet50_<aoi>.yaml
  # (the United Kingdom's recipe). Everything a case above spells out is derived instead: the
  # model tag from that file's name, the imagery dates from the AOI's compose_window, the CSP
  # scan from the Geofabrik extract prepare_country_vida.sh fetched (an area scan of a whole
  # country is what failed for Texas, Chile and Indonesia).
  *)
    CONFIG=$(ls configs/terramind_pv_v*r_resnet50_${AOI}.yaml 2>/dev/null | tail -1)
    [ -n "$CONFIG" ] || { echo "unknown AOI $AOI (no case and no configs/terramind_pv_v*r_resnet50_${AOI}.yaml)"; exit 2; }
    MODEL_TAG=$(basename "$CONFIG" .yaml); MODEL_TAG=${MODEL_TAG#terramind_pv_}
    BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
    BASELINE=$V28
    DATE_RANGE=$($PY -c "
import pandas as pd
from earthpv.config import Settings
w = Settings.load().aois['$AOI'].get('compose_window')
a, b = (pd.Timestamp(x) for x in w)
print(f\"{a:%b} - {b:%b %Y}\" if a.year == b.year else f\"{a:%b %Y} - {b:%b %Y}\")")
    [ -n "$DATE_RANGE" ] || { echo "$AOI: no compose_window in configs/aoi.yaml"; exit 2; }
    START_MARKER=$QMARK/${AOI}_compose_done
    _pbf=$(ls ${HOME_DATA:-/home/tobi/earthpv_data}/geofabrik/${AOI}_*/*.osm.pbf 2>/dev/null | tail -1)
    [ -n "$_pbf" ] && CSP_ARGS="--pbf $_pbf"
    INCREMENTAL=0 ;;
esac
# The general model the localized one must beat on the holdout: v5 for the TerraMind countries,
# v28 for the ResNet ones. compare_local_vs_v5.py keeps calling that side "v5" in its record;
# the quality checklist words it "the general model", and the record names the checkpoint.
BASELINE=${BASELINE:-$V5}
COMPOSE_DONE=$QMARK/${AOI}_compose_done
ALT=data/predictions_alt   # the losing checkpoint's diagnostic run

say() { echo "$(date '+%F %T') COMPUTE[$AOI]: $*" | tee -a "$LOG"; }
# One GPU job at a time across both countries (flock), and none while a FOREIGN job holds
# the card: a 6 GB GTX 1060 cannot fit two trainings. "Foreign" = a compute process using
# over 1 GB, because the desktop (nautilus, ptyxis, loupe) keeps small GPU contexts open
# permanently and a plain "any compute app" test would wait forever.
#
# A concurrent session's Nigeria retrain (earthpv-nigeria-localize, launched 2026-09-23)
# trains and infers WITHOUT this lock, so while that unit is alive this also yields to it,
# for at most GPU_YIELD_MAX_S, so a stuck foreign unit cannot park this run forever.
GPU_YIELD_UNITS="earthpv-nigeria-localize"
GPU_YIELD_MAX_S=172800
gpu() {
  local waited=0 u busy
  while :; do
    busy=""
    for u in $GPU_YIELD_UNITS; do systemctl --user is-active --quiet "$u" && busy=$u; done
    [ -z "$busy" ] || [ "$waited" -ge "$GPU_YIELD_MAX_S" ] && break
    say "GPU step waiting for $busy (${waited}s so far)"; sleep 1800; waited=$((waited + 1800))
  done
  # Priority (scripts/gpu_priority.py --preempt, owner 2026-11-07): while its marker file exists
  # the watcher freezes every other GPU job and holds the lock for this country's steps, so a
  # step waits neither for the lock (a frozen job may hold it) nor for the memory test below (a
  # frozen job keeps its memory). Handshake: <marker>.wants (a step asks), <marker>.go (granted).
  local prio="data/.gpu_priority_${AOI}"
  if [ -e "$prio" ]; then
    : > "$prio.wants"
    while [ ! -e "$prio.go" ] && [ -e "$prio" ]; do sleep 5; done
    if [ -e "$prio.go" ]; then
      "$@"; local rc=$?
      rm -f "$prio.wants"
      return $rc
    fi
    rm -f "$prio.wants"   # the watcher went away: take the lock as usual
  fi
  # The busy test counts numeric rows only and fails the step when nvidia-smi itself fails.
  # NVML errors ("Failed to initialize NVML: Driver/library version mismatch") are printed on
  # stdout, and awk compared "Failed" > 1024 as strings: after the driver upgrade of 2026-12-04
  # a step read that as a busy GPU and held the lock for five days instead of failing.
  flock "$GPU_LOCK" bash -c '
    fails=0
    while command -v nvidia-smi >/dev/null; do   # no nvidia-smi: no NVIDIA card to wait for
      if out=$(nvidia-smi --query-compute-apps=used_memory --format=csv,noheader,nounits 2>&1); then
        fails=0
        printf "%s\n" "$out" | awk "\$1 ~ /^[0-9]+\$/ && \$1 + 0 > 1024 {f=1} END {exit !f}" \
          || break
        echo "$(date "+%F %T") GPU busy with a foreign job; waiting" >&2; sleep 300
      else
        case $out in *"No devices were found"*) break ;; esac   # a machine without a card
        fails=$((fails + 1))
        echo "$(date "+%F %T") nvidia-smi failed ($fails of 3): $out" >&2
        if [ "$fails" -ge 3 ]; then
          echo "$(date "+%F %T") GPU unusable (a driver/library mismatch needs a reboot):" \
               "failing this step and releasing the GPU lock" >&2
          exit 1
        fi
        sleep 60
      fi
    done
    exec "$@"' _ "$@"
}

step() {  # step <marker> <command...>
  local m="$MARK/$1"; shift
  if [ -f "$m" ]; then say "skip $(basename "$m") (done)"; return 0; fi
  say "start $(basename "$m"): $*"
  "$@" >> "$LOG" 2>&1
  local rc=$?
  # check-density exits 1 when a region fails its plausibility check: a finding to read,
  # not a reason to abandon the run (CLAUDE.md, "Plausibility gate").
  if [ $rc -ne 0 ] && [ "$(basename "$m")" != "check_density" ]; then
    say "FAILED $(basename "$m") rc=$rc"; exit $rc
  fi
  say "done $(basename "$m") rc=$rc"; echo "$rc" > "$m"
}

# ---- wait for imagery ------------------------------------------------------------------
while [ ! -f "$START_MARKER" ]; do
  say "waiting for $(basename "$START_MARKER") ($(find -L data/composites/$AOI/composites -name composite_0.tif 2>/dev/null | wc -l) cells composited)"
  sleep 1800
done
say "imagery ready: $(find -L data/composites/$AOI/composites -name composite_0.tif | wc -l) cells"

# ---- localized training -----------------------------------------------------------------
step chips $PY -m earthpv.cli chips --aoi $AOI
# Train chips in the one-cell ring around the holdout could see val installations through
# their window; relabel them `buffer` so neither side of the comparison is in-sample.
step val_buffer $PY scripts/mark_val_buffer.py --aoi $AOI

# The val split is geographic (`val_tiles`). Refuse to train on a corpus whose holdout
# came out too small to score -- datamodule.py would silently fall back to a random 20%
# split, and compare_local_vs_v5.py would then score v5 on chips the local model trained on.
if [ ! -f "$MARK/chips_checked" ]; then
  read -r NTRAIN NVAL NPOS < <($PY -c "
import pandas as pd
d = pd.read_parquet('data/chips/$AOI/index.parquet')
print(int((d.split=='train').sum()), int((d.split=='val').sum()), int((d.pv_pixels>0).sum()))")
  say "chips: $NTRAIN train, $NVAL val, $NPOS with PV"
  if [ "${NVAL:-0}" -lt 8 ] || [ "${NTRAIN:-0}" -lt 50 ]; then
    say "FAILED chips_checked: too few chips to train/score (train $NTRAIN, val $NVAL) -- fix val_tiles in configs/aoi.yaml, delete $MARK/chips and re-run"
    exit 1
  fi
  echo "$NTRAIN $NVAL $NPOS" > "$MARK/chips_checked"
fi
read -r NTRAIN NVAL NPOS < "$MARK/chips_checked"
# Local train rows repeated so they are roughly a quarter of the corpus (v5's other
# corpora are ~23,000 train rows), capped at x8 like Zambia's v7.
REPEAT=$($PY -c "print(max(1, min(8, round(7000 / max(1, $NTRAIN)))))")

# ---- what the country's training chips say (2026-12-03, configs/country_training.yaml) ------
# Two per-country switches, both off by default until scripts/training_data_test/ reports:
#   osm_hardneg  the country's OSM confuser classes (water, greenhouses, farm tanks, barns and
#                farmyards, quarries and bare rock, pools, wastewater) as hard-negative chips,
#                merged at x1 (scripts/confuser_negatives.py);
#   roof_ignore  v28's confident blobs on unlabelled roofs burned as ignore, and the
#                size-weighted Tversky loss (scripts/roof_ignore.py).
# The label audit (roof_mine + roof_audit) runs for every country and FLAGs one whose chips
# teach much unmapped rooftop PV as background; the rule is in the switch file. Never fatal.
# All of it before `merge` only, so a country merged earlier resumes exactly as it was.
TRAIN_DIR=data/${AOI}_training
MERGE_SETS="$AOI:$REPEAT"
REGISTERIGN=$($PY scripts/country_training.py $AOI register_ignore)
REGISTER=$($PY scripts/country_training.py $AOI register)
if [ "$REGISTERIGN" = 1 ] && [ -z "$REGISTER" ]; then
  say "FAILED register_ignore: set register in configs/country_training.yaml"
  exit 1
fi
if [ ! -f "$MARK/merge" ]; then
  HARDNEG=$($PY scripts/country_training.py $AOI osm_hardneg)
  ROOFIGN=$($PY scripts/country_training.py $AOI roof_ignore)
  say "training switches: osm_hardneg=$HARDNEG roof_ignore=$ROOFIGN"
  [ "$HARDNEG" = 1 ] && step hardneg $PY scripts/confuser_negatives.py --aoi $AOI \
                          --train-rows $((NTRAIN * REPEAT))
  step roof_mine gpu bash -c "$MLPY scripts/roof_ignore.py mine --aoi $AOI \
                   || echo 'ROOF AUDIT MISSING: roof_ignore.py mine failed (non-fatal)'"
  step roof_audit bash -c "$PY scripts/roof_ignore.py audit --aoi $AOI \
                   || echo 'ROOF AUDIT MISSING: roof_ignore.py audit failed (non-fatal)'"
  if grep -qs '"flagged": true' "$TRAIN_DIR/roof/audit.json" && [ "$ROOFIGN" != 1 ]; then
    say "FLAG roof audit: many unlabelled roof blobs per labelled PV pixel; see $TRAIN_DIR/roof/audit.json and review/index.html, then decide roof_ignore in configs/country_training.yaml (training goes on without it)"
  fi
  HARD_CENTER=$($PY scripts/country_training.py $AOI hard_negative_centers)
  if [ -n "$HARD_CENTER" ]; then
    step hardneg_centers $PY -m earthpv.cli hard-negative-chips --aoi $AOI --centers "$HARD_CENTER"
    rm -f data/chips/${AOI}_hard_neg/index_prebuffer.parquet
    step hardneg_centers_buffer $PY scripts/mark_val_buffer.py --aoi $AOI --chips ${AOI}_hard_neg
  fi
  HN=""
  if [ "$HARDNEG" = 1 ] || [ -n "$HARD_CENTER" ]; then
    [ -f data/chips/${AOI}_hard_neg/index.parquet ] && HN=${AOI}_hard_neg
  fi
  if [ "$ROOFIGN" = 1 ]; then
    step roof_apply $PY scripts/roof_ignore.py apply --aoi $AOI --chips $AOI $HN
    step train_config $PY scripts/roof_ignore.py train-config --config $CONFIG \
                        --out $TRAIN_DIR/train_config.yaml
    echo "$TRAIN_DIR/train_config.yaml" > "$MARK/train_config_path"
    MERGE_SETS="${AOI}_roofign:$REPEAT${HN:+ ${HN}_roofign:1}"
  else
    MERGE_SETS="$AOI:$REPEAT${HN:+ $HN:1}"
  fi
  if [ "$REGISTERIGN" = 1 ]; then
    REGISTER_ARGS=(--register "$REGISTER")
    CUTOFF=$($PY scripts/country_training.py $AOI register_cutoff)
    [ -n "$CUTOFF" ] && REGISTER_ARGS+=(--cutoff "$CUTOFF")
    MIN_KWP=$($PY scripts/country_training.py $AOI register_min_kwp)
    [ -n "$MIN_KWP" ] && REGISTER_ARGS+=(--min-kwp "$MIN_KWP")
    REGISTER_MERGE=""
    for SPEC in $MERGE_SETS; do
      SET=${SPEC%%:*}
      case "$SPEC" in *:*) REP=${SPEC#*:} ;; *) REP=1 ;; esac
      step register_ignore_$SET $PY scripts/register_ignore.py apply --aoi $AOI --chips $SET \
        "${REGISTER_ARGS[@]}"
      REGISTER_MERGE="$REGISTER_MERGE ${SET}_registerign:$REP"
    done
    MERGE_SETS=$REGISTER_MERGE
  fi
fi
# The config `train` uses: the country's own, or with roof_ignore its size-weighted copy.
TRAIN_CONFIG=$(cat "$MARK/train_config_path" 2>/dev/null || echo "$CONFIG")
step merge $PY scripts/merge_chip_index.py --out data/chips/combined_$AOI/index.parquet \
  $BASE_CORPUS $MERGE_SETS
if [ "$($PY scripts/country_training.py $AOI fine_tune_v28)" = 1 ]; then
  step finetune_config $PY scripts/fine_tune_v28.py --config "$TRAIN_CONFIG" \
    --index data/chips/combined_$AOI/index.parquet --run-dir data/models/$MODEL_TAG \
    --out data/${AOI}_training/finetune_config.yaml --v28 "$V28"
  TRAIN_CONFIG=data/${AOI}_training/finetune_config.yaml
fi
step train gpu $MLPY -m earthpv.cli train --config $TRAIN_CONFIG

# The pick and decide markers hold the checkpoint on line 1 and its operating threshold on
# line 2; a one-line marker (every run before 2026-11-06) means 0.3, so re-running an old
# country reproduces it.
# A config with `snapshots:` keeps every epoch, and the local checkpoint is chosen by
# installation recall at the val/mIoU pick's precision (scripts/pick_checkpoint_by_recall.py:
# select on half the val chips, confirm on the other half, false-alarm guard), with the
# threshold that matches it. PICK_BY_RECALL=0, or no snapshots, keeps the val/mIoU pick at 0.3.
if [ ! -s "$MARK/pick" ]; then
  if [ "${PICK_BY_RECALL:-1}" = 1 ] && ls data/models/$MODEL_TAG/snapshots/epoch=*.ckpt >/dev/null 2>&1; then
    say "start pick: installation recall at matched precision over data/models/$MODEL_TAG"
    PICK_WHOLE=()
    [ "${WHOLECELL_SELECT:-0}" = 1 ] && PICK_WHOLE=(--whole-cell --whole-cell-n "${WHOLECELL_N:-150}" \
      --whole-cell-seed "${WHOLECELL_SEED:-20261210}")
    PICKED=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI \
               --run-dir data/models/$MODEL_TAG --average-best-last "${PICK_WHOLE[@]}" 2>>"$LOG" | tail -2)
    if [ ! -f "$(echo "$PICKED" | sed -n 1p)" ]; then  # never let the new picker stop a run
      say "pick_checkpoint_by_recall.py failed; falling back to the val/mIoU pick at 0.3"
      PICKED="$($MLPY scripts/pick_best_checkpoint.py data/models/$MODEL_TAG 2>>"$LOG" | head -1)
0.3"
    fi
  else
    PICKED="$($MLPY scripts/pick_best_checkpoint.py data/models/$MODEL_TAG 2>>"$LOG" | head -1)
0.3"
  fi
  LOCAL=$(echo "$PICKED" | sed -n 1p)
  [ -f "$LOCAL" ] || { say "FAILED pick: no checkpoint in data/models/$MODEL_TAG"; exit 1; }
  echo "$PICKED" > "$MARK/pick"; say "picked checkpoint: $LOCAL at threshold $(echo "$PICKED" | sed -n 2p)"
fi
LOCAL=$(sed -n 1p "$MARK/pick"); LTHR=$(sed -n 2p "$MARK/pick"); LTHR=${LTHR:-0.3}

# ---- the owner's ship rule: whichever scores better on the held-out region ------------
if [ ! -s "$MARK/decide" ]; then
  say "start decide: $LOCAL vs $BASELINE on the $AOI val chips"
  # Both scored at the same pixel precision (2026-11-06); the winner's threshold comes back too.
  DECIDED=$(gpu $MLPY scripts/compare_local_vs_v5.py --aoi $AOI --local "$LOCAL" \
              --local-threshold "$LTHR" --v5 "$BASELINE" 2>>"$LOG" | tee -a "$LOG" | tail -2)
  CHOSEN=$(echo "$DECIDED" | sed -n 1p)
  [ -f "$CHOSEN" ] || { say "FAILED decide: no checkpoint returned"; exit 1; }
  echo "$DECIDED" > "$MARK/decide"; say "done decide: shipping $CHOSEN at threshold $(echo "$DECIDED" | sed -n 2p) (results/${AOI}_checkpoint_decision.json)"
fi
CHOSEN=$(sed -n 1p "$MARK/decide"); THR=$(sed -n 2p "$MARK/decide"); THR=${THR:-0.3}
if [ "$CHOSEN" = "$LOCAL" ]; then OTHER=$BASELINE; else OTHER=$LOCAL; fi
# The loser's matched threshold, for the diagnostic run below (0.3 for an old decision).
OTHER_THR=$($PY -c "
import json
d = json.load(open('results/${AOI}_checkpoint_decision.json'))
print(d.get('thresholds', {}).get('v5' if d['winner'] == 'local' else 'local', 0.3))" 2>/dev/null || echo 0.3)

# ---- whole cells: the ship rule above sees only holdout chips (2026-12-10) ------------------
# Chips cut around mapped PV cannot see false objects over open countryside: Indonesia's
# localized v48r drew 2.7x v28's unmapped objects per 1,000 km2 over random cells away from its
# training chips, and its holdout could not tell. scripts/wholecell_guard.py infers both
# checkpoints over 150 seeded cells holding none of the country's training chips and keeps the
# chosen one unless it draws more than 1.5x the other's unmapped objects + 1 per 1,000 km2, each
# at its own threshold; then the other ships at its threshold (results/<aoi>_wholecell_guard.json,
# which the quality checklist reads). The marker holds what ships, two lines as decide. It runs
# only before inference: a run already inferring keeps its decision. WHOLECELL_GUARD=0 skips
# it; a failure is never fatal and keeps the holdout decision.
if [ ! -s "$MARK/wholecell" ]; then
  if [ "${WHOLECELL_GUARD:-1}" != 1 ]; then
    say "wholecell guard skipped (WHOLECELL_GUARD=0)"
    printf '%s\n%s\n' "$CHOSEN" "$THR" > "$MARK/wholecell"
  elif [ -f "$MARK/infer" ] || ls data/predictions/$AOI/prob/*.tif >/dev/null 2>&1; then
    say "wholecell guard skipped: inference had already started (the holdout decision stands)"
    printf '%s\n%s\n' "$CHOSEN" "$THR" > "$MARK/wholecell"
  else
    say "start wholecell: $CHOSEN @$THR vs $OTHER @$OTHER_THR over random cells away from the training chips"
    GUARDED=$(gpu $PY scripts/wholecell_guard.py --aoi $AOI --chosen "$CHOSEN" --chosen-thr $THR \
                --other "$OTHER" --other-thr $OTHER_THR 2>>"$LOG" | tee -a "$LOG" | tail -2)
    if [ ! -f "$(echo "$GUARDED" | sed -n 1p)" ]; then
      say "wholecell_guard.py failed (non-fatal); the holdout decision stands"
      GUARDED=$(printf '%s\n%s' "$CHOSEN" "$THR")
    fi
    echo "$GUARDED" > "$MARK/wholecell"
    say "done wholecell: shipping $(echo "$GUARDED" | sed -n 1p) at threshold $(echo "$GUARDED" | sed -n 2p)"
  fi
fi
if [ "$(sed -n 1p "$MARK/wholecell")" != "$CHOSEN" ]; then  # the guard swapped the models
  OTHER=$CHOSEN; OTHER_THR=$THR; CHOSEN=$(sed -n 1p "$MARK/wholecell")
fi
THR=$(sed -n 2p "$MARK/wholecell"); THR=${THR:-0.3}

# ---- inference ----------------------------------------------------------------------------
if [ "$INCREMENTAL" = 1 ]; then
  # Compose is still running. Keep inference caught up every 6 h (infer resumes per cell),
  # so when compose finishes only the last cells remain.
  while [ ! -f "$COMPOSE_DONE" ]; do
    say "incremental infer ($(find -L data/composites/$AOI/composites -name composite_0.tif | wc -l) cells composited, $(ls data/predictions/$AOI/prob 2>/dev/null | wc -l) inferred)"
    gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CHOSEN" >> "$LOG" 2>&1 \
      || say "incremental infer rc=$? (retried next round)"
    sleep 21600
  done
  say "compose finished: $(find -L data/composites/$AOI/composites -name composite_0.tif | wc -l) cells"
fi
step infer gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$CHOSEN"
# What the shipped model finds over whole cells that the other does not (2026-12-03): the
# holdout sees no false object outside its chips and credits no PV that OSM lacks. 100 seeded
# cells, the other model inferred there, and a Sentinel-2-only page of 30 random objects only
# the chosen model draws (and 30 only the other draws): data/<aoi>_training/added/. Look at
# it before the atlas is published. Never fatal.
step added_review gpu bash -c "$PY scripts/added_detections.py chain --aoi $AOI \
                     --chosen '$CHOSEN' --chosen-thr $THR --other '$OTHER' --other-thr $OTHER_THR \
                     || echo 'ADDED-DETECTIONS PAGE MISSING: added_detections.py chain failed (non-fatal)'"

# ---- segmentation half of the main workflow (as scripts/run_nigeria_pipeline.sh) --------
# NO --max-building-dist: that is the leads recipe and would drop ground-mount in farmland.
# --building-buffer-m 500 (not the 2 km default): Vietnam's candidates reach 1,897 of its
# 3,127 cells, and every footprint within 2 km of one of them was OOM-killed three times at
# 14 GB (2026-09-26). Placement and rank_score only use buildings within ~40 m.
# --stream-buildings: fetch/join/discard per 0.25-deg chunk instead of holding a national
# building table. Verified on Vietnam: identical placement and overlap for all 6,536
# candidates and identical distance for all 6,321 within 500 m, at 1.9 GB against 14-18.5 GB.
step postprocess  $PY -m earthpv.cli postprocess --aoi $AOI --threshold $THR --building-buffer-m 500 --stream-buildings
# Solar-thermal (CSP mirror fields, solar water heaters) was dropped from the LABELS by the
# queue (scripts/drop_solar_thermal.py); drop the model candidates lying mostly inside those
# polygons too, before anything reads candidates.parquet. A no-op where nothing was dropped.
step thermal      $PY scripts/drop_solar_thermal.py --aoi $AOI --candidates
# Solar parks OpenStreetMap tags as planned, under construction or disused (owner, 2026-12-17;
# earthpv.osm_lifecycle): pulled from Overpass with backoff, screened at this run's own rasters
# and threshold, and the parks tagged as built but named or dated otherwise listed for a person
# (results/${AOI}_osm_lifecycle/review.csv). From the run's Geofabrik extract where it has one
# (CSP_ARGS, as the thermal filter), Overpass otherwise. Before export, so a planned park holds back no lead,
# and before calibrate and osm_solar, which leave planned ones out and credit one under
# construction at the share with panels. Fatal: without it the page would count planned parks.
_lc_pbf=${CSP_ARGS:-}; _lc_pbf=${_lc_pbf#--pbf }; LC_ARGS=""
[ -n "${CSP_ARGS:-}" ] && [ -f "$_lc_pbf" ] && LC_ARGS="--pbf $_lc_pbf"
step lifecycle    $PY scripts/osm_lifecycle.py all --aoi $AOI $LC_ARGS \
                     --prob-dir data/predictions/$AOI/prob --threshold $THR
step export       $PY -m earthpv.cli export --aoi $AOI --exclude-mapped --min-distance-m 100
# Model outlines above the 100,000 m2 merge cap with no mapped solar nearby: queue every one,
# largest first, and write its on-disk review package, three Sentinel-2 composite panels each
# (the only imagery a verdict may rest on, owner 2026-11-20), a review page and a JOSM layer
# (scripts/oversize_review.py; data/oversize_review/index.html lists every country).
# Nothing counts until a person judges the page and runs `oversize_review.py apply`, so the atlas
# below keeps the cap; a failure here (no outlines, no network) never stops the chain. Each draw
# is tried twice, two minutes apart: on 2026-11-09 a DNS outage left Belgium with no page while
# the step still read done.
step oversize_review bash -c "$PY scripts/oversize_review.py draw --aoi $AOI --labels $LABELS \
                     || { sleep 120; $PY scripts/oversize_review.py draw --aoi $AOI --labels $LABELS; } \
                     || echo 'REVIEW PAGE MISSING: oversize review package failed (non-fatal); re-run pixi run blob-review draw --aoi $AOI'"
# The same review for the large leads BELOW the cap, 10,000 m2 up to it, on roofs and on the
# ground (owner, 2026-11-10; scripts/oversize_review.py --kind large, data/large_review/index.html),
# done in JOSM while mapping since 2026-11-20: `draw` writes the JOSM layer, no page. These
# already count, each at its size bin's P(real); one mapped counts from the map once the
# country's solar is pulled again. Never fatal either.
step large_review bash -c "$PY scripts/oversize_review.py --kind large draw --aoi $AOI --labels $LABELS \
                     || { sleep 120; $PY scripts/oversize_review.py --kind large draw --aoi $AOI --labels $LABELS; } \
                     || echo 'REVIEW PAGE MISSING: large installation review package failed (non-fatal); re-run pixi run large-review draw --aoi $AOI'"
# Ranking of large OSM power=plant perimeters by how much of each the model lights up.
# Review artefacts ONLY; an exclusion list is hand-audited and never auto-applied.
step screen       $PY scripts/screen_osm_ground_perimeters.py --aoi $AOI --labels "$LABELS" \
                     --prob-dir data/predictions/$AOI/prob --min-area-m2 50000 --threshold $THR \
                     --out results/${AOI}_osm_ground_screen/screen_full.csv \
                     --png-dir results/${AOI}_osm_ground_screen
# No quadrat, no register: precision-honest floor, recall deliberately not corrected.
step calibrate    $PY -m earthpv.cli calibrate-candidates --aoi $AOI --recall-reference none
step density      $PY -m earthpv.cli density --aoi $AOI --districts --threshold $THR
step check_density $PY -m earthpv.cli check-density --aoi $AOI
# --labels pins this to the country's own pull (the default pools every country's file).
# --keep-detected-screen: the 5 km2 ground cap is a German measurement; Vietnam's five
# largest mapped parks (5.6-8.3 km2, ~1.9 GWp) are 92-99% detected by the model, and India's
# biggest parks are tens of km2. Above the cap a feature is kept only on that evidence.
step osm_solar    $PY scripts/prepare_national_osm_solar.py --aoi $AOI --labels "$LABELS" \
                     --keep-detected-screen results/${AOI}_osm_ground_screen/screen_full.csv
# Solar thermal power plants (CSP): Best and Verified count them at their electric rating
# (2026-11-07). Writes data/labels/${AOI}_csp_plants.parquet, which the atlas reads by itself,
# and drops any feature lying inside a CSP plant (mirror rows drawn with the PV preset) from
# the national file. Non-fatal: without the table the page says solar thermal was not checked.
step csp          bash -c "$PY scripts/solar_thermal_plants.py --aoi $AOI --osm-solar $OSM ${CSP_ARGS:-} \
                     || echo 'solar thermal plants failed (non-fatal)'"
# --include-offgrid-osm: every label cell is in the compose selection, so this is a no-op
# unless a label cell never composited (cloud); then it keeps that hand-mapped capacity
# rather than dropping it, as France and Germany do.
step atlas        $PY -m earthpv.cli atlas --aoi $AOI --osm-solar "$OSM" --include-offgrid-osm \
                     --imagery-date-range "$DATE_RANGE" \
                     --out results/${AOI}_pv_evidence_atlas.html
# Mapping leads, a default for every atlas (owner, 2026-11-13). The run's outlines more than
# 100 m from mapped solar, screened and split into leads and blobs, go to the lead release
# (scripts/release_leads.py: this country's two files, README.md and SHA256SUMS uploaded, and
# configs/atlas_leads.json updated, to be committed with the page), then the page above gets
# its Downloads link (scripts/patch_atlas_leads.py, from the template it was just built from).
# Tried twice, never fatal: without it the page simply has no lead link.
step leads        bash -c "{ $PY scripts/release_leads.py --aoi $AOI --upload \
                     || { sleep 120; $PY scripts/release_leads.py --aoi $AOI --upload; }; } \
                     && $PY scripts/patch_atlas_leads.py results/${AOI}_pv_evidence_atlas.html \
                          --old-template src/earthpv/templates/pv_evidence_atlas.html \
                     || echo 'LEADS MISSING: lead release failed (non-fatal); re-run scripts/release_leads.py --aoi $AOI --upload and scripts/patch_atlas_leads.py'"
# Every outline behind the page in one GeoParquet, a default for every atlas too (owner,
# 2026-11-13): the run's model outlines and the OSM features the atlas counts go to the polygon
# release (scripts/release_polygons.py: this country's file, README.md and SHA256SUMS uploaded,
# configs/atlas_polygons.json updated, to be committed with the page), then the page gets its
# Downloads card (scripts/patch_atlas_polygons.py). Tried twice, never fatal.
step polygons     bash -c "{ $PY scripts/release_polygons.py --aoi $AOI --upload \
                     || { sleep 120; $PY scripts/release_polygons.py --aoi $AOI --upload; }; } \
                     && $PY scripts/patch_atlas_polygons.py results/${AOI}_pv_evidence_atlas.html \
                          --old-template src/earthpv/templates/pv_evidence_atlas.html \
                     || echo 'POLYGONS MISSING: polygon release failed (non-fatal); re-run scripts/release_polygons.py --aoi $AOI --upload and scripts/patch_atlas_polygons.py'"
# The page's layer of planned and under-construction parks, which it fetches at run time:
# docs/assets/labels/osm_lifecycle/${AOI}.geojson, committed with the page. Never fatal.
step lifecycle_page bash -c "$PY scripts/osm_lifecycle.py publish --aoi $AOI \
                     || echo 'LIFECYCLE LAYER MISSING: re-run scripts/osm_lifecycle.py publish --aoi $AOI'"
touch "$QMARK/${AOI}_atlas_done"
# SKIP_DIAGNOSTIC=1 (the 2026-10-10 queue): stop at the deliverable. The losing checkpoint's
# whole-country run below holds the GPU for hours that the next country's training needs;
# it is re-run afterwards by launching this script again without the flag.
if [ "${SKIP_DIAGNOSTIC:-0}" = 1 ]; then say "ATLAS DONE (diagnostic deferred; chosen $CHOSEN)"; exit 0; fi

# ---- diagnostic: the losing checkpoint over the whole country --------------------------
# AFTER the atlas, so a failure here cannot cost the deliverable. The decision itself was
# made on the held-out region only; this is the whole-country population-shape comparison
# (candidate count, median area, blobs) that France and Nigeria reported.
step infer_other  gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$OTHER" --out-dir $ALT
step postprocess_other $PY -m earthpv.cli postprocess --aoi $AOI --pred-dir $ALT --threshold $OTHER_THR --building-buffer-m 500 --stream-buildings
step compare      $PY scripts/compare_checkpoints_vs_mapped.py --labels "$LABELS" \
                     --model chosen:data/predictions/$AOI/candidates.parquet:data/predictions/$AOI/prob \
                     --model other:$ALT/$AOI/candidates.parquet:$ALT/$AOI/prob
say "ALL DONE (chosen $CHOSEN)"

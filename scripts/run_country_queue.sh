#!/usr/bin/env bash
# Morocco, Egypt, Yemen, South Africa: the unattended queue behind the 2026-10-10 run
# (Poland added 2026-10-19, Namibia 2026-10-28, Türkiye 2026-10-29, Spain 2026-11-02,
# Portugal, Belgium, the Netherlands, Luxembourg and Italy 2026-11-07, Denmark 2026-11-08,
# California, Texas and Mexico 2026-11-10; the two states share data/vida/USA.parquet;
# Chile 2026-11-13, behind Mexico; Australia 2026-11-14, behind Chile; Indonesia
# 2026-11-20, behind Australia; the United Kingdom 2026-11-25).
#
# Generalises scripts/run_vn_in_queue.sh from two hard-wired countries to an ordered list.
# This script owns the NETWORK LANE -- label pulls and compose, one country at a time in
# priority order -- and hands each composed country to its own compute unit
# (scripts/run_country_compute.sh, SKIP_DIAGNOSTIC=1), which overlaps the next country's
# compose. GPU steps inside those units serialize on data/.gpu.lock.
#
# Everything here is a tick loop over files and units, so it is safe to kill and relaunch
# at any time; it re-derives its state from disk. Status: bash scripts/country_queue_status.sh
#
#   systemd-run --user --collect --unit=earthpv-country-queue -p WorkingDirectory="$PWD" \
#     -p LimitNOFILE=65536:65536 -p MemoryMax=4G bash scripts/run_country_queue.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
QMARK=data/country_queue_markers
LOG=data/country_queue.log
mkdir -p "$QMARK"
say() { echo "$(date '+%F %T') QUEUE: $*" | tee -a "$LOG"; }

# aoi | bbox for the Overpass pull | ISO3 | Overpass tile grid | optional building floor per
# cell (default MIN_BUILDINGS) | optional AOI whose compose must be done before this one's
# starts (labels may pull earlier). Order = priority.
COUNTRIES="
morocco|-13.2,27.6,-1.0,35.95|MAR|4x3
egypt|24.7,22.0,36.9,31.7|EGY|4x4
yemen|41.8,12.1,54.6,19.0|YEM|4x3
south_africa|16.4,-34.9,32.9,-22.1|ZAF|8x6
poland|14.0,49.0,24.2,54.9|POL|5x4
namibia|11.7,-29.0,25.3,-16.9|NAM|4x4
turkiye|25.6,35.8,44.9,42.2|TUR|10x4
spain|-18.2,27.6,4.4,43.9|ESP|12x9|1
portugal|-31.4,30.0,-6.1,42.2|PRT|12x6
belgium|2.5,49.4,6.5,51.6|BEL|6x4
netherlands|3.3,50.7,7.3,53.6|NLD|8x6
luxembourg|5.7,49.4,6.6,50.2|LUX|2x2
italy|6.6,35.4,18.6,47.1|ITA|10x10
denmark|8.0,54.5,15.3,57.8|DNK|8x4
california|-124.5,32.5,-114.1,42.1|USA|10x10
texas|-106.7,25.8,-93.4,36.6|USA|12x10
mexico|-118.5,14.5,-86.6,32.8|MEX|16x10
chile|-109.5,-56.6,-66.4,-17.4|CHL|10x20||mexico
australia|112.9,-43.8,159.2,-9.1|AUS|24x18||chile
indonesia|95.0,-11.1,141.1,6.0|IDN|23x9||australia
united_kingdom|-8.7,49.8,1.8,60.9|GBR|20x20
"
# Rows written by a regional campaign (scripts/regional_atlas.py setup, 2026-11-25: EuropePV)
# live in configs/queue/<region>.rows, same fields plus a seventh: the country's Geofabrik
# region(s), comma-separated. A row with one takes its labels from that extract
# (scripts/labels_from_pbf.py) instead of Overpass: prepare_country_vida.sh has already
# downloaded it for the building fill, and on 2026-11-25 every Overpass mirror failed.
for _rows in configs/queue/*.rows; do
  [ -f "$_rows" ] && COUNTRIES="$COUNTRIES$(grep -vE '^[[:space:]]*(#|$)' "$_rows")
"
done
AOIS=$(echo "$COUNTRIES" | awk -F'|' 'NF {print $1}')
# QUEUE_ONLY="<aoi> ..." limits this instance to those countries, so a new country can run
# beside a queue already working through the others without restarting it. Launch guards
# are per unit, so two instances overlapping on one country do not double-launch.
AOIS=${QUEUE_ONLY:-$AOIS}

# Compose settings exactly as scripts/run_vn_in_queue.sh, which carries the measurements
# behind each one (Nigeria livelock post-mortem, the 2026-09-24 dead-connection fix, the
# 2026-09-25 Python-side timeout).
PC_TIMEOUT_S=1800
STALL_S=900
WORKERS=4
MIN_BUILDINGS=1000
GDAL_NET_ENV="--setenv=GDAL_HTTP_TCP_KEEPALIVE=YES --setenv=GDAL_HTTP_TCP_KEEPIDLE=60 \
  --setenv=GDAL_HTTP_TCP_KEEPINTVL=30 --setenv=GDAL_HTTP_LOW_SPEED_TIME=60 \
  --setenv=GDAL_HTTP_LOW_SPEED_LIMIT=1 --setenv=GDAL_HTTP_CONNECTTIMEOUT=30 \
  --setenv=GDAL_HTTP_MAX_RETRY=5 --setenv=GDAL_HTTP_RETRY_DELAY=5 \
  --setenv=EARTHPV_NET_TIMEOUT_S=120 --setenv=EARTHPV_FORCE_IPV4=1"
COVERAGE_MIN=97
MAX_UNPRODUCTIVE=6
ROUND_PROGRESS_MIN=10
ROUND_WAIT=3600
DISK_MIN_HOME_GB=${DISK_MIN_HOME_GB:-5}   # owner 2026-11-22: 5 GB for every country (was 120)
DISK_MIN_AIDISC_GB=${DISK_MIN_AIDISC_GB:-5}   # owner 2026-11-26: 5 GB on every drive (was 6)
# Mexico, Chile and Australia keep their data on the moreaidata partition (owner,
# 2026-11-11), which the two checks above never saw: a compose there would fill it to
# zero and take the chains writing chips and predictions there with it.
MORE=/run/media/tobi/moreaidata
DISK_MIN_MORE_GB=${DISK_MIN_MORE_GB:-5}   # owner 2026-11-26: 5 GB on every drive (was 15)
# New datasets go on the SD card (owner, 2026-12-02; EuropePV wave 2 from Norway, Finland and
# the Baltics on). It is removable and mounted by udisks only: unmounted, its links dangle and
# a compose there fails every cell, which the round book-keeping below would read as
# unproductive rounds and accept as a shortfall. So an instance whose countries keep their
# composites there reads an unmounted card as full; an instance with none never looks at it.
SD=/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238
DISK_MIN_SD_GB=${DISK_MIN_SD_GB:-5}
# The datatrav USB stick (2026-12-11 on: China, Brazil, Canada; Ukraine 2026-12-17) is
# removable in the same way: the same guard, for an instance whose composites link there.
DT=/run/media/tobi/datatrav
DISK_MIN_DT_GB=${DISK_MIN_DT_GB:-5}
COMPUTE_MAX_FAILS=3
# Countries whose solar-thermal check looks the label elements up by OSM id instead of scanning
# the bbox (drop_solar_thermal.py --by-id: the same droppable set, and the one that answers at
# India's size). Indonesia's bbox is 46 x 17 degrees; Chile's area scan failed on every mirror
# for a day (2026-11-20).
THERMAL_BY_ID=${THERMAL_BY_ID:-indonesia united_kingdom}
MAX_COMPUTE_UNITS=2      # two chains may overlap (one training, one on CPU); RAM is 30 GB

unit_active() { systemctl --user is-active --quiet "$1"; }
built() { find -L "data/composites/$1/composites" -name composite_0.tif 2>/dev/null | wc -l; }
selected() { grep -aoE "Selected [0-9]+ cells" "data/compose_$1.log" 2>/dev/null | tail -1 | grep -oE "[0-9]+"; }
free_gb() { df -BG --output=avail "$1" | tail -1 | tr -dc 0-9; }
field() { echo "$COUNTRIES" | awk -F'|' -v a="$1" -v k="$2" '$1 == a {print $k}'; }
floor_of() { local v; v=$(field "$1" 5); echo "${v:-$MIN_BUILDINGS}"; }
vida_ok() { local f="data/vida/$(field "$1" 3).parquet"; [ -s "$f" ] && [ ! -e "$(readlink -f "$f").part" ]; }
labels_ok() { [ -s "data/labels/$1_overpass_solar.parquet" ]; }
compose_active() {
  systemctl --user list-units --type=service --state=active --no-legend 'earthpv-compose-*' 2>/dev/null | grep -q .
}
n_compute_active() {
  systemctl --user list-units --type=service --state=active --no-legend 'earthpv-*-compute.service' 2>/dev/null | wc -l
}
uses_drive() {
  local a; for a in $AOIS; do case "$(readlink "data/composites/$a")" in "$1"/*) return 0 ;; esac; done
  return 1
}
uses_sd() { uses_drive "$SD"; }
val_empty() {
  $PY -c "
from earthpv.config import Settings
import sys; sys.exit(0 if not Settings.load().aois['$1'].get('val_tiles') else 1)"
}

launch_labels() {  # full pull (placement needs the VIDA file); cached tiles are reused
  local aoi=$1 n last
  unit_active "earthpv-$aoi-labels" && return 0
  # The fetch-only pass for all four runs as its own unit (scripts/pull_labels_mena_za.sh);
  # never race it on THIS country's tile cache. Once it has logged this country's return
  # code every tile is cached, and the full pull makes no Overpass requests at all.
  if unit_active earthpv-labels-mena-za && \
     ! grep -q "LABELS\[$aoi\] rc=0" data/labels_mena_za.log 2>/dev/null; then return 0; fi
  n=$(cat "$QMARK/${aoi}_labels_launches" 2>/dev/null || echo 0)
  last=$(stat -c %Y "$QMARK/${aoi}_labels_launches" 2>/dev/null || echo 0)
  [ $(( $(date +%s) - last )) -lt 1800 ] && return 0
  [ "$n" -ge 4 ] && return 0
  echo $((n + 1)) > "$QMARK/${aoi}_labels_launches"
  local gf pbfs r f
  gf=$(field "$aoi" 7)
  if [ -n "$gf" ]; then
    # Labels from the Geofabrik extract(s) prepare_country_vida.sh fetched (md5-checked: `.ok`).
    pbfs=""
    for r in ${gf//,/ }; do
      f=$(ls ${HOME_DATA:-/home/tobi/earthpv_data}/geofabrik/${aoi}_*/"$(basename "$r")"-*.osm.pbf.ok 2>/dev/null | tail -1)
      [ -n "$f" ] && pbfs="$pbfs ${f%.ok}"
    done
    if [ -z "$pbfs" ]; then say "$aoi: no Geofabrik extract on disk yet for $gf"; return 0; fi
    say "launching $aoi labels from the Geofabrik extract (attempt $((n + 1))):$pbfs"
    systemd-run --user --collect --unit="earthpv-$aoi-labels" -p WorkingDirectory="$PWD" \
      -p MemoryMax=10G bash -c "$PY scripts/labels_from_pbf.py --aoi $aoi --iso3 $(field "$aoi" 3) \
        --pbf $pbfs --thermal-marker $QMARK/${aoi}_thermal_checked \
        >> data/${aoi}_labels.log 2>&1" >/dev/null
    return 0
  fi
  say "launching $aoi labels pull (attempt $((n + 1)))"
  systemd-run --user --collect --unit="earthpv-$aoi-labels" -p WorkingDirectory="$PWD" \
    -p MemoryMax=10G bash -c "$PY scripts/overpass_labels_chunked.py --bbox=$(field "$aoi" 2) \
      --iso3 $(field "$aoi" 3) --name $aoi --tiles $(field "$aoi" 4) --timeout 300 --retries 8 \
      >> data/${aoi}_labels.log 2>&1" >/dev/null
}

start_compose() {
  local aoi=$1
  say "compose round for $aoi starting at $(built "$aoi") cells"
  echo "$(built "$aoi")" > "$QMARK/${aoi}_round_start"
  find -L "data/composites/$aoi/composites" -name '*.tif.tmp' -delete 2>/dev/null
  systemd-run --user --collect --unit="earthpv-compose-$aoi" -p WorkingDirectory="$PWD" \
    -p LimitNOFILE=65536:65536 -p MemoryMax=12G \
    --setenv=EARTHPV_PC_TIMEOUT_S=$PC_TIMEOUT_S --setenv=EARTHPV_REQUIRE_BOUNDARY=1 \
    $GDAL_NET_ENV \
    bash scripts/compose_loop.sh "$aoi" 0 "$(floor_of "$aoi")" $WORKERS 3600 $STALL_S \
      "--resampling nearest" >/dev/null
}

finish_round() {  # book-keeping after a compose unit exits (as run_vn_in_queue.sh)
  local aoi=$1 sel got pct start gained unprod
  [ -f "$QMARK/${aoi}_round_start" ] || return 0
  sel=$(selected "$aoi"); got=$(built "$aoi")
  start=$(cat "$QMARK/${aoi}_round_start"); rm -f "$QMARK/${aoi}_round_start"
  gained=$((got - start))
  if [ -z "$sel" ] || [ "$sel" -eq 0 ]; then
    say "WARNING: $aoi compose never logged a cell selection (see data/compose_$aoi.log)"; return 0
  fi
  pct=$((100 * got / sel))
  say "$aoi compose round done: $got/$sel cells (${pct}%), +$gained"
  if [ "$pct" -ge "$COVERAGE_MIN" ]; then
    echo "$got/$sel (${pct}%)" > "$QMARK/${aoi}_compose_done"
    say "$aoi COMPOSE DONE: $got/$sel (${pct}%)"; return 0
  fi
  unprod=$(cat "$QMARK/${aoi}_unproductive" 2>/dev/null || echo 0)
  if [ "$gained" -lt "$ROUND_PROGRESS_MIN" ]; then unprod=$((unprod + 1)); else unprod=0; fi
  echo "$unprod" > "$QMARK/${aoi}_unproductive"
  if [ "$unprod" -ge "$MAX_UNPRODUCTIVE" ]; then
    echo "$got/$sel (${pct}%) SHORTFALL after $unprod unproductive rounds" > "$QMARK/${aoi}_compose_done"
    say "$aoi COMPOSE ACCEPTED WITH SHORTFALL: $got/$sel (${pct}%)"
  elif [ "$gained" -lt "$ROUND_PROGRESS_MIN" ]; then
    touch "$QMARK/${aoi}_cooldown"; say "$aoi round unproductive ($unprod/$MAX_UNPRODUCTIVE); cooling down ${ROUND_WAIT}s"
  fi
}

maybe_compute() {
  local aoi=$1 fails
  [ -f "$QMARK/${aoi}_compose_done" ] || return 0
  [ -f "$QMARK/${aoi}_atlas_done" ] && return 0
  [ -f "$QMARK/${aoi}_thermal_checked" ] || return 0
  unit_active "earthpv-$aoi-compute" && return 0
  if grep -q "ATLAS DONE" "data/${aoi}_pipeline.log" 2>/dev/null; then
    touch "$QMARK/${aoi}_atlas_done"; say "$aoi atlas finished"; return 0
  fi
  [ "$(n_compute_active)" -ge "$MAX_COMPUTE_UNITS" ] && return 0
  fails=$(cat "$QMARK/${aoi}_compute_launches" 2>/dev/null || echo 0)
  if [ "$fails" -ge "$COMPUTE_MAX_FAILS" ]; then
    [ -f "$QMARK/${aoi}_needs_attention" ] || { touch "$QMARK/${aoi}_needs_attention"; \
      say "NEEDS ATTENTION: $aoi compute unit launched $fails times without an atlas; see data/${aoi}_pipeline.log"; }
    return 0
  fi
  if val_empty "$aoi"; then
    say "$aoi has no val_tiles: choosing the holdout from the label map (scripts/pick_val_region.py)"
    if ! $PY scripts/pick_val_region.py --aoi "$aoi" --min-buildings "$(floor_of "$aoi")" --write >> "$LOG" 2>&1; then
      say "NEEDS ATTENTION: $aoi holdout could not be chosen automatically"
      touch "$QMARK/${aoi}_needs_attention"; return 0
    fi
  fi
  echo $((fails + 1)) > "$QMARK/${aoi}_compute_launches"
  say "launching $aoi compute chain (launch $((fails + 1))/$COMPUTE_MAX_FAILS)"
  systemd-run --user --collect --unit="earthpv-$aoi-compute" -p WorkingDirectory="$PWD" \
    -p LimitNOFILE=65536:65536 -p MemoryMax=14G \
    --setenv=QMARK=$QMARK --setenv=SKIP_DIAGNOSTIC=1 \
    --setenv=HOME_DATA="${HOME_DATA:-/home/tobi/earthpv_data}" \
    bash scripts/run_country_compute.sh "$aoi" >/dev/null
}

say "queue start (pid $$): $(echo $AOIS)"
while true; do
  # ---- labels: full pull per country once its VIDA file has landed ------------------------
  for a in $AOIS; do
    labels_ok "$a" || { vida_ok "$a" && launch_labels "$a"; }
  done
  # ...then drop solar-thermal (CSP, water heaters) once, before anything trains on them.
  # Morocco 2026-10-10: 1,697 of 3,440 features, 20.2 km2, were Noor Ouarzazate 1-3 CSP.
  for a in $AOIS; do
    if labels_ok "$a" && [ ! -f "$QMARK/${a}_thermal_checked" ] && ! unit_active "earthpv-$a-labels"; then
      byid=""; case " $THERMAL_BY_ID " in *" $a "*) byid="--by-id" ;; esac
      if $PY scripts/drop_solar_thermal.py --aoi "$a" $byid >> "$LOG" 2>&1; then
        touch "$QMARK/${a}_thermal_checked"; say "$a solar-thermal check done"
      else say "$a solar-thermal check failed (Overpass?); retried next tick"; fi
    fi
  done

  # ---- disk guard -----------------------------------------------------------------------
  hf=$(free_gb /); af=$(free_gb /run/media/tobi/aidisc)
  if mountpoint -q "$MORE"; then mf=$(free_gb "$MORE"); else mf=9999; fi   # unmounted: links dangle anyway
  if ! uses_sd; then sf=9999; elif mountpoint -q "$SD"; then sf=$(free_gb "$SD"); else sf=0; fi
  if ! uses_drive "$DT"; then tf=9999; elif mountpoint -q "$DT"; then tf=$(free_gb "$DT"); else tf=0; fi
  if [ "$hf" -lt "$DISK_MIN_HOME_GB" ] || [ "$af" -lt "$DISK_MIN_AIDISC_GB" ] || [ "$mf" -lt "$DISK_MIN_MORE_GB" ] \
     || [ "$sf" -lt "$DISK_MIN_SD_GB" ] || [ "$tf" -lt "$DISK_MIN_DT_GB" ]; then
    say "DISK GUARD: / ${hf}G free, aidisc ${af}G free, moreaidata ${mf}G free, SD card $( [ "$sf" = 9999 ] && echo unused || { mountpoint -q "$SD" && echo "${sf}G free" || echo UNMOUNTED; })," \
      "datatrav $( [ "$tf" = 9999 ] && echo unused || { mountpoint -q "$DT" && echo "${tf}G free" || echo UNMOUNTED; })" \
      "-- stopping compose until space returns"
    for a in $AOIS; do unit_active "earthpv-compose-$a" && systemctl --user stop "earthpv-compose-$a"; done
    sleep 1800; continue
  fi

  # ---- network lane: one compose at a time, first ready country in priority order -------
  for a in $AOIS; do unit_active "earthpv-compose-$a" || finish_round "$a"; done
  if ! compose_active; then
    for a in $AOIS; do
      [ -f "$QMARK/${a}_compose_done" ] && continue
      vida_ok "$a" && labels_ok "$a" || continue
      after=$(field "$a" 6)   # owner: Chile after Mexico (2026-11-13), Australia after Chile (11-14)
      [ -n "$after" ] && [ ! -f "$QMARK/${after}_compose_done" ] && continue
      cd_file="$QMARK/${a}_cooldown"
      if [ -f "$cd_file" ] && [ $(( $(date +%s) - $(stat -c %Y "$cd_file") )) -lt $ROUND_WAIT ]; then
        continue   # cooling down after an unproductive round; let the next country use the link
      fi
      rm -f "$cd_file"; start_compose "$a"; break
    done
  fi

  # ---- compute lanes ----------------------------------------------------------------------
  for a in $AOIS; do maybe_compute "$a"; done

  all=1; for a in $AOIS; do [ -f "$QMARK/${a}_atlas_done" ] || all=0; done
  if [ "$all" = 1 ]; then say "every country has its atlas; queue exiting"; break; fi
  sleep 300
done

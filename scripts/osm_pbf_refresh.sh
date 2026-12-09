#!/usr/bin/env bash
# Bring an OSM extract forward to the latest minute with the planet's minutely diffs, and clip it
# back to a box. For a quick re-pull after the owner maps more (2026-11-26, Australia v62r: the
# 13:00Z extract was 5 hours behind the owner's latest mapping; ~300 diffs of ~40 KB each).
#
#   scripts/osm_pbf_refresh.sh IN.osm.pbf BBOX OUT_PREFIX
#
# IN must carry header option osmosis_replication_timestamp (Geofabrik extracts and this script's
# own output do). Writes OUT_PREFIX-<YYYYmmddTHHMMZ>.osm.pbf with that header set to the latest
# diff's timestamp and prints its path as the last line. Diffs are cached in
# <dir of OUT_PREFIX>/diffs_minute/.
#
# The diff range starts a few minutes before IN's timestamp: with a contiguous range that runs to
# the latest diff, an object touched in the overlap ends at its newest version anyway, whereas a
# gap would silently lose edits.
set -euo pipefail
IN=$1; BBOX=$2; PREFIX=$3
here=$(cd "$(dirname "$0")" && pwd)
OSMIUM=${OSMIUM:-$(realpath "$here/../../subdetect/.pixi/envs/default/bin/osmium")}
UA="earthpv-label-pull/0.1"
REPL=https://planet.openstreetmap.org/replication/minute
DIFFS=$(dirname "$PREFIX")/diffs_minute
get() { curl -sSfL -A "$UA" --retry 10 --retry-all-errors --retry-delay 30 "$@"; }
path() { local p; p=$(printf "%09d" "$1"); echo "$REPL/${p:0:3}/${p:3:3}/${p:6:3}"; }
ts_of() { get "$(path "$1").state.txt" | sed -n 's/^timestamp=//p' | tr -d '\\'; }
secs() { date -ud "$1" +%s; }

in_ts=$("$OSMIUM" fileinfo -g header.option.osmosis_replication_timestamp "$IN")
[ -n "$in_ts" ] || { echo "$IN has no osmosis_replication_timestamp" >&2; exit 1; }
st=$(get "$REPL/state.txt")
cur=$(sed -n 's/^sequenceNumber=//p' <<<"$st"); ts=$(sed -n 's/^timestamp=//p' <<<"$st" | tr -d '\\')
# About one diff per minute; step back until the diff before the range ends at or before IN.
first=$(( cur - ($(secs "$ts") - $(secs "$in_ts")) / 60 - 3 ))
while [ "$(secs "$(ts_of $((first - 1)))")" -gt "$(secs "$in_ts")" ]; do first=$((first - 5)); done
echo "extract at $in_ts; minutely diffs $first..$cur (the one before ends $(ts_of $((first - 1))); latest ends $ts)"

mkdir -p "$DIFFS"
fetch() {
  local f; f=$DIFFS/$(printf "%09d" "$1").osc.gz
  [ -s "$f" ] || { get -o "$f.part" "$(path "$1").osc.gz" && mv "$f.part" "$f"; }
}
export -f fetch get path; export DIFFS UA REPL
seq "$first" "$cur" | xargs -P 4 -I{} bash -c 'fetch {}'
files=()
for ((s = first; s <= cur; s++)); do
  f=$DIFFS/$(printf "%09d" "$s").osc.gz
  [ -s "$f" ] || { echo "missing diff $s" >&2; exit 1; }
  files+=("$f")
done

out=$PREFIX-$(date -ud "$ts" +%Y%m%dT%H%MZ).osm.pbf
merged=$(dirname "$PREFIX")/merged_minute.osm.pbf
"$OSMIUM" apply-changes --overwrite -o "$merged" "$IN" "${files[@]}"
# The diffs are planet-wide: keep the box (labels_from_pbf.py clips to the border).
"$OSMIUM" extract -b "$BBOX" --overwrite --output-header="osmosis_replication_timestamp=$ts" \
  -o "$out" "$merged"
rm -f "$merged"
echo "refreshed extract $out ($(du -h "$out" | cut -f1)), OSM as of $ts"
echo "$out"

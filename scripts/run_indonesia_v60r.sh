#!/usr/bin/env bash
# Indonesia's localized ResNet retrained with land-cover hard negatives (v60r, 2026-11-26).
#
# The owner checked the published leads (v28 at 0.98): most are false, on mines, ponds,
# clearings and above all oil palm monoculture, and mapped the real ones in OSM. This chain:
#   1. labels   the 2026-11-21 pull plus the owner's nine Indonesian changesets to 2026-11-26
#               09:54 (441 installations; scripts/osm_changeset_labels.py, every Overpass mirror
#               failed that morning), in data/labels/indonesia_changesets_20261126/
#   2. chips    Indonesia's chips re-cut on them (data/chips/indonesia_lab1126 -> /home), the
#               val buffer marked, train chips whose window reaches a cell of the whole-cell
#               comparison's RANDOM sample set aside (that false-alarm rate stays out of
#               sample; holdout chips stay val as before). The lead-dense sample cells hold
#               half the palm and mine leads, so they train: v60r's score there is in-sample.
#   3. hardneg  scripts/landcover_hard_negatives.py centres (v28 candidates on oil palm, mines and
#               OSM aquaculture; random points in those land covers and in forest lost since
#               2021 -- never a candidate on a clearing, see that script; random background
#               in the lead-heavy provinces), cut by `earthpv hard-negative-chips` into
#               data/chips/indonesia_hard_neg (-> /home), val buffer marked
#   4. merge    v28's corpus + indonesia_lab1126 x REPEAT (as run_country_compute.sh) +
#               indonesia_hard_neg x 1 -> data/chips/combined_indonesia_v60r
#   5. train    configs/terramind_pv_v60r_resnet50_indonesia_hn.yaml (v48r's recipe)
#   6. pick     scripts/pick_checkpoint_by_recall.py, as the compute chain
#   7. infer    the pick over the whole-cell sample (data/sheet_scan/indonesia/cells.txt plus
#               the cells of the new mappings), for scripts/sheet_scan.py curve
# It stops there: shipping a model changes a published atlas, the owner's call.
# Markers in data/indonesia_v60r_markers/, log data/indonesia_v60r.log. Run as a unit:
#   systemd-run --user --collect --unit=earthpv-indonesia-v60r -p WorkingDirectory=$PWD \
#     -p MemoryMax=14G bash scripts/run_indonesia_v60r.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.pixi/envs/default/bin/python
MLPY=.pixi/envs/ml/bin/python
AOI=indonesia
LOG=data/indonesia_v60r.log
MARK=data/indonesia_v60r_markers
LABELS=data/labels/indonesia_changesets_20261126
HOME_CHIPS=/home/tobi/earthpv_data/chips
HN=/home/tobi/earthpv_data/indonesia_hardneg
SCAN=data/sheet_scan/indonesia
CONFIG=configs/terramind_pv_v60r_resnet50_indonesia_hn.yaml
MODEL_TAG=v60r_resnet50_indonesia_hn
BASE_CORPUS="germany punjab pakistan gujarat france south_africa"
mkdir -p "$MARK"

say() { echo "$(date '+%F %T') V60R: $*" | tee -a "$LOG"; }
step() {  # step <name> <command...>: run once, marker on success, stop on failure
  local name=$1; shift
  [ -f "$MARK/$name" ] && { say "skip $name (done)"; return 0; }
  say "start $name: $*"
  "$@" >> "$LOG" 2>&1; local rc=$?
  if [ $rc -ne 0 ]; then say "FAILED $name rc=$rc"; exit $rc; fi
  touch "$MARK/$name"; say "done $name"
}
gpu() { flock data/.gpu.lock "$@"; }

[ -s "$LABELS/indonesia_overpass_solar.parquet" ] || { say "no labels in $LABELS"; exit 1; }

# ---- 2. Indonesia's chips on the new labels
mkdir -p "$HOME_CHIPS/lab1126"
[ -e data/chips/indonesia_lab1126 ] || ln -s "$HOME_CHIPS/lab1126/indonesia" data/chips/indonesia_lab1126
step chips $PY -m earthpv.cli chips --aoi $AOI --labels-dir $LABELS --out-dir "$HOME_CHIPS/lab1126"
step val_buffer $PY scripts/mark_val_buffer.py --aoi $AOI --chips indonesia_lab1126
step drop_sample $PY - <<'EOF'
import numpy as np, pandas as pd
from pathlib import Path
p = Path("data/chips/indonesia_lab1126/index.parquet")
d = pd.read_parquet(p)
sample = set()
for n in ("random",):
    sample |= set(Path(f"data/sheet_scan/indonesia/cells_{n}.txt").read_text().split())
cell = lambda x, y: f"{int(np.floor((x - 95.0) / 0.1 + 1e-9)):04d}_{int(np.floor((y + 11.1) / 0.1 + 1e-9)):04d}"
h = 0.0112
hit = np.array([any(cell(x + dx, y + dy) in sample for dx in (-h, 0, h) for dy in (-h, 0, h))
                for x, y in zip(d.lon, d.lat)])
drop = hit & (d.split == "train").to_numpy()
if not (p.parent / "index_presample.parquet").exists():
    d.to_parquet(p.parent / "index_presample.parquet")
d.loc[drop, "split"] = "sample"   # neither train nor val: the loaders select those two only
d.to_parquet(p)
print(f"{int(drop.sum())} train chips reach a sample cell -> split 'sample'; "
      f"{d.split.value_counts().to_dict()}")
EOF

# ---- 3. land-cover hard negatives (wait for every forest-loss tile, 11: 10N_140E is open
# Pacific and does not exist on the server; a partial set would
# silently read as "no clearing" wherever a tile is missing)
until grep -q "hansen done" /home/tobi/earthpv_data/landcover/hansen_gfc2025/fetch.log 2>/dev/null \
      && [ "$(find /home/tobi/earthpv_data/landcover/hansen_gfc2025 -name 'Hansen_*lossyear*.tif' | wc -l)" -eq 11 ]; do
  [ -f "$MARK/centres" ] && break
  say "waiting for the 11 Hansen loss-year tiles"; sleep 120
done
step centres $PY scripts/landcover_hard_negatives.py --aoi $AOI \
  --labels $LABELS/indonesia_overpass_solar.parquet \
  --palm-dir /home/tobi/earthpv_data/landcover/oilpalm_descals2024/extent \
  --mining /home/tobi/earthpv_data/landcover/mining_tang2023/indonesia_mines.parquet \
  --loss-dir /home/tobi/earthpv_data/landcover/hansen_gfc2025 \
  --osm-landuse $HN/landuse_polygons.parquet \
  --exclude-cells $SCAN/cells_random.txt \
  --background-region Riau --background-region Jambi --background-region "South Sumatra" \
  --background-region "West Kalimantan" --background-region "Central Kalimantan" \
  --background-region "East Kalimantan" --background-region "South Kalimantan" \
  --background-region "Bangka-Belitung Islands" --background-region Lampung \
  --out $HN/centers.parquet
mkdir -p "$HOME_CHIPS/hn1126"
[ -e data/chips/indonesia_hard_neg ] || ln -s "$HOME_CHIPS/hn1126/indonesia_hard_neg" data/chips/indonesia_hard_neg
step hardneg_chips $PY -m earthpv.cli hard-negative-chips --aoi $AOI --centers $HN/centers.parquet \
  --labels-dir $LABELS --out-dir "$HOME_CHIPS/hn1126"
step hardneg_buffer $PY scripts/mark_val_buffer.py --aoi $AOI --chips indonesia_hard_neg

# ---- 4. merge (Indonesia's train rows repeated as the compute chain does)
NTRAIN=$($PY -c "import pandas as pd; print(int((pd.read_parquet('data/chips/indonesia_lab1126/index.parquet').split=='train').sum()))")
REPEAT=$($PY -c "print(max(1, min(8, round(7000 / max(1, $NTRAIN)))))")
say "indonesia_lab1126: $NTRAIN train chips -> x$REPEAT"
step merge $PY scripts/merge_chip_index.py --out data/chips/combined_indonesia_v60r/index.parquet \
  $BASE_CORPUS indonesia_lab1126:$REPEAT indonesia_hard_neg

# STOP_AFTER=merge builds the corpus only (scripts/run_indonesia_v61r.sh trains on it too)
[ "${STOP_AFTER:-}" = merge ] && { say "corpus ready, stopping (STOP_AFTER=merge)"; exit 0; }

# ---- 5-6. train and pick
step train gpu $MLPY -m earthpv.cli train --config $CONFIG
if [ ! -s "$MARK/pick" ]; then
  say "start pick"
  PICKED=$(gpu $MLPY scripts/pick_checkpoint_by_recall.py --aoi $AOI --run-dir data/models/$MODEL_TAG \
             --average-best-last --out results/indonesia_v60r_checkpoint_pick.json 2>>"$LOG" | tail -2)
  [ -f "$(echo "$PICKED" | sed -n 1p)" ] || { say "FAILED pick"; exit 1; }
  echo "$PICKED" > "$MARK/pick"; say "picked $(echo "$PICKED" | tr '\n' ' ')"
fi
PICK=$(sed -n 1p "$MARK/pick")

# ---- 7. the pick over the whole-cell sample
step sample_cells bash -c "sort -u $SCAN/cells.txt $SCAN/cells_newmapped.txt > $SCAN/cells_all.txt && paste -sd, $SCAN/cells_all.txt > $SCAN/cells_all.csv"
step infer gpu $MLPY -m earthpv.cli infer --aoi $AOI --checkpoint "$PICK" --out-dir $SCAN/v60r \
  --tiles "$(cat $SCAN/cells_all.csv)"
say "V60R DONE: $PICK at $(sed -n 2p "$MARK/pick"); compare with scripts/sheet_scan.py curve"

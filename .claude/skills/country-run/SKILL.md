---
name: country-run
description: EarthPV country-run runbook. Use when starting, monitoring, resuming or re-running a country's pipeline or one of its stages (compose, chips, train, infer, postprocess, density, atlas, leads), adding a new AOI, working with the country queue, run_country_compute.sh, compose loops, disk or GPU guards, the solar-thermal filter or partial density updates, or when asked which checkpoint or prediction directory a country uses or what is special about rerunning a given country.
---

# Country-run runbook

Moved verbatim from CLAUDE.md. The rules that bite without warning are repeated in CLAUDE.md
("Country runs"); shipped checkpoints and per-country notes are in `countries.md` beside this
file: read it before rerunning any published country.

## Country runs

Owner rules for every new country: **localize** segmentation on the country's own OSM labels,
ship whichever checkpoint scores better on a held-out region (tie goes to local;
`compare_local_vs_v5.py` scores both at the same pixel precision), >= 1,000 buildings per cell
plus label cells, end in an evidence atlas, publish by push to main. Holdouts are picked from
the label map before training by `scripts/pick_val_region.py` and written into
`configs/aoi.yaml`.
**ResNet only (owner, 2026-11-19).** A new country's `case` in `run_country_compute.sh` trains
`<vNN>r_resnet50_<aoi>` (config generated from `configs/terramind_pv_v39r_resnet50_texas.yaml`:
index path and checkpoint dir changed, `resume: true`) on v28's corpus (`BASE_CORPUS` = v5's +
`south_africa`) plus its own chips, with `BASELINE=$V28`: the ship rule then compares it with v28
zero-shot instead of v5 (the decision record still calls that side `v5`), so whatever ships is a
ResNet. Mexico (v40r; its TerraMind v40 was stopped after one epoch), Chile (v44r) and Australia
(v46r) are the first; Nigeria's v45r (`run_nigeria_v2.sh`) was decided against v5.
"terramind" in a ResNet's file names is historical: every config is `configs/terramind_pv_*.yaml`,
and ResNet runs up to v61r saved `terramind-pv-epoch=*.ckpt`. From 2026-11-26 (owner) a ResNet
backbone saves `resnet50-pv-epoch=*.ckpt` (`train.checkpoint_prefix`; a config's
`checkpoint_prefix` still wins, other backbones keep `terramind-pv`). The architecture is the
config's `backbone:` and the `_resnet50_` in the run name, never the file prefix; match
checkpoints with `*-epoch=*.ckpt`, not a prefix.
Machinery: `earthpv-country-queue` (`scripts/run_country_queue.sh`; status `bash
scripts/country_queue_status.sh`; markers `data/country_queue_markers/`; log
`data/country_monitor.log`) and the earlier `earthpv-vn-in-queue` (`scripts/run_vn_in_queue.sh`,
`data/vn_in_monitor.log`) pull labels, run the thermal filter and compose, then hand each country
to `scripts/run_country_compute.sh <aoi>` (chips -> `mark_val_buffer.py` -> merge -> train ->
`pick_best_checkpoint.py` or, with `snapshots:`, `pick_checkpoint_by_recall.py` ->
`compare_local_vs_v5.py` -> `wholecell_guard.py` (whole cells away from the training chips;
the other model ships if the chosen one draws > 1.5x its unmapped objects + 1 per 1,000 km²)
-> infer -> postprocess -> thermal -> lifecycle (OSM parks tagged planned, under construction
or disused, `scripts/osm_lifecycle.py all`, owner 2026-12-17) -> export -> blob and large review
pages -> ground screen -> calibrate -> density -> check-density -> osm_solar -> csp -> atlas ->
leads -> polygons -> lifecycle_page (the map layer), behind markers in
`data/<aoi>_pipeline_markers/`).
- **Training-data steps (2026-12-03), before `merge` only** (a country merged earlier resumes
  unchanged): per-country switches in `configs/country_training.yaml` (read by
  `scripts/country_training.py`; env `OSM_HARDNEG=1|0`, `ROOF_IGNORE=1|0` override), both off
  until `scripts/training_data_test/` reports. `osm_hardneg` -> step `hardneg`
  (`scripts/confuser_negatives.py`: OSM water, greenhouses, farm tanks, barns/farmyards,
  quarries/bare rock, pools, wastewater from the country's Geofabrik extract, a seeded draw of
  ~25% of the country's training rows, into `data/chips/<aoi>_hard_neg`, merged x1).
  `roof_ignore` -> `roof_apply` (`data/chips/<aoi>_roofign`, v28's unlabelled roof blobs as
  ignore) and `train_config` (size-weighted Tversky; `$MARK/train_config_path` names it). Always:
  `roof_mine` (GPU, minutes) + `roof_audit` (the label audit, `data/<aoi>_training/roof/`,
  non-fatal), which logs "FLAG roof audit" at >= 0.20 unlabelled roof-blob px per labelled PV px;
  the rule for switching it on is in the switch file. After `infer`: `added_review`
  (`scripts/added_detections.py chain`: 100 seeded cells, the other model inferred there, a
  Sentinel-2-only page of 30 objects only the shipped model draws, and 30 only the other draws,
  in `data/<aoi>_training/added/`; look before publishing; non-fatal).
- **The queue decides an atlas is finished by grepping `data/<aoi>_pipeline.log` for "ATLAS
  DONE"**, so removing `<aoi>_atlas_done` does not relaunch a finished country: re-run its steps
  as a one-off unit.
- **Editing a script a unit is running is unsafe** (bash reads incrementally): restart the unit.
- **`pixi run pause-downloads` / `resume-downloads` / `downloads-status`** (`scripts/downloads.sh`)
  freeze and thaw the download units by name (compose, queues, label pulls, VIDA, Geofabrik,
  fetches), never one with a process on the GPU or in `train|infer|evaluate`. A compose pass
  paused over an hour exits on thaw (its `timeout 3600` ran on) and the loop starts a fresh one.
- Before stopping a compose unit by hand, `rm data/vn_in_queue_markers/<aoi>_round_start`; stop
  the QUEUE first when removing compute markers.
- Disk guards: **5 GB on every drive (owner, 2026-11-26)**: `DISK_MIN_HOME_GB`,
  `DISK_MIN_AIDISC_GB` and `DISK_MIN_MORE_GB` (on `/run/media/tobi/moreaidata`, where Mexico,
  Chile and Australia (and Texas's composites) keep their data), each overridable by environment;
  `run_vn_in_queue.sh`, `run_baseline_compose.sh` and `france_loop/common.py` likewise. A
  running queue keeps the values it started with until it is restarted.
- A `COUNTRIES` row's sixth field names a country whose compose must finish before this one's
  starts (`chile|...|CHL|10x20||mexico`); its labels may pull earlier.
- **A country can be given the GPU first**: `scripts/gpu_priority.py --aoi <aoi> [--now]` (unit
  `earthpv-gpu-priority-<aoi>`) SIGSTOPs every other process WAITING on `data/.gpu.lock` and
  holds the lock between the country's GPU steps until its `infer` marker; a running job is never
  touched. Killed hard, it leaves waiters stopped: `pkill -CONT -x flock`.
## Adding a new AOI

`scripts/new_region.py` is the front door: `check` preflights the four open sources (Overpass
label count, VIDA parquet for the ISO3, geoBoundaries ADM1/ADM2, Sentinel-2 cloud cover in the
compose window) read-only, `add` appends the AOI block to `configs/aoi.yaml` (with `val_tiles:
[]`) and re-parses it, `plan` prints the runbook. **New AOIs must carry `division.iso3`**
(`buildings._iso3_for` prefers it; the ISO2 fallback covers only PK/DE/IN, so an AOI without it
fails at `density`). `source.coop` 403s any request without a User-Agent header, which reads
exactly like "no such country." Guide: `docs/reproduce.md`, "Scale to a new country". Before a
new country's atlas is built, re-run `scripts/ember_import_ceiling.py` and add any official
figures to `scripts/official_capacity.py` and re-run it.

**New AOIs sit on the global 0.1° lattice**: `grid_origin` on whole tenths of a degree, so a
country's cells are global cells and its atlas combines with its neighbours' cell by cell
(`earthpv.global_grid`, "Combined atlases"). `new_region.py add` writes it
(`global_grid.snap_down` of the bbox corner); `compose` refuses to START an AOI off the lattice
and only warns for one that already holds composites (`EARTHPV_ALLOW_OFF_LATTICE=1` overrides).
**Never change a `grid_origin` after the first compose**: it renames every cell. Off the lattice:
Pakistan, Germany, France, Zambia, Nigeria.

**A state or province can be an AOI** (`division.subtype: region`: California, Texas). Compose
clips to its ADM1 polygon by name (`compose._aoi_boundary`); `density.subnational_units` makes
its ADM2 units (more than half their area inside; a representative point lost Texas's Aransas
County to the bay) its regions, with no district layer, so the province chart, cell count and
`pick_val_region.py`'s holdout stay inside it; `density.aoi_border` clips the OSM solar file and
the CSP table to it. Training labels still take the neighbours inside the bbox.
`scripts/vida_subset.py` (`VIDA_BOXES` in `prepare_country_vida.sh`) installs only some boxes of
a country's VIDA: **`data/vida/USA.parquet` holds California's and Texas's footprints only**, so
another US state needs it redone with its box added (`<raw>.json` lists the boxes).
**Solar thermal is in OSM under the same `generator:source=solar` tag.**
`scripts/drop_solar_thermal.py --aoi <aoi>` drops thermal/CSP elements from the labels before
chips (`--by-id` at India's size); `--candidates` drops candidates at least half inside them
before `density`. Thermal also means `generator:type=solar_thermal_collector` with no method tag
and the plants in `KNOWN_THERMAL`. `scripts/solar_thermal_plants.py --aoi <aoi> --osm-solar <the
atlas's OSM file> [--candidates ...] [--by-id | --pbf <extract> | --tile-deg 2]` filters the
atlas's OSM file in place (original kept as `<stem>_PRE_thermal_<date>.parquet`), drops features
at least half inside a CSP plant (mappers draw mirror rows with the PV preset), writes the CSP
table (even empty) and reports to `results/solar_thermal/`; `run_country_compute.sh` runs it
after `osm_solar` (non-fatal). France and Germany were never checked. Heating plants are dropped
from PV and not counted. The label backup is named `<aoi>_solar_labels_with_thermal.parquet`
because `chips._newest_overpass_path` globs `<aoi>_overpass_solar*.parquet` and takes the last
name in sort order: a backup matching that glob silently undoes the filter.
**A candidate file that only LOST rows needs only the touched cells recomputed**:
`scripts/density_partial_update.sh <aoi> [pred_dir]` moves aside the partials of cells a removed
candidate intersects, rewrites the fingerprint and runs `density` without `--force` (identical
to `--force` to the last digit; India ~1 h against 28 h). **Run `density` and `atlas` from a tree
that has `results/<aoi>_osm_ground_screen/`**: the screen is read by a relative path and is
untracked, so a clean worktree silently skips it (India +2,845 MWp).
Opt-in pieces for large countries: `fetch_geoboundaries` caches to
`data/geoboundaries/gb_<ISO3>_<LEVEL>.geojson`, and `EARTHPV_REQUIRE_BOUNDARY=1` makes compose
fail closed instead of renaming every cell; compose network hardening (GDAL `TCP_KEEPALIVE` +
`LOW_SPEED_TIME=60`, `EARTHPV_NET_TIMEOUT_S=120`, `EARTHPV_FORCE_IPV4=1` via
`compose._harden_python_network`; stall watchdog 900 s); `prepare_national_osm_solar.py
--keep-detected-screen` keeps ground features above the 5 km² cap on the screen's evidence;
`overpass_labels_chunked.py` caches tiles and resumes (`--fetch-only`);
`scripts/ranged_download.py` (source.coop throttles single streams); `parquet_metadata_cache` on
every DuckDB connection.
- **A country-scale `compose` leaks file descriptors and degrades before it dies; run it in a
  restart loop capped by WALL CLOCK** (e.g. `timeout 7200` per pass, rc=124 as the expected
  path), not by waiting for a crash -- a degraded pass looks healthy while running at a quarter
  of the rate. It is resumable and idempotent, and a fresh pass also re-signs the Planetary
  Computer SAS token (~24 h lifetime; on 403s `annual_composite` fails over to Earth Search).
  Let "a pass added nothing" be the stop condition.
- **With `workers` > 1, set `imagery.PC_TIMEOUT_S` to several times the expected per-cell wall
  time, and `compose_loop.sh`'s `STALL_S` well above a pass's startup cost plus one slow cell.**
  Compose is bandwidth-bound (~290 MB per cell), so under N workers a healthy cell takes ~N x its
  uncontended time; a short patience trips on every cell and each hand-off downloads the cell
  twice, a livelock that reads exactly like a provider outage. Diagnostic: measure the link (an
  outage leaves it idle, this leaves it saturated) and count `exceeded <N>s` hand-offs per
  landed cell.

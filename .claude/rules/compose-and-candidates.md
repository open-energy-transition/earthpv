---
paths:
  - "src/earthpv/compose.py"
  - "src/earthpv/imagery.py"
  - "src/earthpv/global_grid.py"
  - "src/earthpv/postprocess.py"
  - "src/earthpv/export.py"
  - "src/earthpv/buildings.py"
  - "src/earthpv/local_source.py"
  - "src/earthpv/overture.py"
  - "scripts/compose_loop.sh"
  - "scripts/scan_composite_defects.py"
  - "scripts/new_region.py"
  - "scripts/vida_subset.py"
  - "scripts/prepare_country_vida.sh"
  - "scripts/fill_vida_from_osm.py"
  - "configs/aoi.yaml"
---

# New AOIs, compose, postprocess and ranking

Detail on adding an AOI, building composites, and turning probability rasters into ranked candidates, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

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
## Compose stage (imagery for AOIs without local composites)

`compose.py` builds Sentinel-2 composites via Planetary Computer STAC
(`imagery.annual_composite`: per 0.1° cell, the least-cloudy scenes of the AOI's window,
reduced per pixel; every composite before 2026-12-04 is a median of at most 12, and a fresh
AOI since then a trimmed mean of up to 36, `imagery.FRESH_AOI_REDUCER`/`FRESH_AOI_MAX_ITEMS`,
owner; an AOI with composites inherits their `earthpv_reducer`/`earthpv_max_items` tags,
untagged meaning median/12, and an AOI on a `source_region` stays median/12). It
composites **building-populated cells** (prioritized by density) plus label cells
(`compose._solar_label_cells` covers a mapped park's whole outline). Output mirrors the
rooftopsenti COG layout (`<cell>/composite_0.tif`) so `CompositeIndex`/`infer` read it
unchanged. It is **resumable** and **network-bound**; it honours an AOI's `compose_window` when
`--window` is not passed. AOI keys: `ring_cells: N` adds every cell within N cells of the
selection (appended, so resumed runs are unchanged); `roi_features: <vector file>` adds every
cell its features touch inside the border, last of all, for parks along transmission lines far
from any building (`_add_feature_cells`; opt-in, no published country uses it);
`cell_selection: duckdb` aggregates
per-cell VIDA counts in DuckDB (cached in `data/cells_cache/`) for very large countries;
`grid_origin` pins the cell naming.

`imagery._rank_items` ranks scenes covering >= 99% of the cell first (`eo:cloud_cover` is per
MGRS tile, so dry-season scenes tie at 0%), and `imagery.BAND_DROPOUT_MAX` raises on a cell that
lost a band (failed reads used to become zeros). Composites built before 2026-10-10 lack both
fixes; India, Zambia, Nigeria and Vietnam were not recomposited (open question 11;
`scripts/scan_composite_defects.py` measures a country). A band DARKENED by a few failed reads,
not emptied, passed the guard until 2026-12-09, when `imagery._mask_valid` began masking DN 0:
`scripts/composite_band_audit.py` finds such cells in a composited country, as
`scan_composite_defects.py` finds empty bands and scene gaps.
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
## Postprocess & ranking

`postprocess.py` polygonizes probability rasters, then joins candidates to building footprints
for a rooftop/ground/no-building `placement` and a `rank_score` (confidence × building prior).
Footprints come from `buildings.py::load_dense_buildings` -- **VIDA Open Buildings**
(Google+Microsoft, includes small/unmapped roofs), fetched windowed-and-cached per AOI; the
local Overture ≥500 m² set is the fallback. `postprocess.replace_with_osm_geometry` substitutes
an OSM-mapped installation's geometry for the model's coarse polygon when one matches (closest
match only). `export.py` sorts by `rank_score` and writes GeoParquet/GeoJSON + a MapRoulette
challenge.

For large countries: `--building-buffer-m` bounds which footprints are fetched (placement uses
30 m and the rank prior ~40 m; 500 for Vietnam/India); `--stream-buildings` fetches/joins/discards
per 0.25° chunk; `--reuse-join <previous candidates.parquet>` (with `--stream-buildings`) keeps
the join of every chunk whose candidates are unchanged (India's full join is 23 h).

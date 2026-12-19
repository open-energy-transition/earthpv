---
paths:
  - "src/earthpv/density.py"
  - "src/earthpv/capacity_calibration.py"
  - "src/earthpv/plausibility.py"
  - "src/earthpv/atlas.py"
  - "src/earthpv/labels.py"
  - "scripts/oversize_review.py"
  - "scripts/split_calibration_tables.py"
  - "scripts/candidate_area_bias.py"
  - "scripts/density_partial_update.sh"
  - "scripts/prepare_national_osm_solar.py"
  - "configs/calibration/**"
  - "docs/methods/density.md"
  - "docs/methods/calibration.md"
---

# Density stage (segmentation capacity)

Detail on `density.py`, its calibration tables and pricing, the plausibility gate and partial density updates, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Density stage (segmentation capacity, PyPSA-ready shapes)

`density.py` reuses the per-cell probability rasters (no GPU) to report capacity per
building/cell/region for the **≥ 400 m²** population. Three area metrics per building: `*_det`
(thresholded polygons, a precision-honest floor), `*_exp` (probability-weighted, an
upper-leaning ceiling) and `*_cal` (`*_det` re-weighted by measured P(real | size, glint,
placement)). The headline is `est_mwp_rc`, which also divides by measured recall per size class
(Horvitz-Thompson). Derivation: `docs/methods/density.md`.

**Area → capacity uses two calibrated constants, never one.** Rooftop converts at
`DEFAULT_KWP_PER_M2_MODULE = 0.18` kWp/m² (module area); ground at `DEFAULT_KWP_PER_M2_LAND =
0.05` (site area: ground labels are OSM `power=plant` perimeters; `KWP_LAND_CI90 = (0.035,
0.075)`; capacity-tagged parks measure 0.043-0.047 in India, South Africa, Texas and
California). The module constant on site area overstates ground-mount 2-3x, so
`_ratios`/`_composed_mwp_draws` split every estimator by `placement` before conversion. Both
constants carry lognormal priors (`capacity_calibration.kwp_draws`) that propagate into the
intervals. France's register measures the module constant at 0.150; 0.18 stays pending an owner
decision.

**Precision/recall calibration is split by placement**
(`capacity_calibration.derive_placement_tables`); ground bins fall back to `p_unmapped = 0.0` (an
honest floor). `density.candidate_p_real`, `candidate_recall` and `_candidate_uncertainty` select
each candidate's placement subtable. **Recall is "was this installation found by ANY candidate"**: a
large array overruns its VIDA footprint and is classified `ground_adjacent`/`no_building`, so a
same-placement finder understated large-rooftop recall up to 24x.

**The checked-in calibration YAML is load-bearing**
(`configs/calibration/<aoi>_candidate_precision.yaml`) and was silently regressed once by a bare
re-run. Guards: `calibrate-candidates --by-placement` defaults to True;
`capacity_calibration.write_table` **refuses** to overwrite a table carrying evidence the new one
lacks (placement split, glint calibration, manual reviews, `register-p-unmapped`, review blocks)
unless `--allow-downgrade`; `density.py` warns when a table lacks `placement_bins` for an AOI with
both placements. Pakistan's table (v16, 41 calibration boxes, `status: interim-mapped-only`:
`p_unmapped` from mapped installations only, no glint sample yet) needs the calibration boxes and
`--glint-sample` to reproduce, not a bare re-run.

**OSM reference polygons are dissolved before use** (`labels.dissolve_overlapping`): a
`power=plant` perimeter with a nested `power=generator`, or duplicate mapping passes, would
otherwise double-count. Wired into `export.load_mapped_reference_attrs`,
`postprocess.replace_with_osm_geometry` and `atlas.build_evidence_atlas`'s OSM sum.

**Panel rows mapped one way each are one installation where the AOI sets `osm_row_cluster_m`**
(configs/aoi.yaml; Australia, 5 m, owner 2026-11-26). Rows do not touch, so the dissolve leaves
them apart, and feature by feature they train as ignore (each row < 400 m²), count once per
row in the holdout's installation recall, and price as sites on the ground.
`labels.group_installations` joins polygons within that distance (plants included, so rows in
a plant join it): `chips._overpass_labels(row_cluster_m=)` sizes by the installation
(`inst_area_m2`) and burns each row at its own shape, `sample_chip_centers` seeds a row-only
installation once, `evaluate` records one installation per group (`label_idx` = its id,
`attrs["installation_grouping"]`, carried into the decision JSON and the picker's cache), and
`prepare_national_osm_solar.py` marks rows <= 12 m wide in a cluster of >= 3 as `panel_traced`
(`labels.row_traced`). Grouping alone flipped Australia's 2026-11-22 decision: 3,791 "installations
>= 500 m²" were 259 (two plants' rows were ~3,600), v46r ties v28 on recall and wins on IoU.
Unset everywhere else: arrays on terraced roofs a few metres apart (the UK) could join, so check
a country before turning it on. The atlas's size bins still count OSM features, not groups.

**The merge cap.** Candidates over `postprocess.MAX_CANDIDATE_M2` (100k m²) are excluded from
capacity (`density.capacity_relevant_candidates`, shared by `density`, the evidence atlas and
`calibrate-candidates`): `polygonize_chips` merges touching pixels with no bound, so a sheet of
false positives becomes one multi-km² "installation". A `geometry_source == "osm"` oversize
candidate is exempt but always ground, and where the AOI has a ground screen
(`results/<aoi>_osm_ground_screen/screen_full.csv`, auto-discovered by `density.load_osm_screen`)
an outline above 5 km² that fails it (imaged >= 0.9, detected >= 0.5) is credited at outline
area x `det_frac`. Verified carries that outline at the same share (`screen_credit`), so Best
takes it through its per-cell floor rather than at the bin's `p_real`.

**Blobs (model outlines above the cap) count only once a person has judged them (owner,
2026-11-01).** `scripts/oversize_review.py draw|apply` writes an `oversize_review` block into
the calibration table; `density.load_oversize_admission` admits exactly the new-lead outlines
(`export.new_lead_mask` at the review's `min_distance_m`) with a `pv` verdict in its
`review_csv`, matched by `candidate_index` and area, whole (`p_real_fixed` 1, stratum
`reviewed`), placed as ground, recall 1. One judged and later mapped is counted from the map; a
verdict naming an outline the candidates no longer hold at that area is an error (a new model
run needs `draw --redraw`, which also clears the crops). `draw` queues every blob (stratum
`queue`, codes largest first, shown most likely solar first: `review_order`); `apply` takes partial exports, keeps earlier verdicts, reports
agreement with them, and refuses unsure census/sample rows unless `--unsure-as`; a blank or
unsure queue outline stays out and returns on the next page; `excluded_regions` no longer
filters (a verdict outranks it). The queue is the published blob
file's population (`oversize_review.lead_screened`; `run_source` takes the candidates and
reference behind the page from `release_leads.SOURCES`). The review blocks act at population
level, outside `process_cell`, so cached partials stay valid and no `--force` is needed;
`calibrate-candidates` carries them forward and `_table_evidence` guards them. A country without
the block keeps the cap exactly.

**The review page shows the imagery the model saw, and only that (2026-11-20).** `draw` runs
`package`: three Sentinel-2 panels per outline in `data/oversize_review/<aoi>/crops/`
(`<code>_s2`, `_pixels`, `_false`: composite true colour, 10 m detail, false colour
SWIR/NIR/red; fixed reflectance stretch) and `index.html` from `build_review_page.write_page`
(keys 1-4, notes, links `LINKS_FREE` + `josm_link`: Copernicus Browser, OSM, JOSM with the
changeset hashtags; CSV export `<aoi>_blob_verdicts.csv` whose `imagery_date` is `Sentinel-2
only, <window>`), plus the same outlines as a JOSM layer. A settled outline (verdict, JOSM
`mapped`/`not_pv`, or `osm` = `mapped`) leaves the page and layer on the next `package`,
`--include-judged` keeps it. Saved progress is keyed to the draw, so old verdicts cannot attach
to a redraw's codes. What 10 m cannot settle stays unsure and out of capacity until mapped.

**A verdict on a lead below the cap replaces its bin's P(real) (owner, 2026-11-10).** `apply
--kind large` writes a `lead_review` block (`capacity_calibration.LEAD_REVIEW_KEY`;
`min_area_m2`, `review_csv`, `mapped_reference`, `min_distance_m`, reviewers).
`density.load_oversize_admission` returns its verdicts with the blob rows (`p_real_judged`:
`not_pv` 0, `pv` 1 on the ground and 1/`rooftop_outline_ratio` on a roof), so every caller of
`capacity_relevant_candidates` gets them; `cc.candidate_p_real(judged=...)` applies them at the
five pricing call sites (`density.judged_of`). Unlike a blob, a judged lead keeps its bin's
recall, its placement and its kWp constant, and stays in `process_cell` and `*_det`. **A roof
lead judged solar counts 1/`rooftop_outline_ratio` of its outline, a ground lead whole**
(owner): the run's own ratio where `scripts/lead_roof_ratio.py measure` matched at least 40 roof
outlines of the review's sizes to mapped arrays (`apply` floors it at 1; owner 2026-12-09:
Netherlands 1.17, Italy 1.50, California 1, South Africa 2.77), else
`capacity_calibration.LEAD_ROOF_OUTLINE_RATIO` 2.5 (Pakistan v16). The measurement sits in the
block (`rooftop_outline_ratio_measured`), `oversize_review.py apply` keeps it, and `measure`
refuses a run whose candidates the review does not name: re-measure after a model or
threshold change. Unsure or blank changes
nothing. Best's per-cell floor adds judged parks and leads (`atlas.judged_floor_kwp`, shared by
`build_evidence_atlas` and `_size_distribution_data`, which must agree; cell column
`judged_park_mwp`).

**`buildings.geoparquet`'s summed rooftop capacity is not `grid.geoparquet`'s region total**, by
construction: the region total sums each rooftop candidate's polygon once, the per-building
table credits only its intersection with each building capped at roof area (~46% gap in
Pakistan). Per-building disaggregation is a conservative floor.

**A model outline is ~2.4x the panel area it found** (Pakistan rooftop >= 400 m²,
`scripts/candidate_area_bias.py` on pre-substitution candidates; open question 17). Published
capacity barely sees it (matched candidates carry their OSM outline, bin `p_real` discounts the
rest); it bites wherever `p_unmapped` credits unmatched candidates as real, i.e. Germany's
register-derived bins.

**The 90% credible interval** (`atlas._evidence_uncertainty`) composes every measured source
(kWp priors, coverage-ratio quadrat bootstrap, `KWP_LAND_CI90`, the farm-ground replicates) with
correlated terms sharing one draw vector, and asserts its component point values sum to the
published total: a guard against adding a component without adding it to the uncertainty.

**OSM and a recall-corrected total: combine, don't add.** `est_mwp_rc` already stands in for the
mapped installations the model missed. `build_evidence_atlas` (and `_size_distribution_data`)
takes, per placement x size bin, `max(HT, D + U)`: the absorbed share comes out of each
candidate's inflation, never below a cell's `est_mwp_cal_*` (`atlas.osm_absorbed_inflation`).
Where a recall correction applies, OSM counts as matched at the table's `min_distance_m`
(100 m). Inside the ge400 roofclf domain every OSM rooftop installation is counted from the map.
`--legacy-osm-addition` reproduces the old convention; the page records it in
`totals.osm_combination`.

**Pricing low-confidence open ground apart exists but is not adopted** (owner decision pending):
`calibrate-candidates --confidence-split 0.9` or `scripts/split_calibration_tables.py` adds a
third placement table (`capacity_calibration.LOWCONF_GROUP`); every pricing call passes
`confidence`, and `_placement_group` refuses a split table without it.

**Overture publishes a coastal admin division twice** (land, and land plus territorial waters).
**Keep the LAND polygon, the SMALLER of a nested pair.** `density.drop_nested_duplicates` (in
`load_admin` at both levels, repeated by `atlas._region_rows`) tests **nesting**, not name
equality. geoBoundaries has no maritime rows.
## Plausibility gate (`plausibility.py`, `earthpv check-density`)

The atlas has no human on each candidate, so a false-positive mode that survives `p_real`
reaches the headline silently. Two per-region checks from artifacts `density` wrote: the
**ground-mount:rooftop capacity ratio** (bare ground, riverbed, salt flat, rock and snow read
bright) and **single-cell concentration** (one 0.1° cell over 25% of a region); both need
`mwp_ground >= 50`. `RATIO_CHECK_EXEMPT_REGIONS` exempts Gilgit-Baltistan from the ratio check.
In segmentation-only countries the ratio check also fires on a *missing rooftop denominator*,
which is stated on publication, not waived. Exit 1 = a region failed, 2 = `density` has not run.
**Run it between `density` and publishing** -- docs CI cannot, since `data/` is gitignored.
**A candidate file that only LOST rows needs only the touched cells recomputed**:
`scripts/density_partial_update.sh <aoi> [pred_dir]` moves aside the partials of cells a removed
candidate intersects, rewrites the fingerprint and runs `density` without `--force` (identical
to `--force` to the last digit; India ~1 h against 28 h). **Run `density` and `atlas` from a tree
that has `results/<aoi>_osm_ground_screen/`**: the screen is read by a relative path and is
untracked, so a clean worktree silently skips it (India +2,845 MWp).

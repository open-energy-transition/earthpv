# Pakistan PV evidence atlas: downloadable data (2026-12-03)

This release accompanies the [Pakistan PV evidence atlas](https://open-energy-transition.github.io/earthpv/atlas/)
built by [`earthpv`](https://github.com/open-energy-transition/earthpv). It reproduces the
page as published on 2026-12-03: **Best estimate 32,435.8 MWp (90% range 26,437 to 38,530)**
and **Verified 3,637.5 MWp (90% range 2,917 to 4,664)**. All geometries are WGS84
(EPSG:4326); capacity columns named `*_mwp*` are MWp and `*_kwp*` are kWp (DC, peak).

**Every file is a point-in-time snapshot.** Nothing here is regenerated when the pipeline
reruns, so check this date against the atlas's own "generated" stamp before treating a number
as current. How each figure is derived: `docs/methods/density.md` and
`docs/methods/roofclf.md` in the repository.

## What changed since the 2026-10-25 release

- **Roofs under 50 m² are not priced (2026-12-03).** Held out one calibration area at a time,
  the building score prices the panels on roofs under 50 m² no better than their roof area
  alone (closer in 10 of 19 areas), while on every band from 50 to 400 m² it beats it
  (`scripts/roofclf_size_floor_test.py`). roofclf's rooftop estimate below 400 m² now counts
  roofs of 50 m² and up in every cell (until then only in the 20 densest), so 40.4 million
  more roofs are left out: rooftop PV on them is not measured, not zero. `small_central`
  moves from 24,381.0 to 22,345.8 MWp and Best from 34,468.6 to 32,435.8; Verified is
  unchanged. This pack replaces only the two files that carry it
  (`pakistan_atlas_capacity_by_cell.parquet`, `pakistan_roofclf_sub400_central_by_cell_and_size.parquet`)
  and this dictionary; the 2026-11-13 pack it builds on was never released.

- **A new segmentation model, trained on Pakistan's current map (v16).** v14's recipe, with
  Pakistan's training labels rebuilt from the 2026-10-25 OpenStreetMap pull. On held-out
  Pakistani installations of 400 m² or more it finds more than v14 (Punjab 72.4% against
  65.5%), at slightly lower pixel precision (0.53 against 0.57). Against the model behind
  the earlier releases it finds 81% of the installations mapped by July 2026 where that one
  found 57%. It yields 13,660 candidates (6,566 before).
- **OpenStreetMap as of 2026-10-25**: 31,186 hand-mapped installations, up from 15,642.
- **The segmentation calibration table is re-derived for the new candidates**: split by
  placement, recall measured as "found by any candidate" against the pre-pipeline OSM
  snapshot plus all 30 calibration quadrats, and unmapped candidates counted as not real (a
  lower bound; the earlier glint term no longer applies to these candidates). Segmentation's
  recall-corrected figure moves from 4,051.9 to 3,129.2 MWp, then to 3,143.1 when two very
  large outlines a person judged solar were admitted (2026-11-04).
- **roofclf refit on 41 calibration areas (2026-11-07)**, up from 30: Kasur, Jacobabad,
  Mastung, Kalat Rural and seven farm areas. Three randomly sampled areas and one with poor
  imagery are held out. The model drops `bf_confidence` (16 features), and the label no
  longer strips factory roofs mapped as `power=plant`: a ground-tagged array of 400 m² or
  more leaves the label only when less than half of it lies on building footprints. The
  coverage ratio and area recall stay on the same 19 areas as before, so the new areas change
  the ranking, not the price. The segmentation table's recall boxes go from 30 to 41
  (3,146.8 MWp). Best moves from 34,142.4 to 34,470.3 MWp, Verified from 7,350.8 to 7,138.3.
- **The checkpoint is now the slimmed v16** (33 MB, no download at load; predictions
  identical to the training checkpoint).
- **SPPI left the atlas (2026-11-13).** Verified is now the hand-mapped OpenStreetMap
  capacity alone: it no longer adds the roofs where roofclf and the SPPI spectral index
  agreed (3,500.7 MWp), and those two files are no longer part of the release. Verified moves
  from 7,138.3 to 3,637.5 MWp; Best, floored per cell at Verified, from 34,470.3 to 34,468.6.

## Start here: Best and Verified per cell

**`pakistan_atlas_capacity_by_cell.parquet`** (4,470 rows): the map on the atlas page, one row
per 0.1° grid cell. This is the PyPSA-ready table. Its columns sum to the page's headline
figures.

| Column | Meaning |
| --- | --- |
| `lon0`, `lat0` | South-west corner of the cell; `geometry` is the cell polygon |
| `mwp_best` | Best estimate: `osm_mwp_unmatched + mwp_large + small_central + small_ground`, floored at `mwp_verified` plus any park a person judged solar there |
| `best_floor_lift` | What that floor added in this cell (257.6 MWp nationally) |
| `mwp_verified` | Verified: `osm_mwp`, the hand-mapped capacity |
| `osm_mwp`, `osm_n` | Hand-mapped OpenStreetMap capacity and installation count, deduplicated |
| `osm_mwp_unmatched` | The part of `osm_mwp` the satellite estimate does not already stand in for |
| `mwp_large` | 400 m² and up: roofclf's rooftop estimate inside the calibrated domain, segmentation's recall-corrected rooftop outside it, plus segmentation's ground-mount everywhere |
| `small_central` | roofclf alone, rooftop on roofs of 50-400 m², priced by probability, inside the domain; roofs under 50 m² are not measured |
| `small_ground` | Farm ground PV below 400 m²: 0, not measured in Pakistan |
| `csp_mwp` | Solar thermal power plants from OpenStreetMap, MW, inside `osm_mwp`: 0, none in Pakistan |
| `in_domain` | 1 inside the density-calibration domain (2,957 cells) |
| `model_covered` | 1 where imagery was processed (all cells) |
| `n_pv_buildings` | Segmentation's count of buildings carrying a detection |
| `potential_gwh`, `potential_mwp` | Rooftop solar potential (free roof area), not installed PV: in no total |

National sums: Best 32,435.8, Verified 3,637.5, `small_central` 22,345.8, `mwp_large`
8,348.9, `osm_mwp` 3,637.5, `osm_mwp_unmatched` 1,483.6 MWp.

## Segmentation: arrays of 400 m² and up

- **`pakistan_capacity_by_cell.parquet`** (4,470 rows): the segmentation half on its own, per
  0.1° cell. Building count, roof area, and PV area/capacity under three estimators: `*_det`
  (thresholded candidate polygons, a precision-honest floor), `*_exp` (probability-weighted
  area, a ceiling), and `*_cal`/`*_rc` (calibrated, and recall-corrected). `est_mwp_rc` is the
  segmentation headline (3,146.8 MWp nationally; rooftop `est_mwp_rc_roof` 1,994.3, ground
  `est_mwp_rc_ground` 1,152.5), with `est_mwp_rc_lo`/`_hi` its interval. Inside the calibrated
  domain the atlas replaces `est_mwp_rc_roof` with roofclf's estimate, so for Best use the
  atlas table above. `bldg_density_km2` sets the density-calibration domain.
- **`pakistan_capacity_by_region.parquet`** (133 rows): the same estimators per admin unit,
  `level` `region` (7 provinces and territories) or `county` (126 districts).
- **`pakistan_capacity_by_building.parquet`** (112,704 rows): one row per building carrying a
  segmentation candidate: roof area, PV area and capacity (`det`/`cal`/`exp`), placement
  (`pv_placement`), region and district. **It sums to less than the cell table's rooftop
  total**: the cell table credits a candidate's whole polygon once, this table only the part
  intersecting each building's own footprint. Use it as a conservative floor for
  per-building disaggregation.
- **`pakistan_raw_detections_unreviewed.parquet`** (13,660 rows): the segmentation model's
  candidate polygons, before any human review: `confidence`, `area_m2`, `placement`
  (rooftop 6,834, ground_adjacent 3,159, no_building 3,667), `rank_score` (confidence times
  a building prior, used to rank mapping leads), `oversize` (above 100,000 m², excluded from
  capacity unless OSM-mapped), `geometry_source` (`osm` for the 4,307 whose outline was
  replaced by the mapped OSM footprint), and the matched OSM element where there is one.
  **Leads, not validated ground truth.**

## roofclf: rooftop PV per building

roofclf scores every building footprint for "does this roof carry PV?". The capacity chain
converts score-weighted roof area to panel area with a coverage ratio, divides by area
recall, both measured on the calibration quadrats per size decile and density band, and
converts at 0.18 kWp per m² of module.

- **`pakistan_roofclf_sub400_central_by_cell_and_size.parquet`** (5,914 rows) and
  **`pakistan_roofclf_ge400_roof_by_cell_and_size.parquet`** (6,033 rows): the two Best
  components, below 400 m² and from 400 m² up, inside the domain. One row per cell
  (`cell`) and roof-size bin (`size_bin_lo`, the lower edge in m²: 0 and 100 below 400 m²,
  where the 0 bin holds roofs of 50-100 m² only, roofs under 50 m² being unpriced; 400, 1,000,
  5,000 and 20,000 above). `n_buildings` is the buildings priced in the group (30.2 million
  and 629 thousand); `sum_p` is the sum of their scores, the expected number of PV-carrying
  roofs (2.31 million and 153.2 thousand); `roof_area_m2` is the group's
  capacity-weighted mean roof size; `geometry` is one real building's representative point,
  not the cell. `est_kwp_sub400`/`est_kwp_ge400_roof` is the capacity (22,345.8 and 7,257.9
  MWp in total). `est_kwp_sub400_ground`/`est_kwp_ge400_roof_ground` is the share of it that
  is ground-placed PV in the building's yard (196.6 and 63.9 MWp), which the atlas books as
  ground-mount.
- **`pakistan_roofclf_model.json`** and **`pakistan_roofclf_summary.json`**: the fitted
  logistic regression (features, coefficients, zonal convention) and its calibration summary
  (41 quadrats, median held-out AUC 0.846, 0.868 over the 30 of the earlier fit, 0.815 within
  roof-size band, deployment threshold 0.2470). Refit 2026-11-07.
- **`pakistan_calibration_quadrat_boundaries.zip`**: the boundary of each of the 41 quadrats
  roofclf was fitted on (every visible panel mapped by hand), plus `quadrats.csv`: buildings,
  PV buildings, held-out AUC, `rate_ratio`, and `coverage_ratio_quadrat` (True for the 19 the
  coverage ratio and area recall were fitted on). The same 41 quadrats are the segmentation
  table's recall boxes. Per-quadrat history: `docs/methods/calibration-quadrats.md` and
  `docs/issues/pakistan-calibration-boxes.md`.

## Panel pose (glint)

**`pakistan_glint_pose_survey.csv`** (2,000 rows): a stratified survey of OSM-mapped
installations (`kind` generator or plant, size class `bucket`, `placement`, `area_m2`).
Per installation: Sentinel-2 scenes (`n_scenes`, cloud-free `n_clear`), specular-glint spikes
(`n_spikes`, `med_spike_amp`, `detected`), and where enough spikes agree, a fitted panel tilt
and azimuth (`fit_tilt`, `fit_az`, `n_consistent`, `validated`). A physical cross-check of
orientation, not a capacity estimate: `docs/methods/glint.md`.

## Model checkpoint

**`terramind_pv_segmentation_checkpoint.ckpt`**: v16, the TerraMind `terramind_v1_tiny`
segmentation fine-tune that produced the detections and segmentation capacity above
(`configs/terramind_pv_v16_pakistan.yaml`, best epoch 30), slimmed for release: optimizer
state dropped and `backbone_pretrained: false`, so it loads offline at 33 MB and predicts
identically to the training checkpoint. The 10-band input is specified in
`src/earthpv/config.py`. It is Pakistan's own checkpoint, not the project's released
general-purpose model (see `docs/pretrained-model.md`), which stays the better choice
elsewhere.

## Everything mapped in OSM today (live, not a snapshot)

For the current state of hand-mapped PV in Pakistan, query Overpass directly:

```
[out:json][timeout:180];
area["name"="Pakistan"]["admin_level"="2"]->.searchArea;
(
  nwr["generator:source"="solar"](area.searchArea);
  nwr["plant:source"="solar"](area.searchArea);
);
out meta geom;
```

Paste it into [overpass-turbo.eu](https://overpass-turbo.eu/) for a map and GeoJSON export.
`out meta` carries each element's last-edit timestamp, which matters because the quadrats'
completeness is only as current as the imagery each mapper used.

The data files derive from OpenStreetMap (ODbL) and contain modified Copernicus Sentinel-2
data.

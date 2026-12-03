---
paths:
  - "src/earthpv/roofclf*.py"
  - "src/earthpv/sub400_capacity.py"
  - "src/earthpv/growth.py"
  - "src/earthpv/potential.py"
  - "scripts/roofclf_*.py"
  - "scripts/roofrank_germany.py"
  - "scripts/calibration_area_false_positives.py"
  - "scripts/export_roofclf_points.py"
  - "docs/methods/roofclf*.md"
  - "docs/issues/roofrank*.md"
---

# roofclf capacity (the sub-400 half)

Detail on roofclf fitting, national scoring and the sub-400 / >= 400 m² capacity functions, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

- **SPPI is in no atlas (owner, 2026-11-13).** `sub400-capacity` still writes the AND-gate and
  out-of-domain files and `roofclf-score-national` still computes SPPI per building: research
  outputs nothing reads. roofclf never used SPPI as a feature. The evidence template reads cells
  by name (`cell_cols`), so pages built with the three retired all-zero columns draw alike.
**Countries without quadrats.** With a complete register (Germany) the capacity half needs no
mapped quadrats: `roof-classifier` fits on pseudo-quadrats, `roofclf-score-national` scores the
country, and `scripts/calibrate_germany_capacity.py` fits kWp per credited m² against the
register (see "MaStR validation"). With a register by municipality the half below 400 m² is
**roof area priced against it, never roofclf** (Germany: register-calibrated roofclf 48.4%
median municipal error against roof area's 37.8%; its mean score is flat across
municipalities): `scripts/pv_register_prep.py <aoi>` -> `scripts/sub400_band.py bands|fit|build
--aoi <aoi> --out-dir data/sub400_band/<aoi>` (`earthpv.band_roof`, registers in
`configs/external/pv_registers.yaml`; `bands` keeps 200-400 m² unless another band beats it by
a tenth on both errors, the UK takes 25-400), then `earthpv atlas --sub400-central-cells
<out>/sub400_central_incremental_buildings.parquet` with `small_rooftop: {method: roof_area}` in
the atlas config. Mapped OSM rooftop PV below 400 m² is combined per cell (max of band and
mapped), not added; roofs under plants and model outlines are dropped. On the UK and Swiss pages
since 2026-12-02; Hungary's settlement fit is held back (87.9% median error, a bias with
settlement size). Switzerland's register labels every roof, and roofclf trained on it beats the
band by only 2.2 points as a SUM OF SCORES (20.0% vs 22.1%) and loses as score x roof area
(`scripts/switzerland_roofclf_register_test.py`, docs/results/switzerland.md): no roofclf
across Europe. Calibration areas simulated on the same register
(`scripts/switzerland_quadrat_simulation.py`): 40 random complete areas give roofclf 21.7% and
the level between -3% and +10%; the most densely mapped OSM boxes bias the level +39-66% even when
complete, so dense OSM mapping is a TRAINING set only (19.9% with the level from 40 random
areas). `heatmap_quadrat_candidates.py --validate-register` checks dense boxes against any
municipal register by count. The UK, Europe's densest rooftop mapping, trained roofclf on OSM
labels with DESNZ for the level (`scripts/united_kingdom_roofclf_osm_test.py`): AUC 0.70, but
22.2% against the band's 20.2% per constituency and a mean score flat against uptake (22 m2
arrays), so dense OSM is no route where arrays are that small. The UK band is priced at one
constant per nation since 2026-12-03 (register entry `constant_per`; `band_roof.fit_constant_by`,
each municipality left out within its region): 20.4% -> 19.8% over 650 constituencies, Northern
Ireland 112% -> 23%. With neither, build the **segmentation-only atlas** (`earthpv
atlas --aoi <aoi> --osm-solar <pull>`, no `--sub400-central-cells`): Best does not reach below the
floor and the page says "not measured" there. France is in this state because roofclf does not
transfer to French residential PV. No level without quadrats or a register has held (a past
epoch, prior-shift estimators, a donor's level, OSM positives: open question 27). The candidate,
"roofrank" (a random roof sample mapped in JOSM sets the level, a ranker only stratifies it), is
built for Germany against the sealed register (`scripts/roofrank_germany.py`,
`docs/issues/roofrank-germany-test-plan.md`) and not yet mapped.
- **Mapped PV outside the calibration areas validates sensitivity only.** It was mapped from
  segmentation leads, area screening and chance finds, so it is positive-only and selected.
  `scripts/roofclf_osm_positive_check.py` compares roofclf's score on those roofs with the
  quadrats' out-of-fold score per array-size bin, post-stratified on proximity to a segmentation
  lead (writes `results/pakistan_roofclf_osm_positive_check/`; sensitivity transfers in every
  bin, 2026-11-27). Never read fill per PV roof, the coverage ratio or the level from that set:
  it holds no roof without PV, and what got mapped is selected (near a segmentation lead 3x as
  often, arrays of 100-400 m² 1.6x, panel cover 1.2-1.3x the pricing quadrats'; the 2026-11-07
  scratch read of 1.4-2.5x used a roof-only label). `scripts/calibration_area_false_positives.py`
  counts both detectors' false positives inside the calibration areas against chance and a
  roof-size ranking (docs/how-it-works.md, "Ranking is not a level").
  `scripts/osm_sweep_completeness_review.py` draws a blind, score-stratified review of unmapped
  roofs in densely mapped ~1 km boxes; a box
  found nearly complete is a candidate calibration area, which only the owner can declare.
## roofclf capacity (the sub-400 half)

Method: `docs/methods/roofclf.md`.

- **≥ 400 m² replacement in-domain** (`roofclf_ge400_capacity.py`, `earthpv
  ge400-roof-capacity`): segmentation is blind to array size relative to its building, so a
  large building with a small array reads as a miss. Outside the domain,
  segmentation's `est_mwp_rc_roof` remains the only number.
- **The coverage ratio** (true mapped PV area / score-weighted roof area) is measured **per
  building-size decile AND per density stratum**
  (`sub400_capacity.coverage_ratio_by_size_and_density`, shared by sub-400 central, the AND-gate and
  the ≥ 400 m² replacement). Its uncertainty comes from **resampling calibration quadrats**, not
  buildings: 200 bootstrap replicates, one replicate index shared across all roofclf components
  (`sub400_capacity.COVERAGE_BOOTSTRAP_SEED`).
- **roofclf's own misses are corrected for** (`sub400_capacity.area_recall_by_size_and_density`):
  divide by the measured share of mapped PV **area** on flagged buildings, per size bin and
  density stratum. Coverage ratio and area recall are refit inside the SAME bootstrap
  replicates. `--no-recall-correct` reproduces uncorrected figures; `--coverage-boot N` (default
  200; 0 disables and narrows the interval).
- **Roofs below a measured size are not priced** (`scripts/roofclf_size_floor_test.py --aoi
  <aoi>`, `sub400_capacity.size_floor_from_test`, since 2026-12-03). Held out per pricing area
  against a roof-area null, the floor is the lowest of 0/25/50/100/200 m² from which every band
  up to 400 m² (under 25, 25-50, 50-100, 100-200, 200-400) beats roof area; one floor for both
  density bands. `sub400-capacity` applies it by default and **refuses** without a decision on
  the same fit (deployment threshold and pricing areas), or when nothing below 400 m² is
  measured; `--size-floor-m2` overrides for research runs (`0,50` reproduces Pakistan's figures
  of 2026-11-07 to 2026-12-03). **Rerun the test after every refit or new pricing area.**
  Pakistan: under 50 m² fails (10 of 19, p 0.43), 50-100 passes (13 of 19, p 0.015), floor
  `50,50`. The rule's first form (all roofs under each rung) read 100 m² on Pakistan; the band
  form was chosen after seeing that (owner), and the summary records both. The floor is "not
  measured", never 0: the page data carries `totals.small_rooftop_status.size_floor_m2` and the
  template keys every surface off it (`ROOF_FLOOR`), never on a register-priced page.
- **Priced by probability, not a threshold** (`sub400_capacity.WEIGHTINGS`, `--weighting`,
  default `probability`): every in-domain building counts by its `p_roofclf`, with coverage
  ratio and area recall refit on the same weights; output is one row per (cell, size bin) with
  `n_buildings` and `sum_p`. It trusts the score's LEVEL in sparse national cells, which is
  unmeasured (open question 1 holds the declared revert rule). The AND-gate files stay
  thresholded (`_check_weighting` refuses probability with SPPI), and the fitting primitives keep
  `"threshold"` as their own default, so a new caller passes `weighting` explicitly. **Give
  `ge400-roof-capacity` and `sub400-capacity` the same `--weighting`.** The atlas records it in
  `totals.roofclf_weighting`.
- **The sub-400 populations dedupe only against candidates whose figure Best uses**
  (`sub400_capacity.dedup_candidates`). `sub400-capacity` reads the domain from
  `ge400-roof-capacity`'s output, so **run ge400-roof-capacity first**.
- **The parcel label (`roof-classifier --parcel-label`) is the production label**: it adds mapped
  PV within `YARD_RING_M` (20 m) of a footprint, whole to the nearest building, for installations
  below 400 m² only (`roofclf.parcel_pv_area`). 80% of what it recovers is rooftop PV overhanging
  an undersized VIDA outline, 20% OSM `placement=ground`; quote
  `sub400_capacity.parcel_label_composition` for the placement claim. A parcel-label model
  needs its own national rescoring; `roofclf.check_scoring_matches_calibration` refuses to pair
  a scoring with another calibration's coverage ratio.
- **A foreign quadrat table can train a country's fit** (`roof-classifier --extra-table
  <other>/buildings.geoparquet --extra-share 0.5`): its rows enter every fold's training and the
  deployment fit at that share of the likelihood, are never a fold, and never reach the coverage
  ratio. There is **no global roofclf**: pooling never beats a country's own fit, and a matched
  donor helps only while a country has few areas (`scripts/roofclf_loco.py`). `bf_confidence`
  is not a feature (empty outside Pakistan).
- **Ranking is not a level.** Check a new country's pricing leave-one-box-out against a
  roof-area-only null (`scripts/roofclf_yemen_pricing.py`), not only its AUC: Yemen's scores rank
  well and price worse than roof area, so Yemen stays "not measured".
- **The density-calibration domain is a building-density band**, fit from the density span of
  every Rule-1-complete calibration quadrat (NOT `select_calibrated_quadrats`'s precision-trust
  selection). Pakistan: **(48.5, 5,258.00) bldg/km²**, 2,957 of 4,463 cells (94.7% of buildings).
  Per AOI: `density.calibrated_density_range(aoi)` looks up `CALIBRATED_BLDG_DENSITY_BY_AOI`
  (france 17.5-390.8), warns when an AOI has none and falls back to Pakistan's; `aoi` is threaded
  through `sub400_capacity.py`, `roofclf_ge400_capacity.py`, `growth.py` and `cli.py`.
  `--ratio-lo`/`--ratio-hi` do **not** affect this domain (they tune the precision-trust band, a
  real footgun). **To widen it**, a quadrat's OWN average density must read below the floor, so
  a range-extending quadrat must deliberately average in non-built land.
**Pakistan's published figures.** Segmentation v16 with the 41-box table: `est_mwp_rc` 3,146.8
MWp (rooftop 1,994.3, ground 1,152.5). roofclf fitted on 41 areas (16 features, parcel label,
area-weighted zonal means, recall-corrected, probability-weighted), coverage ratio and area
recall fitted on the **19 pinned areas** (`sub400_capacity.PINNED_COVERAGE_QUADRATS`): sub-400
central 22,345.8 (roofs of 50 m² and up, since 2026-12-03; 24,381.0 before), ≥ 400 m² rooftop
replacement 7,257.9. Median LOQO fold AUC 0.8459, deployment threshold 0.2470 (precision 0.50,
recall 0.642). **Best 32,435.8 MWp (90% 26,437-38,530), Verified 3,637.5 (2,917-4,664)**;
data release `pakistan-atlas-data-2026-12-03` (the page's earlier `2026-11-07` link pointed at a
release never created). `check-density` passes all 7 regions (Gilgit-Baltistan exempt
from the ratio check). **No random validation cell has been reviewed yet** (every row of
`results/roofclf_random_validation_log.csv` is blank, five seeds) and neither has the blind
score-level review (`results/pakistan_roofclf_level_review/`), so the published figure rests on
an unreviewed rescoring (open question 3). The coverage ratio's lower band (< 1,717 bldg/km²)
prices 2,937 of 2,957 in-domain cells from 9 quadrats.

---
paths:
  - "scripts/new_calibration_quadrat.py"
  - "scripts/propose_calibration_candidates.py"
  - "scripts/publish_calibration_areas.py"
  - "scripts/build_calibration_quadrats_csv.py"
  - "scripts/roofclf_bright_screen.py"
  - "data/labels/**"
  - "docs/assets/labels/calibration_areas/**"
  - "docs/contribute/calibration-areas.md"
  - "docs/methods/calibration-quadrats.md"
  - "docs/issues/pakistan-calibration-boxes.md"
  - "results/*calibration_quadrats.csv"
---

# Calibration quadrats

Detail on registering, sampling and publishing calibration areas (quadrats), moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

- **Imagery date is the gate on sparse areas, not mapping effort.** Out-of-domain random cells
  and low-density quadrats often sit under reference imagery too old to confirm or refute recent
  small PV, so a zero there is uninterpretable. Do not register such a quadrat (it pulls the
  sparse band's coverage ratio toward zero). Check `imagery_layer`/`imagery_date` before
  drawing, not after mapping.
## Calibration quadrats

**45 Pakistani quadrats are registered; 41 are in the roofclf fit, 19 in its coverage ratio**
(pinned, owner). Purposive selections (industrial estates, dense residential blocks), rural
extensions that set the density domain, then sampled boxes. All but Jhang f2 (`corroborated`,
poor imagery) are declared **Rule-1 complete** by the owner (every visible panel mapped). Box
21's three random boxes (Gujranwala s8, Qilla Abdullah s6, Sanghar s2) stay out of both fits as a
test of the level; whether Kalat Rural, Kasur and Sahiwal f6 may set the price is open question
21 (their household PV is mostly farm-yard ground arrays the parcel label hands to roofs).
History: `docs/issues/pakistan-calibration-boxes.md`; per-quadrat table:
`docs/methods/calibration-quadrats.md`.

- **Rule-1 is epoch-relative**: it certifies completeness against the mapping imagery's own
  capture date, so the newest installations are missed. Precision and `base_rate` are **lower
  bounds**, `rate_ratio` an **upper bound**; recall over mapped installations is unaffected.
- **Every area feeds both detectors (owner)**: mappers map every installation, ground and
  rooftop, in building and farm areas alike. `roofclf.discover_quadrats` returns both kinds
  (`farm=True`/`False` selects one); fits name their quadrats with explicit `--quadrat` flags.
- `roofclf.roof_pv_area` ignores a ground-placed installation of 400 m² or more unless at least
  half of it lies on footprints (`GROUND_GUARD_MIN_ON_ROOF`): industrial areas are mapped as
  untagged `power=plant` roof outlines, which the guard would otherwise strip.
- **Ranking transfers across quadrats; absolute adoption rates do not** (`rate_ratio` spans
  0.2-5x), hence the stratified coverage ratio. `select_calibrated_quadrats` picks the
  precision-trusted subset (`rate_ratio` roughly in [0.5, 2.0]) independently of Rule-1 status
  and of the density domain; check both gates for any new quadrat.
- `scripts/new_calibration_quadrat.py` adds one (geodesic square or `--geojson`), checks overlap
  with every existing quadrat, and cross-confirms a live Overpass pull against a second query
  (mirrors have returned truncated, non-error responses).
- Capacity commands read each quadrat's building density from a profile table,
  `sub400_capacity.quadrat_profile_for(aoi)`: `results/calibration_quadrats.csv` for Pakistan,
  `results/<aoi>_calibration_quadrats.csv` otherwise (`scripts/build_calibration_quadrats_csv.py
  --labels-dir data/labels/<aoi> --out ...`), or `--quadrat-profile`.
**Calibration areas open in JOSM or iD from the atlas** (Remote Control `import` as a locked
`upload_policy=never` layer, then `load_and_zoom` with the protocol's changeset comment and
`#tracethesun;#earthpv;#earthpv-calibration`; iD via `#gpx=<url>.geojson`), and a **Propose**
control drops a 2 km square matching `new_calibration_quadrat.geodesic_square`. Boundaries come
from `pixi run calib-publish` (`scripts/publish_calibration_areas.py`) into
`docs/assets/labels/calibration_areas/<aoi>.geojson` plus one file per area; the page fetches the
index at run time. **Re-run it whenever a quadrat or candidate is added or `calibration_boxes`
changes**; `check_atlas_templates.py` fails CI on a configured box without a published file.

**Calibration candidates are sampled, not hand-picked:** `pixi run calib-candidates -- --aoi
<aoi>` (`scripts/propose_calibration_candidates.py`) cuts the density grid into 8 bands of equal
building share and draws one building-weighted candidate per band (seed from the AOI name, 20 km
spacing, one province each while possible), placed on VIDA footprints (1 km boxes above 600
bldg/km², 2 km otherwise), behind an **imagery gate** (the oldest Esri capture at centre and
corners no more than 12 months before `compose_window` start). Output in
`data/labels/<aoi>/candidate_quadrats/`, failures in `screened_out.csv`; `--replace` redraws only
sampled candidates; then run `calib-publish`. **`--wave 2`** adds boxes to the SAME strata once
the first wave is mapped (refuses if the grid's band edges moved; own seed; stems
`<place>_s<k>w<n>`; `--replace` then redraws only that wave), and `--per-stratum` takes one count
per band (`4,2,1,1,1,1,1,1`), fixed before the draw from what the earlier wave measured. One box
per stratum gives a level but no spread: Yemen's Huth s1 carried 84% of its design figure. Other modes: `--bronze --priority` (two purposive
start-here boxes), `--pv-rich --score-dir` (town windows with the most top-5% roofclf roofs from
a model that has not seen the AOI; review each in `pv_rich_review.csv` before
`--pv-rich-confirmed-only`), `--false-alarm`, `--towns` (random town boxes), `--bright`
(bright-roof boxes from `scripts/roofclf_bright_screen.py`), `--farmland` (cropland-stratified
3 km farm boxes), `--exclude-box W,S,E,N`. Pakistan has no `compose_window` or `division.iso3`,
so the sampler takes `--window-start 2025-11-01` there. Whether purposive boxes (PV-rich,
false-alarm, bright) enter a coverage ratio is an owner decision. **Stars**: `calib-publish` stars
the first candidate on every atlas whose own page reports roofclf or groundclf as not measured
(farm boxes first where only farm ground PV is unmeasured); `start_here: <stem>` in the country
config picks the star, `start_here: none` stars nothing. **`mapping_order`** in the country config
lists candidates that lead the order, each with an optional `why` the popup shows (on the star
it replaces the built-in reason): Yemen's second wave, sparsest strata first (2026-12-03). A
listed box once registered drops out; a stem that is neither candidate nor registered fails
`calib-publish`.

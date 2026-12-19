---
paths:
  - "src/earthpv/mastr_validation.py"
  - "scripts/*mastr*"
  - "scripts/*germany*"
  - "tests/test_mastr_validation.py"
  - "docs/methods/mastr-validation.md"
  - "docs/results/germany.md"
  - "configs/atlas/germany.yaml"
---

# Germany: MaStR validation

Detail on the MaStR register and Germany's register-calibrated sub-400 half, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## MaStR validation (Germany)

`mastr_validation.py` / `earthpv validate-mastr` checks against a legally complete register.
**65.5% of German rooftop capacity sits below the 400 m² / 72 kWp floor**, and that share is
**not transferable as a flat constant** (0.25-1.00 across municipalities; France brackets its own
at 17-31%). Read the **above-floor** block of the comparison (truth = `kw_rooftop - kw_le_72`).
German OSM (~3.6% of registered rooftop units) cannot serve as a completeness reference.

- **The register as a precision instrument** (`scripts/mastr_p_unmapped.py`,
  `calibrate-candidates --mastr-p-unmapped`): MaStR geolocates units only at/above 30 kWp, so a
  registered point inside an unmapped candidate is evidence it is real, for exactly
  segmentation's population. `derive_placement_tables` takes it via opt-in
  `p_unmapped_by_placement`. **The chance term must be land-use matched** (base rate among
  undetected buildings, same cells, same size bin); correction `(obs - f) / (1 - f)`, a lower
  bound. `>50k m²` and all ground keep the displaced-polygon control.
- **OSM rooftop polygons convert at a size-dependent constant in Germany**
  (`capacity_calibration.osm_rooftop_kwp_per_m2`: 0.200 / 0.189 / 0.139 / 0.051 kWp/m² for <200 /
  200-500 / 500-2k / >2k m², because German OSM outlines roofs and sites); every other AOI gets
  the flat 0.18. Only `build_evidence_atlas` uses it; `_size_distribution_data` keeps the flat
  constant deliberately.
- **Germany's sub-400 half is register-calibrated.** roofclf calibration is one constant, kWp per
  credited m², fitted against MaStR across fully covered Gemeinden (`vg250_gem.parquet`, AGS):
  0.2793 kWp/m² (`scripts/run_germany_roofclf_production.py`,
  `scripts/calibrate_germany_capacity.py`, `scripts/validate_sub400_against_mastr.py`;
  production fit `data/roofclf_germany_prod/`). **But the published half is
  `scripts/build_germany_sub400_atlas_inputs.py --method size_band --kwp-per-m2 0.03493
  --min-roof-m2 200 --max-roof-m2 400`** (roof area at a register-fitted constant, no classifier;
  `scripts/germany_sub400_topup.sh`), not the builder's roofclf default; `small_rooftop:
  {method: roof_area}` in its atlas config makes the page say so. The component must be
  **INCREMENTAL** (sub-400 roofs only, deduped against OSM and segmentation) and
  **pre-aggregated to one row per cell** (25M geometries OOM `atlas._join_buildings_to_grid_cells`).
  Where PV is near-ubiquitous capacity is close to proportional to roof area, so in Germany the
  roof-area baseline beats roofclf. **A national total agreeing with a register is not evidence
  the geography is right**: errors cancel, and PyPSA consumes the per-cell geography. Germany's
  Best exceeds its register (~74,800 MWp); the page says to read the tiers as geography.

---
paths:
  - "src/earthpv/groundclf*.py"
  - "docs/methods/groundclf.md"
  - "docs/results/yemen.md"
---

# Farm ground PV: groundclf

Detail on `groundclf` and farm calibration areas, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Farm ground PV: `groundclf` and farm calibration areas

A footprint-free pixel detector for small arrays beside fields (solar pumps), which neither
detector above sees (`src/earthpv/groundclf.py`, `docs/methods/groundclf.md`; models tagged with
the old name `roofclf_ground` still load, `LEGACY_DETECTORS`):

```bash
pixi run calib-candidates -- --aoi <aoi> --farmland          # cropland-stratified 3 km boxes
earthpv groundclf --aoi <aoi> --clean-region <b.geojson> --weak-region <b.geojson>
earthpv groundclf-score-national --aoi <aoi>             # blobs per cell, resumable
earthpv groundclf-capacity --aoi <aoi> --osm-solar <national OSM pull>
```

- **Atlas field**: `earthpv atlas --ground-cells <ground_cells.parquet>` adds `small_ground`
  (farm ground PV < 400 m²) to Best in the detector's domain only, in green; without it the page
  says "not measured" where farm areas are mapped or `farm_ground_relevant` is set, and names
  farm ground PV nowhere otherwise (owner, 2026-12-17). Run `groundclf-capacity` with the SAME `--osm-solar` file the atlas
  counts, and `--roofclf-buildings` where a roofclf half exists (a blob within 20 m of a priced
  building is its yard array).
- **A calibration domain per region** (`groundclf.domain_cells`): a cell is priced with a
  region's ratio only if its cropland share, building density AND median elevation (Copernicus
  DEM, cached in `data/cells_cache/<aoi>_elevation.parquet`) each lie within x/÷1.25 of that
  region's areas; a region is the areas sharing the `region` boundary property; a region with
  no detected area prices nothing. Regrouping changes the fit's random draws: retrain, never
  patch `calibration.csv`. The headline is `est_mwp_in_domain`. Interval: `region_ratio_draws`
  bootstraps each region from `BOOT_MIN_AREAS` (3) areas, else a stated x/÷2 (`JUDGEMENT_CI90`).
- **Farm quadrats carry `_farm_calib_` in their stem** (`roofclf.FARM_QUADRAT_INFIX`;
  `new_calibration_quadrat.py --farm`) and are the clean areas; building quadrats join as kind
  `train` (pixels in the fit, not the threshold, ratio or domain). Blobs inside any registered
  area count nothing (`--labels-dir`). A farm area not declared `rule1` trains only.
- **A mapped polygon is priced by its tag** (`groundclf.panel_area_factor`): `power=generator` is
  the array; `power=plant` counts 0.05/0.18 of its area, or 0 when a generator inside carries its
  panels; nodes count 0. **`osm_panel_tracers`** in `configs/aoi.yaml` names mappers whose
  polygons are panel traces whatever the tag (`labels.panel_traced`, matched on last editor); the
  evidence atlas prices those ground polygons at the MODULE constant.
- Clean areas give precision, threshold and capacity ratio; weak areas (`--weak-region`) train
  only, as multiple-instance bags. **Thresholds are logits** (a balanced fit saturates at p = 1.0
  in float32). The capacity estimand defaults to arrays below 400 m² (`--max-array-m2`).
- **Vetoes**: >= 30% of a blob within 8 m of a paved OSM road; SWIR more than 20% below the
  blob's ring (water-harvesting ponds); no pixel within 50 m of a building, cropland or green
  pixel; a blob over 25,000 m² (`MAX_BLOB_M2`); GLO-90 slope over 12° (`SLOPE_VETO_DEG`).
- **Overpass is a cached dependency**: area labels in `data/groundclf/<aoi>/areas/`, paved roads
  per 1° chunk in `data/roads/<aoi>/`; national scoring never calls it. A chunk that cannot be
  fetched leaves its blobs `road_checked=False`, reported in the summary.
- **Only Yemen has a farm figure** (seven areas, 171.0 MWp in 34 cells, no slope veto; the rest
  of Tihama is a training-only weak region, `data/labels/yemen/tihama_stale_imagery_region.geojson`).
  The seven sampled 3 km farm boxes are mapped but `used: false`: the fourteen-area refits of
  2026-10-25 that use them, with the slope veto, are unpublished (docs/results/yemen.md).
  Pakistan's farm fit (object precision 2-5%, ~0 recall on Jhang f5 and Swabi) is not scored,
  so Pakistan's farm ground PV stays "not measured". Farm candidates exist for Yemen, Egypt,
  Morocco, India, Pakistan and South Africa.

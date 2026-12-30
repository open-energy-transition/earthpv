---
paths:
  - "scripts/release_leads.py"
  - "scripts/release_polygons.py"
  - "scripts/patch_atlas_leads.py"
  - "scripts/patch_atlas_polygons.py"
  - "scripts/release_ground_pv.py"
  - "scripts/patch_atlas_ground_pv.py"
  - "src/earthpv/export.py"
  - "src/earthpv/surface_water.py"
  - "configs/atlas_leads.json"
  - "configs/atlas_polygons.json"
  - "configs/atlas_ground_pv.json"
  - "docs/results/leads.md"
---

# Release files: mapping leads and polygons

Detail on the leads and polygon releases and the lead screens, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

**Release files (default steps of `run_country_compute.sh`, owner 2026-11-13).**
- **Mapping leads**: the model's candidates more than 100 m from any OSM solar feature.
  `scripts/release_leads.py --aoi <aoi> --upload` (after `atlas`) rebuilds a country's files
  with export's ranking and `candidate_id`s from the run behind the page, clipped to the page's
  regions (refuses a run whose regions differ), and uploads that country's lead, blob and
  confirmed files plus README.md and SHA256SUMS to the current tag, the manifest linking each
  (owner, 2026-12-11; from 2026-11-19 to 2026-12-11 only confirmed files were uploaded);
  `--refresh` rewrites README/sums/manifest without rebuilding (with `--upload` it re-sends
  every file); the default `--out`, `/home/tobi/earthpv_data/pv_new_leads_2026-11-02`, must
  hold every country's files.
  `scripts/patch_atlas_leads.py` links them on `results/<aoi>_pv_evidence_atlas.html`; commit
  `configs/atlas_leads.json` (manifest, read by `atlas.leads_release`) with the page. `SOURCES`
  needs an entry only for a non-default run or OSM pull; France's entry names its audited
  `france-osm-leads-2026-10-22` release instead. **Sweden's run is not on this machine** (a
  contributor's): `FROM_REVIEW` builds its only file, the solar farm review's outlines judged
  solar, as points, after an Overpass check that OSM still lacks them
  (`release_leads.build_from_review`). Germany's leads are held to the candidates of
  its checked 2026-11-01 files (`keep_ids_from`, copies in `data/leads_reference/`), since the
  pre-cap OSM file its reference also named is gone. **Blobs** (leads above 100,000 m²) go to their
  own `<aoi>_pv_blob_leads.geojson`, largest first (`release_leads.split_blobs`). **Review
  verdicts sort the files** (`release_leads.review_table`, the calibration table's
  `oversize_review`/`lead_review` blocks, shared with `release_polygons`): an outline judged
  `pv` that OSM still lacks goes to `<aoi>_pv_confirmed_leads.geojson` (largest first, written
  only when non-empty, exempt from every lead screen), one judged not PV is in no file, unsure
  ones stay marked `review_verdict`. Manifest keys `confirmed` (with `mapped_since`) and
  `judged_not_pv`. **Every atlas links every lead file (owner, 2026-12-11)**:
  `atlas.leads_for_page` puts the manifest entry, links included, in `totals.leads`, and the
  card lists the confirmed file first, then the lead file and a non-empty blob file, with the
  screens and the release notes. `scripts/patch_atlas_all_leads.py` made that change on the
  published pages as a string edit (as `patch_atlas_anchors.py` did), with the template and
  the checklist's leads row (`quality.leads_detail`). The Downloads heading reads "Download the
  raw data and new OpenStreetMap hints behind this atlas".
- **Two files a mapper works from (owner, 2026-12-30)**: `<aoi>_pv_since_last_leads.geojson`
  (only leads no earlier model run published) and `<aoi>_pv_all_leads.geojson` (every current
  lead, for a second look where imagery was too old). Both join the confirmed, lead and blob
  files, with `first_published` and `new_since_last`; `release_leads.py` writes them on every
  build and on `--refresh`, manifest keys `since_last` and `all`, and the card links these two
  in place of the split files, which stay on the release. The record of what was published is
  `<out>/history/<aoi>.parquet` (`scripts/lead_history.py`), **not in git and not rebuildable
  once a newer run has overwritten the files: never delete it**. It is saved only after
  `--upload`. A build with 95% of its leads in the latest iteration is the same run (OSM
  refresh, verdicts) and keeps its new leads new; anything else is a new iteration. Matching
  is spatial (~30 m), never by `candidate_id`, which every run renumbers. An outline judged
  `not_pv` or `unsure` in any `results/<aoi>_*_review/review.csv` is never listed as new. Denmark and Texas
  were seeded by hand from their TerraMind export files.
- **Unchecked leads on a release of their own (Bulgaria, 2026-12-11), superseded the same day**
  by every atlas linking its lead files: the card shows only where `totals.leads` links no lead
  file (`hasUnchecked`), so Bulgaria's page shows the standard card. A country
  named in `configs/atlas_unchecked_leads.json` gets its unchecked leads linked:
  `atlas.unchecked_leads_release` -> `totals.unchecked_leads`, a card marked unchecked in the
  confirmed leads' slot (`renderUnchecked`), added to a published page by
  `scripts/patch_atlas_unchecked_leads.py`. The file is the lead file plus the blob file in
  one GeoJSON (`oversize` marks the blobs) on a release of its own
  (`bulgaria-pv-new-leads-2026-12-09`, created `--latest=false`; the v28 model release keeps
  Latest).
  A separate manifest because `release_leads.py` rewrites a country's `atlas_leads.json`
  entry wholesale. Rebuilt lead files do not update it: rebuild the GeoJSON, re-upload and
  re-patch by hand.
- **Europe's one lead file** (owner, 2026-12-17): every member's files joined into
  `europe_pv_leads.geojson` on the Europe page's data release (`europe-atlas-data-<date>`),
  not on the leads release; built by `scripts/europepv_leads.py`
  (`.claude/rules/combined-atlas.md`). It goes stale whenever a member's files are rebuilt.
- **Polygons**: `scripts/release_polygons.py --aoi <aoi> --upload` (after `leads`) writes
  `<aoi>_pv_polygons.parquet` (model outlines inside the page's regions, any size, with
  `osm_within_100m` and any `review_verdict`, plus the atlas's own `--osm-solar` rows and CSP
  plants; GeoParquet 1.1, zstd, Hilbert order) to release `pv-polygons-2026-11-11` (default
  `--out` `/home/tobi/earthpv_data/pv_polygons_2026-11-11`, must hold every country's file);
  `configs/atlas_polygons.json` feeds `atlas.polygons_release`; `scripts/patch_atlas_polygons.py`
  adds the card. The OSM rows come from `evidence_atlas_inputs.json`, else `ATLAS_OSM_SOLAR`,
  else the national file. An outline invalid as mapped in OSM is kept as is, never repaired.
- **Ground-mount PV on its own** (India only, owner 2026-12-09; not a chain step):
  `scripts/release_ground_pv.py build|upload|manifest --aoi <aoi>` writes
  `<aoi>_ground_pv_<level>.parquet` to its own release `<aoi>-ground-pv-<date>` (not Latest):
  OSM ground-mount outlines (`mapped`), model ground outlines (`no_building`,
  `ground_adjacent`) more than 100 m from mapped solar after the lead screens, judged `pv`
  (`judged_solar`) or unchecked (`detected`), each with `sppi_p90` and `sppi_pass` against a
  per-size-band threshold keeping 95% of the model outlines on mapped parks. **SPPI flags,
  never drops** (it may not veto). The review GeoJSONs stay local (confirmed-leads rule).
  `manifest` writes `configs/atlas_ground_pv.json` (read by `atlas.ground_pv_release`, size
  checked against the release asset); `scripts/patch_atlas_ground_pv.py` adds the card after
  the polygon file's on a published page (owner, 2026-12-10).
- **Lead screens** (one rule per screen, used by `release_leads.py` and `earthpv export`'s
  new-leads file): `export.steep_rule` drops a lead under `STEEP_MAX_AREA_M2` (1,000 m²) whose
  GLO-90 slope exceeds `STEEP_SLOPE_DEG` (15°) and any lead above `STEEP_CAP_DEG` (30°), and keeps
  a larger one flagged `steep_review` for a human (shaded slopes, cliff edges and gullies read
  like panels; slope from whole cached DEM tiles in `data/dem` -> /home).
  `export.low_confidence_rule` drops a `no_building` lead whose PEAK `confidence` is below
  `LOWCONF_MAX_CONFIDENCE` (0.9); `ground_adjacent` is spared. **The surface-water screen is per
  country** (`lead_water_screen: true` in configs/aoi.yaml: Pakistan, Egypt, Namibia;
  `export --water-screen/--no-water-screen`; `surface_water.py`, JRC Global Surface Water, cache
  `data/jrc_gsw` -> /home): drops non-rooftop leads >= 25% ever wet. Never India or Vietnam
  (salt-marsh, floating and pond PV). `planetary_computer.sign` 404s for this dataset; the module
  signs with the collection token, which lives ~15 min. No screen removes a `steep_review` lead.

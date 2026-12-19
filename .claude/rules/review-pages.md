---
paths:
  - "scripts/oversize_review.py"
  - "scripts/build_review_page.py"
  - "scripts/roofclf_review_page.py"
  - "scripts/roofclf_level_review.py"
  - "scripts/tile_roofclf_detections_geojson.py"
  - "scripts/flywheel_status.py"
  - "scripts/verdict_hard_negatives.py"
  - "scripts/run_texas_verdict_negatives.sh"
  - "scripts/maproulette_review.py"
  - "scripts/label_audit.py"
  - "scripts/aef_render_review_tiles.py"
  - "scripts/spain_greenhouse_check.py"
  - "scripts/osm_sweep_completeness_review.py"
  - "scripts/carry_review_verdicts.py"
  - "src/earthpv/quality.py"
  - "docs/contribute/review.md"
  - "data/oversize_review/**"
  - "data/large_review/**"
  - "data/roofclf_review/**"
  - "results/*_review/**"
  - "results/*roofclf_random*"
---

# Human review pages

Detail on the blob, large-installation and roofclf random-cell review pages and the imagery licences behind them, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

- **No verdict from imagery the project may not use (owner, 2026-11-20).** A verdict that
  feeds capacity, lead files, the quality checklist, a study or a training set rests on
  Sentinel-2 (free Copernicus data) or is an installation mapped in OpenStreetMap. Google,
  Bing, Esri and Mapbox imagery may be used only inside an OSM editor, for tracing into OSM
  (Esri's terms forbid using its imagery to verify a published compilation, 3.3(b), and allow
  tracing into open data; Mapbox's allow deriving only for OSM). So the blob page shows
  Sentinel-2 alone and its links open only free data (`build_review_page.LINKS_FREE`);
  `oversize_review apply` refuses an export without `imagery_date` = `Sentinel-2 only`
  (`S2_ONLY`, every page before 2026-11-20 showed Esri) and records `imagery` per verdict; the
  large review is done in JOSM, where the map is the verdict. Verdicts applied before
  2026-11-20 stand (owner: "in the future"). **Still at odds with the rule, owner to decide:**
  the roofclf random-cell and level pages (Esri + Mapbox panels; their verdicts feed the
  checklist's `roofclf_checked`), `verdict_hard_negatives.py` (Esri-era verdicts as training
  negatives), the MapRoulette pilot (`scripts/maproulette_review.py`, uncommitted; editor
  imagery, `apply` now refuses its CSV), and the research tools that fetch Esri
  (`aef_render_review_tiles.py`,
  `spain_greenhouse_check.py`, `osm_sweep_completeness_review.py`; `label_audit.py review`
  now refuses); docs/open-questions.md 26. **One sanctioned exception (owner, 2026-12-04):**
  `scripts/sppi_verdict_validation.py` uses the Esri-era blob and large verdicts as the truth
  for an SPPI study that feeds nothing; it is not a precedent for any other study, and it
  stays local (owner, 2026-12-09): the script is in `.git/info/exclude`, the write-up in
  `results/sppi_tests/sppi_verdict_validation.md`, nothing of it in docs/.
  Never build a new review whose verdicts rest on commercial imagery.
- **Review order: most likely solar first (owner, 2026-12-09).** `package` (and so `draw`)
  orders the open outlines of the page, the JOSM layer and the glint pull by
  `oversize_review.review_order`: the mean of two percentiles among the open outlines, the
  run's `rank_score` and `earthpv.sppi.outline_sppi_p90` (SPPI's 90th percentile inside the
  outline on composite_0, cell found by grid name; cached in `<package>/order_sppi.csv`, cleared
  by `--redraw`). Codes stay largest first and the draw id is unchanged, so saved page progress
  (keyed by code) and JOSM layers stay valid. Justified on Switzerland's BFE register only
  (large ground leads: 0.93 against 0.30 largest first). It may only ORDER: never drop, hide or
  price an outline by it (SPPI is in no atlas, owner 2026-11-13; arid bare ground is untested
  on licence-clean truth), and the guides say the order is no evidence.
- **roofclf random-cell review, after every national scoring pass (2026-11-19).** The
  calibration quadrats are curated and industrial-leaning; scoring well there is not evidence
  roofclf works on the rest of the country. `pixi run roofclf-review draw --aoi <aoi> --seed S`
  (`scripts/roofclf_review_page.py`) draws 20 cells uniformly from the scored cells inside the
  density domain the atlas prices (`tile_roofclf_detections_geojson.py --random-cells
  --in-domain`; `--all-cells` for every scored cell), quadrats excluded, into
  `results/<aoi>_roofclf_random_<seed>/`, adds blank rows to the country's log
  (`results/roofclf_random_validation_log.csv` for Pakistan, `results/<aoi>_roofclf_random_
  validation_log.csv` elsewhere: `quality.ROOFCLF_LOG`, which the checklist reads) and pages
  20 random flagged roofs per cell like the blob and large pages (`data/roofclf_review/` ->
  /home, hub `index.html`; keys 1-4, bright roof counted not PV, no score shown). Each roof is
  six panels: roof and yard, close up, 300 m, on **Esri and Mapbox, both fetched live by the
  browser and never stored** (see "Review imagery is never saved" below) over the same ground
  (`view`), lines drawn by the page (`o` hides them). A batch drawn from another
  scoring is refused (fingerprint in `review_design.json`). `apply --verdicts --reviewer`
  fills the log and writes the batch's precision (cells weighted by flagged count); `status`
  lists every page. `level` pages the blind score-level review, whose
  `roofclf_level_review.py analyze` reads the level against the published scoring. Only seed
  20261107 (`BATCH_OF`, drawn from every scored cell) describes Pakistan's published scoring.
- **Solar farm (blob) review (owner, 2026-11-02).** A model outline above the merge cap stays
  out of capacity until it is mapped or a person judges it solar on the Sentinel-2 page (three
  composite panels, nothing else, since 2026-11-20). `run_country_compute.sh`
  draws a country's page after `export`; `data/oversize_review/index.html` lists every
  country's page and `pixi run blob-review status` the counts. Sittings can be partial: apply
  any export, then `density --districts` (no `--force`) and the atlas. Mechanics and pricing are
  under "Density stage". **Verdicts of both review pages become mapping leads** (2026-11-19):
  after the atlas, re-run the `leads` release (below), which moves `pv` outlines to the
  confirmed-lead file and drops `not_pv`/`bright_roof` ones from the lead files. **Only the
  confirmed file reaches mappers (owner, 2026-11-19)**: the atlas links no unchecked lead or
  blob file.
  **`pixi run flywheel-status`** (`scripts/flywheel_status.py`) reads the verdicts into a call
  per country and placement: precision of new outlines >= 1 ha with a 90% Wilson interval
  (30+ verdicts; fine if it starts >= 0.8, false alarms if it ends < 0.5; blobs never decide),
  false alarms per 1,000 cells, and new labels (confirmed leads + OSM edits after the latest
  local chip corpus) against the corpus; >= 10% asks for a mapping round and a retrain. The
  thresholds are judgement, approved by the owner (2026-11-19). It cannot see recall: the
  held-out region decides when to stop.
  Verdicts as training negatives are an experiment (`scripts/verdict_hard_negatives.py`,
  Texas v47 vs control v47c, `scripts/run_texas_verdict_negatives.sh`), not a pipeline step.
- **Large installation review (owner, 2026-11-10), in JOSM since 2026-11-20 (owner).** Leads
  from `LARGE_MIN_M2` (10,000 m²) up to the cap, rooftop and ground (`pixi run large-review`,
  `scripts/oversize_review.py --kind large`; `results/<aoi>_large_review/`, packages in
  `data/large_review/` -> /home), drawn after the blob page. `draw` writes the JOSM layer
  `data/large_review/<aoi>/<aoi>_large_review.osm` (`write_josm`: open leads most likely
  solar first, `upload="never" download="never"`, tags
  `earthpv:code`/`earthpv:order`/`earthpv:review=todo`/`earthpv:draw`)
  and no page. The reviewer maps the solar that is there into OSM (Todo list + continuous
  download, `docs/contribute/review.md`) and marks a lead with none `earthpv:review=not_pv`;
  `apply --josm <saved layer>` writes review.csv's `josm`/`josm_reviewer` columns and never
  touches `verdict`. A mapped lead needs no mark: `apply` (and `draw`) set `osm` = `mapped` for
  every lead the given `--labels` pull now covers, and the map counts it at its own shape. A
  `not_pv` mark only takes the lead off the layer and counts as checked in the quality
  checklist; it prices nothing (the lead keeps its bin's P(real)) and no lead file, study or
  training set reads it. `--page` adds the Sentinel-2 page (`GUIDE_LARGE`), whose verdicts
  price as before; once drawn, `draw` keeps it current, `--no-page` removes it, and `package`
  removes a page from before 2026-11-20 (Esri). Both draws are
  retried once and never fatal, so check the layer exists (a DNS outage once left one missing
  while its step read done); `pixi run large-review status` says which countries have them.
  Any named reviewer counts (owner); it is a documented way to contribute
  (`docs/contribute/review.md`). It matters most for large ROOF leads, whose bins price P(real)
  at 0.00-0.07 where reviewers found 92-99% solar. Both pages carry key 4 **"Bright roof"**:
  priced as `not_pv`, kept as `flag: bright_roof` in review.csv (`review_flag` in
  review.geojson, a `status` column) so the false alarm can be studied
  (`build_review_page.write_page(bright_roof=True)`; other pages on that builder keep three
  keys, since their joins know only those).
- **Glint panel, opt-in (2026-12-04).** `package --glint-flash` (blob and large pages) adds a
  fourth panel, the Sentinel-2 scene the outline glinted in (`glint_pixels.find_flash`), saved
  as `crops/<code>_glint.jpg` with its search cached in `<code>_glint.json`. It is Sentinel-2,
  so `S2_ONLY` holds; the export's `imagery_date` adds `; glint scene <day>` and `apply` writes
  review.csv's `glint` column. Off by default (owner: only when the resources are there): it
  pulls 10-40 MB per outline and skips the pull while a compose or glint pull runs or < 5 GB
  free unless `--glint-ignore-busy`, at most `--glint-max` (100) outlines a run, in the page's order.
  The guide says a missing fourth panel is no evidence against PV.
- **Review imagery is never saved (2026-11-19).** Esri's Master Agreement (3.2(c)) allows no
  scraping, downloading or storing of its Data, and its services need a licence; Mapbox's
  product terms (1.9) likewise. The blob and large pages show Sentinel-2 alone since 2026-11-20
  (above; `package` deletes old Esri sheets and `esri_meta.json`). The roofclf pages keep
  Esri World Imagery as a live `esri` panel
  (`build_review_page.write_page`): the browser assembles tiles of ArcGIS Location Platform's
  `ibasemaps-api` World Imagery over exactly the ground of a Mapbox panel of the same zoom,
  stopping at the deepest level Esri holds there (`esri_meta`, metadata cached in the page's
  `esri_meta.json`), with "Powered by Esri" and its attribution on the panel. It needs an
  ArcGIS API key (privilege Location services > Basemaps only) in
  `~/.config/earthpv/arcgis_api_key` or `ARCGIS_API_KEY`, written into the page, or pasted by
  the reviewer; a Mapbox `pk.` token likewise in `~/.config/earthpv/mapbox_token` (its Static
  Images carry Mapbox's logo and attribution). `--no-esri-key` / `--no-mapbox-token` leave
  them out of pages for other people. The endpoint served tiles even to an invalid key when
  tested, so a page cannot tell a wrong key; licensed use means a real one. Building a page
  again deletes the Esri imagery earlier pages saved (`crops/<code>.jpg` sheets,
  `crops/<code>_<scale>.jpg` roofclf panels). `aef_render_review_tiles.py`, `label_audit.py`
  and `spain_greenhouse_check.py` (research tools, not the pipeline) still fetch Esri by
  script. Verdicts used as ML training labels (`verdict_hard_negatives.py`) meet both
  providers' ML clauses (Esri 3.3(f), Mapbox 1.5(ii)): unresolved, owner's call.

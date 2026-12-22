---
paths:
  - "src/earthpv/templates/**"
  - "src/earthpv/atlas.py"
  - "src/earthpv/atlas_config.py"
  - "src/earthpv/quality.py"
  - "src/earthpv/potential.py"
  - "src/earthpv/solar_thermal.py"
  - "scripts/patch_atlas_*.py"
  - "scripts/retemplate_atlas.py"
  - "scripts/check_atlas_templates.py"
  - "scripts/build_docs_figures.py"
  - "scripts/ember_import_ceiling.py"
  - "scripts/official_capacity.py"
  - "scripts/build_pakistan_pv_evidence_overview.py"
  - "configs/atlas/**"
  - "configs/external/**"
  - "configs/atlas_imagery_dates.yaml"
  - "results/*_pv_evidence_atlas.html"
  - "docs/assets/interactive/**"
  - "docs/assets/javascripts/embed-theme.js"
---

# The evidence atlas page

Detail on the shared atlas template, its per-country configs, re-templating and patching published pages, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## One atlas template, one config file per country (`configs/atlas/<aoi>.yaml`)

`templates/pv_evidence_atlas.html` is shared by every country; everything country-specific lives
in `configs/atlas/<aoi>.yaml`, never in the builder. `atlas_config.load(aoi)` supplies `title`,
`cities`, `calibration_boxes`, `composition_page`, `layers`, `validation`, `map_view`,
`start_here`, `small_rooftop` and three optional confidence blocks (`ground_truth`, `caveats`,
`corroboration`). A missing file is normal; a malformed one is an error, including an unknown key.
**`small_rooftop` says how the rooftop estimate below 400 m² is made**: roofclf when absent, or
`method: roof_area` with `roof_m2`, `kwp_per_m2` and `register` (Germany, the UK, Switzerland);
with `constant_per: nation` (the UK) `kwp_per_m2` maps each region to its constant and the page
lists them.
The quality checklist quotes the register fit's leave-one-out error from
`results/sub400_band/<aoi>_fit.json` when its constant is the config's. The page gets it as
`__SMALL_ROOF_JSON__` (`atlas.small_rooftop_json`) and the charts, method text, map layers, KPI
tile, footer, CSVs and `_composition_note` name the method from it, so a roof-area estimate is
never called roofclf. **Its name on every surface is roofband (owner, 2026-12-16)**: "Roofband
priced against <register>", CSV method `roofband`; the config key stays `roof_area`
(`scripts/patch_atlas_roofband.py` moved Germany, Switzerland and the United Kingdom). No page names the segmentation model (TerraMind or ResNet-50 checkpoints;
the page data records neither).
`_confidence_html` gates every claim on the thing that makes it true and derives its counts;
`_composition_note` derives "which method supplies most of Best" from the page's own components.
`_load_calib_boxes` looks in `data/labels/<aoi>/` before `data/labels/`.

**`scripts/check_atlas_templates.py` fails CI** if a published atlas names another country in its
visible text or links another country's page (config strings are exempt). **`pv_growth_atlas.html`
and `pv_size_atlas.html` still carry Pakistan-only prose and links** and are not covered by the
guard.
## The evidence atlas page

**MapLibre GL JS 5.24 and Observable Plot 0.6.17 on D3 7.9**, from jsDelivr at exact versions
with SRI hashes. **MapLibre 5, not 6**: v6 is ESM-only with a separate module worker, which does
not load from a CDN into a `file://` page or an iframe. Offline, hero, KPIs, tables, the
composition bar and the pose plot still render; the map and Plot charts say they could not load.

Page rules worth knowing before touching the template:

- **Unmeasured is "not measured", never 0**, on every surface, keyed off `totals.*_status`
  (`small_rooftop_status`, `small_ground_status`). The size chart continues each unmeasured bar
  below 400 m² as an open-ended fade (also on empty bins; never on the "<400 m², not split"
  column, which holds capacity with no per-installation size: farm ground PV, Germany's per-cell
  rooftop half, `totals.size_unbinned_*_mwp`). The hero total carries a scope chip, ">400 m²
  only" or "rooftops >400 m² only", from the same statuses.
- **Farm ground PV below 400 m² is named only where it is relevant (owner, 2026-12-17)**: where
  its detector ran (`HAS_GROUND`), where the page carries farm calibration areas
  (`calibBoxes[].farm`: Pakistan, Egypt, India, Yemen) or where `configs/atlas/<aoi>.yaml` sets
  `farm_ground_relevant: true` (read into `totals.small_ground_status.relevant` at the next
  build). The template's `GROUND_RELEVANT`/`GROUND_NM` gate the "not measured" tile, the size
  chart's sentence, notes and fade, the map help and the groundclf link, and
  `quality.checklist(farm_areas=...)` reads it the same way (a page with rooftops measured and
  farm ground not relevant has its below-400 check done). Elsewhere no surface mentions it,
  the Europe atlas included. Carried onto the published pages by
  `patch_atlas_hunks.py --context 0` (pages lag the template in neighbouring lines).
- **Colour means method**: OSM teal, segmentation blue, roofclf amber, farm ground PV green;
  hatching means ground-mount. Farm calibration areas (`_farm_calib_`) are green diamonds,
  building areas ink diamonds.
- **Map**: "Show" picks the cell quantity (Best, *Not yet in OpenStreetMap*, hand-mapped, model
  >= / < 400 m², CSP, rooftop potential), always as MWp per cell, on log ember ramps
  (`RAMP_DARK`/`RAMP_LIGHT`, floor `RAMP_FLOOR_SHARE`, night glow `HOT_SHARE`). **No OSM data
  shows when a page opens (owner)**: the OSM capacity rings and the live Overpass overlay are
  opt-in. Basemaps: none, Esri grey, OpenStreetMap, Esri satellite (**CARTO needs an API key**).
  City labels are HTML (no glyph server). Readers can add GeoJSON/CSV/XYZ/WMS; a country can ship
  layers in its config (embedded by `atlas.map_layers_json`, 5 MB cap). **Unimaged cells are
  hatched** (`unimaged` runs from `atlas._cell_coverage`), and the map frames the whole country
  unless the config names a `map_view`.
- **Layout**: one wide template on every page since 2026-11-13 (map ~60% with the size chart
  beside it, KPIs 2 x 2 beside the province chart, lower sections paired). No EarthPV logo above
  the title (owner). A `.dl-item` needs `[hidden] { display: none }` beside its `display: flex`,
  or empty download cards show.
- **Type (owner, 2026-11-27)**: Source Serif 4 for the title, section titles, the large numbers
  and longer prose; Source Sans 3 for captions, labels, legends, tables and chart text
  (`--font-serif`, `--font-text`; `@fontsource-variable/*@5.2.8` from jsDelivr by unicode-range,
  Georgia and the system sans offline). Spacing on `--sp-1`..`--sp-8`; labels, links and buttons
  in ink (links underlined in the accent), so colour stays with the data. **The map card, its
  tooltip, popups and add-a-layer dialog keep `--font-display`/`--font-mono` (owner: the map is
  not touched)**, so never restyle the page through those two tokens. **Never name a
  placeholder in a template comment**: the builder and `retemplate_atlas.py` fill every
  occurrence (a CSS comment naming the badge's placeholder pasted its `<style>` into the page's).
- **Titles link to their own part of the page (owner, 2026-12-11)**, to share: every
  `.sec-title` (its section's id: #references, #pose, #quality, #background, #downloads, and the
  hidden #composition and #uncertainty), the size chart (#sizebins) and the province chart
  (#provinces) is an `a.title-link`, in ink with a `#` on hover. A page opened at an anchor
  scrolls to it and keeps re-scrolling while charts and fonts land (6 s, or until the reader
  scrolls), opening a closed `<details>` (#method) on the way. In the docs site the frame has no
  hash: `docs/assets/javascripts/embed-theme.js` points the title links at the site page
  (`atlas-germany/#quality`, `target=_top`), puts a clicked title's anchor in the site's
  address bar (replaceState, so Back still leaves the page) and scrolls a site page opened at
  one. The markup, CSS and script are written by `scripts/patch_atlas_anchors.py`, which made
  the template's copy too; `check_atlas_templates.py` fails a published atlas without them.
- **One Data section, no "Read more" line (owner, 2026-12-17)**: everything a reader can
  download sits in `#downloads`: the capacity per cell first, across its width
  (`atlas.download_section_html(card=True)`: the CSV built in the browser and the GeoParquet,
  inside the `earthpv:cellcsv` markers), then the lead, outline and ground cards with their
  notes and links visible. A page's release files (`T.downloads`) and the Overpass query sit
  under the closed **Download the underlying data** disclosure (owner, 2026-12-20); the
  mapping-lead details are not collapsed. There is no separate "Capacity data" section. The
  line linking the methods pages under Background is gone and its space left empty.
  `scripts/patch_atlas_data_section.py` made the one-section change on the template and the
  pages; `patch_atlas_hunks.py --context 1` carried the 2026-12-20 disclosure change to all
  60 published pages. The older templates (pv_atlas, the growth atlas) keep the section form.
- **Quality checklist** (`earthpv.quality`, `__QUALITY_HTML__`, section `#quality` below the
  panel orientation, above the background notes; owner, 2026-11-19): 16 checks in five stages (detection, map ground truth, checked by
  people, below 400 m², independent), each done / with flags / under way / not yet / n/a and
  tagged with the level that needs it. Every status is read from a record (page totals,
  `validation` declarations, calibration table, review CSVs, `results/<aoi>_checkpoint_decision.json`,
  `<density>/plausibility.csv`, the roofclf random-cell log, `results/glint_coverage/`); what
  no file holds goes in the config's `quality: {<check>: {status, note}}` (model choice of
  Pakistan, Germany, France, Zambia). `patch_atlas_leads.py` and `retemplate_atlas.py`
  recompute it on every pass, so re-run `patch_atlas_leads.py` on the pages after a review
  sitting or a declaration.
- **Tiles and sections**: the generation tile (`totals.generation`, `atlas.generation_totals`:
  Best times PVGIS yield from a cached probe grid `data/irradiance_probes/<aoi>.csv`, fetched by
  `earthpv atlas` unless `--no-fetch-irradiance`; leans high, carries no yield uncertainty;
  **south of the equator the panel azimuth is 0**); the province chart (top 7, `PROV_TOP`); the
  Capacity and Uncertainty pair (owner, 2026-11-22: every part of Best as its own bar on one
  MWp scale under method headings, and each part's 90% range as % below and above its own
  figure, both in the references chart's idiom: name above the bar, value at its end, no text
  inside a coloured bar, no log axis). **The pair is off every page** (owner, 2026-11-25: "we
  have to work on this further before publishing"): `#capUnc` starts `hidden` and is drawn only
  when `SHOW_CAP_UNC` is true in the template, and `check_atlas_templates.py` fails any published
  atlas whose switch differs from the template's or that predates it (re-template it). Turn it on
  only on the owner's word. "How the estimate is built" (`renderMethod()`
  from the page's own components); "Against official and published figures" (national and
  per-province bars against `configs/external/official_capacity.yaml`, written by
  `scripts/official_capacity.py`, and the Ember import ceiling; drawn side by side, never
  scored). The hero dates the atlas by the scenes' median acquisition date (`totals.imagery_dates`,
  `configs/atlas_imagery_dates.yaml`; `earthpv atlas` reconstructs a missing entry by re-running
  compose's STAC search, `--no-fetch-imagery-dates` skips it).
- **Rooftop potential layer** (`potential.py`, `earthpv roof-potential`): free roof area x roof
  share x 0.18 kWp/m² x PVGIS yield, in GWh/yr, off when the page opens and in no total. `earthpv
  atlas` picks up `<pred_dir>/<aoi>/potential/roof_potential_cells.parquet` by itself, so run
  `roof-potential` wherever a national roofclf scoring exists (only Pakistan has one).
- **Solar thermal power plants (CSP) count in Best and Verified at their electric rating, never
  as PV** (`solar_thermal.py`, `atlas._append_csp`, `docs/methods/solar-thermal.md`): added from
  `data/labels/<aoi>_csp_plants.parquet` as ground rows priced at `csp_mw`, always counted from
  the map, carried as `csp_mwp` and `totals.csp_*`. Capacity is `plant:output:electricity`, else
  site x `CSP_MW_PER_KM2` 27.2 (also for a tag > 3x that density on >= 0.5 km², e.g. a whole
  complex's rating on one plant). A PV outline at least half inside a plant is dropped as mirror
  field. A country without a table reads `csp_status.checked: false`, which no page reports
  (owner, 2026-12-17: a solar thermal check status is not relevant anywhere).
- **Downloads**: every figure as PNG/SVG/CSV, re-rendered at 960 px, never serialised from
  screen; plus the release files below. **Every export carries the page's quality level
  (owner, 2026-11-19)**: `<country>_pv_atlas_<level>_<what>.<ext>` (`exportName`), the
  badge's medallion in a PNG/SVG header plus a level line under the figure, a leading
  `earthpv_quality_level` CSV column and GeoJSON property. `qualityLevel()` reads the badge
  the page shows (`.vscore--<tier>`), so a re-badged page exports its new level unrebuilt.
- **Plot gotchas**: on a log scale Plot routes any `tickFormat` through d3's log formatter, which
  blanks every tick with mantissa > 2 (draw labels with a text mark); a `{value, label}` channel
  object as `barX`'s `y` breaks the implicit stack (rename the field instead); `grid: true` on a
  scale plus a `gridX` mark draws two grids.
**`scripts/retemplate_atlas.py` moves published pages onto a new template without rebuilding
them**: it recovers each placeholder's value by aligning the page with the template it was built
from (`--old-template <git rev>`, default HEAD), proves the split by substituting back, then
fills the current template (only `__LAYERS_JSON__`, `__SMALL_ROOF_JSON__` and `__AOI_KEY__` are
computed fresh). **After
a template commit, pass the revision the pages were last built from**, not HEAD (a page
restored from before 2026-11-13 was built on b1d03e0 plus ad064f7's template diff). `--new-template`
fills a template other than the working tree's; `--refresh-prose REV` rewrites the confidence and
composition prose from each page's data block where `atlas.py` at REV reproduces the existing
prose; `--old-config DIR` checks a page against the country config it was built from when that
config has changed since. **It recomputes the quality checklist from the tree it runs in**: in a
clean worktree the records under `data/` and untracked `results/` are missing and checks fall
to "Not yet", so link `data`, copy the records, or put each page's published `#quality` section
back for a template-only change. Single-purpose patchers (`scripts/patch_atlas_*.py`: leads, polygons, sizes, references,
generation, coverage, view, pose, potential, drop_sppi, ground_pv, unchecked_leads, anchors,
all_leads, data_section) change one section of a published page
without a rebuild. **Re-templating a page that predates the title links** (built before
2026-12-11, patched since): its old template is that revision plus the anchors, so write the
revision's template to a file, run `patch_atlas_anchors.py` on it and pass the file as
`--old-template`. **A pricing change (a verdict, a measured ratio) reaches a published page
through `scripts/patch_atlas_figures.py`**: build the country twice from one tree, a control as
published and the new pricing; it requires the published `pv` block to equal the control's,
swaps in the new block and the builder prose that differs, and replaces the per-cell parquet,
so the page keeps its later template work.

**Re-template the SYNC SOURCES too, not only `docs/assets/interactive/`.** Most published
atlases are copies `build_docs_figures.sync_interactive` makes from
`results/<aoi>_pv_evidence_atlas.html` (Germany from `data/predictions/germany/density/`); a
local `pixi run docs-figures` copies those over the committed pages and would revert them.
Expect `docs-figures` to rewrite ~50 SVGs whose only change is matplotlib's timestamp and random
ids: revert those, keep only real content changes.
**Every evidence atlas shows an import ceiling** (Chinese panel exports to the country from Jan
2017 to the end of the imagery window, Ember customs data, CC-BY-4.0):
`scripts/ember_import_ceiling.py --csv <Ember monthly CSV>` writes
`configs/external/ember_china_panel_imports.yaml`; `atlas.import_ceiling(aoi)` puts it in
`totals.import_ceiling`. Countries with domestic manufacturing or other routes are flagged
`ceiling: false` and the page says why. It is context, never a judge of an estimate.

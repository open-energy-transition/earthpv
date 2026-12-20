---
paths:
  - "src/earthpv/combine.py"
  - "src/earthpv/combine_page.py"
  - "src/earthpv/global_grid.py"
  - "configs/combined/**"
---

# Combined atlases

Detail on `earthpv combine-atlas`, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Combined atlases (`earthpv combine-atlas`)

`earthpv combine-atlas --config configs/combined/<name>.yaml` (`combine.py`, page
`combine_page.py`) sums several countries' evidence atlases on the global grid into
`data/combined/<name>/`. Per member: (1) **control**: `build_evidence_atlas(cells_only=True)` on
its own density run must reproduce its published Verified/Best (`CONTROL_TOL_MWP`) or the member
is refused; (2) **global grid**: `density`'s candidate figure is recomputed on the lattice from
`density.priced_candidates`, OSM and roofclf rows join by position; an off-lattice member's
roofclf half must be split per global cell (Germany: `.../germany/density_gcell/`); (3)
**partition**: detections and OSM count only inside the member's border
(`build_evidence_atlas(partition=...)`), whereas a country's own page keeps border cells whole;
(4) **joint interval**: kWp draws share one seed across members, each member's own terms get a
member seed or permutation (`_evidence_uncertainty(perm_seed=)`); the country pages draw
segmentation's kWp independently of OSM's and so understate that correlation (not changed). The
per-cell floor is
grid-dependent, so a member's combined Best differs slightly from its page's. A Europe preview
(Germany, France, Poland, Turkey) exists, unpublished and uncommitted.

**The published Europe atlas is EuropePV, not `combine-atlas`** (2026-12-17,
`docs/atlas-europe.md`): `scripts/europepv_layout.py` (control, then each member's atlas
re-run with EuropePV's register-priced half below 400 m2 from
`scripts/europepv_below400.py`), `scripts/europepv_atlite.py`, `scripts/europepv_page.py
--data-release-url` (data files on a `europe-atlas-data-<date>` release, the page alone in
`docs/assets/interactive/`). A `page_only` member (Sweden) takes its half on its page's
own cells (`cutout_layout.add_page_half`, floor first); an every-size register's level is cut
by what the member already credits (`level_overlap`, read from the member cache, so build the
member once without its half first); `partly_imaged: register` prices units under 95% imaged
at their own register figure (2026-12-17, Romania, Sweden, Lithuania, Lower Austria). Its
member cache is invalidated only by a changed half: after a member's page is republished,
rerun the layout with `--rebuild --only <aoi>`, or its control is never re-checked. It is listed in `build_atlas_pages.REGIONS`, never `ATLASES` (the
globe would count its Best twice), and not in `check_atlas_templates.PUBLISHED` (it names
every member by design).
- **State-3 level-only register totals are gross and non-spatial** (`level_only: true` in
  `configs/europepv.yaml`, built by `scripts/europepv_below400.py` into
  `data/europepv/level_only/<aoi>/level_only.json`). They need no roofband fit or national
  classifier scoring and are shown **beside Best, never added to it**: no cells, size bars,
  placement totals, intervals or atlite change, and no overlap or AC/DC conversion is invented.
  `level_mw` keeps the source unit; `capacity_basis` is DC, AC or explicitly unstated.
  `size_scope: register_class` is the default. Only `below400_scope: true` with `placement: roof`,
  `capacity_basis: DC` and a class edge at or below 72 kWp marks a separate below-400 total.
  If a later unpublished atlas run left cell-priced halves in `evidence_atlas_inputs.json`, a
  level-only member whose published page lacks them ignores those stale fields; sub-400 and
  >=400 replacement are detected independently, and explicit config always wins. The cache
  compares the whole half record, cell-file content hash, member input signature and logic
  version. A page-only half's floor absorption is a separate negative adjustment; if the
  published page lacks the installation sizes needed to rebin it, the component split is marked
  unreconciled rather than guessed. Every-size register classes are also marked unreconciled,
  never certified as below-400 by the reconciliation check. Implemented 2026-12-20.
  Owner, 2026-12-17:
- **No OSM lifecycle layer on its map**, neither planned parks nor parks under construction
  (`LIFECYCLE_PATCHES` drop the page's `loadLifecycle()`; no `osm_lifecycle/europe.geojson`).
  The members' own pages still draw both, and the totals still count construction at
  `det_frac`.
- **The map opens on mainland Europe up to the south of Scandinavia** (`MAP_VIEW`, north
  edge 61 deg), so the continent fills the panel.
- **One European lead file**, `europe_pv_leads.geojson` on the page's data release:
  `europepv_page.europe_leads` joins every member's files as its atlas links them
  (`configs/atlas_leads.json`, from `leads_dirs` in `configs/europepv.yaml`; a size
  mismatch with the manifest fails), tagged `lead_kind`/`country`/`country_rank`/`osm_as_of`,
  confirmed first. A full build makes it when the config names `leads_dirs`;
  `scripts/europepv_leads.py --patch-page` links it on the published page without a rebuild.
  Rebuild and re-upload it whenever a member's lead files change.
- **Its banner is the #tracethesun campaign meter** (`build_atlas_pages.region_campaign`;
  three stages since 2026-12-20, owner): OpenStreetMap (the page's Verified, from
  `provinces`), EarthPV (the current Best), and an illustrative future scenario at 100%.
  The scenario is **not a forecast or a new Best**. `scripts/europepv_campaign_scenario.py`
  aggregates the released lead outlines and the **full priced Best-candidate population**
  (including OSM-matched detections omitted from located rows) into tracked
  `configs/europepv_campaign.json`: current Best + only previously unmatched, unconfirmed lead
  outlines absent from that population + that same increment times the relative recall gain
  measured in Yemen's mapped-leads retrain (0.128 to 0.152 at matched precision). Matched
  or person-confirmed leads add zero; countries without a priced candidate population are held
  fixed and named (currently Sweden). Small per-country point caches under
  `data/europepv/campaign/` make the membership auditable. The uplift never touches existing
  recall-corrected or register-priced components, and gross level-only register totals stay
  separate. The installation-count-to-capacity assumption and all other caveats are visible in
  an accessible disclosure. The generator checks the embedded page fingerprint and release
  metadata, plus local lead, installation and candidate-cache content hashes when present;
  rerun the scenario script after any change.
  Ember is not the bar's scale and appears nowhere in this banner. Every member with
  unchecked leads follows, most first, each linked to its atlas's lead files
  (`../atlas-<x>/#downloads`), from `totals.leads.by_country`. The call to action is checking
  leads in OpenStreetMap (`contribute/leads`). `by_country` is written by `europe_leads`; on
  a published page without a rebuild, `scripts/europepv_leads.py --from-file <the released
  lead file> --relink-page <page>` reads it from the file's header and replaces only
  `totals.leads`.

`density` writes `gcell` on an on-lattice grid, `candidate_estimates.parquet` (every priced
detection; `candidate_row` counts density's cap-filtered frame, not candidates.parquet, so join
on the point) and `grid_origin`/`grid_on_global_lattice`/`n_candidates_outside_border`/
`est_mwp_rc_outside_border` in `meta.json`; `earthpv atlas` writes
`<density_dir>/evidence_atlas_inputs.json`, which `combine.member_inputs` reads. A test build with
`--out` elsewhere overwrites that record too.

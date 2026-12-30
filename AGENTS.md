# CLAUDE.md

This file guides coding agents, including OpenCode, in this repository. The recommended
agentic setup is OpenCode with Mistral 5 Nano (`mistral/mistral-5-nano`); see
`docs/development-environment.md` for the SSH, tmux, monitoring and sshfs environment. It
records the **current** pipeline: its rules, its gotchas and its published results. What was
tried, rejected or superseded lives in `docs/experiments.md` (the dated experiment register); open items in
`docs/open-questions.md`; method write-ups in `docs/methods/` and `docs/issues/`; per-country
write-ups in `docs/results/<country>.md`. Check those before re-deriving something. Pre-change
outputs are kept beside the canonical paths with `_PRE_<change>_<date>` suffixes or under
`/home/tobi/earthpv_data/*PRE*`.

**This file holds what applies to every task. Topic detail lives in `.claude/rules/*.md`, each
loaded automatically when Claude reads or edits a file its `paths:` names, and in the
`country-run` skill.** The index is under "Where the rest lives" at the end. A rule loads only on
a matching file, so when a task reaches a topic without opening its files, read the rule file
directly.

## What this is

`earthpv` detects solar PV in Sentinel-2 L2A imagery and turns it into a per-country **evidence
atlas** of installed capacity. Labels come from OpenStreetMap solar mapping; building footprints
(VIDA) classify detections as rooftop or ground. It is **recall-first**: candidates are meant to
be validated by people against high-res imagery in OSM workflows, so false positives are
tolerated. Two detectors:

- **Segmentation** outlines arrays **> 400 m²** (the practical floor for per-pixel supervision
  at 10 m GSD), localized per country on that country's own OSM labels (fine-tunes via
  TerraTorch; the released baseline v28 is a ResNet-50). **Every new atlas trains a ResNet-50,
  no more TerraMind (owner, 2026-11-19)**; published atlases keep the checkpoints they shipped.
- **`roofclf`**, a per-building "does this roof carry PV?" classifier, covers roofs below the
  floor. It is not optional: Germany's legally complete register (MaStR) puts **65.5% of rooftop
  capacity in installations below 400 m²** (97.2% by count; quote the capacity share).

`README.md` has the narrative and headline numbers.

## Main workflow (default pipeline)

The evidence atlas (`atlas.build_evidence_atlas`) combines:

- **Segmentation** (`infer` → `postprocess` → `density`): every mapping lead regardless of size,
  the only instrument for ground-mount at any size, and the rooftop instrument for arrays
  **≥ 400 m²** wherever roofclf is not calibrated to replace it. Each country runs its own
  checkpoint (see "Country runs").
- **roofclf** (`roof-classifier` → `roofclf-score-national` → `ge400-roof-capacity` →
  `sub400-capacity`): every building **< 400 m²**, and it **replaces** segmentation's rooftop
  estimate for buildings **≥ 400 m²** inside the density-calibrated domain, where it measures
  better (AUC ~0.76-0.78 against segmentation's ~0.50-0.78, quadrat-dependent). Both capacity
  functions are domain-restricted and refuse to rescale to a national total on their own.
- **Best** = hand-mapped OSM + segmentation's ground-mount + roofclf's rooftop replacement
  in-domain + segmentation's recall-corrected rooftop out-of-domain + roofclf density below
  400 m², de-duplicated against each other and against OSM, floored per cell at Verified plus
  whatever a person judged solar there. **Verified = the hand-mapped OSM capacity alone** (plus
  CSP at its rating). Best carries a 90% credible interval.
- **SPPI is in no atlas (owner, 2026-11-13)**; its outputs are research files nothing reads.

Full sequence: `docs/reproduce.md`, "The full pipeline". Short version:

```bash
earthpv labels --aoi <aoi>       && earthpv chips --aoi <aoi>
earthpv train  --config configs/terramind_pv.yaml
earthpv infer  --aoi <aoi> --checkpoint <ckpt>
earthpv postprocess --aoi <aoi> --threshold 0.3
earthpv export --aoi <aoi>
pixi run blob-review draw --aoi <aoi>   # solar farm review: every outline above the merge cap.
#   Judge on Sentinel-2 in data/oversize_review/index.html, then `blob-review apply --verdicts ...`
pixi run large-review draw --aoi <aoi>  # large installation review: leads 10,000 m2 up to the
#   cap, reviewed in JOSM while mapping (data/large_review/<aoi>/<aoi>_large_review.osm), then
#   `large-review apply --josm <saved layer>`; after a new OSM pull, `apply --labels <pull>`
earthpv density --aoi <aoi> --districts && earthpv check-density --aoi <aoi>

earthpv roof-classifier --aoi <aoi>                 # needs mapped calibration quadrats
earthpv roofclf-score-national --aoi <aoi>          # long: hours at country scale

# ESSENTIAL, not optional -- run after every national scoring pass. See
# docs/methods/roofclf-national-validation.md. Draws 20 random in-domain cells and their page;
#   judge in data/roofclf_review/index.html, then `pixi run roofclf-review apply ...`
pixi run roofclf-review draw --aoi <aoi> --seed <fresh int> [--calib-dir <its fit>]

earthpv ge400-roof-capacity --aoi <aoi> --osm-solar <national OSM solar pull>   # before sub400
pixi run python scripts/roofclf_size_floor_test.py --aoi <aoi>   # the roof size floor sub400 applies
earthpv sub400-capacity     --aoi <aoi> --osm-solar <national OSM solar pull>
earthpv roof-potential --aoi <aoi> --roofclf-dir data/roofclf_national_with_sppi/<aoi>/prob \
  --roof-table <calibration buildings.geoparquet> --osm-solar <national OSM solar pull>
earthpv atlas --aoi <aoi> \
  --sub400-central-cells data/roofclf_national_with_sppi/<aoi>/density/sub400_central_incremental_buildings.parquet \
  --ge400-roof-cells     data/roofclf_national_with_sppi/<aoi>/density/ge400_roof_incremental_buildings.parquet \
  --osm-solar <national OSM solar pull>
```

`--osm-solar` is required, and `density` no longer writes an atlas (`build_combined_atlas`
remains on `templates/pv_atlas.html`).

**Countries without quadrats.** With a complete register (Germany) the capacity half needs no
mapped quadrats: it is fitted against the register (`.claude/rules/germany-mastr.md`). With a
register by municipality (the UK, Switzerland) the half below 400 m² is **roof area priced
against it, never roofclf** (`scripts/sub400_band.py`, `.claude/rules/roofclf.md`). With
neither, build the **segmentation-only atlas** (`earthpv atlas --aoi <aoi> --osm-solar <pull>`,
no `--sub400-central-cells`): Best does not reach below the floor and the page says "not
measured" there. France is in this state because roofclf does not transfer to French
residential PV. No level without quadrats or a register has held (open question 27); the
candidate, "roofrank", is built for Germany and not yet mapped (`.claude/rules/roofclf.md`).

### Human review steps (part of the workflow, not extras)

An agent prepares each of these and **never judges them**; verdicts come from named people.
Page mechanics: `.claude/rules/review-pages.md` and `docs/contribute/review.md`.

- **No verdict from imagery the project may not use (owner, 2026-11-20).** A verdict that
  feeds capacity, lead files, the quality checklist, a study or a training set rests on
  Sentinel-2 (free Copernicus data) or is an installation mapped in OpenStreetMap. Google,
  Bing, Esri and Mapbox imagery may be used only inside an OSM editor, for tracing into OSM.
  **Never build a new review whose verdicts rest on commercial imagery, and never save Esri or
  Mapbox imagery to disk** (their terms forbid storing it). What still conflicts with the rule
  is listed in the review rules and docs/open-questions.md 26.
- **roofclf random-cell review after every national scoring pass** (`pixi run roofclf-review
  draw`, above): the calibration quadrats are curated and industrial-leaning, so scoring well
  there is not evidence roofclf works on the rest of the country.
- **Solar farm (blob) review (owner, 2026-11-02)**: a model outline above the merge cap stays
  out of capacity until it is mapped or a person judges it solar on the Sentinel-2 page.
  **Large installation review (owner, 2026-11-10)**: leads from 10,000 m² up to the cap,
  reviewed in JOSM, where the map is the verdict. Verdicts of both pages become mapping leads
  through the `leads` release. **Every atlas ends with its lead files (owner, 2026-12-11)**:
  the confirmed file first, then the model's unchecked lead and blob files, all on the release
  and linked (this reverses 2026-11-19, when only the confirmed file reached mappers).
  **Mappers get two files (owner, 2026-12-30)**: `<aoi>_pv_since_last_leads.geojson`, only the
  leads no earlier model run published, so nobody checks an outline twice, and
  `<aoi>_pv_all_leads.geojson`, every current lead, for another look where imagery was too
  old. The atlas card links these two; the split files stay on the release.
  `pixi run flywheel-status` reads the verdicts into a call per country.
- **Mapped PV outside the calibration areas validates sensitivity only**: it is positive-only
  and selected, so never read fill per PV roof, the coverage ratio or the level from it.
- **Imagery date is the gate on sparse areas, not mapping effort.** Out-of-domain random cells
  and low-density quadrats often sit under reference imagery too old to confirm or refute recent
  small PV, so a zero there is uninterpretable. Do not register such a quadrat (it pulls the
  sparse band's coverage ratio toward zero). Check `imagery_layer`/`imagery_date` before
  drawing, not after mapping.

## Environments & commands

Managed with **pixi**: `default` (the data pipeline, no PyTorch), `ml` (adds torch on **cu126
wheels** and terratorch; shares `default`'s solve-group), `docs` (mkdocs-material only), and
`ml-cpu` / `ml-rocm` for people without an NVIDIA card, whose model-stack pins must **move
whenever `ml` re-locks** (`.claude/rules/environments.md`).

```bash
pixi install            # default env
pixi install -e ml      # + torch cu126 + terratorch (multi-GB solve)
pixi install -e docs    # mkdocs-material
pixi run -e ml gpu-check # names the device infer/train will use (scripts/gpu_check.py; exit 0 on CPU)
```

Run stages via the CLI (Typer); long GPU stages in the `ml` env, or call the interpreter directly
to avoid pixi's per-invocation overhead:

```bash
pixi run earthpv labels --aoi germany            # default env is fine for data stages
.pixi/envs/ml/bin/python -m earthpv.cli train --config configs/terramind_pv.yaml
.pixi/envs/ml/bin/python -m earthpv.cli infer  --aoi punjab --checkpoint data/models/<best>.ckpt
```

CLI stages (`src/earthpv/cli.py`): `labels → chips → train → evaluate → infer → postprocess →
export`, plus `compose` (imagery for AOIs with no local composites), the capacity stages listed
under "Main workflow", `combine-atlas`, `osm-hard-negatives`, `groundclf*`, `validate-mastr` and
`validate-france`. `train --smoke` runs 50 steps; `chips --limit N` caps the chip count.
`roofclf-score-national` is the long pole (hours) and is resumable per cell like `density`.

**There is no test suite and no lint task wired** (`tests/test_mastr_validation.py` runs as a
plain script; pytest is not a dependency). Ruff is configured (line-length 100) but run
manually. The practical check is a small end-to-end run: `chips --aoi germany --limit 500` →
`train --smoke` → `evaluate`.

**The released segmentation model is v28 (owner, 2026-11-12)**, fetched with `pixi run
fetch-model`; v14, a TerraMind, stays released as the alternative. **Every published atlas runs
on its own country's checkpoint; the release changes no published number.** Release procedure
and licences: `.claude/rules/segmentation.md`.

## Architecture

### Data reuse -- the load-bearing design decision

To avoid re-downloading terabytes, imagery and labels are **reused from a sibling
`rooftopsenti` project** on the same drive, pointed at by `local_root` in `configs/aoi.yaml` and
each AOI's `source_region`. `src/earthpv/local_source.py` reads that project's per-MGRS-tile
Sentinel-2 composite COGs (`CompositeIndex`) and its OSM/Overture label + building parquets
(`load_solar_labels`, `load_buildings`). The Overture (`overture.py`) and Planetary-Computer
(`imagery.py`) fetchers are **fallbacks** for AOIs with no local artifacts. **Direct Overture S3
queries time out from this machine -- prefer the local/VIDA paths.**

An AOI is only fully usable where its `source_region` has composites. `germany` uses
`germany_500`; `punjab` uses `pakistan_500` for *buildings*, but that region's composites cover
**Balochistan, not Punjab**, so Punjab imagery is built by `compose` into
`data/composites/punjab/`, which `infer` prefers over the `source_region`.

### Segmentation models

- **Compare checkpoints on installation recall at matched pixel precision, never on one
  val/mIoU or one fixed threshold** (`scripts/compare_backbones.py`,
  `evaluate(extra_thresholds=...)`). **Chip-level holdouts cannot measure large false sheets**;
  `scripts/sheet_scan.py` compares whole cells, and `scripts/wholecell_guard.py` puts that in
  every country run after the ship rule (2026-12-10): over 150 random cells holding no training
  chip, the shipped model may draw at most 1.5x the other's unmapped objects + 1 per 1,000 km²,
  or the other ships.
- **Inference deliberately keeps PyTorch's default SDPA kernel** (training on the 1060 uses the
  math kernel): the kernels agree only to rounding, so switching would break byte-for-byte
  reproduction of published rasters.

### Invariants that prevent tiling artifacts (do not regress)

Naive sliding-window inference produced a regular grid of false positives. Two fixes must stay:
- **Positive chips are jittered** (`chips.py::sample_chip_centers`, ±900 m) so the array is
  *not* centered in the frame. Without jitter the model learns a center bias and fires once per
  window at inference → a grid at the stride spacing. Diagnostic: nearest-neighbor distance
  between detections spikes at the window stride.
- **`infer.py` overlap-adds windows with a 2D Hann taper** into one seamless raster per cell,
  with a **stride that is not a multiple of the 16 px ViT patch size** (currently 104) so
  patch-edge effects decorrelate between neighbors.

### AOIs and the grid

- **New AOIs carry `division.iso3`** (the ISO2 fallback covers only PK/DE/IN, so an AOI without
  it fails at `density`) and sit on the global 0.1° lattice. **Never change a `grid_origin`
  after the first compose**: it renames every cell. `scripts/new_region.py` is the front door.
- **`data/vida/USA.parquet` holds California's and Texas's footprints only**: another US state
  needs it redone with its box added (`scripts/vida_subset.py`).
- **`data/vida/CHN.parquet` is CMAB, not VIDA (owner, 2026-12-04)**: VIDA has no footprints in
  Jiangsu, Shandong, Xinjiang or Inner Mongolia. `scripts/footprints_cmab.py` converts the whole
  CC BY 4.0 archive (29.5M roofs, natural cities only), filled from OSM where it has none. A
  VIDA subset linked over it selects no Chinese cells.

### Capacity rules that hold everywhere

- **Area → capacity uses two calibrated constants, never one**: rooftop at
  `DEFAULT_KWP_PER_M2_MODULE = 0.18` kWp/m² (module area), ground at
  `DEFAULT_KWP_PER_M2_LAND = 0.05` (site area: OSM `power=plant` perimeters). Every estimator is
  split by `placement` before conversion.
- **The checked-in calibration YAML is load-bearing**
  (`configs/calibration/<aoi>_candidate_precision.yaml`) and was silently regressed once by a
  bare re-run. `capacity_calibration.write_table` refuses a downgrade unless
  `--allow-downgrade`; Pakistan's table needs its calibration boxes and `--glint-sample` to
  reproduce.
- **OSM reference polygons are dissolved before use** (`labels.dissolve_overlapping`), or a
  plant with a nested generator, or a duplicate mapping pass, double-counts.
- **OSM solar parks tagged planned or disused are not counted; one under construction counts
  at the share of its outline the model lights up (owner, 2026-12-17).** The label pull reads no
  lifecycle tag, so `earthpv.osm_lifecycle` does: `scripts/osm_lifecycle.py all` before
  `export`, applied by `prepare_national_osm_solar.py`, `export` and `chips`. Every atlas map
  draws both kinds (`docs/assets/labels/osm_lifecycle/<aoi>.geojson`, fetched at run time),
  except the Europe atlas, which draws neither (owner, 2026-12-17). A
  park only NAMED or dated as not built is listed for a person, never dropped on its name;
  decisions go into `configs/osm_lifecycle_overrides.yaml` (`docs/methods/osm-lifecycle.md`).
- **The merge cap**: candidates over `postprocess.MAX_CANDIDATE_M2` (100k m²) are out of
  capacity; a model outline above it (a blob) counts only once a person has judged it or it is
  mapped (owner, 2026-11-01).
- **OSM and a recall-corrected total: combine, don't add**: `est_mwp_rc` already stands in for
  the mapped installations the model missed.
- **The 90% credible interval asserts that its components sum to the published total**: add a
  new component to the uncertainty as well as to Best.
- **Overture publishes a coastal admin division twice: keep the LAND polygon, the SMALLER of a
  nested pair** (`density.drop_nested_duplicates` tests nesting, not name equality).
- **roofclf**: run `ge400-roof-capacity` before `sub400-capacity`, with the same
  `--weighting`. There is no global roofclf. **Ranking is not a level**: check a new country's
  pricing leave-one-box-out against a roof-area-only null, not only its AUC, and **by roof
  size**: `scripts/roofclf_size_floor_test.py --aoi <aoi>` decides the roof size below which
  roofclf prices no better than roof area, and `sub400-capacity` refuses to run without that
  decision on the same fit (roofs under the floor are "not measured"). The
  density-calibration domain is a per-AOI building-density band
  (`density.calibrated_density_range`); `--ratio-lo`/`--ratio-hi` do **not** affect it.
- **Run `earthpv check-density` between `density` and publishing**: docs CI cannot, since
  `data/` is gitignored.

### Atlas pages and the docs site

- **One template, one config per country**: `templates/pv_evidence_atlas.html` is shared by
  every country; everything country-specific lives in `configs/atlas/<aoi>.yaml`, never in the
  builder. `scripts/check_atlas_templates.py` fails CI if a published atlas names another
  country in its visible text or links another country's page.
- **Every atlas counts its mapping-wheel turns (owner, 2026-12-30)**: every retrain or refit on
  improved underlying data, used or not, adds an entry to `configs/flywheel_turns.yaml` when published
  (`earthpv.turns`; rules in `.claude/rules/quality-tiers.md`). A new atlas needs none.
- **Unmeasured is "not measured", never 0 (owner)**, on every surface of every page. **Only
  what is relevant is named (owner, 2026-12-17)**: farm ground PV below 400 m² only where its
  detector ran, farm calibration areas are mapped (Pakistan, Egypt, India) or the config sets
  `farm_ground_relevant`; whether a country was checked for solar thermal plants, nowhere.
- **The import ceiling (Ember) is context, never a judge of an estimate.**
- **Published pages are changed, not rebuilt**: `scripts/retemplate_atlas.py` moves them onto
  a new template (after a template commit pass the revision the pages were last built from, not
  HEAD) and `scripts/patch_atlas_*.py` change one section. **Re-template the sync sources too**
  (`results/<aoi>_pv_evidence_atlas.html`), or `pixi run docs-figures` copies the old pages back.
- **Generated, never edited by hand**: every figure and embedded page under `docs/assets/`
  (`pixi run docs-figures`, from tracked sources), `docs/index.md` (the globe) and
  `docs/atlas*.md` (`scripts/build_atlas_pages.py`). The build runs `--strict` but does not
  check URLs inside raw HTML (`scripts/check_docs_links.py` does). Docs prose avoids em dashes
  and emoji.
- **`docs/open-questions.md` is published (in no nav)**: link from it only to published pages; a closed
  item is removed and moves to the register (`docs/experiments.md`) with a verdict.

**The "night lights" HTML style (dark glowing choropleth, KPI strip, tab switcher, `<details
class="xdetails">` methodology sections) is the default for any new results page.** Reference:
`src/earthpv/templates/pv_evidence_atlas.html`; a standalone script slices the shared CSS via
matched string markers (`build_pakistan_pv_evidence_overview.py`'s `_slice`/`_shared_fragments`)
rather than forking it. Static figures are only for the docs site's `<img>`s and print.

### Country runs

**Owner rules for every new country**: **localize** segmentation on the country's own OSM
labels, ship whichever checkpoint scores better on a held-out region picked before training
(tie goes to local), end in an evidence atlas, publish by push to main. **Every new atlas trains
a ResNet-50, no more TerraMind (owner, 2026-11-19)**; published atlases keep the checkpoints
they shipped. "terramind" in a ResNet's file names is historical: the architecture is the
config's `backbone:` and the `_resnet50_` in the run name, never the file prefix; match
checkpoints with `*-epoch=*.ckpt`.

The queue, `scripts/run_country_compute.sh` and per-country rerun notes are in the
`country-run` skill (`.claude/skills/country-run/`). What bites without warning:

- **The queue decides an atlas is finished by grepping `data/<aoi>_pipeline.log` for "ATLAS
  DONE"**, so removing `<aoi>_atlas_done` does not relaunch a finished country.
- **Editing a script a unit is running is unsafe** (bash reads incrementally): restart the unit.
- **`scripts/gpu_priority.py` killed hard leaves waiters stopped**: `pkill -CONT -x flock`.
- **Run `density` and `atlas` from a tree that has `results/<aoi>_osm_ground_screen/`**: it is
  read by a relative path and untracked, so a clean worktree silently skips it (India +2,845 MWp).
- **A label backup must not match `<aoi>_overpass_solar*.parquet`**: `chips._newest_overpass_path`
  takes the last match in sort order, so such a backup silently undoes the thermal filter.
- **Yemen runs from `data/predictions_v25/yemen`** (`data/predictions/yemen` is v13's).
  **Poland's** ground screen and holdout use `density._grid_origin`, never the raw `grid_origin`.
  **Spain's and the Netherlands'** `data/vida/*.parquet` are VIDA filled with OSM buildings
  (`scripts/fill_vida_from_osm.py`); other countries are unchecked for VIDA holes.
- **Published numbers are not kept here.** Each page's `totals` holds its figures
  (`docs/assets/landing/earth.json` collects every Best); the shipped checkpoint is in
  `results/<aoi>_checkpoint_decision.json`, and for Pakistan, Germany, France and Zambia in the
  skill's `countries.md`. `scripts/build_atlas_pages.py`'s `ATLASES` lists every published atlas.

## Conventions & gotchas

- **GPU:** the target card is a **GTX 1060 (Pascal, sm_61)** → PyTorch must be **cu126** wheels
  (CUDA 13 dropped Pascal). Pinned in `pixi.toml`.
- **`data/` is gitignored** and lives on the external drive
  (`/run/media/tobi/aidisc/earthpv/data/`): `chips/`, `composites/`, `models/`, `predictions/`.
  Files there are invisible to git/IDE explorers that hide ignored files.
- **`row.mask` / `row.image` on a pandas row:** use bracket access (`row["mask"]`) -- `.mask`
  resolves to the `Series.mask` method. **A column named `cov` is the same trap**
  (`DataFrame.cov`). Name columns something pandas does not already define, and prefer brackets.
- **Selecting "the best checkpoint" by mtime is wrong.** `train.py` sets `save_top_k=2`, so
  `ls -t | head -1` returns the SECOND-best whenever the final improvement is not the argmax. A
  restarted run leaves the dead run's files in the same directory and Lightning writes the live
  run's state to `last-v1.ckpt`. Use `scripts/pick_best_checkpoint.py`, which reads Lightning's
  own `best_model_path` from every `last*.ckpt` and takes the best score. **A run whose config
  sets `snapshots: {keep_last: 12}`** (a slim checkpoint per epoch, EMA weights where the run has
  EMA) is picked by `scripts/pick_checkpoint_by_recall.py`: installation recall at the
  val/mIoU pick's precision, chosen on half the val chips and confirmed on the other, a
  false-alarm guard, and the best+last weight average as a candidate. It ships at 0.3 where
  the chosen candidate's chip false alarms pass the guard there, else at the matched threshold
  (2026-12-10). The `pick`/`decide`/`wholecell` markers then hold the checkpoint AND its
  threshold (line 2; absent means 0.3), which postprocess, the ground screen and density take.
  `PICK_BY_RECALL=0` opts out.
- **`scripts/merge_chip_index.py` writes `data/chips/combined/index.parquet` unless `--out` is
  given**, which is an existing corpus: pass `--out` or back it up first.
- **`roofclf.discover_quadrats` globs `*_calib_*_boundary.geojson`.** A quadrat stem without
  `_calib_` is invisible to `earthpv roof-classifier`, which fails with "No calibration quadrats
  found" seconds after launch -- easy to mistake for a still-running job. Anything in
  `data/labels/` matching the glob joins the next Pakistani refit (keep other countries'
  quadrats in `data/labels/<aoi>/`).
- **`export.load_mapped_reference_attrs` globs `data/labels/*_overpass_solar.parquet`
  AOI-agnostically**, so every country's pull there enters every AOI's mapped reference.
  Matching is spatial, but `recall_reference` provenance counts change: move other countries'
  files aside before re-deriving Pakistan's table.
- **A "national" OSM pull is not national until it is clipped to the border.**
  `prepare_national_osm_solar.py` builds the `--osm-solar` input: it clips on the geoBoundaries
  ADM1 union by default (`--no-clip` opts out), maps `small` -> rooftop, reclassifies rooftop
  features above `MAX_CANDIDATE_M2` as ground, and drops ground features above 5 km² unless
  `--keep-detected-screen`. With the screen, an outline above 5 km² that fails it is credited:
  `area_m2` becomes outline x `det_frac`, floored at the union of the plants mapped inside it
  that are each under the cap, and `screen_credit` records the share, which
  `atlas._apply_screen_credit` reapplies after the atlas's own dissolve. Only an outline earning
  nothing is dropped.
- **Overture prunes its release directory to the last two releases.** A pinned
  `overture_release` eventually 404s as `IO Error: No files found`, which reads like "no data
  for this area". Check
  `https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/`.
  For France the DGFiP cadastre gives the same footprints per INSEE in ~2 s.
- **Anything that loads every scored building at once will OOM** (25M buildings reprojected
  peak at 22.7 GB); stream per cell. Run long jobs with `--property=MemoryMax=` so a regression
  fails fast rather than thrashing swap.
- **A new atlas component must be INCREMENTAL before it goes in.** Best already carries
  segmentation's detections and the hand-mapped OSM population, so a component crediting every
  building double-counts.
- **The native-20 m bands are resampled BILINEAR for fresh AOIs; never mix modes within an
  AOI.** Composites carry an `earthpv_resampling` tag (absent = nearest); Pakistan, Germany,
  France, Zambia and Nigeria are `nearest`. `compose` INHERITS an AOI's existing mode
  (`imagery.BAND_RESAMPLING`, `compose --resampling`). Recompose a country wholesale or leave it
  alone. SCL stays nearest always.
- **A fresh AOI composes a TRIMMED MEAN of up to 36 scenes (owner, 2026-12-04); never mix
  within an AOI.** Composites carry `earthpv_reducer`/`earthpv_max_items` (absent = median of
  at most 12, which every composite before is), `compose` inherits both and warns `MIXING
  SCENE COUNTS` on a mismatch, and an AOI on a `source_region` stays median/12. Every published
  model trained on median/12; on clean reads v28 loses nothing on the new default (Greek
  ground-mount +1.8 points) at 3.1x the compose time (`results/compose_reducer_check/`). A long
  window now admits off-season scenes the 12-scene cut used to leave out.
- **A failed band read used to become 0 and pass the SCL mask** (`odc.stac.load(...,
  fail_on_error=False)`), darkening a band 35-76% without emptying it, so the band-dropout guard
  missed it; 36-scene stacks were hit twice as often as 12-scene ones (8 vs 4 of 47 cells).
  `imagery._mask_valid` masks DN 0 since 2026-12-09 (owner); composites made before keep dark
  bands until recomposed: `scripts/composite_band_audit.py` finds them against their neighbours
  (Greece 28 of 1,394 published cells). Keep `_mask_valid` in any new `odc.stac` loader.
- **roofclf's zonal means are AREA-WEIGHTED, and calibration and national scoring must never
  disagree about that.** `roofclf.area_weighted_zonal_mean` weights each 10 m pixel by the
  fraction of the footprint covering it (`preprocess.coverage_matrix`, subpix 4) instead of
  pixel-centre sampling, where 72.4% of Pakistani VIDA footprints own zero pixels. Applied in
  BOTH `building_table` and `score_buildings_national`, resolved from
  `roofclf.AREA_WEIGHTED_ZONAL`, recorded in `model_full.json` and the scoring's `_model.json`;
  `check_scoring_matches_calibration` refuses a mismatch. `--no-area-weighted` reproduces the
  older figures.
- **`preprocess.trimmed_mean_stack` replaces `np.nanpercentile` in every stack-reading path**
  (`np.nanpercentile` falls back to a per-slice Python loop on any NaN: 24.5 s against 0.08 s);
  bit-identical results.
- **A pre-2022 composite layer is on a different radiometric scale** (no BOA offset before
  baseline 04.00; every model here is fitted on post-2022 composites at +1000 DN). Pakistan's
  composite_1 offset is **per cell, not flat**: 122 cells built 2026-07-05 already match
  composite_0, the rest read ~800 DN darker with a wide spread. Harmonize per cell
  (`scripts/composite1_offset_survey.py`, `roofclf.epoch_feature_frame(..., dn_offset=...)`)
  before scoring one. An old epoch is not a negative set for roofclf.
- **Training positive threshold** is `MIN_PV_AREA` in `chips.py` (arrays below it are burned as
  `ignore = -1`, not negatives). Changing it requires rebuilding chips and retraining.
- **Geographic val split** uses `val_tiles` in `configs/aoi.yaml`; these must be MGRS tiles the
  `source_region` actually downloaded, or the val set ends up empty (datamodule then falls back
  to a random 20% split).
- **Areas are geodesic** (`labels.geodesic_area_m2`), never `.area` on lat/lon geometries.
- Long GPU/network stages are run detached and polled; the rich progress bar does not flush
  cleanly to a redirected log, so watch checkpoint files / cell counts rather than the log.
- **The aidisc drive is the binding constraint; `/home` is where bulk outputs belong.**
  Composites and national scoring passes live under `/home/tobi/earthpv_*` and are symlinked back
  into `data/` (`data/composites/<aoi>` -> `/home/tobi/earthpv_composites/<aoi>`); newer
  countries use `/run/media/tobi/moreaidata`. **A new AOI's composites MUST be symlinked off
  aidisc, never written straight into `data/composites/<aoi>/`** (~10 MB per cell). A full disk
  does not name itself: `compose` dies with Python **exit code 120** (failure to flush stdout)
  and a truncated log. Committed cells survive (atomic `.tif.tmp` rename), so recovery is move,
  symlink, resume. Check `df -h /run/media/tobi/aidisc` BEFORE a national run; moving and
  symlinking preserves data, deleting does not.
- **New datasets go on the SD card (owner, 2026-12-02)**: `/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv`
  (ext4, 234 GB, wiped empty 2026-12-02; USB 3 card reader, ~84 MB/s sequential write). Treat it like
  moreaidata: create `<sd>/earthpv/<kind>/<aoi>` and symlink it back into `data/`. Every
  other drive is 88-100% full. It is removable and mounted by udisks only, not fstab: unplugged or
  unmounted, its symlinks dangle and writes fail (non-root users cannot create the mount
  directory, so nothing spills onto `/`). Remount it with
  `udisksctl mount -b /dev/disk/by-uuid/b20cbdca-5a92-4cc0-a21d-48d30839b238`. Keep hot training
  chips on NVMe; the card is slow at small random reads. `run_country_queue.sh` guards it with
  `DISK_MIN_SD_GB` (5) in an instance whose countries' composites link onto it, reading an
  unmounted card as full (a dangling compose would otherwise end as an accepted shortfall);
  instances started before 2026-12-02 19:34 lack the guard. `configs/combined/europe.yaml`
  routes new members there (`chips_root: local` keeps their chips in `data/chips` on aidisc).
- **A country-scale `compose` leaks file descriptors and degrades before it dies**: run it in a
  restart loop capped by WALL CLOCK, and with `workers` > 1 give `imagery.PC_TIMEOUT_S` and
  `compose_loop.sh`'s `STALL_S` generous patience, or every cell is downloaded twice
  (`.claude/rules/compose-and-candidates.md`).
- **`nohup setsid` alone does not survive a session logout on this machine.** systemd-logind
  kills a whole session's cgroup unless lingering is enabled: check
  `loginctl show-user "$USER" | grep Linger` and `loginctl enable-linger "$USER"` once before
  anything multi-hour. Run each long job as its own `systemd-run --user` unit.

## Where the rest lives

| Topic | File | Loads when Claude touches |
| --- | --- | --- |
| Review pages: blob, large, roofclf random-cell, imagery licences | `.claude/rules/review-pages.md` | review scripts, `data/*_review/`, `quality.py` |
| Density stage, pricing, merge cap, judged leads, plausibility gate | `.claude/rules/density.md` | `density.py`, `capacity_calibration.py`, `atlas.py`, `configs/calibration/` |
| roofclf capacity, SPPI, Pakistan's published figures | `.claude/rules/roofclf.md` | `roofclf*.py`, `sub400_capacity.py`, `scripts/roofclf_*` |
| Calibration quadrats and candidates, JOSM/iD links | `.claude/rules/calibration-quadrats.md` | quadrat scripts, `data/labels/` |
| Atlas template, page rules, retemplate, import ceiling | `.claude/rules/atlas-page.md` | `templates/`, `atlas*.py`, `patch_atlas_*`, `configs/atlas/` |
| Release files: leads, polygons, lead screens | `.claude/rules/release-files.md` | `release_*.py`, `export.py` |
| Quality tiers (Gold/Silver/Bronze) | `.claude/rules/quality-tiers.md` | `build_atlas_pages.py`, `atlas.py`, `configs/atlas/` |
| Docs site, landing globe, screenshots, Contribute | `.claude/rules/docs-site.md` | `docs/`, `mkdocs.yml`, `build_*` scripts |
| Combined atlases | `.claude/rules/combined-atlas.md` | `combine*.py`, `configs/combined/` |
| Bands, backbones, checkpoint selection, model release | `.claude/rules/segmentation.md` | `train.py`, `infer.py`, `chips.py`, `configs/terramind_pv*` |
| New AOI, compose, postprocess and ranking | `.claude/rules/compose-and-candidates.md` | `compose.py`, `imagery.py`, `postprocess.py`, `configs/aoi.yaml` |
| pixi environments (CPU, ROCm) | `.claude/rules/environments.md` | `pixi.toml` |
| Farm ground PV (`groundclf`) | `.claude/rules/groundclf.md` | `groundclf*.py` |
| Glint and panel pose | `.claude/rules/glint.md` | `glint*.py`, `pose*.py` |
| Germany: MaStR register | `.claude/rules/germany-mastr.md` | `mastr_validation.py`, Germany scripts |
| France: ODRE register, OpenPVMapper | `.claude/rules/france.md` | `france_validation.py`, France scripts |
| Country runs: queue, compute script, disk and GPU guards, per-country notes | `country-run` skill | invoked; `.claude/rules/country-run.md` points to it from the run scripts |

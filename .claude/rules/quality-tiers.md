---
paths:
  - "scripts/build_atlas_pages.py"
  - "scripts/apply_validation_badges.py"
  - "scripts/glint_coverage.py"
  - "src/earthpv/atlas.py"
  - "src/earthpv/quality.py"
  - "configs/atlas/**"
  - "docs/atlas-quality-levels.md"
  - "docs/atlas*.md"
---

# Atlas quality tiers (Gold / Silver / Bronze)

Detail on the PV Atlas pages' tiers and the rules each tier needs, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

**The PV Atlas pages are generated** (`scripts/build_atlas_pages.py`, one row per country in
`ATLASES`; **never edit `docs/atlas*.md` by hand**). Each page's tier (Gold/Silver/Bronze) is read
from the calibration badge its own atlas carries (`atlas.VALIDATION_TIERS`); Silver/Bronze pages
open with a closable banner (`WARNING`, `TIER_NOTE` or `LEADS_WARNING`, plus `CTA`;
`docs/assets/javascripts/atlas-banner.js`). Tier rules:
- A judgement tier goes in `configs/atlas/<aoi>.yaml` (`validation: {score, note}`, which beats
  `derive_validation_score` and is read by all three atlas builders and
  `apply_validation_badges.py`), with a country note in `build_atlas_pages.TIER_NOTE`.
- **Wheel turns are a key figure beside the tier (owner, 2026-12-30)**: the badge and the head of
  `#quality` count them, with a table by size class and detector and the models' quality
  (`earthpv.turns`, records in `configs/flywheel_turns.yaml`). **A turn is every retrain or
  refit on improved underlying data** (more or newer mapping, leads, verdicts, hard negatives,
  calibration areas), used on the atlas or not (`used: false`); runs on the same data are one; a
  first training or fit is none (a retrain on a country's map after its atlas ran a general
  model is one), nor is a change of architecture, method or imagery. The badge
  draws them as a wheel with a dot per turn. **Such a retrain or refit adds its
  ledger entry in the same change**, then `python scripts/patch_atlas_turns.py` (also after a
  review sitting). Tier rules are unaffected by the count. No model or architecture names and no
  other country in the ledger's page text.
- **Gold and Silver also need the leads mapped in OSM to localize the model (owner)**: a
  verdict on at least `atlas.LEAD_SHARE_MIN` (a third) of a lead file's leads of 1 ha and up
  (`atlas.LEAD_RULE_MIN_M2`) and of its blobs, i.e. of the two review pages' outlines (owner,
  2026-11-19; smaller leads reach no page and no mapper; earlier declarations counted every
  lead and stand), and the localized model retrained on the OSM pull holding that mapping, declared as
  `validation.retrained_on_leads: {leads, share, blobs_share, model, by, date, note}`
  (`atlas.leads_retrained`). Declared without `model`, the page stays Bronze with "Leads
  checked; the model is not yet retrained on them" (`atlas.LEAD_RULE_SUB`). Without it
  `resolve_validation_badge` shows Bronze whatever the tier earned (keeping it as
  `data-earned`) and the page gets the leads banner; `atlas.lead_rule_gaps` names the gaps.
- **Gold also needs roofclf checked by people (owner)**: random validation and point-data
  inspection (`scripts/export_roofclf_points.py`) on the scoring behind the page.
- **Gold also needs solar glint measured on the large installations (owner, 2026-11-19)**:
  a glint survey read >= `atlas.GLINT_MIN_CLEAR` (10) clear scenes over a census or random
  draw of the installations >= 1 ha mapped in OSM (`atlas.glint_required`: a third, >= 100 or
  all, 1,000 suffice); declared as `validation.glint_survey`, numbers from
  `scripts/glint_coverage.py`. A declared Gold without it shows Silver (`atlas.glint_surveyed`,
  `shown_validation_score`; `build_atlas_pages.GLINT_WARNING`). A fitted pose is not
  required. France, India and Pakistan's surveys meet it; none is declared yet.
  `derive_validation_score` stops at Silver, so Gold is only ever declared. **No atlas is Gold;
  Pakistan is Silver.** `derive_validation_score` gives Silver to any AOI with a registered area
  in `data/labels/<aoi>/`, `used: false` or not (India is pinned Bronze for that reason).
- `docs/atlas-quality-levels.md` is generated (`quality_page`).

---
paths:
  - "src/earthpv/glint*.py"
  - "src/earthpv/pose*.py"
  - "scripts/glint_*.py"
  - "scripts/patch_atlas_pose.py"
  - "docs/methods/glint.md"
  - "docs/results/pv-pose.md"
---

# Glint

Detail on Sentinel-2 glint detection and the panel-pose surveys, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Glint

Sentinel-2's specular glint is a secondary, corroborating signal, not a standalone detector
(`docs/methods/glint.md`):
- **Direct per-target detection boosts (never demotes) `rank_score`**: detection rate rises from
  ~6% to ~73% with installation size; validation plateaus around 26-31% for arrays ≥ 1,000 m².
- **Per-pixel SCL cloud masking** (`glint._read_target_scl`) is gated on the annulus, not the
  target (a real glint is often saturated-bright, which SCL also flags as cloud).
- **Tile copies count once and asset URLs are re-signed per read**: overlapping MGRS tiles
  deliver one pass as 2-4 items (`annotate_spikes` collapses them via
  `one_row_per_acquisition`; `dedupe_items=True` avoids fetching them), and
  `glint._asset_href` re-signs Planetary Computer URLs at open (a cached 45-min token silently
  dropped scenes in long pulls).
- **Opportunity-normalized sensitivity** (`glint_opportunity.py`): the capacity calibration
  models `k ~ Poisson(q_b * opportunity)` instead of dividing by a flat per-bin sensitivity.
- **Panel-pose surveys** (`scripts/glint_pose_survey.py`, `pose.py`) sit on the Pakistan, France
  and India atlases; large installations are read in parts (`pose_parts.py`, `parts-pull`/
  `parts-analyze`: 100 m cells grouped into orientations). Every pose point carries OSM id,
  coordinates, admin-1 and cached OSM `name`/`operator`. `scripts/patch_atlas_pose.py` replaces
  only a page's pose section.

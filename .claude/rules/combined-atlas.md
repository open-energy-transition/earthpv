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

`density` writes `gcell` on an on-lattice grid, `candidate_estimates.parquet` (every priced
detection; `candidate_row` counts density's cap-filtered frame, not candidates.parquet, so join
on the point) and `grid_origin`/`grid_on_global_lattice`/`n_candidates_outside_border`/
`est_mwp_rc_outside_border` in `meta.json`; `earthpv atlas` writes
`<density_dir>/evidence_atlas_inputs.json`, which `combine.member_inputs` reads. A test build with
`--out` elsewhere overwrites that record too.

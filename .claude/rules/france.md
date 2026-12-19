---
paths:
  - "src/earthpv/france_validation.py"
  - "scripts/*france*"
  - "scripts/fetch_odre_vintages.sh"
  - "scripts/france_loop/**"
  - "docs/methods/france-validation.md"
  - "docs/results/france.md"
  - "configs/atlas/france.yaml"
---

# France validation

Detail on the ODRE register, OpenPVMapper and France's run, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## France validation (ODRE register + OpenPVMapper)

`france_validation.py` / `earthpv validate-france`. The register **censors units below 36 kW
into per-commune/IRIS aggregates, publishes no coordinates and has no rooftop/ground field**, so
shares are bracketed, never stated, and there is no `p_unmapped` instrument. Its **dated
year-end vintages** are read back to a quadrat's mapping day by `interpolate_to_date`. Against 14
hand-mapped communes it measures the module constant at **0.150 kWp/m²** (not acted on).
Write-ups: `docs/methods/france-validation.md`, `docs/results/france.md`.

- **`tag` on the French labels is load-bearing**: `thermal` (solar hot water) and `false` are
  dropped; `unknown`/`missing` go to `data/labels/france_sensitivity/`.
- **France quadrats live in `data/labels/france/`, NOT `data/labels/`** (where they would join
  the next Pakistani refit); pass `--labels-dir`. **Saint-Gely-du-Fesc is unfinished** and
  excluded from every fit by explicit `--quadrat` flags; Langoat and Saulny are excluded from the
  module-constant fit (register hole). Commune-sized quadrats: France runs `roof-classifier`
  **without `--seg-prob-dir`** (`building_table` reads seg probability from one 0.1° cell).
- **roofclf does not transfer to French residential PV** (median array 20 m² against a 100 m²
  pixel). Whether roofclf can work is a property of national subsidy design (array size) and
  cannot be inferred from a neighbour.
- **OpenPVMapper** (Kasmi 2026, `doi:10.5281/zenodo.21534856`, CC-BY-4.0) is a model output:
  agreement with it is not validation.
- **Register CSV exports truncate silently on an SSL reset**: `scripts/fetch_odre_vintages.sh`
  re-fetches until the line count is plausible and `load_vintages` refuses a vintage under 1 GWp.
- **Run**: `grid_origin: [-5.15, 41.33]`, `compose_window: ["2024-05-01", "2024-09-30"]`;
  checkpoint `data/models/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt`; the precision
  table is fitted with `--recall-reference none`, so France's figures are a **precision floor,
  not recall-corrected**: quote `est_mwp_det`/`est_mwp_exp`, never `est_mwp_cal` or
  `est_mwp_rc_roof`, in register comparisons. `check-density` fails 9 of 13 regions on the
  ratio (missing rooftop denominator). The v5 register comparison is
  `results/france_validation_v5/` (`results/france_validation/` is a v4 run); `validate-france
  --pred-dir` takes `data/predictions_v5`, not `data/predictions_v5/france` (the wrong one
  silently skips the floor-recall block).

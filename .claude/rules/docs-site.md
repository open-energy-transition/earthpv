---
paths:
  - "docs/**"
  - "mkdocs.yml"
  - ".github/workflows/docs.yml"
  - ".github/ISSUE_TEMPLATE/**"
  - "scripts/build_docs_figures.py"
  - "scripts/build_atlas_pages.py"
  - "scripts/build_landing_page.py"
  - "scripts/check_docs_links.py"
  - "scripts/screenshot_pages.py"
---

# Documentation site

Detail on the MkDocs site, the landing globe, screenshots and the Contribute section, moved verbatim from CLAUDE.md. Rules that hold everywhere stay in CLAUDE.md.

## Documentation site

`mkdocs.yml` + `docs/` build the MkDocs Material site published to GitHub Pages by
`.github/workflows/docs.yml` on every push to `main`. **Every figure and embedded interactive
page under `docs/assets/` is generated** by `scripts/build_docs_figures.py` (`pixi run
docs-figures`) from tracked files (`results/*.csv`, the atlas HTML's embedded JSON, calibration
YAML): edit the sources, not the SVGs. Preview: `pixi run docs-figures && pixi run -e docs
docs-serve`. The build runs `--strict`. Docs prose avoids em dashes and emoji.

**`mkdocs build --strict` does NOT validate URLs inside raw HTML.** A raw relative URL needs one
`../` per path segment of the page's own served URL (`index.md` excepted).
`scripts/check_docs_links.py` checks them and runs in the docs workflow ahead of the build.

**The site root is the Electrify Earth globe**, generated with `docs/assets/landing/earth.json`
by `scripts/build_landing_page.py` (called by `build_atlas_pages.py`): **never edit
`docs/index.md` by hand**; the written introduction is `docs/overview.md`.
`docs/overrides/landing.html` is a standalone template drawn by `docs/assets/landing/landing.js`:
countries with an atlas inked, their 0.1° cells as a raster, a brush stroke whose sweep is the
atlases' summed Best over the world total in `configs/external/global_pv_capacity.yaml` (update
it at each IEA PVPS Snapshot), a hover card with tier medal, Best and a four-bar size chart (an
unmeasured first bar fades and reads "at least"). A click on a country without an atlas opens
`docs/contribute/new-atlas.md` with `?country=&iso3=&bbox=`. Rules: **nothing on the globe may be
a texture fixed to the screen (owner)**, even the hatching is geometry; **Crimea is Ukraine's
(owner)**: `build_base_map` moves Natural Earth's polygon into Ukraine (`TRANSFERS`), so check
any new base map; a simplified ring must keep its winding or d3 fills the rest of the sphere.
`world.json` (Natural Earth 1:50m) is rebuilt only with `--base-map`; US states and Chinese
provinces (`regions.json`, rebuilt with `--admin1`) are picked one by one, a state's `d` being
its geoBoundaries name, which `compose._aoi_boundary` matches. VIDA barely reaches China. The
globe follows the site's light/dark choice; every colour that differs by theme is in `THEMES`
in landing.js (stars from `stars.json`, rebuilt with `--stars bsc5.dat`).
**Every page's social card (`og:image`) is this globe**: `pixi run docs-screenshots
social-preview` serves the built site, renders its root at 1200x630 without buttons or
legend into `docs/assets/figures/social-preview.png` and writes the PNG's hash to
`docs/overrides/partials/social-image-version.html` (the templates' `?v=`, so social sites
refetch). Its figures are fixed in the PNG: **re-run it whenever an atlas is added or a Best
changes.**

**The site opens dark whatever the system's theme (owner, 2026-11-18)**: `mkdocs.yml` lists the dark
palette first with no `media` (landing.html writes the same order, dark 0, light 1), and
`docs/overrides/partials/palette-default.html` forgets a palette Material stored under the old
`(prefers-color-scheme: ...)` entries, once. `embed-theme.js` syncs the PV Atlas frames
(`.page-full-bleed`) as well as `.embed` ones. Standalone result pages opened outside the site still
follow the system.
Nav runs **Results → How it works → Setup → Experiments**. `docs/open-questions.md` is
**published but in no nav** (owner, 2026-12-02; it was in `exclude_docs` from 2026-10-18), so
link from it only to published pages; an item is removed once closed and moves to the register
with a verdict. Every doc under `docs/issues/`
carries a dated status banner. The site chrome (`docs/assets/stylesheets/extra.css`) shares its
`--pv-*` tokens with the embedded result pages; keep both in sync by eye. It also uses the
atlas's two faces (Source Sans 3, Source Serif 4 for h1-h3), served from `docs/assets/fonts/`
with their OFL licences, never from a CDN or Google Fonts.
`docs/assets/javascripts/embed-theme.js` drives each embedded page's theme from Material's toggle.
`pixi run docs-screenshots` needs a real (snap) Firefox profile staged under
`~/earthpv-screenshots/` (not `/tmp` or the external drive) and pins `ui.systemUsesDarkTheme` and
`ui.prefersReducedMotion`.
**`scripts/screenshot_pages.py` drives Firefox over WebDriver BiDi** (`--screenshot` fires at the
load event and captures an empty WebGL map); a Shot can name a `ready` expression, and the atlas
sets `data-atlas-ready` on `<html>` once its map has drawn. Atlas iframes on the docs site carry
`allow="fullscreen"` and `local-network-access; loopback-network` (`build_atlas_pages.py`) and
are **sized to the whole atlas, not the viewport (owner)**: `.page-full-bleed.fit` makes
`embed-theme.js` fit the frame to its `<body>`, so that script also redoes in-page links and the
tooltip's flip test against the site page and its sticky header.
**The community guide is the "Contribute" nav section** (`docs/contribute/`; `index.md`
keeps the `/contribute/` URL that popups, badges and README link to). `index.md` is the
flywheel overview: the stage-by-stage figure (`build_docs_figures.write_flywheel_stages_diagram`,
`mapping_flywheel_stages.svg`, same six station numbers as `osm_ai_flywheel.svg`, station 3
"Check the leads" = review page then editor; violet = false alarms into hard negatives in
both; the 4:5 LinkedIn PNGs of the wheel, `_simple` without hard negatives and shown on `contribute/index.md`,
are `build_docs_figures.py --linkedin`, which needs Firefox and is not part of `docs-figures`), one section per stage and the quality-level
summary; the calibration-area how-to is `calibration-areas.md` (the atlas popup's link since
2026-11-19; older pages still land on the overview) and local datasets `local-data.md`. Nav
follows the stages. Mappers report through
`.github/ISSUE_TEMPLATE/calibration-area.yml` (the popup's "Report progress" link prefills it);
country requests and claims through `new-country.yml` (label `new-country`), prefilled from the
globe by `new-atlas.js`. A screenshot still to be taken is a `<div class="shot-needed" markdown>`
placeholder naming the target file. `new_calibration_quadrat.py --aoi <aoi>` registers outside
Pakistan into `data/labels/<aoi>/`; Pakistan stays flat in `data/labels/`.

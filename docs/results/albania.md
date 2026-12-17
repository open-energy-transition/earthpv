# Albania: the solar parks, on the general model, a first iteration

Albania was set up on 9 December 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation to be
**localized** on the country's own OpenStreetMap labels. When the run began OpenStreetMap held
too little solar here for that (38 training chips and 8 held-out ones, below the chain's
minimum), so no localized model was trained, and the page runs on the general `v28` at 0.3, the
setting of the lead files the project owner checked and partly mapped before publishing. It was
published on 17 December 2026 as a **first iteration**: neither review page has been judged
yet, so every very large model outline is still out of the total.

Interactive: [Albania under Countries](../atlas-albania.md).

## Headline

| | |
| --- | --- |
| Verified | **391.1 MWp** (90% 282 to 555) |
| Best estimate | **417.4 MWp** (90% 346 to 587) |
| Generation | 0.63 TWh/yr from Best (90% 0.52 to 0.89), 1,511 kWh/kWp |
| Grid | 217 imaged cells of 0.1&deg;, of the 315 that cover the country; 12 counties (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 26 July 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.3 |

!!! warning "A map of the solar parks"
    Albania has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 50.5 MWp rooftop and 366.9 MWp ground.
    OpenStreetMap holds 182 solar features in Albania, 141 of them 400 m&sup2; and up; the
    OpenStreetMap pull of 17 December 2026 found 190 in the country's box against 85 in the
    extract of 8 December, all 105 new ones mapped on 17 December while checking this run's leads.
    217 of the 315 cells that cover Albania hold 1,000 buildings or a mapped installation and
    were imaged.
    The energy regulator counts **631.1 MW** of licensed solar plants in production at the end
    of 2025, 410 MW on the transmission grid and 216 MW on the distribution grid plus a 5 MW
    floating plant ([ERE, annual report
    2025](https://www.ere.gov.al/images/files/2026/07/14/RAPORTI_VJETOR_2025.pdf)); it counts
    3,551 self-producers without giving their capacity, and does not say whether panel (DC) or
    inverter (AC) capacity. On the ground Best holds 366.9 MWp against those 631 MW nine months
    before the window ends. Panels imported from China from March 2017 to August 2026 come to
    **1,396 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), a ceiling on
    what was built since 2017; Best is 30% of it.

None of these figures is ground truth for this map.

## No localized detector

The holdout `pick_val_region.py` chose from the 8 December label map was Tiranë (15 cells, 7 of
52 dissolved positives of 400 m&sup2; and up); the chips cut from it and from the rest of the
country, 8 held out and 38 to train on, fell below the chain's minimum of 8 and 50, so no
localized model was trained. The released `v28` runs as it shipped in Serbia, Bosnia and
Herzegovina and North Macedonia, at its default threshold of 0.3, and nothing measures how many
of Albania's installations it misses. `results/albania_checkpoint_decision.json` records this
(`winner: general_only`), and the page's quality checklist shows the localized model as not yet
done. With the solar mapped since, a localized run is the next step.

## What the page holds

- **Verified** is 182 OpenStreetMap features: 141 installations of 400 m&sup2; and up hold
  389.9 MWp and 41 smaller ones 1.2 MWp. Best adds 26.3 MWp; the per-cell floor (Verified plus
  whatever a person judged solar) lifts Best in 24 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.8 to 1.4 times Best.
- By county, Fier (185.4 MWp), Tiranë (21.9), Korçë (15.4), Elbasan (13.4) and Durrës (9.1)
  lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 971 leads and 5 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 5 model outlines above 100,000 m&sup2; (1.9 km&sup2;, about a sixth of the
  area the model outlined), three of them in Fier; the largest is 1.26 km&sup2;. At the site
  density the page uses for parks they would come to roughly 0.1 GWp if all were solar. None
  counts until mapped or judged.
- **Large installation review**: 62 leads of 10,000 m&sup2; and up (1.37 km&sup2;), in JOSM.
- **Plausibility check**: Fier fails and Dibër and Kukës are suspect, on the ground-to-rooftop
  ratio; Fier holds most of the large parks.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
- **Localized model**: re-cut the chips from the 17 December labels and train one; it ships only
  if it beats `v28` on a held-out county.

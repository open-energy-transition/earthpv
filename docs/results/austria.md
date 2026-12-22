# Austria: the parks of the east, not the roofs

Austria was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 2 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Austria under Countries](../atlas-austria.md).

## Headline

| | |
| --- | --- |
| Verified | **687.8 MWp** (90% 495 to 978) |
| Best estimate | **878.5 MWp** (90% 742 to 1,125) |
| Generation | 1.06 TWh/yr from Best (90% 0.89 to 1.36), 1,206 kWh/kWp |
| Grid | 843 imaged cells of 0.1&deg;, of the 1,036 that cover the country; 9 states (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 4 August 2026 |
| Model | `v50r_resnet50_austria` epoch 12 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Austria has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 69.6 MWp rooftop and 809.0 MWp ground.
    Most of Austria's capacity sits on the roofs of homes, farms and businesses, below the
    segmentation floor. E-Control counts **10,885.1 MW** of grid-connected solar PV at the end
    of September 2026, household rooftops included, defined as the maximum possible feed-in
    power ([Elektrizitaetsstatistik](https://www.e-control.at/statistik/e-statistik/data)), so
    Best is about 8% of it. Panels imported from China from January 2017 to August 2026 come to
    **1,069 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: much of Austria's Chinese supply arrives through other EU
    countries: its fleet in September 2026 was ten times the panels it imported directly from
    China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 4 parks as under construction (157 MWp of outline, 94 MWp of it showing
panels on Sentinel-2) in Austria. The first build counted every one mapped with a solar source
tag as built. Since 17 December 2026 a planned or disused park is left out and one under
construction counts only for the share of its outline the model lights up ([Planned and
under-construction parks](../methods/osm-lifecycle.md)): Verified went from 750.7 to 687.8 MWp
and Best from 938.2 to 878.5 MWp. The map draws the parks under construction with a dashed
outline.

## Localizing the detector

The holdout is **Upper Austria** (Oberösterreich): 135 cells, 70 of the country's 677
dissolved positives of 400 m&sup2; and up (10.3%), chosen by `pick_val_region.py` from the
label map before training; Lower Austria, with 240, is never the holdout.

| Compared at equal pixel precision (0.54) | Local `v50r_resnet50_austria` epoch 12 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 164) | 0.848 | **0.854** |
| Pixel IoU | **0.544** | 0.473 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. Recall ties (a gap of 0.006 against the 0.02 rule) and the local
model wins on pixel IoU by 0.07, so it ships, at its own 0.3, where a third of what it marks
on the held-out state is not on the map (nearly half of what the general model marks at its
best). The decision is recorded in `results/austria_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v50r_resnet50_austria` epoch 12 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 164) | 0.848 | 0.854 |
| of 1,000 m&sup2; and up (of 97) | 0.845 | 0.856 |
| of 500 to 1,000 m&sup2; (of 67) | 0.851 | 0.851 |
| Pixel IoU | 0.575 | 0.450 |
| Pixel F1 | 0.730 | 0.620 |

## What the page holds

- **Verified** is 5,434 OpenStreetMap features, 685 of them 400 m&sup2; and up holding 667.3
  MWp. Best adds 190.7 MWp; the per-cell floor (Verified plus whatever a person judged
  solar) lifts Best in 167 cells.
- By state, Burgenland (211.7 MWp), Lower Austria (200.4) and Styria (183.0) hold 68% of
  Best, then Upper Austria (88.6) and Vienna (44.9). E-Control publishes no figures by
  state.
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 4,576 leads and 31 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 31 model outlines above 100,000 m&sup2; (7.9 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 409 leads of 10,000 m&sup2; and up (10.5 km&sup2;), in
  JOSM.
- **Plausibility check**: 4 states fail and 5 are suspect of 9, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

# Latvia: the parks, on a thin test

Latvia was set up on 2 December 2026 on the owner's request, with Norway, Finland and the
other two Baltic states, as the second wave of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 4 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Latvia under Countries](../atlas-latvia.md).

## Headline

| | |
| --- | --- |
| Verified | **436.6 MWp** (90% 305 to 631) |
| Best estimate | **512.7 MWp** (90% 437 to 672) |
| Generation | 0.50 TWh/yr from Best (90% 0.43 to 0.65), 973 kWh/kWp |
| Grid | 378 imaged cells of 0.1&deg;, of the 955 that cover the country; 41 municipalities and state cities (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 29 June 2026 |
| Model | `v64r_resnet50_latvia` epoch 5 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Latvia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 3.4 MWp rooftop and 509.3 MWp ground. Only
    378 of the 955 cells that cover Latvia hold 1,000 buildings or a mapped installation, so
    most of its land was not imaged. The Central Statistical Bureau counts **1,242 MW** of solar
    PV at the end of 2025, household microgenerators included
    ([ENA040](https://data.stat.gov.lv/pxweb/lv/OSP_PUB/START__NOZ__EN__ENA/ENA040/)), nine
    months before the imagery window ends, so Best is about 41% of it. Panels imported from
    China from September 2017 to August 2026 come to **989 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Latvia's Chinese supply arrives through other EU countries: its
    fleet at the end of 2025 was about a quarter larger than the panels it imported directly
    from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Bauska Municipality** (Bauskas novads): 19 cells, 8 of the country's 107
dissolved positives of 400 m&sup2; and up (7.5%), chosen by `pick_val_region.py` from the
label map before training; Jēkabpils Municipality, with 10, is never the holdout. Latvia's
whole map holds only 107 such installations.

| Compared at equal pixel precision (0.89) | Local `v64r_resnet50_latvia` epoch 5 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 10) | **0.900** | 0.800 |
| Pixel IoU | **0.636** | 0.627 |

At equal pixel precision the local model finds 9 of the 10 held-out installations of 500
m&sup2; and up and the general model 8: one installation, but a gap of 0.10 against the 0.02
rule, so the local model ships, at 0.3. Ten installations is a thin test; it says little
either way. The decision is recorded in `results/latvia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v64r_resnet50_latvia` epoch 5 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 10) | 0.900 | 0.800 |
| of 1,000 m&sup2; and up (of 10) | 0.900 | 0.800 |
| Pixel IoU | 0.636 | 0.627 |
| Pixel F1 | 0.778 | 0.771 |

## What the page holds

- **Verified** is 537 OpenStreetMap features, 107 of them 400 m&sup2; and up holding 434.7
  MWp. Best adds 76.1 MWp; the per-cell floor (Verified plus whatever a person judged solar)
  lifts Best in 55 cells.
- By municipality, Jēkabpils (96.6 MWp), Bauska (84.8), Saldus (65.3) and Ventspils (44.5)
  hold 57% of Best.
- **Solar thermal**: the scan found one plant OpenStreetMap tags as a thermal plant with an
  electric output, a collector field of 67,000 m&sup2; at Salaspils near Riga, and the page
  counts it as concentrated solar power at 1.8 MW, priced by area. It is a district heating
  plant of 1,720 collectors that makes heat, not electricity
  ([Bankwatch](https://bankwatch.org/blog/first-large-scale-solar-district-heating-plant-in-the-baltics-opens-in-latvia)),
  so those 1.8 MW should not be in Best. Its 1,724 collector rows, drawn with the
  photovoltaic preset, are rightly kept out of the PV count.
- **Mapping leads**: 524 leads and 43 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 43 model outlines above 100,000 m&sup2; (12.4 km&sup2;). None counts
  until mapped or judged.
- **Large installation review**: 113 leads of 10,000 m&sup2; and up (4.8 km&sup2;), in JOSM.
- **Plausibility check**: none of 41 municipalities fails and 38 are suspect, on the
  ground-to-rooftop ratio, which has little rooftop capacity to divide by here.
- **Salaspils**: fix the plant's tags in OpenStreetMap, or teach the CSP filter to clear
  collector rows inside a heating plant, so that the 1.8 MW come out without the collectors
  coming back as PV.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

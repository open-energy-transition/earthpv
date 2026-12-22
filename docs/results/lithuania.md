# Lithuania: the parks, a first iteration

Lithuania was set up on 2 December 2026 on the owner's request, with Norway, Finland and the
other two Baltic states, as the second wave of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 4 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Lithuania under Countries](../atlas-lithuania.md).

## Headline

| | |
| --- | --- |
| Verified | **1,205.2 MWp** (90% 841 to 1,741) |
| Best estimate | **1,332.3 MWp** (90% 1,094 to 1,841) |
| Generation | 1.32 TWh/yr from Best (90% 1.09 to 1.83), 993 kWh/kWp |
| Grid | 784 imaged cells of 0.1&deg;, of the 934 that cover the country; 10 counties (apskritys, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 29 June 2026 |
| Model | `v63r_resnet50_lithuania` epoch 11 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Lithuania has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 13.5 MWp rooftop and 1,318.7 MWp ground.
    The Lithuanian Energy Agency counts **3,803 MW** of solar PV at the end of September 2026,
    the last day of the imagery window, 2,715 MW of it prosumers' systems, from the transmission
    group's data ([LEA monthly
    report](https://www.ena.lt/uploads/NEL-generacija/2026/NEL-2026-09-generacija-20261006.pdf)),
    so Best is about 35% of it. Panels imported from China from January 2017 to August 2026 come
    to **3,553 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: Lithuania's fleet in August 2026 already exceeded all the
    panels it imported directly from China since 2017, so part of its supply arrives through
    other EU countries.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Vilnius County**: 116 cells, 99 of the country's 606 dissolved positives of
400 m&sup2; and up (16.3%), chosen by `pick_val_region.py` from the label map before
training; Kaunas County, with 121, is never the holdout.

| Compared at equal pixel precision (0.84) | Local `v63r_resnet50_lithuania` epoch 11 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 229) | **0.651** | 0.620 |
| Pixel IoU | **0.600** | 0.583 |

At equal pixel precision the local model finds 3 points more of the held-out installations,
past the 0.02 rule, so it ships, at 0.3. Both models find only about half of the
installations of 1,000 m&sup2; and up, and more of the smaller ones. The decision is
recorded in `results/lithuania_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v63r_resnet50_lithuania` epoch 11 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 229) | 0.651 | 0.625 |
| of 1,000 m&sup2; and up (of 128) | 0.508 | 0.461 |
| of 500 to 1,000 m&sup2; (of 101) | 0.832 | 0.832 |
| Pixel IoU | 0.600 | 0.574 |
| Pixel F1 | 0.750 | 0.729 |

## What the page holds

- **Verified** is 3,291 OpenStreetMap features, 606 of them 400 m&sup2; and up holding
  1,195.2 MWp. Best adds 127.1 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 147 cells.
- By county, Vilnius (279.8 MWp), Klaipėda (207.2), Šiauliai (206.4), Kaunas (159.6) and
  Utena (154.6) lead; no official figure is published by county.
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 899 leads and 30 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 30 model outlines above 100,000 m&sup2; (6.3 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 208 leads of 10,000 m&sup2; and up (6.0 km&sup2;), in JOSM.
- **Plausibility check**: 6 counties fail and 4 are suspect of 10, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

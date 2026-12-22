# Slovenia: the largest roofs, on the general model

Slovenia was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. The localized ResNet-50 lost, so the page runs on the
general `v28`. It was published on 2 December 2026 as a **first iteration**: neither review
page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Slovenia under Countries](../atlas-slovenia.md).

## Headline

| | |
| --- | --- |
| Verified | **109.4 MWp** (90% 93 to 130) |
| Best estimate | **140.9 MWp** (90% 130 to 169) |
| Generation | 0.18 TWh/yr from Best (90% 0.16 to 0.21), 1,254 kWh/kWp |
| Grid | 219 imaged cells of 0.1&deg;, of the 243 that cover the country; 2 cohesion regions (geoBoundaries ADM1), the only level the page splits by |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 12 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.98 |

!!! warning "A map of the parks and the largest roofs"
    Slovenia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 97.3 MWp rooftop and 43.5 MWp ground, the
    only country here where roofs outweigh parks: Slovenia has few solar parks. The energy
    ministry counts **1,571 MW** of solar PV at the end of 2025, 815 MW of it household
    self-supply systems ([MOPE, 30 January
    2026](https://www.gov.si/novice/2026-01-30-slovenija-vec-kot-potrojila-soncne-kapacitete-v-stirih-letih/)),
    so Best is about 9% of it. Panels imported from China from January 2017 to August 2026 come
    to **20,074 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: Slovenia's port of Koper is an entry point for central
    Europe: since 2017 it has imported about thirteen times its installed fleet, most of it
    passed on to other countries.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Western Slovenia** (Zahodna Slovenija): 75 cells, 136 of the country's 277
dissolved positives of 400 m&sup2; and up (49.1%), chosen by `pick_val_region.py` from the
label map before training. With only two regions, the holdout took half of the country's
mapped installations, and the local model learnt from the other half.

| Compared at equal pixel precision (0.23) | Local `v54r_resnet50_slovenia` epoch 31 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 242) | 0.322 | **0.583** |
| Pixel IoU | 0.132 | **0.171** |

At equal pixel precision the general model finds 26 points more of the held-out
installations, well past the 0.02 rule, so it ships, at 0.98. Both models agree with the map
on under a quarter of the pixels they mark, the weakest test of any country here: much of
what they mark is on roofs nobody has mapped, or is not solar. The decision is recorded in
`results/slovenia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v54r_resnet50_slovenia` epoch 31 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 242) | 0.306 | 0.612 |
| of 1,000 m&sup2; and up (of 130) | 0.400 | 0.615 |
| of 500 to 1,000 m&sup2; (of 112) | 0.196 | 0.607 |
| Pixel IoU | 0.136 | 0.167 |
| Pixel F1 | 0.239 | 0.287 |

## What the page holds

- **Verified** is 1,611 OpenStreetMap features, 288 of them 400 m&sup2; and up holding 86.2
  MWp. Best adds 31.5 MWp; the per-cell floor (Verified plus whatever a person judged solar)
  lifts Best in 45 cells.
- By region, Eastern Slovenia 76.9 MWp and Western Slovenia 62.1.
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 1,722 leads and 1 blob, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 1 model outline above 100,000 m&sup2; (0.1 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 118 leads of 10,000 m&sup2; and up (2.2 km&sup2;), in JOSM.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

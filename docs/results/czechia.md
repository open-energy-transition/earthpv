# Czechia: the parks of 2010, a first iteration

Czechia was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 2 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Czechia under Countries](../atlas-czechia.md).

## Headline

| | |
| --- | --- |
| Verified | **2,273.5 MWp** (90% 1,637 to 3,228) |
| Best estimate | **2,432.8 MWp** (90% 2,020 to 3,411) |
| Generation | 2.77 TWh/yr from Best (90% 2.30 to 3.89), 1,140 kWh/kWp |
| Grid | 968 imaged cells of 0.1&deg;, of the 1,004 that cover the country; 14 regions (kraje, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 4 August 2026 |
| Model | `v52r_resnet50_czechia` epoch 20 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Czechia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 210.0 MWp rooftop and 2,222.8 MWp ground:
    the parks, many of them built in 2009 and 2010, and the largest roofs. The energy regulator
    ERU counts **5,074.1 MW** of solar PV at the end of September 2026, household rooftops
    included, by region ([quarterly
    report](https://eru.gov.cz/sites/default/files/obsah/prilohy/eruelektroq32026.pdf)); 1,583.7
    MW of it is in systems of 10 kW and less. Best is about 48% of the total. Panels imported
    from China from April 2017 to August 2026 come to **816 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Czechia's fleet was built before 2017, and most of its Chinese
    supply arrives through other EU countries: its fleet in September 2026 was six times the
    panels it imported directly from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is the **Central Bohemian Region** (Středočeský kraj): 137 cells, 196 of the
country's 1,417 dissolved positives of 400 m&sup2; and up (13.8%), chosen by
`pick_val_region.py` from the label map before training; the South Moravian Region, with
256, is never the holdout.

| Compared at equal pixel precision (0.82) | Local `v52r_resnet50_czechia` epoch 20 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 1,550) | 0.917 | **0.932** |
| Pixel IoU | **0.742** | 0.702 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. Recall ties (a gap of 0.015 against the 0.02 rule, in the general
model's favour) and the local model wins on pixel IoU by 0.04, so it ships, at its own 0.3.
The decision is recorded in `results/czechia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v52r_resnet50_czechia` epoch 20 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 1,550) | 0.914 | 0.938 |
| of 1,000 m&sup2; and up (of 260) | 0.719 | 0.723 |
| of 500 to 1,000 m&sup2; (of 1,290) | 0.953 | 0.981 |
| Pixel IoU | 0.760 | 0.685 |
| Pixel F1 | 0.864 | 0.813 |

## What the page holds

- **Verified** is 10,942 OpenStreetMap features, 1,741 of them 400 m&sup2; and up holding
  2,226.4 MWp. Best adds 159.3 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 417 cells.
- By region, South Moravia (520.4 MWp against ERU's 783.7 MW), Central Bohemia (303.9
  against 744.6), South Bohemia (260.4 against 487.9), Ústí (244.5 against 460.7) and Plzeň
  (237.4 against 422.1).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 2,157 leads and 14 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 14 model outlines above 100,000 m&sup2; (5.0 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 179 leads of 10,000 m&sup2; and up (4.3 km&sup2;), in JOSM.
- **Plausibility check**: 12 regions fail and 1 is suspect of 14, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

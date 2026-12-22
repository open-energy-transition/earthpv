# Estonia: the parks and the largest roofs, a first iteration

Estonia was set up on 2 December 2026 on the owner's request, with Norway, Finland and the
other two Baltic states, as the second wave of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 4 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Estonia under Countries](../atlas-estonia.md).

## Headline

| | |
| --- | --- |
| Verified | **806.9 MWp** (90% 572 to 1,154) |
| Best estimate | **901.5 MWp** (90% 740 to 1,245) |
| Generation | 0.88 TWh/yr from Best (90% 0.72 to 1.21), 973 kWh/kWp |
| Grid | 564 imaged cells of 0.1&deg;, of the 733 that cover the country; 15 counties (maakonnad, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 22 June 2026 |
| Model | `v65r_resnet50_estonia` epoch 31 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Estonia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 43.9 MWp rooftop and 857.6 MWp ground. The
    renewable energy chamber Taastuvenergia Koda counts **1,430 MW** of grid-connected solar PV
    at the end of 2025 from the network operators' data, household systems included, an industry
    association's figure ([ETEK yearbook
    2025](https://www.taastuvenergeetika.ee/wp-content/uploads/2026/07/ETEK_aastaraamat_2025.pdf));
    the latest official figure, the transmission operator Elering's, is 1,210 MW at the start of
    2025 ([Elering](https://www.elering.ee/elektri-tarbimine-ja-tootmine)). Best is about 63% of
    the first. Panels imported from China from April 2017 to August 2026 come to **1,396 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: Estonia's fleet at the end of 2025 already matched all the panels it
    imported directly from China since 2017, so part of its supply arrives through other EU
    countries.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Tartu County** (Tartu maakond): 38 cells, 105 of the country's 934
dissolved positives of 400 m&sup2; and up (11.2%), chosen by `pick_val_region.py` from the
label map before training; Harju County, with 171, is never the holdout.

| Compared at equal pixel precision (0.47) | Local `v65r_resnet50_estonia` epoch 31 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 251) | **0.912** | 0.633 |
| Pixel IoU | **0.450** | 0.380 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. The local model finds 28 points more of the held-out
installations, well past the 0.02 rule, so it ships, at its own 0.3, where about half of
what it marks on the held-out county is not on the map. The decision is recorded in
`results/estonia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v65r_resnet50_estonia` epoch 31 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 251) | 0.880 | 0.649 |
| of 1,000 m&sup2; and up (of 145) | 0.869 | 0.531 |
| of 500 to 1,000 m&sup2; (of 106) | 0.896 | 0.811 |
| Pixel IoU | 0.461 | 0.378 |
| Pixel F1 | 0.631 | 0.548 |

## What the page holds

- **Verified** is 4,216 OpenStreetMap features, 934 of them 400 m&sup2; and up holding 786.6
  MWp. Best adds 94.6 MWp; the per-cell floor (Verified plus whatever a person judged solar)
  lifts Best in 255 cells.
- By county, Harju (165.0 MWp), Pärnu (103.3), Ida-Viru (77.7), Lääne-Viru (69.6) and Lääne
  (67.4) lead; no official figure is published by county.
- **Solar thermal**: the scan found one solar thermal plant without an electric output and
  no concentrated solar power plant, so the page counts no CSP.
- **Mapping leads**: 1,043 leads and 26 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 26 model outlines above 100,000 m&sup2; (7.6 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 134 leads of 10,000 m&sup2; and up (3.1 km&sup2;), in JOSM.
- **Plausibility check**: 5 counties fail and 10 are suspect of 15, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

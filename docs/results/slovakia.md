# Slovakia: the parks of the south, a first iteration

Slovakia was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 2 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Slovakia under Countries](../atlas-slovakia.md).

## Headline

| | |
| --- | --- |
| Verified | **628.2 MWp** (90% 445 to 899) |
| Best estimate | **739.8 MWp** (90% 612 to 1,000) |
| Generation | 0.86 TWh/yr from Best (90% 0.71 to 1.16), 1,158 kWh/kWp |
| Grid | 571 imaged cells of 0.1&deg;, of the 618 that cover the country; 8 regions (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 5 August 2026 |
| Model | `v55r_resnet50_slovakia` epoch 5 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Slovakia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 40.6 MWp rooftop and 699.2 MWp ground.
    Slovakia's latest official figure found is Eurostat's for 2024 (728 MW); the page shows
    IRENA's **1,028 MW** for the end of 2025 ([Renewable Capacity Statistics
    2026](https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2026/Mar/IRENA_DAT_RE_Capacity_Statistics_2026.pdf)),
    so Best is about 72% of it. Panels imported from China from July 2017 to August 2026 come to
    **99 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page
    does not call that a ceiling: Slovakia buys nearly all its panels through other EU
    countries: its fleet at the end of 2025 was ten times the panels it imported directly from
    China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is the **Prešov Region**: 94 cells, 39 of the country's 356 dissolved positives
of 400 m&sup2; and up (11.0%), chosen by `pick_val_region.py` from the label map before
training; the Banská Bystrica Region, with 127, is never the holdout.

| Compared at equal pixel precision (0.67) | Local `v55r_resnet50_slovakia` epoch 5 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 51) | **1.000** | 0.941 |
| Pixel IoU | **0.620** | 0.597 |

At equal pixel precision the local model finds all 51 held-out installations of 500 m&sup2;
and up and the general model 48, past the 0.02 rule, so the local model ships, at 0.3.
Fifty-one installations is a thin test. The decision is recorded in
`results/slovakia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v55r_resnet50_slovakia` epoch 5 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 51) | 1.000 | 0.922 |
| of 1,000 m&sup2; and up (of 47) | 1.000 | 0.915 |
| of 500 to 1,000 m&sup2; (of 4) | 1.000 | 1.000 |
| Pixel IoU | 0.620 | 0.616 |
| Pixel F1 | 0.765 | 0.762 |

## What the page holds

- **Verified** is 753 OpenStreetMap features, 364 of them 400 m&sup2; and up holding 623.0
  MWp. Best adds 111.6 MWp; the per-cell floor (Verified plus whatever a person judged
  solar) lifts Best in 145 cells.
- By region, Banská Bystrica (294.9 MWp) holds 40% of Best, then Košice (123.0), Nitra
  (85.9), Trnava (64.7) and Prešov (46.8).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 1,218 leads and 7 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 7 model outlines above 100,000 m&sup2; (1.4 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 146 leads of 10,000 m&sup2; and up (3.6 km&sup2;), in JOSM.
- **Plausibility check**: 3 regions fail and 5 are suspect of 8, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

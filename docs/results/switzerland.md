# Switzerland: mapped rooftops and the largest roofs, on the general model

Switzerland was set up on 25 November 2026 as part of the Europe-wide build, under the rules
every recent country follows: no calibration quadrats, no register used to correct the map,
the segmentation **localized** on the country's own OpenStreetMap labels and shipped only if
it beats the general model on a held-out region. The localized ResNet-50 lost, so the page
runs on the general `v28`. Its first page build failed on the federal plant register, which
lists Basel-Stadt, a canton the page has no row for (see below). With that fixed, it was
published on 2 December 2026 as a **first iteration**, a few hours after the first wave:
neither review page has been judged yet, so every very large model outline is still out of
the total.

Interactive: [Switzerland under Countries](../atlas-switzerland.md).

## Headline

| | |
| --- | --- |
| Verified | **773.9 MWp** (90% 655 to 906) |
| Best estimate | **1,478.1 MWp** (90% 1,307 to 1,683) |
| Generation | 1.82 TWh/yr from Best (90% 1.61 to 2.07), 1,232 kWh/kWp |
| Grid | 426 imaged cells of 0.1&deg;, of the 518 that cover the country; 25 of the 26 cantons (geoBoundaries ADM1; Basel-Stadt holds no cell centre) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 11 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.98 |

!!! warning "A map of the mapped rooftops and the largest roofs"
    Switzerland has **no calibration quadrats**, so there is no `roofclf` half and no
    instrument below the 400 m&sup2; segmentation floor. Best is 1,447.0 MWp rooftop and 31.1
    MWp ground: Swiss solar is almost all on roofs, and mappers have drawn 61,124 solar
    features below 400 m&sup2;, which count. The federal statistic counts **9,498.6 MW** at
    the end of 2025, household rooftops included ([BFE and Swissolar, Statistik
    Sonnenenergie 2025](https://pubdb.bfe.admin.ch/de/publication/download/12679)), so Best is
    about 16% of it. The federal plant register holds 9,003.5 MW in operation at the end of
    September 2026, by canton. Panels imported from China from January 2017 to August 2026
    come to **799 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but
    the page does not call that a ceiling: Switzerland buys most of its panels through EU
    countries, and its fleet at the end of 2025 was about twelve times the panels it imported
    directly from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **St. Gallen**: 22 cells, 249 of the country's 1,999 dissolved positives of
400 m&sup2; and up (12.5%), chosen by `pick_val_region.py` from the label map before
training; Luzern, with 321, is never the holdout.

| Compared at equal pixel precision (0.17) | Local `v51r_resnet50_switzerland` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 303) | 0.538 | **0.706** |
| Pixel IoU | 0.161 | 0.150 |

The general model never gets as precise as the local one, so both are compared at its best
precision, 0.17, which it reaches at threshold 0.98; the local model matches it at 0.004. There
the general model finds 17 points more of the held-out installations, well past the 0.02 rule,
so it ships, at 0.98. The general model agrees with the map on under a fifth of the
pixels it marks: much of that is on roofs nobody has mapped, or is not solar, which is why
the model's half of Best is the uncertain half. The decision is recorded in
`results/switzerland_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v51r_resnet50_switzerland` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 303) | 0.482 | 0.726 |
| of 1,000 m&sup2; and up (of 55) | 0.436 | 0.745 |
| of 500 to 1,000 m&sup2; (of 248) | 0.492 | 0.722 |
| Pixel IoU | 0.154 | 0.144 |
| Pixel F1 | 0.267 | 0.253 |

## What the page holds

- **Verified** is 63,130 OpenStreetMap features: 2,006 of them 400 m&sup2; and up hold 376.3
  MWp, and the 61,124 smaller ones (96% of them placed on a roof) 397.6 MWp. Best adds 704.2
  MWp from the model; the per-cell floor (Verified plus whatever a person judged solar) lifts
  Best in 48 cells.
- By canton, Bern 165.8 MWp, Luzern 149.8, Vaud 141.2, Zürich 127.1 and Aargau 118.9.
- **Basel-Stadt has no row.** The page counts each cell in the canton holding its centre, and
  none lies in Basel-Stadt (37 km&sup2;): 41% of it falls in a cell centred in
  Basel-Landschaft, the rest in one centred across the German border. Its 68 MW in the
  federal plant register stay in the register's national figure but out of the canton bars,
  and the page says so. This is the case that had stopped the build
  (`scripts/official_capacity.py`, `switzerland_bfe`).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 6,983 leads and 4 blobs, none confirmed yet, so the page links no lead
  file (owner, 2026-11-19). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 4 model outlines above 100,000 m&sup2; (0.7 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 229 leads of 10,000 m&sup2; and up (4.3 km&sup2;), in JOSM.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;. With this
  much rooftop mapping, Switzerland is a good place to draw the first ones.

# Croatia: the Dalmatian parks, on the general model

Croatia was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. The localized ResNet-50 lost, so the page runs on the
general `v28`. It was published on 2 December 2026 as a **first iteration**: neither review
page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Croatia under Countries](../atlas-croatia.md).

## Headline

| | |
| --- | --- |
| Verified | **289.2 MWp** (90% 204 to 415) |
| Best estimate | **366.8 MWp** (90% 307 to 486) |
| Generation | 0.52 TWh/yr from Best (90% 0.43 to 0.68), 1,406 kWh/kWp |
| Grid | 597 imaged cells of 0.1&deg;, of the 720 that cover the country; 21 counties (geoBoundaries ADM1, Zagreb city included) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 12 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.85 |

!!! warning "A map of the parks and the largest roofs"
    Croatia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 15.7 MWp rooftop and 351.2 MWp ground. The
    distribution operator HEP ODS counts 1,065.5 MW of solar PV on its grid at the end of
    September 2025, household self-supply included, and the transmission operator HOPS 119.2 MW
    at the end of 2025: **1,184.7 MW**, both as connection power ([HEP ODS ten-year
    plan](https://www.hep.hr/ods/UserDocsImages/dokumenti/Javne_rasprave/2026/10g_plan_2026/10g_2026_2035.pdf)).
    Best is about 31% of it. Panels imported from China from January 2017 to August 2026,
    **3,213 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), are a
    ceiling on what was built since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 1 park as planned (about 6 MWp had it been built) and 1 park as under
construction (10 MWp of outline, 8 MWp of it showing panels on Sentinel-2) in Croatia. The
first build counted every one mapped with a solar source tag as built. Since 17 December 2026 a
planned or disused park is left out and one under construction counts only for the share of its
outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 291.3 to 289.2 MWp and Best from 369.0
to 366.8 MWp. The map draws the planned parks with a dotted outline and the parks under
construction with a dashed one.

## Localizing the detector

The holdout is **Istria**: 30 cells, 11 of the country's 93 dissolved positives of 400
m&sup2; and up (11.8%), chosen by `pick_val_region.py` from the label map before training;
Varaždin, with 13, is never the holdout.

| Compared at equal pixel precision (0.72) | Local `v56r_resnet50_croatia` epoch 28 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 24) | 0.958 | **1.000** |
| Pixel IoU | 0.691 | 0.691 |

At equal pixel precision the general model finds all 24 held-out installations of 500
m&sup2; and up and the local model 23: one installation, but a gap of 0.042 against the 0.02
rule, so the general model ships, at 0.85. The test says little either way. The decision is
recorded in `results/croatia_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v56r_resnet50_croatia` epoch 28 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 24) | 0.958 | 1.000 |
| of 1,000 m&sup2; and up (of 24) | 0.958 | 1.000 |
| Pixel IoU | 0.691 | 0.677 |
| Pixel F1 | 0.817 | 0.808 |

## What the page holds

- **Verified** is 369 OpenStreetMap features, 93 of them 400 m&sup2; and up holding 285.7
  MWp. Best adds 77.6 MWp; the per-cell floor (Verified plus whatever a person judged solar)
  lifts Best in 46 cells.
- By county, Zadar (120.6 MWp) and Split-Dalmatia (63.3) hold 50% of Best, then Varaždin
  (23.2), Osijek-Baranja (21.0) and Međimurje (20.0).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 2,206 leads and 30 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 30 model outlines above 100,000 m&sup2; (5.6 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 223 leads of 10,000 m&sup2; and up (5.3 km&sup2;), in JOSM.
- **Plausibility check**: 1 county fails and 18 are suspect of 21, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

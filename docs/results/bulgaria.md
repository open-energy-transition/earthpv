# Bulgaria: the parks and the largest roofs, a first iteration

Bulgaria was set up on 25 November 2026 as part of the first wave of the Europe-wide build,
under the rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region. It was published on 9 December 2026 as a
**first iteration**: neither review page has been judged yet, so every very large model
outline is still out of the total.

Interactive: [Bulgaria under Countries](../atlas-bulgaria.md).

## Headline

| | |
| --- | --- |
| Verified | **2,655.9 MWp** (90% 1,855 to 3,835) |
| Best estimate | **2,923.1 MWp** (90% 2,453 to 4,034) |
| Generation | 4.12 TWh/yr from Best (90% 3.46 to 5.69), 1,410 kWh/kWp |
| Grid | 1,051 imaged cells of 0.1&deg;, of the 1,246 that cover the country; 28 provinces (oblasti, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 12 August 2026 |
| Model | `v58r_resnet50_bulgaria`, the average of epochs 24 and 32, at threshold 0.8, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Bulgaria has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 30.1 MWp rooftop and 2,893.0 MWp ground.
    1,051 of the 1,246 cells that cover Bulgaria hold 1,000 buildings or a mapped installation
    and were imaged. The transmission operator ESO counts **6,104 MW** of solar PV at the end of
    2025 in its statistical yearbook, without saying whether that is panel or inverter capacity
    or whether every household system is in it ([ESO, Statisticheska knizhka
    2025](https://www.eso.bg/fileObj.php?oid=5908)), nine months before the imagery window ends,
    so Best is about 48% of it. Panels imported from China from January 2017 to August 2026 come
    to **3,486 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: about 1 GW of Bulgaria's fleet was built before 2017, and
    much of its Chinese supply arrives through other EU countries: its fleet at the end of 2025
    was nearly twice the panels it imported directly from China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 12 parks as under construction (23 MWp of outline, 18 MWp of it showing
panels on Sentinel-2) in Bulgaria. The first build counted every one mapped with a solar source
tag as built. Since 17 December 2026 a planned or disused park is left out and one under
construction counts only for the share of its outline the model lights up ([Planned and
under-construction parks](../methods/osm-lifecycle.md)): Verified went from 2,661.2 to 2,655.9
MWp and Best from 2,928.3 to 2,923.1 MWp. The map draws the parks under construction with a
dashed outline.

## Localizing the detector

The holdout is **Haskovo Province**: 55 cells, 105 of the country's 916 dissolved positives
of 400 m&sup2; and up (11.5%), chosen by `pick_val_region.py` from the label map before
training; Sliven Province, with 114, is never the holdout.

| Compared at equal pixel precision (0.71) | Local `v58r_resnet50_bulgaria`, epochs 24 + 32 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 152) | **0.901** | 0.829 |
| Pixel IoU | **0.464** | 0.449 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. The local model finds 7 points more of the held-out installations
(137 against 126 of 152), past the 0.02 rule, so it ships, at its own 0.8. The decision is
recorded in `results/bulgaria_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v58r_resnet50_bulgaria`, epochs 24 + 32 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 152) | 0.888 | 0.849 |
| of 1,000 m&sup2; and up (of 146) | 0.897 | 0.863 |
| of 500 to 1,000 m&sup2; (of 6) | 0.667 | 0.500 |
| Pixel IoU | 0.471 | 0.438 |
| Pixel F1 | 0.640 | 0.610 |

## What the page holds

- **Verified** is 2,929 OpenStreetMap features, 924 of them 400 m&sup2; and up holding
  2,638.8 MWp. Best adds 267.2 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 309 cells.
- By province, Pazardzhik (383.4 MWp), Stara Zagora (310.4), Haskovo (269.5), Sliven (237.2)
  and Burgas (192.0) lead; no official figure is published by province.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 5,178 leads and 70 blobs, none confirmed yet. The page links the lead and
  blob files, unchecked, as every atlas does since 2026-12-11 (owner); the same leads in one
  GeoJSON, the blobs marked `oversize`, stay on release `bulgaria-pv-new-leads-2026-12-09`. The
  polygons file is in release `pv-polygons-2026-11-11`.
- **Two cells inferred on the CPU**: the first run stopped when the disk filled during
  inference and left two cells' probability rasters empty (0035_0009 and 0035_0010). They
  were inferred again on the CPU with the same checkpoint, at full precision where the other
  1,049 cells ran under the GPU's mixed precision; the difference is rounding.

## Open

- **Blob review**: 70 model outlines above 100,000 m&sup2; (22.1 km&sup2;). None counts
  until mapped or judged.
- **Large installation review**: 621 leads of 10,000 m&sup2; and up (16.1 km&sup2;), in
  JOSM.
- **Plausibility check**: 12 provinces fail and 16 are suspect of 28, on the
  ground-to-rooftop ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

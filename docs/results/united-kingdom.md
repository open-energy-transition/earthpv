# United Kingdom: the farms and the hand-mapped roofs

The United Kingdom was added on the owner's request on 25 November 2026 ("Please create a PV
atlas for UK"), under the rules every recent country follows: no calibration quadrats, no
register used, the segmentation **localized** on the country's own OpenStreetMap labels and
shipped only if it beats the general model on a held-out region. It was published on 2
December 2026 as a **first iteration**: neither review page has been judged yet, so every
very large model outline is still out of the total.

Interactive: [United Kingdom under Countries](../atlas-united-kingdom.md).

## Headline

| | |
| --- | --- |
| Verified | **14,680.7 MWp** (90% 10,484 to 20,932) |
| Best estimate | **15,182.5 MWp** (90% 12,576 to 22,065) |
| Generation | 16.6 TWh/yr from Best (90% 13.8 to 24.2), 1,096 kWh/kWp |
| Grid | 3,007 imaged cells of 0.1&deg;, of the 3,688 that cover the country; 4 nations (geoBoundaries ADM1; the Isle of Man and the Channel Islands are outside) |
| Imagery | Sentinel-2 L2A, March to October 2026 (a per-city check of clear days found April to September too cloudy for Manchester, Newcastle, Cardiff and Inverness), median scene 24 June 2026 |
| Model | `v49r_resnet50_united_kingdom` epoch 19 at threshold 0.98, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    The United Kingdom has **no calibration quadrats**, so there is no `roofclf` half and no
    instrument below the 400 m&sup2; segmentation floor. Best is 1,186.9 MWp rooftop and
    13,995.6 MWp ground. Most of the United Kingdom's installations are small domestic systems;
    the ones mappers have drawn in OpenStreetMap count, which is why Verified holds over half a
    million features, but the rest are below the segmentation floor. DESNZ counts **23,402.1
    MW** of solar PV at the end of September 2026, household rooftops included, across about
    2.16 million installations ([Solar photovoltaics
    deployment](https://www.gov.uk/government/statistics/solar-photovoltaics-deployment)), so
    Best is about 65% of it. Panels imported from China from January 2017 to August 2026 come to
    **16,314 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: about half of the United Kingdom's fleet was built before
    2017: in September 2026 it was nearly one and a half times the panels it imported directly
    from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Wales**: 218 cells, 358 of the country's 3,839 dissolved positives of 400
m&sup2; and up (9.3%), chosen by `pick_val_region.py` from the label map before training;
England, with 3,178, is never the holdout.

| Compared at equal pixel precision (0.90) | Local `v49r_resnet50_united_kingdom` epoch 19 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 4,280) | 0.973 | 0.973 |
| Pixel IoU | **0.820** | 0.810 |

Recall ties exactly and the local model wins on pixel IoU by just over the 0.01 rule, so it
ships, at 0.98, the threshold at which it matches the general model's pixel precision. The
decision is recorded in `results/united_kingdom_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v49r_resnet50_united_kingdom` epoch 19 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 4,280) | 0.975 | 0.973 |
| of 1,000 m&sup2; and up (of 1,508) | 0.978 | 0.975 |
| of 500 to 1,000 m&sup2; (of 2,772) | 0.973 | 0.972 |
| Pixel IoU | 0.811 | 0.810 |
| Pixel F1 | 0.896 | 0.895 |

## What the page holds

- **Verified** is 577,096 OpenStreetMap features, 4,123 of them 400 m&sup2; and up holding
  14,122.2 MWp. Best adds 501.8 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 821 cells.
- **Hand-mapped rooftops**: 572,973 OpenStreetMap features below 400 m&sup2; hold 558.5 MWp,
  the work of the United Kingdom's rooftop mapping.
- By nation, England 12,977.4, Wales 1,083.1, Scotland 413.5 and Northern Ireland 205.2 MWp,
  against DESNZ's 20,111.2, 1,836.1, 939.3 and 424.8 MW: 65%, 59%, 44% and 48%.
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 6,360 leads and 73 blobs, none confirmed yet, so the page links no lead
  file (owner, 2026-11-19). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 73 model outlines above 100,000 m&sup2; (27.9 km&sup2;). None counts
  until mapped or judged.
- **Large installation review**: 495 leads of 10,000 m&sup2; and up (12.0 km&sup2;), in
  JOSM.
- **Plausibility check**: 4 nations fail of 4, on the ground-to-rooftop ratio, which has
  little rooftop capacity to divide by here.
- **Rooftops below 400 m&sup2;**: DESNZ publishes domestic PV by parliamentary constituency,
  enough to price roof area the way Germany's half is priced against MaStR; a first fit
  exists, nothing of it is on the page.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

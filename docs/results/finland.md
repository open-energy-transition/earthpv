# Finland: the parks and the largest roofs, on the general model, a first iteration

Finland was set up on 2 December 2026 as part of the second wave of the Europe-wide build,
under the rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region. The localized ResNet-50 lost, so the page runs
on the general `v28`. It was published on 10 December 2026 as a **first iteration**: neither
review page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Finland under Countries](../atlas-finland.md).

## Headline

| | |
| --- | --- |
| Verified | **364.5 MWp** (90% 270 to 505) |
| Best estimate | **439.1 MWp** (90% 386 to 549) |
| Generation | 0.42 TWh/yr from Best (90% 0.37 to 0.53), 957 kWh/kWp |
| Grid | 1,449 imaged cells of 0.1&deg;, of the 6,364 that cover the country; 19 regions (maakunnat with the Åland Islands, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 16 July 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.3 |

!!! warning "A map of the parks and the largest roofs"
    Finland has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 64.0 MWp rooftop and 375.1 MWp ground.
    1,449 of the 6,364 cells that cover Finland hold 1,000 buildings or a mapped installation
    and were imaged; most of the north and the forests are not. The energy authority counts
    **about 1,600 MW** of solar PV at the end of 2025 in its preliminary figures: 1,251 MW of
    grid-connected systems under 1 MW, household rooftops included, 326 MW of plants over 1 MW
    as inverter capacity, and an estimated 24 MW off grid, mostly on holiday cabins
    ([Energiavirasto, 11 June
    2026](https://energiavirasto.fi/-/aurinkosahkon-tuotantokapasiteetti-kasvoi-yli-neljanneksen-vuonna-2025-eniten-kasvua-teollisessa-mittaluokassa)),
    nine months before the imagery window ends, so Best is about 27% of it. Nearly all of the
    gap is the small systems below the floor. The renewable energy industry association counts
    **842 MW** of parks of 1 MW and over at the end of June 2026, 478 MW of them added in the
    first half of 2026 ([Suomen Uusiutuvat](https://suomenuusiutuvat.fi/media/aurinkovoima-30.6.2026.pdf)),
    against Best's 375.1 MWp on the ground: many of the new parks are among the model outlines
    still waiting for review (below). Panels imported from China from January 2017 to August
    2026 come to **1,320 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)),
    but the page does not call that a ceiling: much of Finland's Chinese supply arrives through
    other EU countries: its fleet at the end of 2025 was a quarter larger than the panels it
    imported directly from China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 8 parks as planned (about 44 MWp had they been built) in Finland. The first
build counted every one mapped with a solar source tag as built. Since 17 December 2026 a
planned or disused park is left out and one under construction counts only for the share of its
outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 408.0 to 364.5 MWp and Best from 482.6
to 439.1 MWp. The map draws the planned parks with a dotted outline.

## Localizing the detector

The holdout is **Päijät-Häme**: 57 cells, 40 of the country's 224 dissolved positives of
400 m&sup2; and up (17.9%), chosen by `pick_val_region.py` from the label map before training;
Uusimaa, with 63, is never the holdout.

| Both at threshold 0.3, pixel precision 0.79 | Local `v66r_resnet50_finland` epoch 14 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 61) | 0.656 | **0.689** |
| of 1,000 m&sup2; and up (of 43) | 0.581 | 0.581 |
| of 500 to 1,000 m&sup2; (of 18) | 0.833 | 0.944 |
| Pixel IoU | 0.127 | 0.133 |
| Pixel F1 | 0.226 | 0.235 |

Both models reach the same pixel precision at threshold 0.3, so they are compared there. The
general model finds 3 points more of the held-out installations (42 against 40 of 61), past
the 0.02 rule, so it ships, at 0.3. Both agree with the map on about four in five of the
pixels they mark but cover only about a seventh of the mapped area. The decision is recorded
in `results/finland_checkpoint_decision.json`.

## What the page holds

- **Verified** is 1,928 OpenStreetMap features, 216 of them 400 m&sup2; and up holding
  343.7 MWp. Best adds 74.6 MWp; the per-cell floor (Verified plus whatever a person judged
  solar) lifts Best in 83 cells.
- By region, Finland Proper (106.9 MWp), South Ostrobothnia (79.9), Lapland (41.6),
  Northern Ostrobothnia (40.6) and Uusimaa (36.2) lead; no official figure is
  published by region.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,741 leads and 25 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 25 model outlines above 100,000 m&sup2; (5.7 km&sup2;, about 30% of the
  area the model outlined). None counts until mapped or judged. At the site density the page
  uses for parks they would come to roughly 0.3 GWp if all were solar.
- **Large installation review**: 174 leads of 10,000 m&sup2; and up (4.9 km&sup2;), in JOSM.
- **Plausibility check**: none of the 19 regions fails and 13 are suspect, on the
  ground-to-rooftop ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

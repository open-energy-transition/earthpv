# Jiangsu: the solar parks, a first iteration

Jiangsu is a Chinese province run as an AOI of its own (`division.subtype: region`), like
Shandong and the US states: its regions are its counties and county-level cities, and the
hand-mapped solar is clipped to the province's own outline. It was set up on 4 December 2026 at
the owner's request for Chinese provinces with a lot of PV, under the rules every recent country
follows: no calibration quadrats, no register used to calibrate, the segmentation **localized**
on Jiangsu's own OpenStreetMap labels and shipped only if it beats the general model on a
held-out county, a tie going to the localized one. The localized `v70r` tied and ships. It was
published on 17 December 2026 as a **first iteration**: neither review page has been judged
yet, so every very large model outline is still out of the total.

Interactive: [Jiangsu under Countries](../atlas-jiangsu.md).

## Headline

| | |
| --- | --- |
| Verified | **3,720.6 MWp** (90% 2,603 to 5,365) |
| Best estimate | **3,994.2 MWp** (90% 3,495 to 5,405) |
| Generation | 5.12 TWh/yr from Best (90% 4.48 to 6.92), 1,281 kWh/kWp |
| Grid | 528 imaged cells of 0.1&deg;, of the 998 that cover the province; 71 of its 72 counties show capacity |
| Imagery | Sentinel-2 L2A, March to November 2026, median scene 29 July 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v70r_resnet50_jiangsu` epoch 18 at threshold 0.3 |

!!! warning "A map of the parks, about a twenty-fifth of the province's solar"
    Jiangsu has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor, and OpenStreetMap maps almost no rooftop solar
    here, so the model's outlines on roofs price at close to nothing. Best is 3,922.2 MWp
    ground and 72.0 MWp rooftop. China's National Energy Administration counts **102.5 GW** of
    grid-connected solar in Jiangsu at the end of September 2026, the most of any province:
    31.5 GW of centralized plants and 71.0 GW of distributed systems, 25.1 GW of them on
    households
    ([NEA, PV construction in the first three quarters of 2026](https://www.nea.gov.cn/20261116/f5a85af49499420598ce8e0adfdbba9f/c.html)).
    It does not say whether that is panel or inverter capacity, and publishes nothing below
    the province. Best is 3.9% of the NEA's total and its ground-mounted part 12% of the
    centralized plants. Most of the gap is distributed solar the map cannot see, and the
    rest is parks nobody has mapped: the 294 blobs alone would come to about 4.8 GWp if all
    were solar.

Ember's customs data are national, so this page has no import ceiling.

## Localizing the detector

The holdout is **Huaiyin** (Huaiyinxian): 5 cells, 42 of the province's 497 dissolved
positives of 400 m&sup2; and up (8.5%). `pick_val_region.py` first chose Nanjing, whose 4
validation chips fell short of the chain's minimum of 8; Huaiyin is its rule's next region, set
before any model was trained, as Luxembourg's Mersch was. (A stale chip-index backup had undone
each re-cut of the chips; `scripts/mark_val_buffer.py` was fixed for it on 16 December.)

| Both at pixel precision about 0.55 | Local `v70r_resnet50_jiangsu` epoch 18 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.95 |
| Pixel precision | 0.549 | 0.550 |
| Recall, mapped outlines of 500 m&sup2; and up (of 83) | 0.964 | 0.976 |
| Pixel IoU | 0.544 | 0.546 |

| Both at threshold 0.3 | Local | General `v28` |
| --- | ---: | ---: |
| Pixel precision | 0.549 | 0.534 |
| Recall, mapped outlines of 500 m&sup2; and up (of 83) | 0.964 | 0.976 |
| Pixel IoU | 0.544 | 0.532 |

At equal pixel precision the localized model finds 80 of the 83 mapped outlines against the
general model's 81: a difference of 0.012, inside the 0.02 rule, and pixel IoU differs by
0.002, inside 0.01. A tie goes to the localized model, so it ships at its own 0.3. Too few
installations of 400 m&sup2; and up fall in the validation chips to choose among epochs by
recall (79 to select, 4 to confirm), so the epoch is the one with the best validation mIoU.
Over 150 random cells holding no training chip (16,310 km&sup2;) it draws 187.6 unmapped
objects per 1,000 km&sup2; against the general model's 1,104.2, within the whole-cell guard's
limit of 1,657.4: the general model outlines far more unmapped ground here. The decisions are
recorded in `results/jiangsu_checkpoint_decision.json` and `results/jiangsu_wholecell_guard.json`.

## What the page holds

- **Verified** is 553 OpenStreetMap features: 498 installations of 400 m&sup2; and up hold
  3,719.4 MWp and 55 smaller ones 1.2 MWp. Best adds 273.6 MWp; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 111 cells.
- By county, Weishan (311.8 MWp), Baoying (311.3), Gaoyou (222.9), Yixing (197.1), Guanyun
  (190.5) and Donghai (175.7) lead, nearly all of it mapped.
- **Imaged cells**: a cell is imaged if it holds 1,000 buildings or a hand-mapped solar site.
  The building footprints are CMAB's (`data/vida/CHN.parquet`), which maps cities only, so
  the villages and the open country between them were not imaged: 528 of the province's 998
  cells were.
- **Solar thermal**: the scan found no CSP plant, so the page counts none; 15 solar thermal
  plants without electric output are left out of the PV.
- **Mapping leads**: 7,642 leads and 294 blobs, none confirmed yet; the page links both
  files, unchecked (owner, 2026-12-11). The polygons file is in release
  `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 294 model outlines above 100,000 m&sup2; (96.2 km&sup2;, 39% of the area
  the model outlined) in 48 counties, most in Gaoyou (51), Yixing (18), Jiangdu (15) and
  Wujin (14); the largest is 3.0 km&sup2;. At the site density the page uses for parks they
  would come to roughly 4.8 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 1,800 leads of 10,000 m&sup2; and up (51.3 km&sup2;), in
  JOSM.
- **Plausibility check**: 5 of the 72 counties fail and 52 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Unimaged land**: parks outside cities are on the page only where they are mapped. Imaging
  all 998 of the province's cells, 470 more than now, would let the model look there.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

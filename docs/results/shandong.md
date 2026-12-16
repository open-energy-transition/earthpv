# Shandong: the solar parks, a first iteration

Shandong is a Chinese province run as an AOI of its own (`division.subtype: region`), like the
US states: its regions are its counties and county-level cities, and the hand-mapped solar is
clipped to the province's own outline. It was set up on 4 December 2026 at the owner's request
for Chinese provinces with a lot of PV, under the rules every recent country follows: no
calibration quadrats, no register used to calibrate, the segmentation **localized** on
Shandong's own OpenStreetMap labels and shipped only if it beats the general model on a
held-out county, a tie going to the localized one. The localized `v71r` won on recall. It was
published on 16 December 2026 as a **first iteration**: neither review page has been judged
yet, so every very large model outline is still out of the total.

Interactive: [Shandong under Countries](../atlas-shandong.md).

## Headline

| | |
| --- | --- |
| Verified | **9,041.3 MWp** (90% 6,296 to 13,084) |
| Best estimate | **9,498.5 MWp** (90% 8,298 to 13,197) |
| Generation | 13.71 TWh/yr from Best (90% 11.98 to 19.05), 1,443 kWh/kWp |
| Grid | 619 imaged cells of 0.1&deg;, of the 1,500 that cover the province; all 106 counties hold an imaged cell |
| Imagery | Sentinel-2 L2A, March to November 2026, median scene 5 August 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v71r_resnet50_shandong` epoch 3 at threshold 0.3 |

!!! warning "A map of the parks, about a tenth of the province's solar"
    Shandong has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor, and OpenStreetMap maps almost no rooftop solar
    here, so the model's outlines on roofs price at close to nothing. Best is 9,464.3 MWp
    ground and 34.2 MWp rooftop. China's National Energy Administration counts **97.7 GW** of
    grid-connected solar in Shandong at the end of September 2026: 35.5 GW of centralized
    plants and 62.3 GW of distributed systems, 29.7 GW of them on households
    ([NEA, PV construction in the first three quarters of 2026](https://www.nea.gov.cn/20261116/f5a85af49499420598ce8e0adfdbba9f/c.html)).
    It does not say whether that is panel or inverter capacity, and publishes nothing below
    the province. Best is 9.7% of the NEA's total and its ground-mounted part 27% of the
    centralized plants. Most of the gap is distributed solar the map cannot see, and the
    rest is parks nobody has mapped: the 372 blobs alone would come to about 6.5 GWp if all
    were solar.

Ember's customs data are national, so this page has no import ceiling.

## Localizing the detector

The holdout is **Xintai** (Xintaishi): 8 cells, 47 of the province's 596 dissolved positives
of 400 m&sup2; and up (7.9%), chosen by `pick_val_region.py` from the label map before
training; Zhanhua, with 55, is never the holdout. All 91 of its mapped outlines of
500 m&sup2; and up are larger than 1,000 m&sup2;.

| Both at pixel precision about 0.64 | Local `v71r_resnet50_shandong` epoch 3 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.004 | 0.98 |
| Pixel precision | 0.652 | 0.642 |
| Recall, mapped outlines of 500 m&sup2; and up (of 91) | 0.967 | 0.934 |
| Pixel IoU | 0.640 | 0.576 |

| Both at threshold 0.3 | Local | General `v28` |
| --- | ---: | ---: |
| Pixel precision | 0.677 | 0.619 |
| Recall, mapped outlines of 500 m&sup2; and up (of 91) | 0.967 | 0.934 |
| Pixel IoU | 0.658 | 0.561 |

The general model never reaches the precision the local one has at 0.3 (0.68), so both are
compared at the general model's best, 0.64. The localized model finds 88 of the 91 mapped
outlines against the general model's 85, ahead by 0.033, more than the 0.02 rule, so it ships
at its own 0.3 (pixel precision 0.68, IoU 0.66). Pixel precision is low on both: much of what
either model outlines on the holdout is not mapped, and some of it will be parks nobody has
mapped yet. Too few installations of 400 m&sup2; and up fall in the validation chips to choose
among epochs by recall, so the epoch is the one with the best validation mIoU. Over 150 random
cells holding no training chip (15,380 km&sup2;) it draws 261.5 unmapped objects per
1,000 km&sup2; against the general model's 572.5, within the whole-cell guard's limit of
859.7. The decisions are recorded in `results/shandong_checkpoint_decision.json` and
`results/shandong_wholecell_guard.json`.

## What the page holds

- **Verified** is 655 OpenStreetMap features: 646 installations of 400 m&sup2; and up hold
  9,041.2 MWp and 9 smaller ones 0.1 MWp. Best adds 457.2 MWp; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 169 cells.
- By county, Shouguang (1,623.5 MWp), Laizhou (652.5), Xintai (612.1), Zhanhua (487.9),
  Changyi (414.6) and Kenli (334.2) lead.
- **Imaged cells**: a cell is imaged if it holds 1,000 buildings or a hand-mapped solar site.
  The building footprints are CMAB's (`data/vida/CHN.parquet`), which maps cities only, so
  the villages and the open country between them were not imaged: 619 of the province's 1,500
  cells were.
- **Solar thermal**: the scan found no CSP plant, so the page counts none; 15 solar thermal
  plants without electric output are left out of the PV.
- **Mapping leads**: 13,699 leads and 372 blobs, none confirmed yet; the page links both
  files, unchecked (owner, 2026-12-11). The polygons file is in release
  `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 372 model outlines above 100,000 m&sup2; (130.0 km&sup2;, 26% of the area
  the model outlined) in 83 counties, most in Shouguang (25), Feicheng (19), Xintai (17) and
  Dongying (15); the largest is 7.0 km&sup2;. At the site density the page uses for parks
  they would come to roughly 6.5 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 3,690 leads of 10,000 m&sup2; and up (104.8 km&sup2;), in
  JOSM.
- **Plausibility check**: 16 of the 106 counties fail and 88 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Unimaged land**: parks outside cities are on the page only where they are mapped. Imaging
  all 1,500 of the province's cells, 881 more than now, would let the model look there.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

# Japan: the solar parks and the largest roofs, a first iteration

Japan was set up on 4 December 2026 under the rules every recent country follows: no
calibration quadrats, no register used, the segmentation **localized** on the country's own
OpenStreetMap labels and shipped only if it beats the general model on a held-out region, a
tie going to the localized one. The localized `v68r` won clearly on recall. It was published
on 12 December 2026 as a **first iteration**: neither review page has been judged yet, so
every very large model outline is still out of the total.

Interactive: [Japan under Countries](../atlas-japan.md).

## Headline

| | |
| --- | --- |
| Verified | **18,717.2 MWp** (90% 13,105 to 26,976) |
| Best estimate | **21,572.5 MWp** (90% 18,176 to 28,559) |
| Generation | 28.4 TWh/yr from Best (90% 23.9 to 37.6), 1,316 kWh/kWp |
| Grid | 3,131 imaged cells of 0.1&deg;, of the 4,299 that cover the country; 47 prefectures (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, March to November 2026, median scene 23 August 2026; the median of up to 12 scenes per cell |
| Model | `v68r_resnet50_japan` epoch 12 at threshold 0.3 |

!!! warning "A map of the solar parks and the largest roofs"
    Japan has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 328.5 MWp rooftop and 21,243.9 MWp
    ground. 3,131 of the 4,299 cells that cover Japan hold 1,000 buildings or a mapped
    installation and were imaged; most of the unimaged ones are forest and mountain. METI
    counts **78.4 GW** of solar in operation under the feed-in tariff and feed-in premium
    schemes at the end of June 2026, 17.9 GW of it in systems below 10 kW, almost all
    household rooftops, and 60.5 GW in systems of 10 kW or more ([METI, table A, June
    2026](https://www.fit-portal.go.jp/PublicInfoSummary)). METI counts the lesser of panel
    and inverter output, so overpanelled plants enter at about their inverter (AC) rating,
    and PV built outside the schemes is not in it. Best is about 28% of it. The systems below
    10 kW are all below the floor, so the page does not measure them. Panels imported from
    China from January 2017 to August 2026 come to **62.8 GW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: about half of Japan's fleet was built before 2017, when over 40 GW
    was already in operation under the feed-in tariff.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Ibaraki**: 59 cells, 4,934 of the country's 36,530 dissolved positives of
400 m&sup2; and up (13.5%), chosen by `pick_val_region.py` from the label map before training;
Miyagi, with 5,833, is never the holdout.

| Both at pixel precision about 0.61 | Local `v68r_resnet50_japan` epoch 12 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.7 |
| Pixel precision | 0.615 | 0.618 |
| Recall, mapped outlines of 500 m&sup2; and up (of 11,473) | 0.688 | 0.554 |
| of 1,000 m&sup2; and up (of 8,141) | 0.802 | 0.679 |
| of 500 to 1,000 m&sup2; (of 3,332) | 0.408 | 0.293 |
| Pixel IoU | 0.546 | 0.509 |

| Both at threshold 0.3 | Local | General `v28` |
| --- | ---: | ---: |
| Pixel precision | 0.615 | 0.602 |
| Recall, mapped outlines of 500 m&sup2; and up (of 11,473) | 0.688 | 0.567 |
| Pixel IoU | 0.546 | 0.504 |

The localized model finds 7,891 of the 11,473 mapped outlines against the general model's
6,350 at the same pixel precision, 0.134 more recall where the rule asks for 0.02, so it
ships at its own 0.3. Over 150 random cells holding no training chip (15,174 km&sup2;) it
draws 156.8 unmapped objects per 1,000 km&sup2; against the general model's 111.2, within
the whole-cell guard's limit of 167.9, and finds 73.7% of the 951 mapped ground installations
there against 58.3%. The decisions are recorded in `results/japan_checkpoint_decision.json`
and `results/japan_wholecell_guard.json`.

## What the page holds

- **Verified** is 110,224 OpenStreetMap features: 36,542 installations of 400 m&sup2; and up
  hold 18,279.9 MWp and 73,674 smaller ones 437.3 MWp. Best adds 2,855.3 MWp; the per-cell
  floor (Verified plus whatever a person judged solar) lifts Best in 1,134 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.84 to 1.3 times Best.
- By prefecture, Ibaraki (1,954.4 MWp), Hokkaido (1,845.3), Fukushima (1,274.7), Tochigi
  (1,268.1), Miyagi (978.3) and Chiba (917.5) lead; METI's figure for every prefecture is on
  the page.
- **Solar thermal**: 8 unnamed sites near Nakashibetsu in eastern Hokkaido are tagged as
  solar thermal in OpenStreetMap with no rating; the page counts them as CSP at 5.1 MW from
  their area. Their tags have not been checked.
- **Mapping leads**: 65,009 leads and 504 blobs, none confirmed yet; the page links both
  files, unchecked (owner, 2026-12-11). The polygons file is in release
  `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 504 model outlines above 100,000 m&sup2; (135.5 km&sup2;) in 42
  prefectures, most in Fukushima, Hokkaido and Mie; the largest is 2.5 km&sup2;. At the site
  density the page uses for parks they would come to roughly 6.8 GWp if all were solar. None
  counts until mapped or judged.
- **Large installation review**: 11,539 leads of 10,000 m&sup2; and up (277.5 km&sup2;), in
  JOSM.
- **Plausibility check**: 42 of the 47 prefectures fail and 5 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here; Hokkaido,
  Ibaraki, Tochigi and Fukushima hold the most ground-mounted capacity.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;, where
  METI counts 17.9 GW in household systems alone.

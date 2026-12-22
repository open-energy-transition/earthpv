# Florida: the solar parks, a first iteration

Florida is the third US state run as an AOI of its own (`division.subtype: region`), after
California and Texas: its regions are its counties, and the hand-mapped solar is clipped to
the state's own outline. It was set up on 11 December 2026 on the owner's own compose, under
the rules every recent country follows: no calibration quadrats, no register used to
calibrate, the segmentation **localized** on Florida's own OpenStreetMap labels and shipped
only if it beats the general model on a held-out county, a tie going to the localized one.
The localized `v81r` won. It was published on 13 December 2026 as a **first iteration**:
neither review page has been judged yet, so every very large model outline is still out of
the total.

Interactive: [Florida under Countries](../atlas-florida.md).

## Headline

| | |
| --- | --- |
| Verified | **10,946.4 MWp** (90% 7,623 to 15,840) |
| Best estimate | **11,048.5 MWp** (90% 9,283 to 16,402) |
| Generation | 16.0 TWh/yr from Best (90% 13.4 to 23.7), 1,446 kWh/kWp |
| Grid | 863 imaged cells of 0.1&deg;, of the 1,467 that cover the state; 67 counties (geoBoundaries ADM2) |
| Imagery | Sentinel-2 L2A, November 2025 to April 2026 (the dry season), median scene 22 January 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v81r_resnet50_florida` epoch 16 at threshold 0.3 |

!!! warning "A map of the parks, in panel capacity"
    Florida has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 11,005.6 MWp ground and 42.9 MWp
    rooftop: the small-scale systems the U.S. Energy Information Administration estimates at
    **3,369.4 MW**, about a fifth of the state's solar, are almost all missing. EIA counts
    **16,712.5 MW** of solar PV in Florida at the end of August 2026: 13,343.1 MW of
    utility-scale plants and those small-scale systems, and no solar thermal
    ([Electric Power Monthly, table 6.2.B](https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b)).
    Its generator inventory lists 13,494.2 MW of utility-scale PV at the end of September
    ([EIA-860M](https://www.eia.gov/electricity/data/eia860m/)). Those are **inverter (AC)**
    figures; this page counts **panels (DC)**, and where EIA-860M reports both, Florida's PV
    plants carry 1.36 times as much panel as inverter capacity (213 of 229 plants), about
    18 GW DC for the utility-scale fleet. Best is 66% of EIA's total and about 60% of the
    utility-scale fleet in DC terms. The imagery ends in April 2026, four to five months
    before EIA's figures.

The page compares the state total with both EIA figures, and the counties with EIA-860M's
utility-scale plants summed by county (54 counties; EIA writes Miami-Dade, St. Johns and
St. Lucie without their punctuation, matched to the page's names). Over those 54 counties
Best and EIA rank the counties at Spearman 0.68. In the ten counties with the most EIA
capacity Best is 0 to 1.6 times EIA's AC figure: close to it in St. Lucie (0.96),
Hillsborough (1.02) and Putnam (0.96), high in Polk (1.56), low in Manatee (0.28), Okeechobee
(0.23) and DeSoto, where EIA lists 621 MW and the page holds nothing: no park there is
mapped, and the model drew neither an outline nor a blob in its imaged cells. None of these figures is ground truth for this map. Ember's customs
data are national, so this page has no import ceiling.

## Localizing the detector

The holdout is **Orange County**: 24 cells, 27 of the state's 301 dissolved positives of
400 m&sup2; and up (9.0%), chosen by `pick_val_region.py` from the label map before training;
Seminole, with 35, is never the holdout. A thin holdout, like Luxembourg's.

| Both at pixel precision about 0.80 | Local `v81r_resnet50_florida` epoch 16 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.02 |
| Pixel precision | 0.797 | 0.800 |
| Recall, mapped outlines of 500 m&sup2; and up (of 42) | 0.762 | 0.643 |
| of 1,000 m&sup2; and up (of 30) | 0.867 | 0.800 |
| of 500 to 1,000 m&sup2; (of 12) | 0.500 | 0.250 |
| Pixel IoU | 0.723 | 0.713 |

| Both at threshold 0.3 | Local | General `v28` |
| --- | ---: | ---: |
| Pixel precision | 0.797 | 0.824 |
| Recall, mapped outlines of 500 m&sup2; and up (of 42) | 0.762 | 0.643 |
| Pixel IoU | 0.723 | 0.727 |

The localized model finds 32 of the 42 mapped outlines against the general model's 27 at the
same pixel precision, 0.119 more recall where the rule asks for 0.02, so it ships at its own
0.3. Over 150 random cells holding no training chip (16,527 km&sup2;) it draws 11.3 unmapped
objects per 1,000 km&sup2; against the general model's 20.9, well within the whole-cell
guard's limit of 32.4. The decisions are recorded in
`results/florida_checkpoint_decision.json` and `results/florida_wholecell_guard.json`.

## What the page holds

- **Verified** is 859 OpenStreetMap features: 309 installations of 400 m&sup2; and up hold
  10,943.0 MWp and 550 smaller ones 3.4 MWp. Best adds 102.1 MWp; the per-cell floor
  (Verified plus whatever a person judged solar) lifts Best in 141 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.84 to 1.5 times Best.
- By county, Polk (903.8 MWp), St. Lucie (858.2), Hillsborough (757.3), Hardee (644.3),
  Putnam (502.2) and Bay (469.7) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,069 leads and 82 blobs, none confirmed yet; the page links both
  files, unchecked (owner, 2026-12-11). The polygons file is in release
  `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 82 model outlines above 100,000 m&sup2; (73.6 km&sup2;), most in Manatee,
  Polk, Hillsborough and Putnam; the largest is 4.1 km&sup2;. At the site density the page
  uses for parks they would come to roughly 3.7 GWp if all were solar, about half the gap
  between Best and EIA's utility-scale fleet in DC terms. None counts until mapped or judged.
- **Large installation review**: 174 leads of 10,000 m&sup2; and up (5.1 km&sup2;), in JOSM.
- **Plausibility check**: 38 of the 67 counties fail and 19 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

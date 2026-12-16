# Oregon: the solar parks, a first iteration

Oregon is a US state run as an AOI of its own (`division.subtype: region`), like California,
Texas and Florida: its regions are its counties, and the hand-mapped solar is clipped to the
state's own outline. It was set up on 11 December 2026 on the owner's own compose, under the
rules every recent country follows: no calibration quadrats, no register used to calibrate,
the segmentation **localized** on Oregon's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out county, a tie going to the localized one. The
localized `v82r` won on pixel IoU. It was published on 16 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Oregon under Countries](../atlas-oregon.md).

## Headline

| | |
| --- | --- |
| Verified | **1,846.4 MWp** (90% 1,295 to 2,657) |
| Best estimate | **1,913.3 MWp** (90% 1,603 to 2,763) |
| Generation | 3.05 TWh/yr from Best (90% 2.56 to 4.41), 1,596 kWh/kWp |
| Grid | 403 imaged cells of 0.1&deg;, of the 2,792 that cover the state; 35 counties hold an imaged cell |
| Imagery | Sentinel-2 L2A, April to September 2026, median scene 10 July 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v82r_resnet50_oregon` epoch 15 at threshold 0.3 |

!!! warning "A map of the parks, in panel capacity"
    Oregon has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 1,873.1 MWp ground and 40.2 MWp
    rooftop: the small-scale systems the U.S. Energy Information Administration estimates at
    **600.5 MW**, close to a third of the state's solar, are almost all missing. EIA counts
    **2,063.8 MW** of solar PV in Oregon at the end of August 2026: 1,463.3 MW of
    utility-scale plants and those small-scale systems
    ([Electric Power Monthly, table 6.2.B](https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b)).
    Its generator inventory lists 1,462.2 MW of utility-scale PV at the end of September
    ([EIA-860M](https://www.eia.gov/electricity/data/eia860m/)). Those are **inverter (AC)**
    figures; this page counts **panels (DC)**, and where EIA-860M reports both, Oregon's PV
    plants carry 1.31 times as much panel as inverter capacity (149 of 152 plants), about
    1.9 GW DC for the utility-scale fleet. Best is 93% of EIA's total and about the size of
    the utility-scale fleet in DC terms (1.00).

Over the 23 counties with an EIA-860M plant, Best and EIA rank the counties at Spearman 0.95.
In the six counties with the most EIA capacity Best is 0.4 to 1.6 times EIA's AC figure:
high in Lake (1.58), Wasco (1.51), Klamath (1.50) and Gilliam (1.45), about 1.15 in DC
terms, and low in Morrow (0.44). None of these figures is ground truth for this map. Ember's
customs data are national, so this page has no import ceiling.

## Localizing the detector

The holdout is **Clackamas County**: 24 cells, 42 of the state's 289 dissolved positives of
400 m&sup2; and up (14.5%), chosen by `pick_val_region.py` from the label map before
training; Marion, with 49, is never the holdout.

| Both at pixel precision about 0.91 | Local `v82r_resnet50_oregon` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.05 | 0.98 |
| Pixel precision | 0.915 | 0.913 |
| Recall, mapped outlines of 500 m&sup2; and up (of 610) | 0.903 | 0.910 |
| of 1,000 m&sup2; and up (of 103) | 0.942 | 0.942 |
| of 500 to 1,000 m&sup2; (of 507) | 0.895 | 0.909 |
| Pixel IoU | 0.865 | 0.807 |

The general model never reaches the precision the local one has at 0.3 (0.93), so both are
compared at the general model's best, 0.91. Recall ties within the 0.02 rule (551 against 555
of 610 mapped outlines), and the localized model is ahead on pixel IoU by 0.058, more than
the 0.01 rule, so it ships at its own 0.3 (pixel precision 0.93, IoU 0.87). Over 150 random
cells holding no training chip (13,560 km&sup2;) it draws 7.1 unmapped objects per
1,000 km&sup2; against the general model's 4.7, within the whole-cell guard's limit of 8.1.
The decisions are recorded in `results/oregon_checkpoint_decision.json` and
`results/oregon_wholecell_guard.json`.

## What the page holds

- **Verified** is 5,314 OpenStreetMap features: 304 installations of 400 m&sup2; and up hold
  1,819.3 MWp and 5,010 smaller ones 27.0 MWp. Best adds 66.9 MWp; the per-cell floor
  (Verified plus whatever a person judged solar) lifts Best in 105 cells.
- By county, Wasco (320.2 MWp), Gilliam (234.1), Klamath (206.2), Lake (192.6), Crook (190.0)
  and Clackamas (109.0) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 340 leads and 50 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 50 model outlines above 100,000 m&sup2; (24.1 km&sup2;), 22 of them in
  Umatilla; the largest is 3.1 km&sup2;. At the site density the page uses for parks they
  would come to roughly 1.2 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 73 leads of 10,000 m&sup2; and up (2.9 km&sup2;), in JOSM.
- **Plausibility check**: 8 of the 35 counties fail and 24 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

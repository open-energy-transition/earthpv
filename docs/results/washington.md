# Washington: the solar parks, on Oregon's model, a first iteration

Washington is a US state run as an AOI of its own (`division.subtype: region`), like
California, Texas, Florida and Oregon: its regions are its counties, and the hand-mapped
solar is clipped to the state's own outline. It was set up on 11 December 2026 on the
owner's own compose, with no calibration quadrats and no register used to calibrate. It is
the first page whose segmentation is **not localized on its own labels**: OpenStreetMap holds
too few large installations in Washington to train and test a model there, so the page runs
on Oregon's localized `v82r`, chosen over the general model on every Washington chip. It was
published on 16 December 2026 as a **first iteration**: neither review page has been judged
yet, so every very large model outline is still out of the total.

Interactive: [Washington under Countries](../atlas-washington.md).

## Headline

| | |
| --- | --- |
| Verified | **658.7 MWp** (90% 460 to 951) |
| Best estimate | **688.6 MWp** (90% 634 to 952) |
| Generation | 1.10 TWh/yr from Best (90% 1.01 to 1.51), 1,591 kWh/kWp |
| Grid | 515 imaged cells of 0.1&deg;, of the 2,133 that cover the state; 38 counties hold an imaged cell |
| Imagery | Sentinel-2 L2A, April to September 2026, median scene 13 July 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v82r_resnet50_oregon` epoch 15 at threshold 0.3, Oregon's localized model |

!!! warning "A map of the parks, in panel capacity"
    Washington has **no calibration quadrats**, so there is no `roofclf` half and no
    instrument below the 400 m&sup2; segmentation floor. Best is 680.1 MWp ground and 8.5 MWp
    rooftop: the small-scale systems the U.S. Energy Information Administration estimates at
    **618.0 MW**, about two thirds of the state's solar, are almost all missing. EIA counts
    **966.3 MW** of solar PV in Washington at the end of August 2026: 348.3 MW of
    utility-scale plants and those small-scale systems
    ([Electric Power Monthly, table 6.2.B](https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b)).
    Its generator inventory lists 348.4 MW of utility-scale PV at the end of September in six
    counties ([EIA-860M](https://www.eia.gov/electricity/data/eia860m/)). Those are
    **inverter (AC)** figures; this page counts **panels (DC)**, and where EIA-860M reports
    both, Washington's PV plants carry 1.30 times as much panel as inverter capacity (9 of 10
    plants), about 0.45 GW DC for the utility-scale fleet. Best is 71% of EIA's total and 1.5
    times the utility-scale fleet in DC terms: the mapped park outlines, priced by site area,
    read high here, most in Klickitat (2.2 times EIA's AC figure) and Yakima (1.6).

Over the six counties with an EIA-860M plant, Best and EIA rank the counties at Spearman
0.94. None of these figures is ground truth for this map. Ember's customs data are national,
so this page has no import ceiling.

## Choosing the detector

Washington has 49 dissolved installations of 400 m&sup2; and up in OpenStreetMap, which gave
66 chips. The chain needs a held-out county with at least 8 chips and at least 50 chips left
to train on; only King County has 8 (17), and it is the largest, never the holdout, and
holding it out would leave fewer than 50. So no Washington model was trained. Neither the
general `v28` nor Oregon's `v82r` has seen a Washington label, so all 66 chips, holding 88
mapped outlines of 500 m&sup2; and up, are a clean holdout for choosing between them
(2026-12-13, `washington_regional.sh` in the run notes).

| Both at pixel precision about 0.97 | Oregon's `v82r` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.05 |
| Pixel precision | 0.968 | 0.969 |
| Recall, mapped outlines of 500 m&sup2; and up (of 88) | 0.818 | 0.318 |
| of 1,000 m&sup2; and up (of 50) | 0.900 | 0.200 |
| of 500 to 1,000 m&sup2; (of 38) | 0.711 | 0.395 |
| Pixel IoU | 0.797 | 0.479 |

Oregon's model finds 72 of the 88 outlines against the general model's 28, so it ships at
its own 0.3. Over 150 random Washington cells (12,998 km&sup2;) it draws 9.4 unmapped objects
per 1,000 km&sup2; against the general model's 17.2, within the whole-cell guard's limit of
26.7. The decisions are recorded in `results/washington_checkpoint_decision.json` and
`results/washington_wholecell_guard.json`.

## What the page holds

- **Verified** is 1,243 OpenStreetMap features: 51 installations of 400 m&sup2; and up hold
  653.4 MWp and 1,192 smaller ones 5.4 MWp. Best adds 29.9 MWp; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 18 cells.
- By county, Klickitat (333.2 MWp), Yakima (248.2), Adams (42.1), Kittitas (26.0) and
  Okanogan (9.5) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 527 leads and 39 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 39 model outlines above 100,000 m&sup2; (21.9 km&sup2;), most in Lincoln,
  Okanogan and Douglas; the largest is 5.6 km&sup2;. At the site density the page uses for
  parks they would come to roughly 1.1 GWp if all were solar, more than EIA's utility-scale
  fleet, so most are not. None counts until mapped or judged.
- **Large installation review**: 88 leads of 10,000 m&sup2; and up (2.9 km&sup2;), in JOSM.
- **Plausibility check**: 2 of the 38 counties fail and 21 are suspect, on the
  ground-to-rooftop ratio.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

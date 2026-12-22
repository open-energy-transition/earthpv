# Bosnia and Herzegovina: the solar parks, on the general model, a first iteration

Bosnia and Herzegovina was set up on 9 December 2026 as part of the Europe-wide build, under
the rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region. The localized ResNet-50 lost on pixel IoU, so
the page runs on the general `v28`. It was published on 16 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Bosnia and Herzegovina under Countries](../atlas-bosnia-herzegovina.md).

## Headline

| | |
| --- | --- |
| Verified | **326.6 MWp** (90% 227 to 473) |
| Best estimate | **387.8 MWp** (90% 348 to 489) |
| Generation | 0.56 TWh/yr from Best (90% 0.50 to 0.70), 1,433 kWh/kWp |
| Grid | 439 imaged cells of 0.1&deg;, of the 603 that cover the country; 3 regions (the Federation of Bosnia and Herzegovina, Republika Srpska and Brčko District, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 30 July 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.004 |

!!! warning "A map of the solar parks"
    Bosnia and Herzegovina has **no calibration quadrats**, so there is no `roofclf` half and
    no instrument below the 400 m&sup2; segmentation floor. Best is 0.3 MWp rooftop and 387.5
    MWp ground: OpenStreetMap holds almost no rooftop solar here, so the model's rooftop
    outlines have nothing to be priced against and count for close to nothing. 439 of the 603
    cells that cover the country hold 1,000 buildings or a mapped installation and were
    imaged.
    The system operator counts **914 MW** of solar plants at the end of 2025, 306 MW on the
    transmission grid and 609 MW of small plants on the distribution grid ([NOS BiH, generation
    plan 2027-2036](https://www.derk.ba/DocumentsPDFs/Indikativni-plan-razvoja-proizvodnje-2027-2036.pdf)),
    in MW without saying whether panel (DC) or inverter (AC) capacity; the regulator estimates
    about 50 MW more producing for its owners' own use that is not recorded. Best is about 42%
    of the 914 MW, nine months before the imagery window ends. On the ground it holds more than
    the transmission-grid parks; how much of the small plants' 609 MW is on roofs or too small
    for the model is not published. Panels imported from China from March 2017 to August 2026
    come to **561 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but
    the page does not call that a ceiling: much of Bosnia and Herzegovina's Chinese supply
    arrives through other countries: its fleet at the end of 2025 was more than one and a half
    times the panels it imported directly from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

geoBoundaries divides the country into its two entities and Brčko District, so the holdout is
a whole entity: **the Federation of Bosnia and Herzegovina**, 200 cells, 33 of the country's
88 dissolved positives of 400 m&sup2; and up (37.5%), chosen by `pick_val_region.py` from the
label map before training; Republika Srpska, with 55, is never the holdout.

| Both at pixel precision about 0.63 | Local `v74r_resnet50_bosnia_herzegovina` epoch 23 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.004 |
| Pixel precision | 0.625 | 0.646 |
| Recall, mapped outlines of 500 m&sup2; and up (of 101) | 0.861 | 0.861 |
| of 1,000 m&sup2; and up (of 96) | 0.885 | 0.885 |
| of 500 to 1,000 m&sup2; (of 5) | 0.400 | 0.400 |
| Pixel IoU | 0.585 | **0.613** |

The general model stays more precise than the local one even at its lowest threshold, 0.004,
so both are compared there, which favours the local model's recall. Both find the same 87 of
101 held-out outlines, and the general model is ahead on pixel IoU by 0.028, more than the
0.01 rule, so it ships, at 0.004. Over 150 random cells holding no training chip
(14,109 km&sup2;) it draws 54.4 unmapped objects per 1,000 km&sup2; against the local model's
40.8, within the guard's limit of 62.2, so it stays. The decisions are recorded in
`results/bosnia_herzegovina_checkpoint_decision.json` and
`results/bosnia_herzegovina_wholecell_guard.json`.

## What the page holds

- **Verified** is 102 OpenStreetMap features: 88 installations of 400 m&sup2; and up hold
  326.4 MWp and 14 smaller ones 0.2 MWp. Best adds 61.2 MWp; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 44 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.9 to 1.3 times Best.
- By entity, the Federation holds 218.4 MWp and Republika Srpska 164.7; Brčko District has
  no solar the page can see.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,858 leads and 19 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 19 model outlines above 100,000 m&sup2; (5.7 km&sup2;, about a fifth of the
  area the model outlined), 12 in the Federation and 7 in Republika Srpska; the largest is
  1.6 km&sup2;. At the site density the page uses for parks they would come to roughly
  0.3 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 386 leads of 10,000 m&sup2; and up (10.5 km&sup2;), in JOSM.
- **Plausibility check**: both entities fail and Brčko District is suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

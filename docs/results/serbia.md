# Serbia: the solar parks, on the general model, a first iteration

Serbia was set up on 9 December 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. The localized ResNet-50 lost, so the page runs on the
general `v28`. It was published on 16 December 2026 as a **first iteration**: neither review
page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Serbia under Countries](../atlas-serbia.md).

## Headline

| | |
| --- | --- |
| Verified | **125.7 MWp** (90% 88 to 181) |
| Best estimate | **176.0 MWp** (90% 146 to 226) |
| Generation | 0.23 TWh/yr from Best (90% 0.19 to 0.30), 1,319 kWh/kWp |
| Grid | 782 imaged cells of 0.1&deg;, of the 901 that cover the country; 25 regions (the 24 districts and the City of Belgrade, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 1 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.1 |

!!! warning "A map of the solar parks"
    Serbia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 2.1 MWp rooftop and 173.9 MWp ground.
    OpenStreetMap holds only 73 solar features in Serbia, 45 of them 400 m&sup2; and up, so
    the share of the model's unmapped outlines that is real can barely be measured here, and
    the model's rooftop outlines, with almost nothing mapped on roofs to compare them with,
    are priced at close to nothing. 782 of the 901 cells that cover Serbia hold 1,000
    buildings or a mapped installation and were imaged.
    The energy regulator counts **195 MW** of solar plants at the end of 2025, all on the
    distribution grid ([AERS, annual report
    2025](https://www.aers.rs/media/Files/Izvestaji/Godisnji/Izvestaj%20Agencije%202025.pdf)),
    and the distribution operator's registers hold **182.5 MW** of prosumers on 15 December
    2026, households, businesses and public bodies producing for their own use, nearly all of
    it on roofs ([EDS](https://elektrodistribucija.rs/pdf/OSTALI_KP.pdf),
    [households](https://elektrodistribucija.rs/pdf/DOMACINSTVA.pdf)); neither says whether
    panel (DC) or inverter (AC) capacity. On the ground Best holds 173.9 MWp against the
    regulator's 195 MW of plants nine months before the window ends; the prosumers are almost
    all below the floor, so the page does not measure them. Panels imported from China from
    January 2017 to August 2026 come to **470 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), a ceiling on what was
    built since 2017; Serbia had about 12 MW before that (IRENA), and Best is 37% of
    the ceiling.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Mačva**: 35 cells, 7 of the country's 45 dissolved positives of 400 m&sup2;
and up (15.6%), chosen by `pick_val_region.py` from the label map before training; South
Bačka, with 15, is never the holdout.

| Both at pixel precision about 0.75 | Local `v73r_resnet50_serbia` epoch 7 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.1 |
| Pixel precision | 0.745 | 0.747 |
| Recall, mapped outlines of 500 m&sup2; and up (of 7, all of 1,000 m&sup2; and up) | 0.857 | **1.000** |
| Pixel IoU | 0.732 | 0.738 |

The general model reaches the local model's precision at threshold 0.1, so both are compared
there. It finds all seven held-out installations and the local model six, a difference of one
installation that is past the 0.02 rule, so the general model ships, at 0.1. With seven
installations the holdout is thin, and it decides little either way. Over 150 random cells
holding no training chip (13,613 km&sup2;) the general model at 0.1 draws 28.7 unmapped
objects per 1,000 km&sup2; against the local model's 19.3, within the guard's limit of 30.0,
so it stays. The decisions are recorded in `results/serbia_checkpoint_decision.json` and
`results/serbia_wholecell_guard.json`.

## What the page holds

- **Verified** is 73 OpenStreetMap features: 45 installations of 400 m&sup2; and up hold
  125.4 MWp and 28 smaller ones 0.2 MWp. Best adds 50.3 MWp; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 27 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.8 to 1.3 times Best.
- By district, South Bačka (60.1 MWp), Mačva (16.8), Srem (16.4), Braničevo (12.4) and Nišava
  (8.2) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 2,122 leads and 17 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 17 model outlines above 100,000 m&sup2; (3.0 km&sup2;, about a sixth of the
  area the model outlined), in 12 districts; the largest is 0.31 km&sup2;. At the site density
  the page uses for parks they would come to roughly 0.15 GWp if all were solar. None counts
  until mapped or judged.
- **Large installation review**: 220 leads of 10,000 m&sup2; and up (6.3 km&sup2;), in JOSM.
- **Plausibility check**: none of the 25 regions fails and all 25 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
- **Mapping**: with so little of Serbia mapped, every park traced from the leads both adds to
  Verified and gives the model's unmapped outlines a share to be priced at.

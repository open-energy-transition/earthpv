# Canada: the solar parks and largest roofs, a first iteration

Canada was set up on 11 December 2026 on the owner's own compose, as a member of the North
American set, under the rules every recent country follows: no calibration quadrats, no
register used to calibrate, the segmentation **localized** on Canada's own OpenStreetMap
labels and shipped only if it beats the general model on a held-out province, a tie going to
the localized one. The localized `v84r` won on pixel IoU. It was published on 16 December
2026 as a **first iteration**: neither review page has been judged yet, so every very large
model outline is still out of the total.

Interactive: [Canada under Countries](../atlas-canada.md).

## Headline

| | |
| --- | --- |
| Verified | **5,866.8 MWp** (90% 4,234 to 8,313) |
| Best estimate | **6,455.9 MWp** (90% 5,485 to 8,794) |
| Generation | 9.34 TWh/yr from Best (90% 7.94 to 12.73), 1,447 kWh/kWp |
| Grid | 2,154 imaged cells of 0.1&deg;, of the 168,652 that cover the country; every province and territory but Nunavut holds capacity |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 22 July 2026; a trimmed mean of up to 36 scenes per cell |
| Model | `v84r_resnet50_canada` epoch 35 at threshold 0.3 |

!!! warning "A map of the parks and the largest roofs, in panel capacity"
    Canada has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 5,493.4 MWp ground and 962.6 MWp
    rooftop. Statistics Canada counts **5,728.5 MW** of solar at the end of 2025, by
    province, systems below 100 kW included since 2024
    ([table 25-10-0022-01](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=2510002201)).
    It does not say whether that is panel or inverter capacity; its 2024 row matches Natural
    Resources Canada's 5.29 GW **inverter (AC)** figure, which the same report puts at
    7.35 GW of **panels (DC)**, 1.39 times as much
    ([IEA PVPS National Survey Report, Canada 2024](https://iea-pvps.org/wp-content/uploads/2025/12/IEA-PVPS-Task-1-NSR-Canada-2024.pdf)).
    Best is 113% of Statistics Canada's figure and about 81% of it in DC terms. About a third
    of the fleet (1.72 GW AC at the end of 2024) is distributed, much of it on roofs below
    the floor.

Over the 13 provinces and territories, Best and Statistics Canada rank them at Spearman 0.78.
Best is 1.24 times Statistics Canada's figure in Ontario and 1.02 times in Alberta, which
together hold more than 90% of both; it is well below it in Nova Scotia (0.13), Prince Edward Island
(0.30) and New Brunswick (0.33), where the fleet is mostly small systems, and well above it in
Quebec (4.9, 80.2 against 16.4 MW) and Manitoba (1.9, 75.0 against 40.1 MW), where almost all
of Best is model outlines nobody has mapped. None of these figures is ground truth for this
map.

Ember's record of panels exported from China to Canada since 2017 comes to 1,774 MWp, less
than a third of the fleet: most of Canada's panels come from Southeast Asia (Viet Nam,
Malaysia and Indonesia were 75% of the value imported in 2025, UN Comtrade), Chinese modules
carried duties from March 2021 to September 2026, and 2.26 GW was already built at the end of
2016. So it is no ceiling here, and the page says so.

## Localizing the detector

The holdout is **Alberta**: 214 cells, 70 of the country's 1,652 dissolved positives of
400 m&sup2; and up (4.2%), chosen by `pick_val_region.py` from the label map before training;
Ontario, with 1,488, is never the holdout. Many of Alberta's parks are mapped as many separate
outlines, so the holdout counts 1,891 mapped outlines of 500 m&sup2; and up.

| Both at pixel precision about 0.93 | Local `v84r_resnet50_canada` epoch 35 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.004 |
| Pixel precision | 0.926 | 0.928 |
| Recall, mapped outlines of 500 m&sup2; and up (of 1,891) | 0.996 | 0.994 |
| of 1,000 m&sup2; and up (of 371) | 0.989 | 0.984 |
| of 500 to 1,000 m&sup2; (of 1,520) | 0.998 | 0.995 |
| of 250 to 500 m&sup2; (of 358) | 0.992 | 0.966 |
| Pixel IoU | 0.840 | 0.824 |

| Both at threshold 0.3 | Local | General `v28` |
| --- | ---: | ---: |
| Pixel precision | 0.926 | 0.941 |
| Recall, mapped outlines of 500 m&sup2; and up (of 1,891) | 0.996 | 0.993 |
| Pixel IoU | 0.840 | 0.823 |

Recall ties within the 0.02 rule (1,884 against 1,879 of 1,891), and the localized model is
ahead on pixel IoU by 0.017, more than the 0.01 rule, so it ships at 0.3. Over 150 random
cells holding no training chip (13,132 km&sup2;) it draws 17.1 unmapped objects per
1,000 km&sup2; against the general model's 40.8, well within the whole-cell guard's limit of
62.2. The decisions are recorded in `results/canada_checkpoint_decision.json` and
`results/canada_wholecell_guard.json`.

## What the page holds

- **Verified** is 12,968 OpenStreetMap features: 1,661 installations of 400 m&sup2; and up
  hold 5,798.2 MWp and 11,307 smaller ones 68.6 MWp. Best adds 589.1 MWp; the per-cell floor
  (Verified plus whatever a person judged solar) lifts Best in 271 cells.
- By province, Ontario (3,591.7 MWp) and Alberta (2,399.5) hold 93% of Best; Quebec (80.2),
  Manitoba (75.0), British Columbia (56.7) and Saskatchewan (56.6) follow.
- **Imaged cells**: a cell is imaged if it holds 1,000 buildings or a hand-mapped solar site,
  2,154 of the 168,652 cells that cover the country; 95% of them lie south of 53.5&deg;N. The
  map opens on the south, from the Yukon to Newfoundland, and the north is a pan away. The
  boundary file draws about 176,000 islets; the page leaves those below 1 km&sup2; out of the
  outlines (`region_min_part_km2`), which changes the drawing only.
- **Solar thermal**: the page counts no CSP. The scan that checks the page's OSM file for
  solar thermal plants could not reach Overpass when the chain ran; the 99 solar thermal
  collectors the label filter found before training are not in that file.
- **Mapping leads**: 4,189 leads and 64 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 64 model outlines above 100,000 m&sup2; (16.7 km&sup2;, 11% of the area
  the model outlined), 37 of them in Manitoba and 15 in Alberta; the largest is
  1.0 km&sup2;. At the site density the page uses for parks they would come to roughly
  0.8 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 398 leads of 10,000 m&sup2; and up (10.1 km&sup2;), in JOSM.
- **Quebec and Manitoba**: Best is several times the mapped capacity there and above
  Statistics Canada's figure, from model outlines alone; the review pages will tell whether
  they are solar.
- **Plausibility check**: Alberta and Manitoba fail and Ontario, Saskatchewan, Prince Edward
  Island and the Northwest Territories are suspect, on the ground-to-rooftop ratio, which has
  little rooftop capacity to divide by where small systems are below the floor.
- **Solar thermal scan**: re-run `scripts/solar_thermal_plants.py --aoi canada` once Overpass
  answers.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

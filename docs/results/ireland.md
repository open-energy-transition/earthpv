# Ireland: the solar farms and the largest roofs, a first iteration

Ireland was set up on 9 December 2026 as part of the second wave of the Europe-wide build,
under the rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region, a tie going to the localized one. The two
tied, so the page runs on the localized `v72r`. It was published on 11 December 2026 as a
**first iteration**: neither review page has been judged yet, so every very large model
outline is still out of the total. The atlas covers the Republic of Ireland; Northern Ireland
is in the United Kingdom's.

Interactive: [Ireland under Countries](../atlas-ireland.md).

## Headline

| | |
| --- | --- |
| Verified | **1,162.5 MWp** (90% 824 to 1,663) |
| Best estimate | **1,258.0 MWp** (90% 1,049 to 1,764) |
| Generation | 1.32 TWh/yr from Best (90% 1.10 to 1.86), 1,053 kWh/kWp |
| Grid | 907 imaged cells of 0.1&deg;, of the 1,024 that cover the country; 26 regions (the counties, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 13 July 2026 |
| Model | `v72r_resnet50_ireland` epoch 4 at threshold 0.3 |

!!! warning "A map of the solar farms and the largest roofs"
    Ireland has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 74.2 MWp rooftop and 1,183.8 MWp ground.
    907 of the 1,024 cells that cover Ireland hold 1,000 buildings or a mapped installation and
    were imaged. The national energy authority counts **2.09 GW** of solar PV at the end of
    2025, rooftop systems and solar farms, as inverter (AC) capacity ([SEAI, 10 July
    2026](https://www.seai.ie/sites/default/files/2026-07/First_Look_Energy_Supply_and_Security_of_Supply_2025.pdf)),
    nine months before the imagery window ends, so Best is about three fifths of it. The solar
    industry association counts **2.7 GW** connected at the end of May 2026, from the
    distribution operator's data: 1.59 GW utility-scale, 0.82 GW microgeneration (household
    rooftops) and 0.18 GW non-exporting autoproduction ([Solar
    Ireland](https://solarireland.ie/sites/default/files/2026-06/ScaleOfSolarReport2026_1.pdf)),
    against Best's 1,183.8 MWp on the ground: some of the newer farms are among the model
    outlines still waiting for review (below), and the household rooftops are almost all below
    the floor. Panels imported from China from January 2017 to August 2026 come to **1,925 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Ireland's Chinese supply arrives through other European
    countries: its fleet at the end of 2025 was one and a half times the panels it imported
    directly from China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 20 parks as planned (about 668 MWp had they been built) and 6 parks as under
construction (135 MWp of outline, 34 MWp of it showing panels on Sentinel-2) in Ireland. The
first build counted every one mapped with a solar source tag as built. Since 17 December 2026 a
planned or disused park is left out and one under construction counts only for the share of its
outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 1,312.2 to 1,162.5 MWp and Best from
1,403.0 to 1,258.0 MWp. The map draws the planned parks with a dotted outline and the parks
under construction with a dashed one.

## Localizing the detector

The holdout is **Cork**: 92 cells, 24 of the country's 210 dissolved positives of
400 m&sup2; and up (11.4%), chosen by `pick_val_region.py` from the label map before training;
Dublin, with 66, is never the holdout.

| Both at pixel precision 0.92 | Local `v72r_resnet50_ireland` epoch 4 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.3 | 0.05 |
| Pixel precision | 0.921 | 0.923 |
| Recall, mapped outlines of 500 m&sup2; and up (of 2,241) | 0.992 | 0.996 |
| of 1,000 m&sup2; and up (of 839) | 0.993 | 0.998 |
| of 500 to 1,000 m&sup2; (of 1,402) | 0.992 | 0.995 |
| Pixel IoU | 0.860 | 0.862 |

Ireland's farms are mapped in OpenStreetMap as many separate blocks of panels: 3,968
outlines of 500 m&sup2; and up nationwide against 210 dissolved installations of 400 m&sup2;
and up. The 2,241 are therefore outlines, nearly all of them blocks of the holdout's 24
dissolved installations, not 2,241 installations. Both models find nearly all of them at the
same pixel precision; the 9 outlines between them are inside the 0.02 rule, so the localized
model ships, at 0.3. The decision is recorded in `results/ireland_checkpoint_decision.json`.

## What the page holds

- **Verified** is 14,992 OpenStreetMap features: 203 installations of 400 m&sup2; and up hold
  1,131.9 MWp and 14,789 smaller ones, about 2 kWp each, 30.6 MWp. Best adds 95.5 MWp; the
  per-cell floor (Verified plus whatever a person judged solar) lifts Best in 70 cells.
- Farms are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.83 to 1.4 times Best.
- By county, Meath (249.3 MWp), Kildare (227.6), Wexford (169.9), Dublin (154.6), Westmeath
  (134.1) and Cork (118.6) lead; no official figure is published by
  county.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 665 leads and 50 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 50 model outlines above 100,000 m&sup2; (16.3 km&sup2;, about a third of
  the area the model outlined), spread over 15 counties, 11 of them in Cork. At the site density the page uses for parks they would come to roughly 0.8 GWp if all
  were solar. None counts until mapped or judged.
- **Large installation review**: 48 leads of 10,000 m&sup2; and up (2.5 km&sup2;), in JOSM.
- **Plausibility check**: 6 of the 26 counties fail and 9 are suspect, on the
  ground-to-rooftop ratio, which has little rooftop capacity to divide by here; the six that
  fail (Meath, Kildare, Wexford, Westmeath, Dublin, Cork) hold the largest mapped farms.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

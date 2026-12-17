# Romania: the solar parks and the largest roofs, a first iteration

Romania was set up on 25 November 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region, a tie going to the localized one. The localized `v59r`
won on pixel IoU. It was published on 12 December 2026 as a **first iteration**: neither
review page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Romania under Countries](../atlas-romania.md).

## Headline

| | |
| --- | --- |
| Verified | **2,999.8 MWp** (90% 2,091 to 4,338) |
| Best estimate | **3,315.0 MWp** (90% 2,805 to 4,585) |
| Generation | 4.32 TWh/yr from Best (90% 3.66 to 5.98), 1,304 kWh/kWp |
| Grid | 2,333 imaged cells of 0.1&deg;, of the 2,798 that cover the country; 42 regions (the 41 counties and Bucharest, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 5 August 2026 |
| Model | `v59r_resnet50_romania` epoch 18 at threshold 0.3 |

!!! warning "A map of the solar parks and the largest roofs"
    Romania has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 19.7 MWp rooftop and 3,295.3 MWp ground.
    2,333 of the 2,798 cells that cover Romania hold 1,000 buildings or a mapped installation
    and were imaged. The transmission operator counts **4.6 GW** of licensed solar plants on 1
    October 2026 and the energy regulator **4.4 GW** of prosumers on 30 September 2026,
    households and businesses producing for their own use, nearly all of it rooftop solar:
    **9.0 GW** together, at the end of the imagery window ([Transelectrica, 1 October
    2026](https://www.transelectrica.ro/documents/10179/45094/7productie23.xls/4ed0d546-a1b7-4bde-a25f-656057902e3d);
    [ANRE, September
    2026](https://anre.ro/wp-content/uploads/2026/11/situatie-prosumatori_septembrie_2026.pdf)),
    in MW without saying whether panel (DC) or inverter (AC) capacity. Best is about 37% of
    the total. On the ground Best holds 3.3 GWp against the 4.6 GW licensed: how many of the
    newest parks are among the model outlines still waiting for review (below) is what that
    review will tell. The prosumers' 4.4 GW is almost all below the floor, so the page does not
    measure it. Panels imported from China from March 2017 to August 2026 come to **4,022 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Romania's Chinese supply arrives through other EU countries:
    its fleet in September 2026 was more than twice the panels it imported directly from China
    since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 1 park as planned (under 1 MWp had it been built) and 3 parks as under
construction (158 MWp of outline, 156 MWp of it showing panels on Sentinel-2) in Romania. The
first build counted every one mapped with a solar source tag as built. Since 17 December 2026 a
planned or disused park is left out and one under construction counts only for the share of its
outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 3,002.8 to 2,999.8 MWp and Best from
3,318.0 to 3,315.0 MWp. The map draws the planned parks with a dotted outline and the parks
under construction with a dashed one.

## Localizing the detector

The holdout is **Timiș**: 89 cells, 46 of the country's 662 dissolved positives of
400 m&sup2; and up (6.9%), chosen by `pick_val_region.py` from the label map before training;
Dolj, with 61, is never the holdout.

| Both at pixel precision about 0.80 | Local `v59r_resnet50_romania` epoch 18 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.004 | 0.98 |
| Pixel precision | 0.808 | 0.792 |
| Recall, mapped outlines of 500 m&sup2; and up (of 167) | 0.976 | 0.964 |
| of 1,000 m&sup2; and up (of 66) | 0.939 | 0.924 |
| of 500 to 1,000 m&sup2; (of 101) | 1.000 | 1.000 |
| Pixel IoU | 0.765 | 0.745 |

The general model never reaches the precision the local one has at 0.3 (0.84), so both are
compared at the general model's best, 0.79. Recall ties within the 0.02 rule (163 against 161
of 167), and the localized model is ahead on pixel IoU by 0.020, more than the 0.01 rule, so
it ships, at its own 0.3 (pixel precision 0.84, IoU 0.78). Over 150 random cells holding no
training chip (13,369 km&sup2;) it draws 26.0 unmapped objects per 1,000 km&sup2; against the
general model's 27.4, so the whole-cell guard keeps it. The decisions are recorded in
`results/romania_checkpoint_decision.json` and `results/romania_wholecell_guard.json`.

## What the page holds

- **Verified** is 1,090 OpenStreetMap features: 665 installations of 400 m&sup2; and up hold
  2,994.9 MWp and 425 smaller ones 4.9 MWp. Best adds 315.2 MWp; the per-cell floor
  (Verified plus whatever a person judged solar) lifts Best in 315 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.85 to 1.4 times Best.
- By county, Giurgiu (515.0 MWp), Olt (172.4), Călărași (171.2), Dolj (166.3), Mureș (156.4)
  and Prahova (156.2) lead; the regulator publishes prosumers by county (on the page), the
  licensed plants only nationally.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 6,418 leads and 117 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 117 model outlines above 100,000 m&sup2; (42.3 km&sup2;, about a third of
  the area the model outlined), in 30 counties, most in Dolj, Dâmbovița and Vâlcea; the
  largest is 3.3 km&sup2;. At the site density the page uses for parks they would come to
  roughly 2.1 GWp if all were solar. None counts until mapped or judged.
- **Large installation review**: 641 leads of 10,000 m&sup2; and up (19.6 km&sup2;), in JOSM.
- **Plausibility check**: 17 of the 42 regions fail and 24 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here; the
  counties that fail hold the largest mapped parks, Giurgiu first.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

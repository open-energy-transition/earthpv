# Kosovo: the solar parks, on the general model, a first iteration

Kosovo was set up on 9 December 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation to be
**localized** on the country's own OpenStreetMap labels. OpenStreetMap maps too little solar
here for that: no district holds enough mapped installations to be held out, so no localized
model was trained, and the page runs on the general `v28` at 0.3, the setting of the lead files
the project owner checked before publishing. It was published on 17 December 2026 as a **first
iteration**, without two mapped parks whose names mark them as planned (below).

Interactive: [Kosovo under Countries](../atlas-kosovo.md).

## Headline

| | |
| --- | --- |
| Verified | **13.9 MWp** (90% 10 to 20) |
| Best estimate | **22.2 MWp** (90% 15 to 34) |
| Generation | 0.032 TWh/yr from Best (90% 0.022 to 0.048), 1,432 kWh/kWp |
| Grid | 106 imaged cells of 0.1&deg;, of the 122 that cover the country; 7 districts (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 29 July 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.3 |

!!! warning "A map of the solar parks"
    Kosovo has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 0.8 MWp rooftop and 21.4 MWp ground.
    OpenStreetMap holds only 18 counted solar features in Kosovo, 13 of them 400 m&sup2; and
    up, so the share of the model's unmapped outlines that is real can barely be measured here.
    106 of the 122 cells that cover Kosovo hold 1,000 buildings or a mapped installation and
    were imaged.
    The energy regulator's annual report for 2025 lists **14 solar plants of 35.5 MW** at the
    end of the year, 14.0 MW from before 2025 and 21.5 MW that entered commercial operation in
    2025 ([ERO, annual report
    2025](https://ero-ks.org/zrre/sites/default/files/Publikimet/Raportet%20Vjetor/Raporti%20vjetor%202025.pdf),
    Tab. 6.5; the sum is ours, the table gives no solar subtotal); prosumers come on top, 11.1
    MW authorized in 2025 alone, with no total in place published. It does not say whether
    panel (DC) or inverter (AC) capacity. On the ground Best holds 21.4 MWp against those
    35.5 MW nine months before the window ends. Ember's data on panels exported from China
    has no entry for Kosovo, so the page shows no import figure.

None of these figures is ground truth for this map.

## Two planned parks left out

Two `power=plant` outlines in Kosovo are named as planned projects: way 1211804964,
"Solar4Kosovo 1 PV - planned" (operator KEK, Obiliq, 2.67 km&sup2;), and way 1362823334,
"Parku Solar 100MW - Planned" (near Gjakova, 1.25 km&sup2;). Their tags say built, so the label
pull counted them; the ground screen (`screen_osm_ground_perimeters.py`) finds no PV-like pixel
in either (fully imaged, `det_frac` and `p_max` both 0.0), and the regulator lists no plant
above 6 MW. Counted, they would have put about 196 MWp into Verified, 209.8 MWp against the
regulator's 35.5 MW. The project owner decided on 17 December 2026 that they are planned, and
the same day made the rule general: parks OpenStreetMap tags as planned are not counted on any
atlas, and parks under construction count only where Sentinel-2 shows panels
([Planned and under-construction parks](../methods/osm-lifecycle.md)). Kosovo's two are named,
not tagged, as planned, so the decision is recorded in `configs/osm_lifecycle_overrides.yaml`.
The map draws both with a dotted outline. This is not a claim that the projects do not exist:
once mappers retag them, or they are built, the entry can go.

## No localized detector

`pick_val_region.py` found no district that qualifies as a holdout (Prishtina 8, Peja 3, Gjilan
2 and Gjakova 2 dissolved positives). Without a holdout no localized model can be trained and
compared, so the released `v28` runs as it shipped in Serbia, Bosnia and Herzegovina and North
Macedonia, at its default threshold of 0.3, and nothing measures how many of Kosovo's
installations it misses. `results/kosovo_checkpoint_decision.json` records this
(`winner: general_only`), and the page's quality checklist shows the localized model as not yet
done.

## What the page holds

- **Verified** is 18 OpenStreetMap features from a pull of 17 December 2026: 13 installations
  of 400 m&sup2; and up hold 13.8 MWp and 5 smaller ones close to nothing. Best adds 8.3 MWp;
  the per-cell floor (Verified plus whatever a person judged solar) lifts Best in 6 cells.
- By district, Gjakova (5.7 MWp), Peja (4.5), Ferizaj (4.5) and Mitrovica (2.6) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 500 leads and no blobs, none confirmed yet; the page links the lead file,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`,
  without the two planned outlines.

## Open

- **Blob review**: the model drew no outline above 100,000 m&sup2; here.
- **Large installation review**: 33 leads of 10,000 m&sup2; and up, in JOSM.
- **Plausibility check**: none of the 7 districts fails and all 7 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
- **Planned parks**: retag the two outlines in OpenStreetMap as `proposed:power=plant` (or
  re-screen once built), then drop their entries from `configs/osm_lifecycle_overrides.yaml`.

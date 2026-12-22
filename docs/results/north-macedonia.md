# North Macedonia: the solar parks, on the general model, a first iteration

North Macedonia was set up on 9 December 2026 as part of the Europe-wide build, under the
rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region and then passes the whole-cell guard. The
localized ResNet-50 tied on the holdout but failed the guard, so the page runs on the general
`v28`. It was published on 16 December 2026 as a **first iteration**: neither review page has
been judged yet, so every very large model outline is still out of the total.

Interactive: [North Macedonia under Countries](../atlas-north-macedonia.md).

## Headline

| | |
| --- | --- |
| Verified | **223.3 MWp** (90% 155 to 324) |
| Best estimate | **268.4 MWp** (90% 228 to 346) |
| Generation | 0.39 TWh/yr from Best (90% 0.33 to 0.50), 1,447 kWh/kWp |
| Grid | 150 imaged cells of 0.1&deg;, of the 280 that cover the country; 8 regions (the statistical regions) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 2 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.98 |

!!! warning "A map of the solar parks"
    North Macedonia has **no calibration quadrats**, so there is no `roofclf` half and no
    instrument below the 400 m&sup2; segmentation floor. Best is 0.1 MWp rooftop and 268.3
    MWp ground: OpenStreetMap holds almost no rooftop solar here, so the model's rooftop
    outlines have nothing to be priced against and count for close to nothing. 150 of the 280
    cells that cover the country hold 1,000 buildings or a mapped installation and were
    imaged.
    The energy regulator counts **963 MW** of solar plants at the end of 2025, 1,458 of them,
    115 MW of it added during 2025, and **33 MW** of prosumers separately, households and
    businesses producing for their own use ([ERC, annual report
    2025](https://www.erc.org.mk/odluki/32026.04.28%20-%20RKE%20GI%202025.pdf)), in MW without
    saying whether panel (DC) or inverter (AC) capacity. Best is about 28% of the plants, nine
    months before the imagery window ends. The plants average well under a megawatt, a size
    often built on roofs, which the model sees only in part; parks nobody has mapped yet may be
    among the model outlines still waiting for review (below), or in cells that were not
    imaged. Panels imported from China from March 2017 to August 2026 come to **264 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: most of North Macedonia's Chinese supply arrives through other
    countries: its fleet at the end of 2025 was nearly four times the panels it imported
    directly from China since 2017.

None of these figures is ground truth for this map.

## The regions

geoBoundaries' ADM1 layer for North Macedonia holds only two of the eight statistical regions
(East and Northeast, about a third of the country). The regions on this page are the eight
statistical regions dissolved from OpenStreetMap's 80 municipalities by the region digit of
their ISO 3166-2 code (MK-1xx Vardar to MK-8xx Skopje); they agree with OpenStreetMap's own
region polygons where it has them. The fix was made before any imagery was composed.

## Localizing the detector

The holdout is **Northeast**: 8 cells, 17 of the country's 78 dissolved positives of
400 m&sup2; and up (21.8%), chosen by `pick_val_region.py` from the label map before training;
Vardar, with 21, is never the holdout.

| Both at pixel precision about 0.64 | Local `v76r_resnet50_north_macedonia` epoch 10 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.2 | 0.98 |
| Pixel precision | 0.650 | 0.644 |
| Recall, mapped outlines of 500 m&sup2; and up (of 104, all of 1,000 m&sup2; and up) | 0.942 | 0.933 |
| Pixel IoU | 0.644 | 0.639 |

The general model never reaches the precision the local one has at 0.3, so both are compared
at the general model's best, 0.64. Recall ties within the 0.02 rule (98 against 97 of 104) and
so does pixel IoU, and a tie goes to the localized model, at its own 0.3. Over the 95 cells
holding no training chip (8,943 km&sup2;, every such cell imaged) the localized model at 0.3
draws 107.5 unmapped objects per 1,000 km&sup2; against the general model's 68.8 at 0.98,
above the guard's limit of 104.2, so the general model ships instead, at 0.98. The decisions
are recorded in `results/north_macedonia_checkpoint_decision.json` and
`results/north_macedonia_wholecell_guard.json`.

## What the page holds

- **Verified** is 85 OpenStreetMap features: 78 installations of 400 m&sup2; and up hold
  223.3 MWp and 7 smaller ones 0.1 MWp. Best adds 45.1 MWp; the per-cell floor (Verified plus
  whatever a person judged solar) lifts Best in 29 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, which is
  why the 90% range runs from 0.85 to 1.3 times Best.
- By region, Southwest (89.5 MWp), Vardar (48.0), Northeast (43.1), Pelagonia (34.0) and East
  (25.6) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,007 leads and 26 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 26 model outlines above 100,000 m&sup2; (5.2 km&sup2;, about 30% of the
  area the model outlined), most in East, Southeast and Vardar; the largest is 0.79 km&sup2;.
  At the site density the page uses for parks they would come to roughly 0.26 GWp if all were
  solar. None counts until mapped or judged.
- **Large installation review**: 193 leads of 10,000 m&sup2; and up (5.8 km&sup2;), in JOSM.
- **Plausibility check**: none of the 8 regions fails and all 8 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

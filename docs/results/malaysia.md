# Malaysia: a first-iteration Bronze atlas from the seasia campaign, with an open plausibility finding

Malaysia was set up on 22 December 2026 as part of the Southeast Asia campaign
(`configs/combined/seasia.yaml`), composed and run on the project machine from 22 to 27
December 2026, under the rules every recent country follows: no calibration quadrats, no
register used. It is published as a **first iteration**: the segmentation was localized on
Malaysia's own OpenStreetMap labels, but neither review page has been judged by people yet,
so the atlas shows **Bronze**.

Interactive: [Malaysia under Countries](../atlas-malaysia.md).

## Headline

| | |
| --- | --- |
| Verified | **1,762.5 MWp** (491 OpenStreetMap features: 196 of 400 m² and up hold 1,757.4 MWp, 295 smaller ones 5.1 MWp) |
| Best estimate | **1,924.2 MWp** (90% 1,638 to 2,657) |
| Grid | 1,221 of the 2,805 cells of 0.1° that cover the country imaged (the rest hold fewer than 1,000 buildings and no mapped installation) |
| Imagery | Sentinel-2 L2A, March to September 2026 |
| Model | localized ResNet-50 `v91r_resnet50_malaysia` epoch 42 at threshold 0.1 |

!!! warning "Read the plausibility finding before quoting Best"
    `check-density` **fails 6 of the 14 regions it checked and flags 7 more as suspect**
    (`data/predictions/malaysia/density/plausibility.csv`): in Perak, Kedah, Selangor,
    Pahang, Kelantan and Johor the ground-mount estimate is 3 to 63 times the rooftop
    estimate, with single cells holding 27 to 59% of a region's total — the signature of
    false sheets on open ground (plantation rows and clearings read like panels at 10 m).
    Best is 1,778.0 MWp ground-mount against 146.1 MWp rooftop, so **much of Best may be
    false detections, not a floor**. Verified (hand-mapped OSM alone, 1,762.5 MWp) does not
    carry this risk. Treat Best in those regions as an upper-bound lead list until people
    judge the review pages. No CSP plants were found.

!!! warning "What this page does not measure"
    Malaysia has **no calibration quadrats** and no register, so there is no `roofclf` half
    and no instrument below the 400 m² segmentation floor: rooftop systems smaller than that
    are **not measured**. The blob and large installation review pages are drawn but **not
    yet judged by people** (2,279 leads and 61 blobs of 3,282 candidates are published for
    mappers). None of these figures is ground truth for this map.

## Localizing the detector

Done, and the ship rule turned twice, as in Singapore. The holdout was chosen from the label
map before any training by `pick_val_region.py`: **Penang**, 7 cells, 23 of the country's 156
dissolved positives of 400 m² and up (14.7%); Selangor, with 25, is never the holdout. On the
holdout chips the general model v28 won, so the chip decision picked v28 at 0.3 — and the
whole-cell guard reversed it: the **localized v91r epoch 42 at 0.1 ships**
(`results/malaysia_checkpoint_decision.json` and the `decide`/`wholecell` markers record both
turns). The guard confirms the model does not over-draw on whole cells *at the country
level*; it does not clear the regional plausibility failures above, which are about where the
detections land, not how many.

## What the page holds

- **Verified** is the 491 hand-mapped OpenStreetMap features alone, 1,762.5 MWp — mostly large
  ground-mounted parks (1,757.4 MWp in features of 400 m² and up). Best adds the model's
  recall-corrected outlines and is floored per cell at Verified; the floor lifts Best in 81 of
  the 1,221 cells. Best splits 146.1 MWp rooftop and 1,778.0 MWp ground — read the warning
  above before quoting the ground half.
- The composition chart and the per-cell table are on the page; the cell table, its CSV and
  GeoParquet stop at the 0.1° grid. Lead and polygon files are on the GitHub releases
  (`pv-new-leads-2026-11-02`, `pv-polygons-2026-11-11`), linked from the page.

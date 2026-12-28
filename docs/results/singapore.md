# Singapore: a first-iteration Bronze atlas from the seasia campaign

Singapore was set up on 22 December 2026 as the first country of the Southeast Asia campaign
(`configs/combined/seasia.yaml`), composed and run on the project machine from 22 to 24
December 2026, under the rules every recent country follows: no calibration quadrats, no
register used. It is published as a **first iteration**: the segmentation was localized on
Singapore's own OpenStreetMap labels, but neither review page has been judged by people yet,
so the atlas shows **Bronze**.

Interactive: [Singapore under Countries](../atlas-singapore.md).

## Headline

| | |
| --- | --- |
| Verified | **166.7 MWp** (294 OpenStreetMap features: 251 of 400 m² and up hold 165.3 MWp, 43 smaller ones 1.3 MWp) |
| Best estimate | **189.5 MWp** (90% 170 to 231) |
| Grid | all 12 cells of 0.1° that cover the country imaged; 4 of its 5 regions (geoBoundaries ADM1) hold capacity, all pass the plausibility gate (`check-density` rc=0) |
| Imagery | Sentinel-2 L2A, March to September 2026 |
| Model | localized ResNet-50 `v88r_resnet50_singapore` epoch 29 at threshold 0.1 |

!!! warning "What this page does not measure"
    Singapore has **no calibration quadrats** and no register, so there is no `roofclf` half
    and no instrument below the 400 m² segmentation floor: rooftop systems smaller than that
    are **not measured**, and every figure is a floor for the small half. The blob and large
    installation review pages are drawn but **not yet judged by people** (600 leads and 3
    blobs of 838 candidates are published for mappers). No CSP plants were found. None of
    these figures is ground truth for this map.

## Localizing the detector

Done, and the ship rule turned twice. The holdout was chosen from the label map before any
training by `pick_val_region.py`: **EAST REGION**, 1 cell, 26 of the country's 249 dissolved
positives of 400 m² and up (10.4%); WEST REGION, with 192, is never the holdout. On the
holdout chips the general model v28 beat the localized one (recall over installations of
500 m² and up lower by 0.50), so the chip decision picked v28 at 0.3 — and the whole-cell
guard then reversed it: over random cells away from the training chips v28 drew too many
unmapped objects, so the **localized v88r epoch 29 at 0.1 ships** (`results/singapore_checkpoint_decision.json`
and the `decide`/`wholecell` markers record both turns).

## What the page holds

- **Verified** is the 294 hand-mapped OpenStreetMap features alone, 166.7 MWp. Best adds the
  model's recall-corrected outlines and is floored per cell at Verified; the floor lifts Best
  in 5 of the 12 cells. Best splits 131.7 MWp rooftop and 57.8 MWp ground.
- The composition chart and the per-cell table are on the page; the cell table, its CSV and
  GeoParquet stop at the 0.1° grid. Lead and polygon files are on the GitHub releases
  (`pv-new-leads-2026-11-02`, `pv-polygons-2026-11-11`), linked from the page.

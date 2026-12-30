# Ukraine: a first-iteration Bronze atlas, published per 0.1° cell only

Ukraine was set up on 17 December 2026 as a wave-2 member of the Europe campaign
(`configs/combined/europe.yaml`), composed and run on the project machine from 17 to 24
December 2026, under the rules every recent country follows: no calibration quadrats, no
register used. It is published as a **first iteration**: the segmentation was localized on
Ukraine's own OpenStreetMap labels, but neither review page has been judged by people yet,
so the atlas shows **Bronze**.

**Cells-only publication (owner, 2026-12-17).** For this country the atlas publishes no
mapping leads, no outlines and no location of any single installation: the map, its CSV and
GeoParquet stop at the 0.1° grid cell, and the national and regional totals. The lead,
outline and calibration-area releases refuse the AOI (`publish_cells_only` in
`configs/atlas/ukraine.yaml`), the page carries no Propose control, no pose survey, no data
release, no live OpenStreetMap overlay and no Overpass query, and the solar farm and large
installation review pages stay local. Crimea and Sevastopol are part of the AOI (owner rule,
every map).

Interactive: [Ukraine under Countries](../atlas-ukraine.md), and as a member of
[EuropePV](../atlas-europe.md).

## Headline

| | |
| --- | --- |
| Verified | **3,977.0 MWp** (90% 2,778 to 5,742) — 4,296 hand-mapped OpenStreetMap features: 693 of 400 m² and up hold 3,952.9 MWp, 3,603 smaller ones 24.0 MWp |
| Best estimate | **4,299.2 MWp** (90% 3,597 to 6,087) |
| Grid | 5,745 cells of 0.1° on the global lattice; 27 regions (geoBoundaries ADM1) hold capacity, all pass the plausibility gate |
| Imagery | Sentinel-2 L2A, May to September 2026 (median scene 1 August 2026) |
| Model | localized ResNet-50 `v86r_resnet50_ukraine` epoch 12 at threshold 0.1 |

!!! warning "What this page does not measure"
    Ukraine has **no calibration quadrats** and no register, so there is no `roofclf` half
    and no instrument below the 400 m² segmentation floor: rooftop systems smaller than that
    are **not measured**, and every figure is a floor for the small half. The blob and large
    installation review pages are drawn (170 and 453 outlines queued) but **not yet judged by
    people**, and by the owner's cells-only rule their leads are not published. No CSP plants
    were found (the OSM pull was checked). Two parks OSM tags as planned (38.2 MWp if built)
    are not counted; two under construction (21.9 MWp of outline) count only where the model
    lights them up, which here is nowhere. **What stands, not what generates:** the imagery
    shows panels visible in the compose window, in every region including the territories
    under occupation — a damaged plant whose panels are still in place reads as installed,
    and the page cannot say what is connected to the grid. None of these figures is ground
    truth for this map.

## Localizing the detector

Done, under the ship rule. The holdout was chosen from the label map before any training by
`pick_val_region.py`: **Dnipropetrovsk Oblast**, 333 cells, 55 of the country's 524
dissolved positives of 400 m² and up (10.5%); the largest region (Ivano-Frankivsk Oblast,
63) is never the holdout. `pick_checkpoint_by_recall` chose epoch 12 on the val chips
(recall over installations of 400 m² and up 0.996 against the reference's 0.988, confirmed
0.982 against 0.982 on the other half), and the whole-cell guard then set the shipping
threshold to 0.1: over random whole cells away from the training chips the shipped model
draws 5.4 unmapped objects per 1,000 km² against the general model's 20.8, within the limit
of 32.2 (`results/ukraine_wholecell_guard.json`, verdict *kept*). Against the general v28
on the held-out oblast the localized model wins (`results/ukraine_checkpoint_decision.json`):
recall over installations of 500 m² and up tied (0.9906, +0.005) and pixel IoU ahead by
0.076 (0.7608), so the **localized v86r epoch 12 at 0.1 ships**.

## What the page holds

- **Verified** is the 4,296 hand-mapped OpenStreetMap features alone, 3,977.0 MWp, as of the
  16 December 2026 pull. Best adds the model's recall-corrected outlines — 2,839.4 MWp of
  ground-mount and 1.4 MWp of rooftop outside any roofclf domain — and is floored per cell
  at Verified; the floor lifts Best in 322 of the 5,745 cells. OSM and the recall-corrected
  total are combined, not added: the model's total already stands in for the mapped
  installations it missed.
- 175 of the model's 3,371 candidates above the 100,000 m² merge cap (34.9% of candidate
  area) stay out of capacity until mapped or judged; 180 OSM-verified oversize outlines
  (62.5 km²) are exempted and counted from the map.
- The composition chart, the per-cell table and the 27-region chart are on the page; the
  cell table, its CSV and GeoParquet stop at the 0.1° grid. The largest regions by Best:
  Dnipropetrovsk 534.4 MWp, Mykolaiv 480.8, Odessa 420.5, the Autonomous Republic of Crimea
  391.7, Lviv 354.5.
- No Ember import bar and no official-figures chart are shown (owner, 2026-12-29): the
  fleet-vs-imports question for Ukraine is not researched here.

## EuropePV

Ukraine joins [EuropePV](../atlas-europe.md) as a member (ISO UA) from 29 December 2026 —
the first member that is not a PyPSA-Eur country. Its control rebuild reproduces its own
page exactly (Verified 3,977.0, Best 4,299.2 MWp), 2.7 MWp detected beyond the border is
left out, and its 4,296.5 MWp join the continental total on both the 0.1° lattice and
PyPSA-Eur's atlite cutout. By the cells-only rule it contributes no leads to the joint
`europe_pv_leads.geojson`; the campaign banner lists it with zero leads to check.

The released file of located installations leaves Ukraine out, and the European page's live
OpenStreetMap layer and Overpass query skip it: for this country only the 0.1° cell capacity
is published.

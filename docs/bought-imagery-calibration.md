# Calibration data from bought imagery

!!! note "PROPOSED (2026-11-27, Pakistan added 2026-12-03)"

    Nothing has been bought and nothing below is built. Prices are UP42's catalogue prices
    as printed on 2026-11-27. Whether the archive holds a clear capture over each area
    inside the compose window has not been checked. Airbus's and Planet's licences were read
    in full; Vantor's and the licences UP42 shows per product were not. The Pakistan section's
    sample sizes were measured on 2026-12-03 from the mapped calibration areas, which were
    chosen by hand, so they are indicative.

!!! tip "Recommended: the OpenStreetMap way"

    The default way to make calibration data is to map it in OpenStreetMap: volunteers trace
    every panel inside a calibration area from the imagery their editor offers (Esri, Bing,
    Mapbox), following [the mapping protocol](calibration-mapping-protocol.md), and the
    [Map a calibration area](contribute/calibration-areas.md) guide. **Use it wherever it
    works.** Data in OpenStreetMap is easier to maintain: anyone can correct it, add the
    panels installed since, or remove the ones taken down; other mappers check it; everyone
    can reuse it; and EarthPV re-reads it with one Overpass query whenever an area is
    refreshed. Outlines traced from bought imagery live only in EarthPV's own files, only the
    buyer's people can see the imagery behind them, and nobody else can keep them current.

This page describes the alternative for places where the OpenStreetMap way cannot deliver:
**buy very-high-resolution archive imagery for just the places that need it, captured inside
the country's Sentinel-2 compose window, and have it mapped or judged by people the buyer
employs or contracts.** For very small regions the place to buy is
[UP42](https://up42.com/), whose catalogue bills an area by its own size, down to 0.1 to 5 km²
depending on the product. Nigeria's ten calibration candidates are the worked example for
calibration areas; [Pakistan](#pakistan-a-random-sample-for-the-level-below-400-m2) is the
worked example for a random sample that sets the level of the estimate below 400 m².

!!! warning "The licence must let EarthPV use the data and combine it with other data"

    Imagery is only worth buying for EarthPV if its licence allows everything EarthPV does
    with calibration data. Before ordering, check that the licence lets the buyer and EarthPV:

    1. use outlines and verdicts derived from the imagery in EarthPV's published estimates;
    2. combine them with other data: Sentinel-2, OpenStreetMap, building footprints,
       registers, other countries' calibration areas;
    3. train and evaluate EarthPV's models on them, whose weights are released openly;
    4. publish the derived outlines openly, under EarthPV's data licences.

    A licence that allows only internal use, or forbids using the data to improve other
    datasets, makes the purchase useless to EarthPV however cheap it is. See
    [Which licences qualify](#which-licences-qualify).

## When to use it

Only where the OpenStreetMap way cannot give a usable result:

- **The free imagery predates the composite.** Rule 1 certifies completeness only as of the
  mapping imagery's capture date, so an area mapped on imagery older than the compose window
  misses the newest arrays, and its precision and `base_rate` become lower bounds
  ([imagery dating](issues/calibration-imagery-dating.md)). Imagery bought from inside the
  window closes that gap, and its metadata fills `imagery_date` to the minute.
- **A sampled area fails the imagery gate.** The candidate sampler drops boxes whose Esri
  capture is too old. In Nigeria it rejected 31 draws (captures from 2019-01 to 2024-09) before
  ten passed, so the surviving set is conditioned on where Esri happens to be recent, the bias
  the stratified draw exists to prevent. A bought capture lets a rejected draw stay in.
- **The free imagery is too soft.** By eye, 30 of the 166 open calibration areas were too soft
  on Esri to map small arrays, at a nominal 0.31 to 0.34 m (review of 2026-11-08). A bought
  product states its off-nadir angle, sun elevation and cloud cover over the box before it is
  ordered.
- **A verdict needs more than Sentinel-2.** Since 2026-11-20 reviewers judge candidates on
  Sentinel-2 alone, and what 10 m pixels cannot settle stays unsure and out of capacity until
  someone maps it. A 30 or 50 cm capture of the candidate can settle it.
- **Nobody volunteers, but someone can pay.** A partner with staff but no mapping community can
  still produce complete areas.

## Nigeria's calibration areas

The ten candidate areas drawn for Nigeria, listed in the mapping order they had on the
[Nigeria atlas](atlas-nigeria.md) before 30 December, cover 28 km² and hold about 9,500
buildings. Two partly mapped squares added that day now come first there; they are not priced
here. Esri already passes the 12-month
gate on all ten, but the capture over eight of them predates the compose window (2025-11-01 to
2026-03-15) by 5.6 to 11.8 months. Buildings are VIDA footprints inside the box; the Esri date is
the oldest of centre and corners.

| # | area | state | box | buildings | Esri capture | before the window opens |
|---:|---|---|---|---:|---|---:|
| 1 | Ikeja | Lagos | 1 km | 1,231 | 2025-05-15 | 5.6 months |
| 2 | Ikorodu | Lagos | 1 km | 711 | 2024-11-30 | 11.0 months |
| 3 | Ado Odo/Ota | Ogun | 1 km | 2,291 | 2025-04-29 | 6.1 months |
| 4 | Ojo | Lagos | 1 km | 979 | 2024-11-06 | 11.8 months |
| 5 | Kware | Sokoto | 2 km | 2,053 | 2025-03-16 | 7.6 months |
| 6 | Kafur | Katsina | 2 km | 777 | 2025-04-15 | 6.6 months |
| 7 | Kibiya | Kano | 2 km | 565 | 2025-02-18 | 8.4 months |
| 8 | Ukwa West | Abia | 2 km | 464 | 2024-12-18 | 10.4 months |
| 9 | Bauchi | Bauchi | 2 km | 256 | 2025-12-21 | inside |
| 10 | Gombi | Adamawa | 2 km | 156 | 2025-12-11 | inside |
| | **total** | | **28 km²** | **9,483** | | |

### What the imagery costs

UP42 prices in credits (100 credits = €1, sold from €100). An area smaller than a product's
minimum is billed at the minimum. One capture per area; the margin adds 100 m around each box
for alignment and for arrays on the line. The four Lagos-area boxes lie 20 to 25 km apart, so
each area is its own order.

| product | resolution | credits per km² | minimum billed area | ten boxes (28 km²) | with 100 m margin (34.8 km²) |
|---|---|---:|---|---:|---:|
| Airbus Pléiades Neo (Display or Analytic) | 30 cm | 1,800 | 0.1 km² for scenes ready in 10 minutes; 5 km² for scenes delivered in 2 days | €504; €900 at the 5 km² minimum | €626; €900 |
| Vantor WorldView Legion or WorldView-3 | 30 cm | 2,200 | 1 km² | €616 | €766 |
| Airbus Pléiades | 50 cm | 1,000 | 0.1 km² or 1 km² | €280 | €348 |

**One 30 cm capture of all ten areas costs about €500 to €900.** For rooftop arrays of a few
panels, buy 30 cm; Pléiades Neo's "HD15" product is computed from the same 30 cm data, adds no
information to settle a verdict on, and is billed at 25 km². UP42 bills its non-integrated
products at 25 km² too, so stay with the integrated ones above. Whether a scene is in the
10-minute catalogue shows only in a catalogue search.

The protocol asks mappers to flip between imagery layers, because an array dark on one pass is
obvious on another; one bought capture is one look. A second date per area doubles the figures
(about €1,000 to €1,800 for Nigeria) and is worth most in the dense Lagos boxes.

If the archive holds nothing clear in the window, UP42 also takes orders for a new capture,
at higher prices and larger minimum areas; not costed here. Southern Nigeria (Lagos, Ukwa West)
is cloudy for much of the year and the north hazy with Harmattan dust from December to
February, so the south is where the archive is likeliest to come up empty.

Any other country's 1 to 4 km² candidate boxes cost the same way: about €20 to €90 per area for
one 30 cm capture.

### The imagery is the small cost

Every one of the ~9,500 buildings in Nigeria's boxes still has to be inspected and every panel
traced. This project has no measured mapping rate, so the time is not estimated here, but paid
mapping of that many roofs costs well above the imagery. Bought imagery cannot go to
volunteers (below), so a bought area is mapped by the buyer's own people, and it keeps costing:
when the area is refreshed, someone has to buy a newer capture and update the outlines, work
OpenStreetMap's mappers would otherwise share.

## Pakistan: a random sample for the level below 400 m²

Nigeria needs bought imagery to finish a few calibration areas. Pakistan needs it for a
different job: to set the level of the estimate below 400 m², which is most of the atlas.

### Why Pakistan

- **Most of Best rests on one borrowed ratio.** Of the [Pakistan atlas](atlas.md)'s Best of
  32,436 MWp (90% interval 26,437 to 38,530), 22,346 MWp is the rooftop classifier's estimate
  below 400 m² (roofs of 50 m² and up; smaller roofs are not measured since 2026-12-03), and
  its level comes from the coverage ratio of 19 calibration areas chosen by hand. Fitted with
  each area left out in turn, that price errs by a median 10% in areas of 1,000 buildings per
  km² and more, and by 61% below, with the sign changing from place to place (open question
  27 in the [open questions](open-questions.md)).
- **More hand-picked areas cannot fix it.** An interval from purposive areas describes the
  kind of place that has been mapped, not the country (open question 5). A level that holds
  in the sparse cells needs areas drawn at random, with known chances of being drawn.
- **The free route is open but dated.** The candidate sampler drew eight boxes, one per
  density band, in October 2026
  ([Box 21](issues/pakistan-calibration-boxes.md#box-21-eight-sampled-building-boxes-one-per-density-band-2026-10-28-proposed-imagery-screened)).
  Three are mapped (Qilla Abdullah s6, Sanghar s2, Gujranwala s8); five are not
  (Dera Ghazi Khan s1, Upper Dir s3, Zhob s4, Azad Kashmir s5, Malakand s7). Five earlier
  draws failed the Esri date gate before these eight passed. All eight sit on Esri captures
  from 2025-02-22 to 2025-05-22, 5 to 8 months before the compose window opens on 2025-11-01.
  In a market growing as fast as Pakistan's, the arrays installed in those months are in
  the Sentinel-2 composite but not on the map, so a level read from them comes out low by
  that growth. A capture bought from inside the window removes the gap, and lets a draw that
  fails the gate stay in the sample.
- **No imagery of Pakistan may be processed for free.** JOSM's imagery list holds no
  Pakistani orthophoto, so an OSM editor offers only the worldwide layers: Esri, Bing and
  Mapbox, whose terms allow tracing into OpenStreetMap and nothing else. They can carry a
  sample mapped in OpenStreetMap, but never a detector, a review page or a stored copy.
  OpenAerialMap, whose images are CC BY 4.0, holds one drone flight of about 1 km² in Sindh
  (April 2025). Imagery that may be downloaded and processed outside OpenStreetMap has to be
  bought. Europe is different: most countries publish orthophotos under open licences (see
  [Imagery you may use](contribute/imagery.md)).

### How many sample blocks

Measured on 2026-12-03 from the 30 mapped calibration areas whose building density is
known: every roof below 400 m² with its mapped PV area, cut into square blocks, and the
spread of PV area per roof between blocks, with each block weighted by its buildings.
Blocks with fewer than 20 roofs are left out. The number of blocks for a national 90%
half-width h is (1.645 x CV / h)², the same as a building-weighted random draw of blocks.

| Block | Between-block CV, all areas | Blocks for ±20% | Roofs for ±20%, blocks as in the mapped areas | Blocks for ±10% | CV, areas below 1,000 bldg/km² | Blocks for ±20% there |
|---|---:|---:|---:|---:|---:|---:|
| 250 m | 1.10 | 82 | about 15,000 | 325 | 2.16 | 315 |
| 500 m | 0.98 | 66 | about 37,000 | 261 | 1.53 | 158 |
| 1 km | 0.91 | 56 | about 86,000 | 223 | 1.25 | 107 |
| whole area (1 to 4 km²) | 0.82 | 46 | about 300,000 | 181 | 0.96 | 63 |

- **Map small blocks, not whole calibration areas.** Whole areas need the fewest units but
  about 20 times the roofs, because neighbouring roofs in a town are alike. For the same
  precision, 250 to 500 m blocks need about 15,000 to 37,000 roofs mapped.
- **500 m is the safer size.** In sparse places most 250 m blocks hold no PV at all, so the
  spread there doubles (CV 2.16 against 1.53).
- **A national draw differs from the mapped areas in both directions.** Most mapped areas
  are dense, so their blocks hold more roofs than a national draw's: drawn equally from the
  eight density bands, a 500 m block holds about 15 roofs in the sparsest band and 750 in the
  densest, about 160 on average. But the national draw lands mostly in sparse and middling
  cells, whose spread is nearer the sparse column. Plan on **about 70 to 160 blocks of 500 m
  for ±20%** (about 11,000 to 26,000 roofs), and 260 to 630 for ±10%.
- **What ±20% buys.** The published interval already spans about -18% to +19%. A ±20%
  sample makes that width design-based, valid in the sparse cells where the borrowed price
  errs by a median 61%; it does not make it narrower. ±10% does. Because the blocks are
  mapped whole, the sample also measures the roofs below 50 m² that the atlas now leaves
  unmeasured. The block counts above were measured on all roofs below 400 m².
- **The rooftop classifier helps in dense places only.** Used as a helper variable (the
  ratio of mapped PV to the model's price), it cuts the spread between areas to CV 0.37 in
  dense areas, but raises it to 1.34 in sparse ones. Stratify by density band, and use the
  model ratio only in the dense bands.
- **For comparison:** in Switzerland, whose register places every small unit on a building,
  40 random areas of 1.5 km give the national level to ±11% and 80 to ±8%. Places there
  differ about half as much as in Pakistan (CV 0.44).

The roof-level design in open question 27 (about 2,400 roofs for ±20%, each roof drawn on
its own) needs fewer roofs, but every roof is then its own imagery order. Blocks keep the
orders few and the mapping fast.

### What the imagery costs

A 500 m block with the 100 m margin is 0.49 km². At UP42's prices above:

| product | one block | 70 blocks | 160 blocks | 630 blocks |
|---|---:|---:|---:|---:|
| Pléiades Neo 30 cm, 10-minute scene (0.1 km² minimum) | €8.80 | €620 | €1,410 | €5,560 |
| Vantor WorldView Legion or WorldView-3 30 cm (1 km² minimum) | €22 | €1,540 | €3,520 | €13,860 |
| Pléiades Neo 30 cm, 2-day scene (billed at 5 km²) | €90 | €6,300 | €14,400 | €56,700 |

With the 10-minute or the 1 km² products, even 630 blocks cost under €14,000 in imagery.
Buy through a catalogue that bills small areas. Reseller price lists that bill 25 km² per area and date
(for instance Pléiades Neo archive at $22.50 per km² on LandInfo's January 2026 sheet) would
put each block at about $560, which a sample of hundreds of small blocks cannot afford.

Pakistan's dry season, November to March, is its clearest time of year, so captures inside
the window are likely over most blocks. That has not been checked against the catalogue.
Winter smog and fog over the Punjab plains, November to January, is the likeliest gap.

### The mapping is the cost

In the roof-level simulation's national population about 7.75% of roofs below 400 m² carry
PV, so 160 blocks of about 160 roofs mean about 26,000 roofs inspected and about 2,000 arrays
traced.
No mapping rate has been measured; the pilot below measures it. Each array is traced, not
just counted: borrowing array area from other places errs by a median 37.5% per area.

### Who buys decides who maps

Airbus's Standard licence lets the imagery go only to contractors in the buyer's own territory
unless Airbus agrees in writing (see [Which licences qualify](#which-licences-qualify)).
Imagery bought by Open Energy Transition in Germany may not go to mappers in Pakistan without
that consent. Either a partner established in Pakistan buys it and its people map, or the
order asks Airbus for consent. The outlines themselves travel freely.

The same blocks can also be mapped in OpenStreetMap from Esri by volunteers. Then the
difference between the two maps of a block measures the growth between the Esri date and the
window, a second use of the same sample, and OpenStreetMap keeps a maintained copy.

### How it would run

1. **Pilot, free, now.** Map the five open Box 21 boxes in OpenStreetMap, and record the time
   per box. The 400-roof blind level review drawn in October 2026
   (`results/pakistan_roofclf_level_review/`) is a roof-level pilot; under the 2026-11-20
   rule it is mapped in JOSM, not judged on a yes/no page.
2. **Draw the frame.** `pixi run calib-candidates -- --aoi pakistan --side-m 500
   --dense-side-m 500 --per-stratum <k>`, over the eight density bands of equal building
   share, building-weighted, with a smaller `--min-spacing-km` than the default 20 km. A
   bought sample needs the Esri gate off (a flag still to add; `--max-imagery-lag-months`
   only loosens it).
3. **Pilot purchase.** 20 blocks across the bands (€180 to €1,800). Map them, and measure the
   time per block, the PV rate and the spread between blocks. These set the full sample: at
   0.4 times the calibration areas' PV rate the sample more than doubles.
4. **Full sample** sized from the pilot's spread: about 70 to 160 blocks for ±20%.
5. **Estimate.** A ratio estimator stratified by density band, with the classifier's price as
   the helper variable in the dense bands only, and a bootstrap over blocks for the interval.
   Normal intervals under-cover here (0.84 to 0.89 of a nominal 90% in the roof-level
   simulation).
6. **Atlas.** The classifier keeps the geography; the sample sets the level per density band,
   and its interval replaces the bootstrap over calibration areas for the level. This moves
   Best and is the owner's decision.

### Decisions for the owner (Pakistan)

1. The rule change in [Decisions for the owner](#decisions-for-the-owner) (verdicts from bought
   imagery may feed calibration).
2. Who buys and who maps: a partner in Pakistan, or Open Energy Transition with Airbus's
   consent for mappers in Pakistan.
3. The target: ±20% (about 70 to 160 blocks) or ±10% (260 to 630).
4. Whether the sample's level replaces the pinned coverage ratio on the page.

## Checks on candidates

The [candidate-precision calibration](methods/calibration.md) needs people's verdicts on the model's
large outlines. The same catalogue makes a high-resolution look at one candidate cheap: a
300 m window around a lead is 0.09 km², billed at the product's minimum.

| product | resolution | one lead, 10-minute scene | one lead, 2-day scene |
|---|---|---:|---:|
| Airbus Pléiades | 50 cm | €1.00 | €10.00 |
| Airbus Pléiades Neo | 30 cm | €1.80 | €90.00 |
| Vantor WorldView Legion or WorldView-3 | 30 cm | €22.00 (1 km² minimum) | €22.00 |

Leads of a hectare and more are well resolved at 50 cm, so a hundred unsure verdicts cost
roughly €100 to €1,000 of imagery. The verdicts are then recorded in the review files with the
product as their imagery, not mapped into OpenStreetMap (see below).

## Which licences qualify

**Airbus, Standard End-User Licence (version November 2025)**, which covers Pléiades and
Pléiades Neo, meets all four requirements above:

- 1.1(e) grants "the right to access or use the PRODUCT for the purpose of developing or
  training machine learning algorithms".
- 1.1(c) and (g): the end user may produce derivative works and "owns and may freely
  distribute DERIVATIVE WORKS to third parties". A derivative work "does not contain any
  imagery data from the PRODUCT and is irreversible and uncoupled from the PRODUCT". A traced
  outline or a verdict is one, so it can be combined with any other data and published under
  EarthPV's licences. If a partner buys the imagery, it can still hand the outlines to EarthPV.

Its limits fall on the imagery, not on what is derived from it:

- 1.2(a): the imagery may go to no third party other than contractors who agree in writing,
  in advance, to the same limits and to return it (1.1(f)), "nor transfer outside of the
  territory of its establishment, unless expressly authorised by AIRBUS DS". So
  **volunteers cannot map bought areas**, and **who buys decides where the mapping happens**:
  imagery bought in Germany may not go to mappers in Nigeria without Airbus's written consent,
  while imagery bought by a Nigerian organisation stays in Nigeria and only the outlines travel.
- 1.2(d) forbids publishing a competitive analysis or benchmark of the product, for instance
  a public comparison of what Pléiades Neo shows against Esri.

**Planet, Master Content License Agreement 2026.1 (effective 2026-06-24)** fails: 3.2(a)(g)
forbids using the content or its derivative products "to calibrate, tune, or otherwise improve
the accuracy of any non-Planet satellite imagery or geospatial datasets, whether via
algorithmic processing, artificial intelligence training, or manual correlation", and 3.2(b)
bars open-sourcing a model improved on the content unless the order permits it. Do not buy
Planet products (SkySat) for EarthPV under these terms.

**Check before ordering**: UP42 shows each product's licence only in its console (Account
management, EULAs), and Vantor's licence text was not read. Read the licence attached to the
order against the four requirements, and ask UP42 in writing where it is unclear. A Pléiades or
Pléiades Neo order should carry Airbus's Standard licence or one at least as permissive.

**OpenStreetMap.** The OSM Foundation's Licence and Legal FAQ (2.1.2) does not allow importing
data whose rights belong to someone else "unless you have a specific waiver and their agreement
that it will be licensed under the ODbL". Outlines traced from bought imagery therefore stay in
EarthPV's own files unless the imagery owner grants that waiver. Ask for it with the order:
with a waiver the outlines can go into OpenStreetMap and be maintained there like any other
calibration area, which is the better outcome.

**The project's own rule.** Since 2026-11-20 a verdict EarthPV uses rests on Sentinel-2 or is an
installation mapped in OpenStreetMap (CLAUDE.md, "No verdict from imagery the project may not
use"). Imagery bought under a licence that meets the four requirements is imagery the project
may use, but the rule names only those two sources: admitting a third is the owner's decision.

## How it would run

1. **Pick the places that need it**: calibration candidates whose free imagery fails the date
   gate or is too soft (for Nigeria, the ten, or a redraw of the sampled eight without the Esri
   gate), or candidates whose Sentinel-2 verdict stayed unsure.
2. **Search UP42's catalogue** (free) for each: a capture inside the compose window, clear over
   the box, off-nadir below about 20 to 25 degrees, nearest the window's middle.
3. **Read the licence** against the four requirements, then order 30 cm (50 cm for candidate
   checks), one polygon per area with a 100 m margin. Keep the product id, capture time,
   off-nadir angle and licence with the order.
4. **Map or judge** in JOSM or QGIS with the image as a local layer, by the buyer's staff or
   contractors who have signed the licence's terms. Rule 1 is unchanged: every panel inside the
   line, and a second mapper checks.
5. **Store** the outlines as a label file with the columns of an Overpass pull, published under
   EarthPV's data licences; upload to OpenStreetMap only with the imagery owner's waiver.
6. **Register** the area with `imagery_layer` = the product and `imagery_date` = its capture
   date.

What would need building: `scripts/new_calibration_quadrat.py` always pulls an area's labels
from Overpass, so it needs a file-based label source and the provenance fields;
`propose_calibration_candidates.imagery_gate` reads Esri only; the review pages record
Sentinel-2 as every verdict's imagery; and the atlas offers every area for "Open in iD/JOSM",
which a bought area cannot offer the public, so it needs a "mapped on bought imagery" state.

## Decisions for the owner

1. Whether verdicts and outlines from bought imagery under a qualifying licence may feed
   calibration (an addition to the 2026-11-20 rule).
2. Who buys, which decides who may map: Open Energy Transition, or a partner in the country
   whose people map there.
3. One capture per area or two.
4. For Nigeria, keep the ten Esri-gated candidates or redraw without the Esri gate.
5. Ask the imagery owner for an OpenStreetMap waiver (recommended, so the outlines can be
   maintained in OpenStreetMap), or keep them in EarthPV's files.

## Sources

Read on 2026-11-27.

- UP42: [minimum charges for catalog](https://docs.up42.com/data/catalog-min-charges),
  [Pléiades Neo](https://docs.up42.com/data/pleiades-neo), [Pléiades](https://docs.up42.com/data/pleiades),
  [Vantor](https://docs.up42.com/data/vantor), [credit purchase](https://docs.up42.com/getting-started/credits/purchase)
  and [EULAs](https://docs.up42.com/getting-started/eulas).
- Airbus Defence and Space, [licences](https://space-solutions.airbus.com/legal/licences/):
  Standard End-User Licence Agreement, version November 2025.
- Planet, [Master Content License Agreement 2026.1](https://planet.widen.net/s/gmbbjxcggq/master-content-license-agreement_2026.1).
- Vantor, [legal index](https://vantor.com/legal).
- OSM Foundation, [Licence and Legal FAQ](https://osmfoundation.org/wiki/Licence/Licence_and_Legal_FAQ).
- Nigeria's candidate areas: `docs/assets/labels/calibration_areas/nigeria.geojson` and
  `data/labels/nigeria/candidate_quadrats/screened_out.csv`.
- LandInfo, [imagery price sheet, January 2026](https://landinfo.com/wp-content/uploads/Imagery_LandInfo_202601-1.pdf)
  (read 2026-12-03), for the 25 km² reseller minimum.
- Pakistan's sample sizes: `scripts/area_sample_size.py` (2026-12-03), from
  `data/roofclf/buildings.geoparquet`, `results/calibration_quadrats.csv` and
  `results/roofclf_survey_sim/b_area_populations.csv`; Switzerland's from
  `data/roofclf_register_test/switzerland/boxes.parquet`.
- Imagery licences: JOSM's [imagery list](https://josm.openstreetmap.de/wiki/Maps), sorted by
  `scripts/josm_imagery_inventory.py` into `results/josm_imagery_licences.csv` (2026-12-03);
  OpenAerialMap's [catalogue API](https://api.openaerialmap.org/meta), queried over Pakistan
  on 2026-12-03.

# Australia: parks from the map, rooftops from the register

Australia was added on the owner's request on 14 November 2026, behind Chile, under the rules
every recent country follows: no calibration quadrats, the segmentation **localized** on
Australia's own OpenStreetMap labels and shipped only if it beats the general model on a
held-out region. It was published on 22 November 2026 as a **first iteration** on the general
`v28`, because the first localized model lost.

On 4 December 2026 (owner) the page was updated with two changes:

- **The rerun's localized model, `v62r`**, which won the holdout.
- **A half below 400 m&sup2;**: the roofs of homes and businesses, priced against the Clean
  Energy Regulator's small-scale solar by postcode.

Neither review page has been judged yet.

Interactive: [Australia under Countries](../atlas-australia.md).

## Headline

| | |
| --- | --- |
| Verified | **17,848.4 MWp** (90% 12,575 to 25,604) |
| Best estimate | **43,444.2 MWp** (90% 38,944 to 49,337) |
| Generation | 70.6 TWh/yr from Best (90% 63.3 to 80.2), 1,625 kWh/kWp |
| Grid | 1,985 imaged cells of 0.1&deg;, of the 69,746 that cover the country; 9 regions (geoBoundaries ADM1, "Other Territories" included) |
| Imagery | Sentinel-2 L2A, September 2025 to March 2026, median scene 16 December 2025 |
| Model | `v62r_resnet50_australia` epoch 18, localized, at threshold 0.3 |
| Below 400 m&sup2; | Roof area priced against the Clean Energy Regulator, one constant per state: 25,798.2 MWp on the map |

Best is 17,117.4 MWp ground-mounted and 26,326.8 MWp rooftop, by the page's size chart, which
re-bins the same total. (Until 17 December the chart's ground-mounted bins summed to 370 MWp more
than Best's ground share; the rebuild under the rule below carried the builder's fix onto the
page.)

Two outside figures give context:

- **IRENA** puts Australia's solar PV at **41,065 MW** at the end of 2025, from an official
  source ([Renewable Capacity Statistics 2026](https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2026/Mar/IRENA_DAT_RE_Capacity_Statistics_2026.pdf)).
  That is about 95% of Best.
- **Panels imported from China** from January 2017 to March 2026 come to **46,928 MW**
  ([Ember](https://ember-energy.org/data/china-solar-exports-data/)).

Neither is ground truth for this map. Best on the first iteration was 16,818.4 MWp: it held the
parks and the largest roofs, and almost none of the household systems that make up most of
Australia's solar.

## Choosing the detector

The holdout is **New South Wales**: 440 cells, chosen by `pick_val_region.py` from the label
map before training. South Australia, the region with the most labels, is never the holdout.

**The first localized model, `v46r` (22 November), lost.** At equal pixel precision it found
0.034 of the held-out installations of 500 m&sup2; and up, against `v28`'s 0.303. Its size
split was hard to believe: it found almost every array of 250 to 500 m&sup2; and almost none
of 500 to 1,000 m&sup2;. The holdout also counted 3,791 installations of 500 m&sup2; and up
where the label map had few dissolved positives.

**The rerun, `v62r` (27 November), won.** It was trained after the owner's mapping in
Australia. Its holdout groups panel rows within 5 m into one installation, which leaves 900
installations of 500 m&sup2; and up, against the 3,791 counted before. At matched pixel
precision (the localized model at
0.3; `v28` at its lowest threshold stays more precise, which favours the localized model's
recall):

| Held-out New South Wales | Localized `v62r` epoch 18 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 900) | **0.654** | 0.538 |
| of 1,000 m&sup2; and up (of 586) | **0.811** | 0.695 |
| of 500 to 1,000 m&sup2; (of 314) | **0.363** | 0.169 |
| of 250 to 500 m&sup2; (of 114) | **0.219** | 0.079 |
| Pixel IoU | **0.713** | 0.681 |
| Pixel F1 | **0.833** | 0.808 |

The localized model wins in every size bucket (`results/australia_checkpoint_decision.json`).

**It draws far more very large outlines.** There are 954 candidates above the 100,000 m&sup2;
cap (966 km&sup2;). Of these, 145 (406.4 km&sup2;) are mapped plants, which leaves **809
blobs**, against `v28`'s 81. It also draws 1,556 outlines of 10,000 to 100,000 m&sup2; (50.2
km&sup2;). A blob counts only once it is judged or mapped, so Best does not move, but the blob
review is ten times longer than it was.

## Rooftops below 400 m&sup2;: roof area priced against the Clean Energy Regulator

**The register.** The Clean Energy Regulator's *Small-scale installation postcode data* gives
the rated output of small-scale solar (SGU-Solar) by postcode, current to 31 October 2026,
under CC BY 4.0. Cut at March 2026, the end of the imagery window, it holds **29,229.1 MW** of
systems up to 100 kW. Of that, 29,209.6 MW falls in the 2,631 postal areas of the ABS's 2021
boundaries (`scripts/pv_register_prep.py australia`, `data/registers/australia/`). Postcodes
without a postal area, such as PO boxes, hold 19.5 MW. The postal areas of Norfolk, Christmas
and Cocos Islands lie outside the AOI and are left out.

Three things make the register read high against the roofs it is spread over:

- It has no placement field, so small ground-mounted systems on farms and businesses are in
  it.
- It is cumulative: systems that were replaced or removed are not subtracted.
- Its largest systems, roughly 72 to 100 kW, are arrays of 400 m&sup2; and up, which the
  segmentation also outlines. The page does not remove that overlap.

**Every roof of 200 to 400 m&sup2; is priced at its state's constant**, in kW per m&sup2; of
roof. Each constant is fitted so that VIDA's roof area (with its OpenStreetMap fill) matches
the register, summed over that state's postal areas. Each postal area takes the state that
holds most of its area. A postal area predicted from the others in its state is off by
**33.3%** at the median (quartiles 14.7% and 82.2%) and by 26.5% weighted by capacity, with a
Spearman correlation of 0.94 (`results/sub400_band/australia_fit.json`). One constant for the
whole country, 0.026336, gives 39.0% at the median and 30.5% weighted (Spearman 0.93).

| State | Postal areas | Register, MW | kW per m&sup2; of roof (90%) | One constant prices it at | Median error, own constant |
| --- | ---: | ---: | --- | ---: | ---: |
| New South Wales | 615 | 8,317.7 | 0.029192 (0.028168 to 0.030448) | 0.90 | 33.3% |
| Victoria | 693 | 5,812.2 | 0.023251 (0.022338 to 0.024272) | 1.13 | 27.6% |
| Queensland | 431 | 7,830.4 | 0.029502 (0.028773 to 0.030296) | 0.89 | 30.6% |
| South Australia | 341 | 2,958.5 | 0.032005 (0.030707 to 0.033379) | 0.82 | 41.5% |
| Western Australia | 380 | 3,202.2 | 0.018941 (0.018070 to 0.019802) | 1.39 | 67.0% |
| Tasmania | 114 | 413.9 | 0.019174 (0.017557 to 0.020912) | 1.37 | 32.7% |
| Northern Territory | 34 | 219.4 | 0.019550 (0.016620 to 0.022480) | 1.35 | 27.2% |
| Australian Capital Territory | 23 | 455.4 | 0.031472 (0.029553 to 0.033716) | 0.84 | 15.1% |
| **Australia** | **2,631** | **29,209.6** | one constant: 0.026336 | | **33.3%** (39.0% at one constant) |

**Why one constant per state.** Summed over each state's postal areas, the single constant
priced roof area at 0.82 to 0.90 times the register in South Australia, the ACT, Queensland
and New South Wales. It priced it at 1.13 to 1.39 times in Victoria, the Northern Territory,
Tasmania and Western Australia. A constant per state removes that bias, as the United
Kingdom's per-nation constant did ([United Kingdom](united-kingdom.md)). Western Australia's
postal areas spread widest, with a median error of 67% and quartiles of 21% and 232%, yet its
error weighted by capacity is 27.5%. The postal areas it misses most therefore hold little of
its capacity.

**The band is Germany's 200-400 m&sup2;.** Six bands were scored against the register at one
constant (`scripts/sub400_band.py bands`, `results/sub400_band/australia_bands.csv`). The rule
keeps 200-400 m&sup2; unless another band lowers both errors by a tenth. Here no other band
lowers either error. This is the opposite of the United Kingdom, where the whole range below
400 m&sup2; priced best:

| Roofs priced | Median error | Weighted error | Spearman |
| --- | --- | --- | --- |
| **200-400 m&sup2;** | **39.0%** | **30.5%** | **0.93** |
| 100-400 m&sup2; | 40.5% | 31.1% | 0.94 |
| 50-400 m&sup2; | 43.9% | 33.2% | 0.93 |
| 25-400 m&sup2; | 45.2% | 34.0% | 0.92 |
| 100-200 m&sup2; | 58.3% | 48.3% | 0.89 |
| 50-100 m&sup2; | 95.1% | 86.4% | 0.54 |

**What goes on the page.** VIDA, filled with OpenStreetMap buildings, holds 4,134,414 roofs of
200 to 400 m&sup2;. Dropping the 1,345 that lie under a model outline or a mapped plant leaves
1,111.2 km&sup2; of roof, priced at 29,260.4 MWp.

The 439.0 MWp of small rooftop arrays mapped in OpenStreetMap in those cells are **combined,
not added**: each cell's estimate is reduced by what is mapped there, never below zero. That
leaves 29,109.2 MWp. Of this, **3,311.0 MWp lies in 20,931 cells that were never imaged** and
stays off the map, which is 11% of the half (0.6% in the United Kingdom). Australia was
composed only in its 1,988 most built-up cells, so the roofs of small towns and farms outside
them carry no estimate on the map. That leaves **25,798.2 MWp** on the page, in 1,885 cells.

On the rerun's inputs Best rises from 18,411.2 MWp to 43,561.1 MWp, by 25,149.9 MWp. The rise
is smaller than the half because, where the per-cell floor at Verified had already lifted Best
above the model's own figure, the estimate first fills that gap: floored cells fall from 345 to
177. By state, as built then (the parks not yet built, [below](#parks-not-yet-built-2026-12-17),
have since taken 22.2 MWp from New South Wales's Best and 94.6 MWp from Victoria's):

| State | Verified, MWp | Half below 400 m&sup2;, MWp | Best without it, MWp | Best, MWp |
| --- | ---: | ---: | ---: | ---: |
| New South Wales | 8,032.8 | 6,588.4 | 8,149.8 | 14,495.5 |
| Queensland | 5,522.7 | 6,235.3 | 5,626.3 | 11,733.8 |
| Victoria | 2,664.8 | 5,054.1 | 2,718.3 | 7,639.9 |
| Western Australia | 687.8 | 2,452.7 | 771.3 | 3,211.1 |
| South Australia | 871.9 | 2,262.5 | 922.4 | 3,109.2 |
| Australian Capital Territory | 16.2 | 409.5 | 17.2 | 422.1 |
| Tasmania | 1.0 | 274.9 | 6.4 | 280.9 |
| Northern Territory | 120.0 | 144.5 | 133.2 | 245.3 |
| Other Territories (Jervis Bay) | 0.0 | 8.3 | 0.0 | 8.4 |

The page's 90% interval carries no spread for this half beyond the module constant's. As in
the United Kingdom, the register fit's own interval is not wired into the atlas yet. On the
constant, that interval is 3% to 4% either side in the large states and up to 15% in the
Northern Territory; postal area by postal area, the error is far larger.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 2 parks as planned (about 113 MWp had they been built), 6 parks as disused
and 9 parks as under construction (1,570 MWp of outline, 603 MWp of it showing panels on
Sentinel-2) in Australia. The first build counted every one mapped with a solar source tag as
built. Since 17 December 2026 a planned or disused park is left out and one under construction
counts only for the share of its outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 17,965.3 to 17,848.4 MWp and Best from
43,561.1 to 43,444.2 MWp. The map draws the planned parks with a dotted outline and the parks
under construction with a dashed one.

One park is tagged as built but named as proposed: "Halls Creek Proposed Solar Farm"
([way 1354130166](https://www.openstreetmap.org/way/1354130166), 1.0 km&sup2;, about 50 MWp at
the land constant), where the model sees no panels. A name is not a tag, so it still counts,
until a person checks it and the map or `configs/osm_lifecycle_overrides.yaml` says otherwise.

## What the page holds

- **Verified** is 78,608 OpenStreetMap features (pulled 26 November 2026): 1,515 of
  400 m&sup2; and up hold 17,352.7 MWp, and 77,091 smaller ones, mostly rooftop arrays mappers
  have traced, hold 495.7 MWp. The mapped park outlines are priced at the land constant (0.05
  kWp per m&sup2; of site), which capacity-tagged parks elsewhere read at 0.043 to 0.047, so
  they may read a little high.
- **Solar thermal**: two concentrated solar power plants count at 4.9 MW, Jemalong's pilot
  plant (1.1 MW, tagged) and an unnamed mirror field near Port Augusta (3.8 MW from its area).
  `solar_thermal_plants.py --pbf` read the Geofabrik extract, and no mapped PV feature turned
  out to be thermal.
- **Mapping leads**: 10,014 leads and 745 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file (14,760 model outlines and 78,608 OSM
  features) is in release `pv-polygons-2026-11-11`.
- **Quality**: the register half earns Silver on calibration, but the page shows Bronze until
  enough of its large leads have been checked.

## Open

- **Blob review**: 809 model outlines above 100,000 m&sup2;; none counts until mapped or judged.
- **Large installation review**: 1,046 leads of 10,000 m&sup2; up to the cap (31.7 km&sup2;),
  in JOSM.
- **Rooftops below 400 m&sup2;**: 3,311.0 MWp of the register half lies in cells never imaged
  and stays off the map. Within a postal area the estimate follows roof area, not uptake, and
  the fit's own interval is not wired into the atlas.
- **Plausibility check**: 6 states fail and 1 is suspect of 9, on the segmentation's
  ground-to-rooftop ratio. The check reads the model's own rooftop outlines, not the register
  half.
- **Official figures**: the Clean Energy Regulator's small- and large-scale capacity by state
  into `scripts/official_capacity.py`. The small-scale postcode data now prices the half below
  400 m&sup2;, but is not in the official comparison.
- **Calibration areas**: none drawn yet. Australia's dense rooftop mapping in OpenStreetMap
  may hold areas that are complete enough to calibrate a rooftop classifier on; nobody has
  checked.

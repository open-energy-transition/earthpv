# Hungary: the industrial parks, a first iteration

Hungary was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 2 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Hungary under Countries](../atlas-hungary.md).

## Headline

| | |
| --- | --- |
| Verified | **4,392.3 MWp** (90% 3,066 to 6,346) |
| Best estimate | **4,672.2 MWp** (90% 3,805 to 6,802) |
| Generation | 5.77 TWh/yr from Best (90% 4.70 to 8.41), 1,236 kWh/kWp |
| Grid | 1,066 imaged cells of 0.1&deg;, of the 1,135 that cover the country; 19 counties (geoBoundaries ADM1; Budapest in Pest) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 5 August 2026 |
| Model | `v53r_resnet50_hungary` epoch 11 at threshold 0.3, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Hungary has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 55.3 MWp rooftop and 4,616.8 MWp ground.
    Nearly all of it is the industrial parks; the household-sized plants are below the
    segmentation floor. The energy regulator MEKH counts **8,349 MW** of solar PV at the end of
    2025: 4,740 MW of industrial plants, 2,913 MW of household-sized plants up to 50 kVA and 696
    MW of own-use plants ([MEKH, May
    2026](https://rekk.hu/downloads/events/F%C3%BCl%C3%B6p%20P%C3%A9ter_MEKH_20260512.pdf)).
    Best is about 56% of the total, and close to the industrial plants alone. The
    household-sized plants are also on the page by county, from MEKH's own register. Panels
    imported from China from February 2017 to August 2026 come to **3,260 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Hungary's Chinese supply arrives through other EU countries:
    its fleet at the end of 2025 was two and a half times the panels it imported directly from
    China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 1 park as planned (about 18 MWp had it been built) and 1 park as under
construction (12 MWp of outline, none of it showing panels on Sentinel-2) in Hungary. The first
build counted every one mapped with a solar source tag as built. Since 17 December 2026 a
planned or disused park is left out and one under construction counts only for the share of its
outline the model lights up ([Planned and under-construction
parks](../methods/osm-lifecycle.md)): Verified went from 4,409.9 to 4,392.3 MWp and Best from
4,673.9 to 4,672.2 MWp. The map draws the planned parks with a dotted outline and the parks
under construction with a dashed one.

## Localizing the detector

The holdout is **Szabolcs-Szatmár-Bereg**: 73 cells, 160 of the country's 1,750 dissolved
positives of 400 m&sup2; and up (9.1%), chosen by `pick_val_region.py` from the label map
before training; Pest, with 169, is never the holdout.

| Compared at equal pixel precision (0.83) | Local `v53r_resnet50_hungary` epoch 11 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 1,283) | **0.962** | 0.956 |
| Pixel IoU | **0.806** | 0.792 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. Recall ties and the local model wins on pixel IoU by 0.015, so it
ships, at its own 0.3. The decision is recorded in
`results/hungary_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v53r_resnet50_hungary` epoch 11 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 1,283) | 0.960 | 0.961 |
| of 1,000 m&sup2; and up (of 1,209) | 0.967 | 0.967 |
| of 500 to 1,000 m&sup2; (of 74) | 0.851 | 0.865 |
| Pixel IoU | 0.821 | 0.768 |
| Pixel F1 | 0.901 | 0.869 |

## What the page holds

- **Verified** is 5,834 OpenStreetMap features, 1,764 of them 400 m&sup2; and up holding
  4,380.7 MWp. Best adds 279.9 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 477 cells.
- By county, Jász-Nagykun-Szolnok (490.6 MWp), Borsod-Abaúj-Zemplén (471.2), Bács-Kiskun
  (398.2), Szabolcs-Szatmár-Bereg (381.7) and Pest (366.9) lead; no county holds more than a
  tenth of Best.
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 2,045 leads and 32 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Rooftops below 400 m&sup2;: the settlement register, held back

MEKH publishes its household-sized plants (HMKE, up to 50 kVA) for every settlement:
**2,910.3 MW** at the end of 2025 in 3,155 settlements (`HMKE_2025_Statisztika.xlsx`). That
is enough to price roof area the way Germany's, the United Kingdom's and Switzerland's halves
are priced against their registers. The settlements join to OpenStreetMap's own boundaries
(admin level 8 inside the extract's polygon of Hungary) at 100% of the capacity
(`scripts/pv_register_prep.py hungary`).

**The fit does not hold up, so nothing of it is on the page (2026-12-02).** Roof area of
200-400 m&sup2; buildings at one constant, 0.014269 kW/m&sup2;, misses a settlement predicted
from all the others by **87.9%** at the median (quartiles 35% and 225%), 49.9% weighted by
capacity, Spearman 0.86 (`results/sub400_band/hungary_fit.json`). Germany's municipalities,
of a similar size, come out at 31%. Aggregated, the error shrinks to 43% per district
(176) and 27% per county (19), but the atlas maps 0.1&deg; cells, about three settlements
each.

The error is a bias, not noise. By the settlement's number of roofs in the band, the
register holds this share of what the constant gives it:

| Roofs of 200-400 m&sup2; in the settlement | Settlements | Register MW | Register over estimate |
| --- | --- | --- | --- |
| up to 30 | 412 | 17.2 | 0.57-0.99 |
| 30-100 | 1,168 | 154.3 | 0.58 |
| 100-300 | 1,019 | 489.1 | 0.74 |
| 300-1,000 | 438 | 745.4 | 0.89 |
| over 1,000 | 119 | 1,504.3 | 1.35 |

Villages carry less household solar per square metre of roof than towns, so one constant
puts too much in the countryside and too little in the towns. No other band removes it (all
six bands come out at 88-103% median error, `results/sub400_band/hungary_bands.csv`), nor a
constant per local building density (0.01&deg; blocks), which does not see settlement size.
A constant that varies with settlement size would, but the atlas has no settlement layer per
cell yet.

## Open

- **Blob review**: 32 model outlines above 100,000 m&sup2; (9.3 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 383 leads of 10,000 m&sup2; and up (9.0 km&sup2;), in JOSM.
- **Plausibility check**: 18 counties fail and 1 is suspect of 19, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Rooftops below 400 m&sup2;**: the settlement register is joined and fitted, and held
  back (above).
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

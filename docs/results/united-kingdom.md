# United Kingdom: the farms, and household roofs priced against DESNZ

The United Kingdom was added on the owner's request on 25 November 2026 ("Please create a PV
atlas for UK"), under the rules every recent country follows: no calibration quadrats, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region. It was published on 2 December 2026 as a
**first iteration**: neither review page has been judged yet, so every very large model
outline is still out of the total. The same evening the rooftop half below 400 m&sup2; went
on the page: roof area priced against the government's count of domestic solar in each
parliamentary constituency (below), the second country after Germany whose small rooftops
are priced against a register. Since 3 December each nation has its own constant.

Interactive: [United Kingdom under Countries](../atlas-united-kingdom.md).

## Headline

| | |
| --- | --- |
| Verified | **13,313.4 MWp** (90% 9,542 to 18,955) |
| Best estimate | **20,055.5 MWp** (90% 16,283 to 25,668) |
| Generation | 21.8 TWh/yr from Best (90% 17.7 to 27.9), 1,088 kWh/kWp |
| Grid | 3,007 imaged cells of 0.1&deg;, of the 3,688 that cover the country; 4 nations (geoBoundaries ADM1; the Isle of Man and the Channel Islands are outside) |
| Imagery | Sentinel-2 L2A, March to October 2026 (a per-city check of clear days found April to September too cloudy for Manchester, Newcastle, Cardiff and Inverness), median scene 24 June 2026 |
| Model | `v49r_resnet50_united_kingdom` epoch 19 at threshold 0.98, a localized ResNet-50 |

!!! warning "Household rooftops are priced, not detected"
    The United Kingdom has **no calibration quadrats**, so there is no `roofclf` half; one
    trained on OpenStreetMap's rooftop mapping loses to roof area
    ([below](#would-roofclf-price-the-rooftops-better-a-test-on-openstreetmaps-labels-2026-12-02)). Below
    the 400 m&sup2; segmentation floor, rooftop capacity is roof area priced against DESNZ's
    domestic PV per constituency: it puts the household fleet where the roofs are, at the
    level the register sets in each nation, and cannot see one street's uptake from the next.
    Best is 7,762.6 MWp rooftop and 12,292.9 MWp ground. DESNZ counts **23,402.1 MW** of solar PV at the end
    of September 2026 across about 2.16 million installations ([Solar photovoltaics
    deployment](https://www.gov.uk/government/statistics/solar-photovoltaics-deployment)), so
    Best is about 86% of it; small systems on schools, farms and businesses are in that figure
    and not in Best. Panels imported from China from January 2017 to August 2026 come to
    **16,314 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: about half of the United Kingdom's fleet was built before
    2017: in September 2026 it was nearly one and a half times the panels it imported directly
    from China since 2017.

None of these figures is ground truth for this map.

## Parks not yet built (2026-12-17)

OpenStreetMap tags 22 parks as planned (about 1,056 MWp had they been built), 2 parks as
disused and 41 parks as under construction (1,338 MWp of outline, 640 MWp of it showing panels
on Sentinel-2) in the United Kingdom. The first build counted every one mapped with a solar
source tag as built. Since 17 December 2026 a planned or disused park is left out and one under
construction counts only for the share of its outline the model lights up ([Planned and
under-construction parks](../methods/osm-lifecycle.md)): Verified went from 14,680.7 to
13,313.4 MWp and Best from 21,228.7 to 20,055.5 MWp. The map draws the planned parks with a
dotted outline and the parks under construction with a dashed one.

## Localizing the detector

The holdout is **Wales**: 218 cells, 358 of the country's 3,839 dissolved positives of 400
m&sup2; and up (9.3%), chosen by `pick_val_region.py` from the label map before training;
England, with 3,178, is never the holdout.

| Compared at equal pixel precision (0.90) | Local `v49r_resnet50_united_kingdom` epoch 19 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 4,280) | 0.973 | 0.973 |
| Pixel IoU | **0.820** | 0.810 |

Recall ties exactly and the local model wins on pixel IoU by just over the 0.01 rule, so it
ships, at 0.98, the threshold at which it matches the general model's pixel precision. The
decision is recorded in `results/united_kingdom_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v49r_resnet50_united_kingdom` epoch 19 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 4,280) | 0.975 | 0.973 |
| of 1,000 m&sup2; and up (of 1,508) | 0.978 | 0.975 |
| of 500 to 1,000 m&sup2; (of 2,772) | 0.973 | 0.972 |
| Pixel IoU | 0.811 | 0.810 |
| Pixel F1 | 0.896 | 0.895 |

## Rooftops below 400 m&sup2;: roof area priced against DESNZ

The register is DESNZ's *Solar photovoltaics deployment* table of domestic PV by parliamentary
constituency (ET 6.3, `Table_3_dom_by_PC`, end of September 2026, Open Government Licence):
**7,188.6 MW** in 1.78 million installations, mean 4.05 kW, across all 650 constituencies.
It holds systems on homes only, registered through MCS or the Central FiT Register.

**Every roof below 400 m&sup2; is priced at the constant of its nation**, kW per m&sup2; of
roof, fitted so that VIDA's roof area (with its OpenStreetMap fill) matches the register
summed over that nation's constituencies (owner, 3 December 2026; until then one constant for
the whole country). Each constituency predicted from the others in its nation is off by
**19.8%** at the median (quartiles 8.6% and 38.4%) and 22.4% weighted by capacity, Spearman
0.85 (`results/sub400_band/united_kingdom_fit.json`; `scripts/sub400_band.py fit`, with
`constant_per` in the register entry):

| Nation | Constituencies | kW per m&sup2; of roof (90%, constituencies resampled) | Median error, one UK constant | Median error, constant per nation |
| --- | ---: | --- | ---: | ---: |
| England | 543 | 0.003569 (0.003491 to 0.003646) | 19.5% | 19.7% |
| Wales | 32 | 0.004008 (0.003842 to 0.004193) | 12.0% | 12.3% |
| Scotland | 57 | 0.002888 (0.002648 to 0.003119) | 39.0% | 30.5% |
| Northern Ireland | 18 | 0.001744 (0.001580 to 0.001940) | 111.5% | 22.7% |
| **United Kingdom** | **650** | one constant: 0.003446 (0.003369 to 0.003531) | **20.4%** (24.7% weighted) | **19.8%** (22.4% weighted) |

**Why one per nation.** Summed over each nation's constituencies, the single constant priced
roof area at 0.97 times the registered domestic PV in England, 0.86 in Wales, 1.19 in
Scotland and 1.98 in Northern Ireland. A constant per nation removes that bias, and the gain is
there: England, 543 of the 650 constituencies, prices the same either way, so the median over
all constituencies falls by only 0.6 points (90% from 2.2 better to 0.5 worse, constituencies
resampled in pairs; better in 49% of them). The roofclf test below measured 20.2% to 18.6% on
619 constituencies and its own roof table; the 31 it left out, whose band roofs the imaged
cells do not cover (15 in Scotland, 15 in England, 1 in Northern Ireland), are off by 29% at
the median. Whether Northern Ireland has less domestic solar per roof, or its register holds
less of it (its small systems were supported outside Great Britain's Feed-in Tariff), is not
settled here; either way the page now prices Northern Ireland at its register's level.

**The band is the whole range below 400 m&sup2;, not Germany's 200-400 m&sup2;.** Six bands
were scored against the register at one constant (`scripts/sub400_band.py bands`,
`results/sub400_band/united_kingdom_bands.csv`); the rule keeps 200-400 m&sup2; unless
another band lowers both the median and the capacity-weighted error by a tenth:

| Roofs priced | Median error | Weighted error | Spearman |
| --- | --- | --- | --- |
| 200-400 m&sup2; (Germany's) | 25.5% | 30.6% | 0.69 |
| 100-400 m&sup2; | 21.8% | 26.6% | 0.79 |
| 50-400 m&sup2; | 21.4% | 25.1% | 0.82 |
| **25-400 m&sup2;** | **20.4%** | **24.7%** | **0.82** |
| 100-200 m&sup2; | 22.5% | 26.7% | 0.79 |
| 50-100 m&sup2; | 23.7% | 29.0% | 0.81 |

British houses are small: most terraced and semi-detached houses have footprints well below
200 m&sup2;, so the German band leaves out much of the housing stock domestic systems sit on.

**What goes on the page.** The 16.9 million roofs below 400 m&sup2;, each at its nation's
constant (1,763 roofs outside every constituency's polygon take the nearest one), price at
7,224.4 MWp.
Roofs under a model outline or a mapped plant are dropped (VIDA traces a park's panel rows as
buildings). The 66,936 rooftop arrays below 400 m&sup2; drawn in OpenStreetMap, 540.4 MWp in
Verified, are **combined, not added**: the register counted them too, so each cell's estimate
is reduced by what is mapped there, never below zero. That leaves 6,686.7 MWp, of which 42.2
MWp lies in cells that were never imaged and stays off the map: **6,644.5 MWp** on the page.
Best rises by 6,046.2 MWp, less than that, because where the per-cell floor at Verified had
already lifted Best above the model's own figure, the estimate first fills that gap. By
nation the half holds 5,363.6 MWp in England, 394.1 in Wales, 424.6 in Scotland and 147.8 in
Northern Ireland; at one constant it held 5,165.1, 330.6, 517.5 and 302.3.

## Would roofclf price the rooftops better? A test on OpenStreetMap's labels (2026-12-02)

The United Kingdom is the one European country whose OpenStreetMap rooftop mapping looked
dense enough to train roofclf without calibration areas: the 2019-20 crowd campaign left
540,733 rooftop solar features. Simulated on Switzerland's register, densely mapped OSM
trained a ranker as well as the register itself did, as long as something else set the level
([Switzerland](switzerland.md#calibration-areas-simulated-on-the-register-2026-12-02)). Here
DESNZ sets it. The handicap is size: DESNZ's domestic mean is 4.05 kW, about 22 m&sup2; of
module, a fifth of one 10 m pixel (`scripts/united_kingdom_roofclf_osm_test.py`,
`results/united_kingdom_roofclf_osm_test/`).

**The test.** roofclf's own features, area-weighted as national scoring computes them, for all
20.2 million footprints in the 3,007 imaged cells (VIDA filled with OSM buildings, the
footprints the band is fitted on). 512,569 of the 540,733 OSM features the label pull puts on a
roof go to the footprint holding them or the nearest within 5 m, and 313,666 of the band's 16.9
million roofs of 25-400 m&sup2; carry one. A logistic roofclf (roof size and 15 spectral
features) was trained three ways, each roof scored by a model that never saw its 0.4&deg;
block: on every roof of the other folds (`national`), on the 87 constituencies OSM has mapped
to at least 30% of DESNZ's count (`dense`), and on the 9 register-checked 1.5 km boxes
(`box9`, whose 10 constituencies leave the evaluation). Each estimator was summed over the
band's roofs and priced at one constant against DESNZ, constituencies left out one by one,
over the 619 constituencies whose band roof area the imaged cells cover to 98%.

**Mapping is thinner per roof than per feature.** Counted by feature, OSM holds 31% of DESNZ's
domestic installations, the count that picked the 9 boxes; counted by roof it holds 17.6%
(313,666 of 1.78 million), 15% in the median constituency and 57% at most, because many roofs
carry several features. Only 2 constituencies reach half.

**The classifier ranks roofs, weakly.** Against OSM's labels the `national` model reaches AUC
0.700 (folds 0.694 to 0.715) and 0.651 within size bands; roof area alone reaches 0.642.
Training on the 87 best-mapped constituencies gives the same 0.700 as training on every roof,
as the Swiss simulation predicted; the 9 boxes, 13,746 roofs, give 0.645. Against labels this
incomplete an AUC is a floor, since an unmapped PV roof counts as a negative.

| Priced at one constant, 619 constituencies | Median error | Weighted by capacity | Spearman |
| --- | --- | --- | --- |
| Number of roofs of 25-400 m&sup2; | 19.9% | 23.8% | 0.83 |
| Roof size alone, sum of scores | 19.9% | 24.5% | 0.82 |
| Roof area of 25-400 m&sup2; (the band at one constant) | 20.2% | 24.4% | 0.82 |
| roofclf `national`, sum of scores | 22.2% | 26.1% | 0.81 |
| roofclf `dense`, sum of scores | 22.4% | 25.8% | 0.81 |
| roofclf `national`, score x roof area | 22.6% | 26.5% | 0.79 |
| roofclf `box9`, sum of scores | 24.7% | 30.5% | 0.75 |
| The roofs OSM has mapped, alone | 55.3% | 53.2% | 0.65 |

**roofclf loses to roof area, however it is trained.** The `national` sum of scores is 2.1
points worse than the band at the median (90% 0.6 to 4.1, constituencies resampled in pairs;
0.8 to 2.6 weighted by capacity) and better in 47% of constituencies; `dense` is 2.3 points
worse (0.6 to 4.1). A constituency's mean score does not follow its uptake: DESNZ kW per
m&sup2; of band roof and the mean score rank-correlate at -0.08 (Switzerland: 0.21). The
spectra add rank roof by roof and nothing constituency by constituency, which is what 22
m&sup2; arrays under a 100 m&sup2; pixel predicted. Counting roofs prices as well as their area
(19.9% against 20.2%, inside the noise).

**A constant per nation takes away roofclf's only gains and is the band's own fix.** With one
UK-wide constant, roofclf `national` beats the band only in Scotland (37.7% against 52.3%) and
Northern Ireland (84% against 108%), where that constant is badly off. With one constant per
nation, each constituency left out of its own nation's, the band falls to **18.6%** at the
median (21.9% weighted): England 18.7%, Wales 12.4%, Scotland 23.7%, Northern Ireland 23.0%.
roofclf `national` stays at 22.2%, now 3.6 points worse (1.5 to 5.0)
(`results/united_kingdom_roofclf_osm_test/per_nation.json`).

**What this means.** The United Kingdom has Europe's densest rooftop mapping and a register by
constituency, and roofclf still does not beat roof area there: the arrays are too small for the
sensor, as in France. The page keeps roof area priced against DESNZ. A constant per nation
measured better than one for the country, and has priced the page since 3 December
([above](#rooftops-below-400-m2-roof-area-priced-against-desnz)).

## What the page holds

- **Verified** is 577,030 OpenStreetMap features, 4,098 of them 400 m&sup2; and up holding
  12,754.9 MWp. Best adds 6,742.1 MWp, almost all of it the household roofs above; the
  per-cell floor (Verified plus whatever a person judged solar) lifts Best in 161 cells.
- **Hand-mapped rooftops**: 572,932 OpenStreetMap features below 400 m&sup2; hold 558.4 MWp,
  the work of the United Kingdom's rooftop mapping.
- By nation, England 16,720.2, Wales 1,415.1, Scotland 780.7 and Northern Ireland 345.3 MWp,
  against DESNZ's 20,111.2, 1,836.1, 939.3 and 424.8 MW: 83%, 77%, 83% and 81%. At one
  constant for the whole country (until 3 December) they were 88%, 74%, 97% and 117%:
  Northern Ireland read above its register because the single constant priced its roofs at
  twice its registered domestic PV (`results/sub400_band/united_kingdom_municipal.csv`).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 6,360 leads and 73 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 73 model outlines above 100,000 m&sup2; (27.9 km&sup2;). None counts
  until mapped or judged.
- **Large installation review**: 495 leads of 10,000 m&sup2; and up (12.0 km&sup2;), in
  JOSM.
- **Plausibility check**: 4 nations fail of 4, on the ground-to-rooftop ratio, which has
  little rooftop capacity to divide by here.
- **Rooftops below 400 m&sup2;**: the register holds homes only, so small systems on
  schools, farms and businesses are missing; within a constituency the estimate follows
  roof area, not uptake, and Scotland's constituencies are still off by 30% at the median
  with their own constant; and the page's 90% interval for this half borrows the spread of
  the module constant, since no interval of its own (the register fit's is 2% in England,
  5% in Wales and about a tenth in Scotland and Northern Ireland) has been wired into the
  atlas yet.
- **Calibration areas**: none drawn. roofclf trained on OpenStreetMap's rooftop mapping
  instead loses to roof area (above), so there is no rooftop classifier below 400 m&sup2;.

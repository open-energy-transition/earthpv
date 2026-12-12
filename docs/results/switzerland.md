# Switzerland: rooftops priced against the federal plant register, on the general model

Switzerland was set up on 25 November 2026 as part of the Europe-wide build, under the rules
every recent country follows: no calibration quadrats, the segmentation **localized** on the country's own OpenStreetMap labels and shipped only if
it beats the general model on a held-out region. The localized ResNet-50 lost, so the page
runs on the general `v28`. Its first page build failed on the federal plant register, which
lists Basel-Stadt, a canton the page has no row for (see below). With that fixed, it was
published on 2 December 2026 as a **first iteration**, a few hours after the first wave:
neither review page has been judged yet, so every very large model outline is still out of
the total. The same evening the rooftop half below 400 m&sup2; went on the page: roof area
priced against the federal plant register per commune (below).

Interactive: [Switzerland under Countries](../atlas-switzerland.md).

## Headline

| | |
| --- | --- |
| Verified | **773.9 MWp** (90% 655 to 906) |
| Best estimate | **6,087.1 MWp** (90% 5,298 to 6,986) |
| Generation | 7.51 TWh/yr from Best (90% 6.54 to 8.62), 1,234 kWh/kWp |
| Grid | 426 imaged cells of 0.1&deg;, of the 518 that cover the country; 25 of the 26 cantons (geoBoundaries ADM1; Basel-Stadt holds no cell centre) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 11 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.98 |

!!! warning "Rooftops below 400 m&sup2; are priced, not detected"
    Switzerland has **no calibration quadrats**, so there is no `roofclf` half. Below the
    400 m&sup2; segmentation floor, rooftop capacity is roof area priced against the federal
    plant register per commune: it puts the small rooftop fleet where the roofs are, at the
    level the register sets, and cannot see one village's uptake from the next. Best is
    6,101.0 MWp rooftop and 29.8 MWp ground. The federal statistic counts **9,498.6 MW** at
    the end of 2025, household rooftops included ([BFE and Swissolar, Statistik
    Sonnenenergie 2025](https://pubdb.bfe.admin.ch/de/publication/download/12679)), so Best is
    about 64% of it. The federal plant register holds 9,003.5 MW in operation at the end of
    September 2026, by canton. Panels imported from China from January 2017 to August 2026
    come to **799 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but
    the page does not call that a ceiling: Switzerland buys most of its panels through EU
    countries, and its fleet at the end of 2025 was about twelve times the panels it imported
    directly from China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **St. Gallen**: 22 cells, 249 of the country's 1,999 dissolved positives of
400 m&sup2; and up (12.5%), chosen by `pick_val_region.py` from the label map before
training; Luzern, with 321, is never the holdout.

| Compared at equal pixel precision (0.17) | Local `v51r_resnet50_switzerland` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 303) | 0.538 | **0.706** |
| Pixel IoU | 0.161 | 0.150 |

The general model never gets as precise as the local one, so both are compared at its best
precision, 0.17, which it reaches at threshold 0.98; the local model matches it at 0.004. There
the general model finds 17 points more of the held-out installations, well past the 0.02 rule,
so it ships, at 0.98. The general model agrees with the map on under a fifth of the
pixels it marks: much of that is on roofs nobody has mapped, or is not solar, which is why
the model's half of Best is the uncertain half. The decision is recorded in
`results/switzerland_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v51r_resnet50_switzerland` epoch 15 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 303) | 0.482 | 0.726 |
| of 1,000 m&sup2; and up (of 55) | 0.436 | 0.745 |
| of 500 to 1,000 m&sup2; (of 248) | 0.492 | 0.722 |
| Pixel IoU | 0.154 | 0.144 |
| Pixel F1 | 0.267 | 0.253 |

## Rooftops below 400 m&sup2;: roof area priced against the federal plant register

The register is the BFE's *Elektrizitaetsproduktionsanlagen* (opendata.swiss, source to be
credited), one row per unit with coordinates and a building id. The truth is photovoltaic
units of at most 100 kW, attached to or integrated in a building, in operation by 30 June
2026 (registration lags commissioning by months): 322,739 units, of which 320,708 carry
coordinates and are placed in their commune, **5,111.2 MW** in 2,104 communes. The median
unit is 11.9 kW. The register runs about 9% below the federal statistic, so the constant it
fits reads low against the statistic.

**Roofs of 200-400 m&sup2; are priced at one constant**, fitted so that VIDA's roof area (with
its OpenStreetMap fill) matches the register summed over the communes: **0.035251
kW/m&sup2;** (90% 0.034461 to 0.035968, communes resampled). Each commune predicted from all
the others is off by **23.0%** at the median (quartiles 11.2% and 42.3%) and 26.8% weighted
by capacity, Spearman 0.91 (`results/sub400_band/switzerland_fit.json`). Germany's 200-400
m&sup2; band is kept: of six bands scored against the register
(`results/sub400_band/switzerland_bands.csv`), 100-400 m&sup2; came closest (22.3% and
26.2%), not the tenth better on both errors that the rule asks before a band is changed.

**What goes on the page.** The 528,653 roofs in the band price at 5,108.3 MWp. Roofs under a
model outline or a mapped plant are dropped. The 45,773 rooftop arrays below 400 m&sup2;
drawn in OpenStreetMap, 396.7 MWp in Verified, are **combined, not added**: the register
counted them too, so each cell's estimate is reduced by what is mapped there, never below
zero. That leaves 4,712.7 MWp, of which 43.7 MWp lies in cells that were never imaged and
stays off the map: **4,669.0 MWp** on the page.

## Would roofclf price the rooftops better? A test on the register's own labels (2026-12-02)

Germany's register-calibrated roofclf lost to plain roof area at municipality scale, but its
classifier was handicapped twice: OpenStreetMap labelled about 3.6% of registered rooftop
units, and MaStR locates units only from 30 kWp ([Germany](germany.md#register-labels-a-better-classifier-that-makes-a-worse-estimate)).
The federal plant register removes both. It locates units of every size, median 11.9 kW,
about 66 m&sup2; at 0.18 kWp/m&sup2;, above Pakistan's 47 m&sup2; median array, so the arrays
are not too small for the sensor either. Switzerland is the fairest test of whether roofclf
can beat roof area anywhere rooftop solar is common
(`scripts/switzerland_roofclf_register_test.py`, `results/switzerland_roofclf_register_test/`).

**The test.** roofclf's own features, area-weighted as national scoring computes them, for
all 2,406,863 VIDA footprints in the 426 imaged cells. 307,197 of the register's 320,708 units
(4,863.5 of 5,111.2 MW) go to the footprint holding their coordinate or the nearest within
5 m, so 287,137 buildings (11.9%) carry a unit and every other building is a negative from a
register, not a guess. A logistic roofclf (roof size and 15 spectral features) was fitted on
four of five folds of 0.4&deg; blocks and scored the fifth, so every building has a score from
a model that never saw its neighbourhood. Each estimator was then priced at one constant
against the register and left out commune by commune, over the 1,970 communes whose roof area
the scored cells cover to 98%.

**The classifier ranks Swiss roofs less well than Pakistani ones**: AUC 0.763 (folds 0.756
to 0.768) and 0.707 within size bands, against Pakistan's 0.86; roof size alone reaches 0.659.

| Priced at one constant | Median error | Weighted by capacity | Spearman |
| --- | --- | --- | --- |
| Number of buildings | 24.5% | 30.1% | 0.90 |
| All roof area | 24.0% | 27.7% | 0.93 |
| Roof area of 200-400 m&sup2; buildings (the page) | 22.1% | 25.6% | 0.92 |
| Roof size alone, sum of scores | 21.3% | 25.5% | 0.93 |
| roofclf, sum of score x roof area | 26.6% | 30.9% | 0.92 |
| **roofclf, sum of scores** | **20.0%** | **23.1%** | **0.93** |
| A perfect classifier, roofs with a unit | 16.1% | 18.0% | 0.97 |

**Summed as scores, roofclf beats the band; summed as score times roof area, it loses**, as it
did in Germany. The score total, the expected number of roofs carrying a unit, is off by 20.0%
at the median against the band's 22.1%: 2.2 points better (90% 1.0 to 3.4, communes resampled
in pairs) and 1.3 to 3.7 points weighted by capacity, but better in only 54% of communes.
Against the same logistic on roof size alone it is 1.3 points better (0.6 to 2.3), so the
spectra carry a small commune-level signal here, which they did not in Germany. A perfect
classifier would reach 16.1%: roofclf goes about a third of the way from the band to it.
Credited roof area loses because a unit of up to 100 kW does not grow with its roof: a large
building carrying one small system counts its whole roof.

**The score tracks uptake weakly, also inside one cell.** Across communes, registered kW per
m&sup2; of roof and the mean score rank-correlate at 0.21. Among communes sharing a 0.1&deg;
cell (182 cells with five or more), the median correlation is 0.20, positive in 65% of cells.
In Germany the mean score was flat across municipalities (-0.031); the measurement
[left open there](germany.md#where-german-roofclf-actually-loses-and-what-does-not-fix-it)
comes out positive here, with complete labels.

**What this means for Europe.** The gain is real and small, and it needs labels that only a
register locating every unit can give. Where such a register exists it is itself a better map
than either estimate: Switzerland's places 95% of its small rooftop capacity on a building.
Elsewhere roofclf would train on OpenStreetMap labels, Germany's handicap, and its level would
follow the donor country. So the page keeps roof area priced against the register, and
roofclf is not run across Europe. If a country ever has complete labels and a reason not to
use its register directly, the sum of scores is the form to price, not score times roof area.

## Calibration areas, simulated on the register (2026-12-02)

Pakistan's roofclf is trained and priced on calibration areas mapped panel by panel. Would
such areas help in Europe, and could the densest OpenStreetMap mapping stand in for them?
Because the register places 95% of Switzerland's small rooftop capacity on a building, any
1.5 km box can be treated as a completely mapped area, with the register's buildings as its
labels and the register's kW as its capacity (`scripts/switzerland_quadrat_simulation.py`,
`results/switzerland_quadrat_simulation/`). roofclf is trained on the boxes' buildings and
priced in the count form at the boxes' kW over their score total; roof area is priced on the
same boxes; every estimate is scored against the register's 1,970 covered communes.

**How complete Swiss OpenStreetMap is.** Of the 287,137 buildings the register gives a unit,
4.2% carry a mapped solar feature; by capacity OpenStreetMap holds 7.8%. Mappers often trace
every panel row, so the 58,769 small features sit on only 19,841 buildings, 61% of which the
register also has. Of the 4,355 boxes with at least 150 buildings and 10 registered PV roofs,
8 are at least 80% mapped, in two clusters: Bonstetten, Stallikon and Wettswil am Albis
(Zurich) and Flawil and Degersheim (St. Gallen). The mapped-solar heatmap
(`scripts/heatmap_quadrat_candidates.py`) finds them, rank correlation 0.90 with completeness
and its top ten boxes 86% complete at the median, but a municipal count is a weak
certificate: of the ten boxes in communes the register counts as at least 80% mapped, two
are.

| Calibration areas | Their labels | The level from | roofclf | Roof area of 200-400 m&sup2; | Level, roofclf |
| --- | --- | --- | --- | --- | --- |
| 10 at random | complete | the areas | 23.6% | 25.5% | 1.05 (0.93-1.20) |
| 40 at random | complete | the areas | 21.7% | 23.2% | 1.04 (0.97-1.10) |
| 10 most densely mapped | complete | the areas | 59.3% | 43.3% | 1.66 |
| 40 most densely mapped | complete | the areas | 34.9% | 36.2% | 1.39 |
| 10 most densely mapped | OpenStreetMap's | their mapped capacity | 22.9% | 26.7% | 0.94 |
| 40 most densely mapped | OpenStreetMap's | their mapped capacity | 58.7% | 57.6% | 0.44 |
| 20 most densely mapped, training only | OpenStreetMap's | 40 random complete areas | **19.9%** | 22.5% | 1.04 (1.01-1.10) |

Median commune error and the national level (estimate over register); random designs are
the median of 30 draws, with the 10th to 90th percentile of the level. For reference, roof
area priced against the whole register misses a commune by 22.1%, and roofclf trained on the
whole register by 20.0%.

**Random, completely mapped areas work.** Forty of them give roofclf 21.7% and set the
national level between 3% low and 10% high: as good as roof area priced against the whole register, and
1.5 points better than roof area priced on the same areas. In a country with no register,
this is what a sample of calibration areas buys; in one with a register, it adds nothing the
register does not already give.

**The most densely mapped areas cannot set the level.** Mappers map where there is solar:
even mapped completely, the densest boxes price the country 39% to 66% too high. With
OpenStreetMap's own labels and mapped capacity the two errors cancel by chance at ten boxes
and fail beyond (0.68 at twenty, 0.44 at forty), the national-total lesson again.

**But they are a good training set.** Trained on the twenty densest boxes' OpenStreetMap
labels as they are, with the level from forty random complete areas, roofclf reaches 19.9%,
as good as a model trained on the whole register. Dense mapping teaches the classifier what
Swiss rooftop solar looks like; only a random sample can say how much there is. Forty random
1.5 km areas hold about 25,600 buildings and 3,200 roofs with solar to trace, about Pakistan's
41 areas' worth of mapping.

**Elsewhere in Europe**, the registers on disk give the same check by count (mapped small
installations over registered units, per municipality; `heatmap_quadrat_candidates.py
--validate-register`):

| Country | Register by | Mapped over registered, nationally | Municipalities at least 80% mapped | Boxes passing |
| --- | --- | --- | --- | --- |
| United Kingdom | constituency, households | 31% | 7 of 650 | 9 |
| Switzerland | commune | 9.6% | 19 of 1,792 | 10 (2 of them per building) |
| Germany | municipality | 3.0% | 38 of 9,068 | not rerun |
| Hungary | settlement, households | 1.0% | none | none |

Only the United Kingdom's mapping is dense enough to train a ranker nationally, and none of
these boxes is a calibration area: a register cannot certify a box, and the level must come
from areas drawn at random.

## What the page holds

- **Verified** is 63,130 OpenStreetMap features: 2,006 of them 400 m&sup2; and up hold 376.3
  MWp, and the 61,124 smaller ones (96% of them placed on a roof) 397.6 MWp. Best adds
  5,313.2 MWp, most of it the rooftops above; the per-cell floor (Verified plus whatever a
  person judged solar) lifts Best in 1 cell.
- By canton, Bern 843.6 MWp, Zürich 752.2, Aargau 539.4, Vaud 516.1 and St. Gallen 422.7.
- **Basel-Stadt has no row.** The page counts each cell in the canton holding its centre, and
  none lies in Basel-Stadt (37 km&sup2;): 41% of it falls in a cell centred in
  Basel-Landschaft, the rest in one centred across the German border. Its 68 MW in the
  federal plant register stay in the register's national figure but out of the canton bars,
  and the page says so. This is the case that had stopped the build
  (`scripts/official_capacity.py`, `switzerland_bfe`).
- **Solar thermal**: the scan found no concentrated solar power plant tagged with an
  electric output, so the page counts no CSP.
- **Mapping leads**: 6,983 leads and 4 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 4 model outlines above 100,000 m&sup2; (0.7 km&sup2;). None counts until
  mapped or judged.
- **Large installation review**: 229 leads of 10,000 m&sup2; and up (4.3 km&sup2;), in JOSM.
- **Rooftops below 400 m&sup2;**: within a commune the estimate follows roof area, not
  uptake, and the page's 90% interval for this half borrows the spread of the module
  constant, since no interval of its own (the register fit's is a few percent nationally)
  has been wired into the atlas yet. The constant converts band roof area into every
  registered rooftop unit of up to 100 kW, wherever it sits, so units on roofs above
  400 m&sup2; are priced through the band too, as in Germany.
- **Calibration areas**: none drawn yet, so no rooftop classifier below 400 m&sup2;. With this
  much rooftop mapping, Switzerland is a good place to draw the first ones.

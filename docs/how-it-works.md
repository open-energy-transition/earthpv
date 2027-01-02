# How it works

This page describes the pipeline as it runs today: **two detectors, split by placement
and calibration coverage rather than by size alone, combined into one evidence atlas**.
[Workflow](#workflow) tells the human story of how a
Sentinel-2 pixel becomes a verified OpenStreetMap feature. [Architecture](#architecture) is
the technical complement, covering what reads what, stage by stage, and
[what is optional](#the-main-workflow-and-whats-optional) alongside the default path.
[Methods](#methods) links out to the deep-dive reference page for each stage.
[The pipeline, step by step](pipeline-diagram.md) draws every step one country runs, with
its command, what it reads and what it writes.
[Comparison](#comparison-with-other-pakistan-solar-capacity-estimates) sets the resulting
figure against every other public estimate of Pakistan's solar fleet.

Two things deliberately live elsewhere, so that this page stays a description of the working
pipeline rather than a history of the project: [Experiments](experiments.md) is the record of
everything that was tried, including the majority that did not ship.

## Workflow

The technical novelty in EarthPV is not one model. It is a wheel that combines free
low-resolution imagery, open foundation models, human mappers working inside OpenStreetMap
with the high-resolution imagery they are already licensed to look at, and the local data a
country already keeps. The model does three of its six stations and people do the other
three; OpenStreetMap sits at the hub, because everything people map goes in there and comes
back out as counted capacity and as training labels. Each turn leaves the map more complete,
the models more local and the estimate better measured.

![The mapping flywheel: six numbered stations run clockwise round a ring with the OpenStreetMap logo at the hub. 1, detect from space with each country's TerraMind model and the small-installation classifiers. 2, publish the evidence atlas with mapping leads and areas to map. 3, people check the leads, judging the largest on review pages and mapping the real ones. 4, people map calibration areas completely. 5, people investigate local datasets such as registers and official statistics. 6, retrain the model and recalibrate on what was mapped. Arrows from stations 3 and 4 carry mapped panels into OpenStreetMap, and arrows out of it carry them to the atlas as counted capacity and to retraining as labels. A violet dashed arrow carries the false alarms people find at station 3 to a card inside the ring, the hard negatives, look-alikes with no solar in them, and on to retraining at station 6. A dashed frame round the whole wheel marks an LLM assistant that helps at every station but never edits OpenStreetMap, declares an area complete or signs off a number.](assets/figures/osm_ai_flywheel.svg#only-light)
![The mapping flywheel: six numbered stations run clockwise round a ring with the OpenStreetMap logo at the hub. 1, detect from space with each country's TerraMind model and the small-installation classifiers. 2, publish the evidence atlas with mapping leads and areas to map. 3, people check the leads, judging the largest on review pages and mapping the real ones. 4, people map calibration areas completely. 5, people investigate local datasets such as registers and official statistics. 6, retrain the model and recalibrate on what was mapped. Arrows from stations 3 and 4 carry mapped panels into OpenStreetMap, and arrows out of it carry them to the atlas as counted capacity and to retraining as labels. A violet dashed arrow carries the false alarms people find at station 3 to a card inside the ring, the hard negatives, look-alikes with no solar in them, and on to retraining at station 6. A dashed frame round the whole wheel marks an LLM assistant that helps at every station but never edits OpenStreetMap, declares an area complete or signs off a number.](assets/figures/osm_ai_flywheel.dark.svg#only-dark)

### Why the loop exists

Two licences pull in opposite directions, and the loop is what resolves them.

Sentinel-2 is free, global, and reprocessed every five days, but at 10 m per pixel a
typical rooftop array is four to twenty pixels. Esri, Bing and Mapbox imagery resolves
individual panels, but their terms allow a person to trace from them inside the
OpenStreetMap editor and do not allow a machine to be trained on them.

So the machine only ever reads Sentinel-2, and people only ever read the high-resolution
layers. The model proposes; a mapper disposes; the disposal is recorded in OpenStreetMap
as an ordinary, openly licensed feature; and that feature is legitimate training data for
the next model. Nothing proprietary crosses into the model, and nothing the model produces
is trusted until a person has looked at it.

The leads alone would turn the wheel for large arrays, which is how it started. Most of a
country's rooftop solar is too small for any 10 m model to outline, and a number for it
needs two things a lead cannot give: areas where *every* panel is mapped, to fit and check
the small-installation estimate on, and whatever the country itself already counts, to set
the result beside. Those are stations 4 and 5.

### The six stations

#### 1. Detect from space

`earthpv infer` runs the country's TerraMind checkpoint over every 0.1&deg;
cell of dry-season Sentinel-2 composites and writes one probability raster per cell. Below
the 400 m<sup>2</sup> floor, where an array has no outline in 10 m pixels, a per-building
classifier (`roofclf`) scores every roof and, where farm areas calibrate it, a pixel
detector (`groundclf`) scores small arrays beside fields ([two ways to see a
panel](#two-ways-to-see-a-panel-in-a-10-m-pixel)). Building footprints come from VIDA Open
Buildings, which is imagery-derived and therefore includes the small structures
OpenStreetMap does not yet have.

#### 2. Publish the evidence atlas and the leads

`earthpv postprocess` polygonizes each raster, attaches each candidate to a building
footprint, and scores it. The pipeline is deliberately **recall-first**: false positives
cost a mapper a few seconds, whereas a missed installation is invisible forever. Nothing is
dropped by the default export. What the priors do is reorder the queue so mappers hit real
installations first:

| Signal | What it does | Direction |
| --- | --- | --- |
| Building prior | overlap with, or distance to, a VIDA footprint | reorders |
| [Glint corroboration](methods/glint.md) | specular flashes consistent with one panel plane | boosts only |
| Pre-boom epoch check | high probability in 2021 imagery too, so probably not new PV | demotes |
| Vegetation veto | a crop cycle observed over the year, so not a panel | drops, into a separate clean file |

`earthpv export` writes GeoParquet, GeoJSON and a MapRoulette challenge ordered by
`rank_score`. The candidates more than 100 m from any solar installation already in
OpenStreetMap are the [mapping leads](results/leads.md); each country's atlas offers mappers
those a person has judged solar. The
atlas itself publishes the best estimate with its 90% range and every gap as a gap: cells
nobody imaged are hatched, an instrument that has not been calibrated reads "not measured"
rather than zero, and the candidate calibration areas still to map are drawn on the map, a
star on the one to start with.

#### 3. Check the leads

The largest outlines are checked first, in two reviews every country's run sets up. The
solar farms above 10 ha are judged on a page of Sentinel-2 pictures, the imagery the model
saw; a verdict counts in the atlas at the next rebuild, and it sorts the lead files: a park
judged solar that OpenStreetMap lacks moves to the country's confirmed-lead file, the first
the atlas offers mappers, and one judged not solar is dropped. The large installations
from 1 ha are reviewed in JOSM, where the real ones are mapped into OpenStreetMap and counted
from the map. A verdict EarthPV uses rests on free Sentinel-2 imagery or is an installation
mapped in OpenStreetMap, never on commercial imagery whose terms allow only tracing into
OpenStreetMap ([Check large installations](contribute/review.md)).

Mappers then open the leads in the OpenStreetMap editor, the confirmed ones first, find each on the
high-resolution layers and map the installation properly. Local mappers add what no imagery
shows: which industrial estate this is, whether the
roof belongs to a factory or a school, whether the array is net-metered. Leads carry no
completeness rule ([Map the leads](contribute/leads.md)).

A lead that turns out not to be solar is a result too. OpenStreetMap has no place for it, so
the review files keep it: each verdict stays with its model run and goes out with the
country's polygon release. Read together, the false alarms show what the model confuses with
panels in that country, and that is what the hard negatives of station 6 are built from.

#### 4. Map calibration areas

A calibration area is a box, usually 1 to 3 km across, in which a mapper traces **every**
visible panel down to the smallest rooftop unit
([the protocol](calibration-mapping-protocol.md)). New candidates are drawn at random across
a country's building-density range rather than picked by hand, so the sample is not chosen
for its solar. Complete areas are what the small-installation half is fitted and tested on:
`roofclf`'s leave-one-area-out skill, its coverage ratio and area recall per building size
and density stratum, and the density band a figure is published in all come from
them ([Calibration quadrats](methods/calibration-quadrats.md)). Pakistan has 41
in its fit, 19 of which set the coverage ratio. Why only complete areas can do this is
explained under [Ranking is not a level](#ranking-is-not-a-level). A country without any
publishes large installations only, and its atlas says so.

#### 5. Investigate local datasets

Every country keeps some count of its own solar: a register, the statistics office or
energy ministry, a utility's net-metering list, a published study. Each one found is read
for what it actually counts (registered or installed, AC or DC, rooftop or ground, above
which size) and for its licence, then drawn beside the atlas in its *Against official and
published figures* section, nationally and per province. None is treated as ground truth
for the map, and none is used to score it. A register that is legally complete and
geolocated goes further and becomes a calibration instrument: Germany's
[MaStR](methods/mastr-validation.md) replaces calibration areas for its small-installation
half and measures segmentation's precision, France's [ODRE register](methods/france-validation.md)
measured the module constant at 0.150 kWp/m<sup>2</sup>, and India's MNRE register puts
ground-mounted Best at 0.73 of registered with a rank agreement of 0.97 over 19 states.
Customs records give an [import ceiling](methods/validity.md#an-upper-ceiling-from-customs-data)
where a country has no domestic manufacturing.

#### 6. Retrain the model and recalibrate

Newly mapped installations come back through the live Overpass pull (`earthpv
overpass-labels`). `earthpv chips` cuts training windows around them and burns the label
polygons into per-pixel masks, and `earthpv train` fine-tunes TerraMind-tiny on the
country's own labels. The localized checkpoint ships only if it beats the general model on
a held-out region (a tie goes to the local one); see
[Detection model](methods/detection.md). This is where the wheel first paid off: the
label-driven compose in Punjab unlocked roughly 2,500 in-domain Pakistani positives, and
adding them tripled large-array recall there against the Germany-only model.

**Hard negatives** are the other half of what a retrain learns from: training chips centred on
look-alikes, with no solar in them, or with what is mapped there burned in as solar. They are
cut where open data names the look-alike, swimming pools and wastewater basins from
OpenStreetMap in Egypt, oil palm and mines from open land-cover maps in Indonesia, and not
from the verdicts themselves, whose use as training data is still an
[open question](open-questions.md). In Indonesia the owner's check of the leads named the
land covers; the retrained model, with 2,422 such chips and the newly mapped installations,
draws about half as many unmapped objects on random land as the general one, and the lead
file fell from 9,400 to 4,989
([register](experiments.md#indonesias-false-leads-land-cover-hard-negatives-and-a-fine-tuned-v28-2026-11-26)).
A country run adds the chips whenever a file of centres exists for the country; choosing the
look-alikes is a preparation step per country, and most countries do not have one yet
([Hard-negative mining](methods/calibration.md#hard-negative-mining)).

Newly registered calibration areas refit `roofclf` and its coverage ratio, can widen the
density band a figure is published in, and reviewed samples of the model's candidates
re-derive its precision table. The next turn of station 1 starts from all of it.

### An LLM assistant at every station

EarthPV is built and run with an LLM coding assistant, and the recommended setup is
[OpenCode](https://opencode.ai/) with **Mistral 5 Nano** (`mistral/mistral-5-nano`). The
repository is written to be read by an agent: `CLAUDE.md` holds the pipeline's current state,
its invariants and the mistakes already made ([running this with OpenCode or another coding
agent](reproduce.md#running-this-with-opencode-or-another-coding-agent)). For the shared
remote development setup, see [Agentic development environment](development-environment.md).
Around the wheel an assistant runs and watches the long stages, finds a country's registers
and statistics and reads them (India's MNRE register was fetched through the statistics
ministry's own data service this way), prepares candidate areas and review pages, gives a
first reading of a sample that a person then reviews, and answers mappers' questions about
the editors and tagging.

The boundary is fixed. An assistant never edits OpenStreetMap, never declares a
calibration area complete, and never signs off a validation or a published number: every
point where evidence enters the estimate is a person's call.

### Two ways to see a panel in a 10 m pixel

The pipeline runs two detectors, and the reason is not organisational, it is optical. A
Sentinel-2 pixel is 10 by 10 metres, and everything depends on how an array compares to
that square:

![The same Sentinel-2 10 metre pixel grid over three solar arrays. A 2,000 square metre array covers 20 pixels mostly with panel and has a clear shape to outline. A 400 square metre array, the segmentation floor, mostly covers only 3 pixels. A 100 square metre array covers no pixel even half way, peaking at 54 percent of one mixed pixel, leaving only a shifted spectral signature.](assets/figures/pixel_grid.svg#only-light)
![The same Sentinel-2 10 metre pixel grid over three solar arrays. A 2,000 square metre array covers 20 pixels mostly with panel and has a clear shape to outline. A 400 square metre array, the segmentation floor, mostly covers only 3 pixels. A 100 square metre array covers no pixel even half way, peaking at 54 percent of one mixed pixel, leaving only a shifted spectral signature.](assets/figures/pixel_grid.dark.svg#only-dark)

- **Above roughly 400 m<sup>2</sup> an array has a shape**, so detection works in the
  **spatial domain**: the fine-tuned TerraMind model labels each pixel and its outline
  becomes a candidate polygon. The [detection model page](methods/detection.md) walks
  through this on real installations, from a utility plant the model cannot miss to a
  715 m<sup>2</sup> rooftop it usually does.
- **Below the floor an array is a fraction of one mixed pixel**, so detection moves to
  the **spectral domain**: a panel-covered roof is a few percent darker than the same
  roof without panels, deepest in red and near-infrared, with a slight blue tint and a
  relative SWIR excess. No outline exists, so
  [the rooftop classifier](methods/roofclf.md) scores whole buildings on that signature
  instead, and its skill is measured on exhaustively mapped calibration quadrats.
  [How roofclf sees panels](methods/roofclf-physics.md) explains why silicon makes a roof
  darkest in the near infrared.

Neither domain proves an individual roof. The spatial detector tolerates false positives
because a person reviews every lead; the spectral detector is never read per building at
all, only summed into calibrated adoption rates. Both of those design choices follow from
the physics in the figure above.

### Where the spectral detector stops working

The physics above has a boundary, and France measured it. `roofclf` reaches 0.857 AUC in
Pakistan and 0.710 in France, 0.821 against 0.627 once building size is controlled for. The
interesting part is which explanation survives measurement, because the obvious candidates do
not.

**It is not the buildings.** French roofs carrying PV are essentially the same size as
Pakistani ones. What differs is what sits on them:

| | Median PV-bearing roof | Median array on it | Array's share of its roof |
| --- | --- | --- | --- |
| Pakistan | 195 m&sup2; | 54 m&sup2; | **0.309** |
| France | 202 m&sup2; | 24 m&sup2; | **0.119** |

A Pakistani array covers about a third of its roof; a French one about an eighth. That ratio,
not the building, is what a mixed pixel responds to, and the feature ablation shows it
directly:

| | Pakistan | France |
| --- | --- | --- |
| Footprint size only | 0.744 | 0.673 |
| **Reflectance only** | **0.833** | **0.672** |
| Size and reflectance together | 0.857 | 0.710 |
| What reflectance adds over size | **+0.113** | **+0.037** |

In Pakistan reflectance alone reaches 0.833: the sensor genuinely sees panel. In France
reflectance alone is 0.672, indistinguishable from footprint size alone at 0.673, so the
French model is a building-size model with a spectral decoration on top. The dilution reading
is supported by an external control: the same installations are recovered at 0.67 from
sub-metre imagery with no size gradient, so the signal is present in the scene and averaged
away by the pixel, rather than genuinely ambiguous.

**The regime is set by policy, not by landscape.** The France-Germany border is the natural
experiment, since climate and building stock are continuous across it and feed-in tariff
history is not.

![Two panels. Left, median mapped rooftop array against signed distance to the France-Germany border: France is flat at about 21 square metres across every ten-kilometre bin right up to the border, while the German series sits far higher and is erratic. Right, the same question asked of the two complete national registers cut to the same sub-36 kilowatt band: France averages 5.34 kilowatts peak per unit against Germany 10.41, a factor of 1.95.](assets/figures/border_array_size.svg#only-light)
![Two panels. Left, median mapped rooftop array against signed distance to the France-Germany border: France is flat at about 21 square metres across every ten-kilometre bin right up to the border, while the German series sits far higher and is erratic. Right, the same question asked of the two complete national registers cut to the same sub-36 kilowatt band: France averages 5.34 kilowatts peak per unit against Germany 10.41, a factor of 1.95.](assets/figures/border_array_size.dark.svg#only-dark)

French installations do not grow as they approach Germany. They sit at 20.5 to 21.7 m&sup2;
in every ten-kilometre band out to 60 km, and then the step happens at the line itself.

**How big the step is depends entirely on which instrument you ask, which is why the figure
carries two panels.** The geolocated comparison suggests roughly 5x, but its German side is
OSM at ~3.6% completeness and mappers trace large arrays first. Cutting both *complete*
registers to the same sub-36 kW band gives the unbiased answer: **5.34 kWp per unit in Alsace
and Moselle against 10.41 in Baden-Wuerttemberg, Rhineland-Palatinate and Saarland, a factor
of 1.95** over 42,694 and 1,004,930 units. Real, large, and half what the imagery-based
comparison implies.

That is the practical warning for any new country: the size regime, and therefore whether
`roofclf` can work at all, is a property of national subsidy design rather than of geography,
so it cannot be inferred from a neighbour.

**Three plausible fixes have been measured, and two of them do nothing.**

| Fix | Effect on French AUC within size band |
| --- | --- |
| 13x more training labels, from [OpenPVMapper](results/france.md#was-it-just-too-few-labels-no) | -0.010 |
| Authoritative footprints (French cadastre instead of VIDA) | +0.027 |
| Retraining segmentation on 18,577 French chips | no change in recall (0.0118) |

The footprint result is worth keeping even though it does not rescue the instrument: VIDA is
imagery-derived and in these communes finds 44,314 buildings where the DGFiP cadastre finds
103,697, missing 58% of buildings and 30% of the PV-bearing ones. Better footprints are a real
improvement to feature quality, and they close 14% of the gap to Pakistan. The remaining 86%
is the sensor.

**What this means for reading the atlas.** The sub-400 m&sup2; half of the method is
calibrated on installations that are small relative to the 400 m&sup2; segmentation floor but
still large relative to a 100 m&sup2; pixel. Where that stops being true, the instrument stops
working, and France has no `roofclf` half in its atlas for exactly this reason. The nearest
thing to the French regime inside Pakistan is the sparse-density stratum, already the least
well supported part of the coverage-ratio fit, and it should be read with this in mind.

### Ranking is not a level

`roofclf` does two jobs, and they need different evidence. Its **ranking** says which roofs
are likelier than others to carry panels. Its **level** says how much PV the roofs of a place
carry in total, which is the number the atlas prints. Any set of mapped panels can test the
ranking. Only a completely mapped area can set the level, because the level depends as much
on the roofs without panels as on the roofs with them, and only a complete area says which
roofs those are.

![Two panels. Left, one point per Pakistani calibration area: the share of the roofs roofclf flags that carry mapped PV, against the share of all the area's roofs that do. Every area sits well above the chance diagonal, and above a second marker showing roofs picked by size alone in the same number; precision ranges from 0.15 in Attock and 0.17 in Quetta to 0.70 in Hasal and Rahim Yar Khan, and all 41 areas together sit at 0.50 against a base rate of 0.13. Right, PV roofs inside the 19 areas that set the price against PV roofs mapped elsewhere in OpenStreetMap: the share roofclf flags agrees within 0.07 in every array-size bin, while the roofs mapped elsewhere sit near a segmentation lead three times as often, carry arrays of 100 to 400 square metres 1.6 times as often and read 1.2 to 1.3 times the panel cover of a same-sized roof in the areas.](assets/figures/ranking_vs_level.svg#only-light)
![Two panels. Left, one point per Pakistani calibration area: the share of the roofs roofclf flags that carry mapped PV, against the share of all the area's roofs that do. Every area sits well above the chance diagonal, and above a second marker showing roofs picked by size alone in the same number; precision ranges from 0.15 in Attock and 0.17 in Quetta to 0.70 in Hasal and Rahim Yar Khan, and all 41 areas together sit at 0.50 against a base rate of 0.13. Right, PV roofs inside the 19 areas that set the price against PV roofs mapped elsewhere in OpenStreetMap: the share roofclf flags agrees within 0.07 in every array-size bin, while the roofs mapped elsewhere sit near a segmentation lead three times as often, carry arrays of 100 to 400 square metres 1.6 times as often and read 1.2 to 1.3 times the panel cover of a same-sized roof in the areas.](assets/figures/ranking_vs_level.dark.svg#only-dark)

**Half the roofs roofclf flags carry no mapped PV, and that is the number it is set to.** The
41 Pakistani areas in the fit hold 130,418 roofs, 17,268 of them (13.2%) with mapped PV. At
the deployment threshold roofclf flags 22,184 roofs, and 11,092 of those have no mapped PV: a
precision of 0.50. The threshold is chosen that way. It flags as many roofs as the ranking
allows while precision holds at 0.50, so 0.50 is a setting, not a verdict. The number has to
be read against how common PV is, at the same count of flagged roofs:

| The same 22,184 roofs, picked by | Precision | PV roofs found | Mapped PV area on them |
| --- | --- | --- | --- |
| Chance | 0.13 | 17% | 19% |
| Roof size alone | 0.35 | 45% | 78% |
| `roofclf` | **0.50** | **64%** | **88%** |

A flagged roof is 3.8 times likelier than a random one to carry panels, and roofclf beats the
roof-size ranking in all 23 areas with enough PV to compare (left panel). A stricter cut is
purer: 83% of the top 1% of roofs carry PV, 75% of the top 5%. Every score here is out of
fold, from a model that never saw the roof's area. Two things keep per-roof precision from
going much higher. A typical array covers a fraction of one 10 m pixel ([the pixel
figure](#two-ways-to-see-a-panel-in-a-10-m-pixel)), so a roof of the kind that adopts PV
scores like one that has. And an area is complete only against the imagery it was mapped
on, so panels built since then count as false here: 0.50 is a floor.

**The roofs without PV do not inflate the figure where it is calibrated.** The atlas never
counts flagged roofs. It adds up every roof's score and turns the sum into capacity with the
coverage ratio, mapped PV area over score-weighted roof area, measured in these same areas per
building size and density stratum. In the areas 60% of the summed score sits on roofs without
PV (47% once weighted by roof area), and the coverage ratio is fitted with that share inside
it, so it is priced out.

**What can go wrong is that the share changes from place to place.** Precision runs from 0.15
in Attock and 0.17 in Quetta, where bright roofs score like panels, to 0.70 in Hasal and
Rahim Yar Khan. A coverage ratio carries the share of the areas it was fitted on to every
cell it prices, and where a cell's roofs differ, the level is off, in either direction. The
first two sparse areas read this way disagree in sign: the scores understate PV about 2.5
times in the Kasur gap area and overstate it about twice in the randomly drawn Qilla Abdullah
area, on 16 and 33 PV roofs, so pointers rather than answers. In Pakistan 2,937 of the 2,957
cells priced fall in the lower density band, which 9 areas set. This is why the
[random-cell review](methods/roofclf-national-validation.md) follows every national scoring,
and why a country whose areas show a ranking but no stable level publishes its small rooftops
as "not measured": Yemen's scores rank roofs well and price them worse than roof size alone.

**Mapped PV outside the areas tests the ranking, never the level.** Thousands of arrays below
400 m&sup2; are mapped across Pakistan outside the calibration areas: 7,538 in the
2026-10-25 pull, in 129 cells, which put mapped PV on 10,890 roofs inside the priced
density band. They look like free validation, and half of what they offer is. They were
mapped from segmentation leads, by screening areas and by chance finds; three accounts made
the last edit to 89% of them; and nobody checked the roofs around them. The right panel sets
them beside the PV roofs of the 19 areas that set the price, size bin by size bin:

- **Sensitivity transfers.** A PV roof mapped outside the areas scores like a PV roof inside
  them. Pooled over both density bands, the mean score differs by at most 0.03 in any array-size
  bin and the share flagged by at most 0.07; in every bin of either band the 90% interval of
  the difference contains zero. The comparison is made within "near a segmentation lead" and
  "not", since arrays found through a lead are the easier ones to see.
- **What got mapped does not.** The roofs mapped outside sit near a segmentation lead three
  times as often (15% against 5%), carry arrays of 100 to 400 m&sup2; 1.6 times as often, and
  read 1.2 to 1.3 times the panel cover of a same-sized roof in the areas. A coverage ratio
  fitted on them would carry that selection into the price.
- **The level cannot be read at all**: the set holds no roof without PV.

So the set is a standing out-of-sample check of sensitivity, re-run after each refit
(`scripts/roofclf_osm_positive_check.py`, which writes the verdict per size bin to
`results/pakistan_roofclf_osm_positive_check/`), and never a source for the coverage ratio.
The same missing half closed every other route to a level without complete areas tried so
far: a past image epoch as the negative set, prior-shift estimators and a donor country's
level ([Experiments](experiments.md)).

**Segmentation, asked the same question.** Inside Pakistan's 45 calibration areas the
published model drew 321 candidates, in 11 of them; the rest hold only PV too small for it.
3 have no mapped array within 100 m, the distance its [precision table](methods/calibration.md)
counts as a match, and 39 (12%) touch no mapped array: 19 of 284 on roofs, 20 of 37 on the
ground. That ground candidates are far less often real is why the table prices every
candidate by size and placement. Both counts are upper bounds for the same imagery-date
reason as above. The numbers are in `results/pakistan_calibration_area_false_positives.json`,
written by `scripts/calibration_area_false_positives.py` with the per-area table beside it.

### Two products fall out of one model

![Two products from one model: Sentinel-2 composites feed TerraMind, whose probability raster splits into a leads product of polygons for human review, which flows to OpenStreetMap through a MapRoulette challenge, and a capacity product of megawatts peak per building and grid cell, which flows to PyPSA-Earth as a grid CSV.](assets/figures/two_products.svg#only-light)
![Two products from one model: Sentinel-2 composites feed TerraMind, whose probability raster splits into a leads product of polygons for human review, which flows to OpenStreetMap through a MapRoulette challenge, and a capacity product of megawatts peak per building and grid cell, which flows to PyPSA-Earth as a grid CSV.](assets/figures/two_products.dark.svg#only-dark)

The split matters because the two products have opposite tolerances. On the leads path a
false positive is cheap and a miss is expensive, so the model runs hot. On the capacity
path there is no human in the loop at all, so every candidate is reweighted by a
**measured** probability of being real before its area is counted. Same rasters, different
accounting, documented in [Calibration](methods/calibration.md).

### Reproducing the loop

Every step above is a CLI command that is resumable and safe to re-run. The full runbook,
including how to start on a region with no pre-existing data, is in
[Setup New Country](reproduce.md).

## Architecture

[Workflow](#workflow) tells the human story: OpenStreetMap labels a model, the model
proposes leads, mappers dispose of them, and verified installations become the next
round of labels. This section is the technical complement: what actually reads what, stage
by stage, from raw Sentinel-2 pixels to the two published products. Each box below is a
real module or CLI stage; the [Setup New Country](reproduce.md) runbook runs them in this order.
For all 28 steps of a country run in order, with the review pages between them, see
[The pipeline, step by step](pipeline-diagram.md).

![How raw data becomes a mapping lead and a capacity number: Sentinel-2 composites and OpenStreetMap labels train a TerraMind checkpoint; four inference instruments (segmentation, the fraction head, glint, roofclf) read the same imagery; postprocess, density and the sub-400 square metre capacity step combine their outputs; a plausibility gate checks the capacity numbers; and four outputs follow: MapRoulette leads back to OpenStreetMap, a capacity atlas, a PyPSA-Earth grid CSV, and an evidence atlas.](assets/figures/architecture.svg#only-light)
![How raw data becomes a mapping lead and a capacity number: Sentinel-2 composites and OpenStreetMap labels train a TerraMind checkpoint; four inference instruments (segmentation, the fraction head, glint, roofclf) read the same imagery; postprocess, density and the sub-400 square metre capacity step combine their outputs; a plausibility gate checks the capacity numbers; and four outputs follow: MapRoulette leads back to OpenStreetMap, a capacity atlas, a PyPSA-Earth grid CSV, and an evidence atlas.](assets/figures/architecture.dark.svg#only-dark)

### Raw data, once

Three inputs, each reused everywhere downstream rather than re-fetched per stage:

- **Sentinel-2 L2A** -- 10-band dry-season composites (`local_source.py`'s
  `CompositeIndex` where a sibling project already downloaded a tile, otherwise
  `compose.py` builds one on demand from Planetary Computer STAC). Every instrument in
  the inference lane reads from this same set of rasters.
- **OSM / Overture solar labels** -- mapped installations from Overture's periodic
  snapshot, or a live Overpass pull for a region being freshly mapped
  (`earthpv overpass-labels`). This is both the training signal and, through the
  flywheel, the destination the pipeline's own output eventually feeds back into.
- **VIDA / Overture buildings** -- imagery-derived footprints (`buildings.py`), which
  matter because they include small, unmapped structures OpenStreetMap does not yet
  have. Buildings feed three downstream consumers directly: `postprocess`'s building
  join, `roofclf`'s per-building features, and the sub-400 m² capacity step's domain
  restriction. The diagram omits those three arrows to stay legible; the dependency is
  real in all three places.

### The main workflow and what's optional

`chips` cuts jittered training windows and burns label polygons into per-pixel masks;
`train` fine-tunes `terramind_v1_tiny` through TerraTorch into a checkpoint that
monitors validation mIoU. See [Detection model](methods/detection.md) for the model
internals and the two invariants (chip jitter, Hann-tapered overlap-add) that keep
inference from tiling into a grid of false positives.

From there, four instruments can read the same Sentinel-2 composites, but only two of
them are the **main workflow** -- everything else is optional, kept as evidence, a
secondary product, or a documented negative result:

| Instrument | Part of the main workflow? | Needs the trained checkpoint? | What it outputs |
| --- | --- | --- | --- |
| **Segmentation raster** (`infer`) | **Yes -- every mapping lead; all ground-mount capacity; rooftop &ge; 400 m² outside roofclf's calibrated cells** | Yes, the primary one | per-pixel PV probability; the only instrument with a polygon and a defended ≥ 400 m² floor |
| **[roofclf](methods/roofclf.md)** | **Yes -- every rooftop < 400 m², plus rooftop &ge; 400 m² inside its calibrated cells, where it replaces segmentation** | No, a separate lightweight classifier | per-building "does this roof carry PV," trained on exhaustively mapped calibration quadrats |
| **Glint matched filter** | Optional -- boosts the leads ranking only | No | specular-flash geometry consistent with one fixed panel plane; a physical corroboration, not a probability |
| **Fraction head** | Optional, not promoted (see below) | Yes, a separately trained checkpoint | per-pixel PV *coverage fraction*; drops the polygon, aims at sub-400 m² signal a segmentation threshold cannot see |

Glint needs no model fit at all. roofclf is trained, but on a different, much
smaller, hand-labelled corpus (the calibration quadrats), not on the segmentation
checkpoint. This matters for how much to trust agreement between instruments: two
signals that share no training data corroborating each other is real evidence; two
heads of the same checkpoint agreeing is not.

### Two optional instruments never got promoted past "evidence"

The fraction head is marked in the diagram as auxiliary, and SPPI, a zero-training
spectral index, is no longer drawn at all: each carries real signal, but roofclf already does its job with a calibration measured on the
quadrats. Neither is part of the main workflow, and the main workflow does not need them
to be:

- The fraction head recovers far more sub-400 m² PV area than segmentation (0.520 of
  mapped area against 0.023 in Lahore DHA, 0.042 against 0.000 in Karachi coastal), but
  its predicted/true ratio spans 0.042 to 2.077 across quadrats, a quadrat-supervised
  retrain that looked consistent in sample did not hold on its holdout, and as a roofclf
  input it lowers AUC on small buildings. It is therefore not in the evidence atlas; it
  appears only in the directional [growth map](results/growth.md). The `check-density`
  failure first blamed on it happened without it too and has since been fixed.
- SPPI beats roofclf on nothing (median AUC 0.823 against 0.874 on the same nine-quadrat
  evaluation; roofclf reaches 0.879 on the full 27-quadrat set it is fitted on) and adds nothing as a
  roofclf feature, but an AND-gate (roofclf **and** SPPI agreeing) raises precision by
  4 points at matched recall in the three quadrats where roofclf alone overestimates.
  Until 2026-11-13 that AND-gate was an internal floor under [the evidence
  atlas](#the-outputs-leads-the-evidence-atlas-and-what-else-comes-out)'s Verified tier;
  the owner then took SPPI out of the atlases, and it remains a research instrument only.

Glint is the one instrument in the "boosts only" lane: it can raise `rank_score`, never
lower it, because a missing glint on a real array (bad viewing geometry, wrong season)
is common, while a glint on something that is not PV is rare. It is optional -- the
leads queue and the evidence atlas both work without it -- but costs nothing to leave on.
See [Solar glint](methods/glint.md) and [Panel pose from glint](results/pv-pose.md).

### Combine, rank, and gate

- **`postprocess`** polygonizes the segmentation raster, joins each candidate to a
  building footprint, and computes `rank_score` -- the ranking the leads queue is sorted
  by. Glint corroboration boosts this score; nothing here demotes a candidate to zero,
  because a false positive on this path costs a mapper seconds and a miss is invisible
  forever.
- **`density`** aggregates the same candidates into per-building, per-cell and
  per-region MWp using three metrics (`*_det`, `*_exp`, `*_cal`) described in
  [Capacity density](methods/density.md). This is segmentation's own **≥ 400 m² total**,
  rooftop and ground-mount; below that floor the recall correction cannot rescue what
  was never detected, and `ge400-roof-capacity` below supersedes its rooftop component
  wherever roofclf has been calibrated.
- **`roof-classifier` → `roofclf-score-national` → `sub400-capacity`** fits `roofclf` on
  the calibration quadrats, scores every VIDA building nationally, then restricts to the
  2,957 of 4,463 cells whose building density matches the quadrats, explicitly refusing
  to rescale that figure to a national total. It
  covers roofclf's **< 400 m² population**, a separate module (`sub400_capacity.py`) not
  merged into `density.py`.
- **`ge400-roof-capacity`** applies the same domain restriction and coverage-ratio
  conversion to buildings roofclf flags at **or above** 400 m², and its output
  *replaces* `density`'s own rooftop estimate for those buildings, inside those same
  cells only -- measured better there (0.896 AUC against segmentation's 0.73-0.78 on
  identical buildings). Outside the calibrated cells, and for every ground-mount
  candidate, `density`'s own segmentation-based figure stays authoritative. Both
  functions feed the same evidence atlas.
  [The rooftop classifier](methods/roofclf.md) walks the whole path, from a hand-mapped
  square kilometre to the atlas numbers, with a flow chart.
- **`check-density`** (`plausibility.py`) is the only automated check between `density`
  and publishing: a ground-mount-to-rooftop capacity ratio per region and a
  single-cell concentration check, both tuned so the pre-fix 18.3 GWp Pakistan run
  (Gilgit-Baltistan 166 MWp of ground-mount against 0.8 MWp of rooftop) fails and the
  current run passes. It has no CI hook -- `data/` is gitignored, so a human must run it.

### The outputs: leads, the evidence atlas, and what else comes out

Everything converges on the main workflow's two outputs, plus optional extras built from
the same underlying artifacts:

- **MapRoulette leads → OpenStreetMap** (main workflow). Every candidate, ranked, with a
  human verifying each one before it becomes a map edit. False positives are cheap here.
- **The evidence atlas** (main workflow, and this project's **primary output**). Reports
  **Best estimate**, this project's own highest defensible figure: hand-mapped OSM
  installations, plus segmentation's ground-mount detections, plus rooftop &ge; 400 m²
  from roofclf inside its calibrated cells and from segmentation elsewhere, plus
  roofclf-alone density below 400 m² -- OSM overlap removed rather than double-counted
  throughout, and floored per cell at what a person has actually mapped (**Verified**, the
  hand-mapped capacity alone). An earlier, looser tier,
  **Ceiling** (a flat-precision, uncalibrated upper bound), was removed on 2026-08-06: a
  later roofclf refit's lower deployment threshold roughly doubled it with no
  accompanying validation, so it had stopped being a meaningful bound.
- **PyPSA-Earth grid CSV** (a byproduct of the main workflow's `density` stage, no extra
  computation). No human in the loop, so every candidate is reweighted by a *measured*
  probability of being real (`configs/calibration/`) before its area counts. See
  [Calibration](methods/calibration.md).
- **Optional extras, same artifacts, not required for the above**: the plain segmentation-
  only capacity atlas (`earthpv atlas` with no `--sub400-*` flags, what a country with no
  mapped quadrats yet gets), the
  rooftop potential/saturation atlas, and the retired config-driven national dashboard
  bundle (`earthpv dashboard`, kept working but no longer built by this site -- Results
  links directly to each standalone artifact page instead).

### Where each stage is documented in depth

| Stage | Main workflow? | Module | Read next |
| --- | --- | --- | --- |
| Labels, buildings | Yes | `labels.py`, `overture.py`, `buildings.py` | [Scale to a new country](reproduce.md#scale-to-a-new-country) |
| Chips, train, infer | Yes -- the segmentation checkpoint every polygon comes from | `chips.py`, `train.py`, `infer.py` | [Detection model](methods/detection.md) |
| postprocess, export | Yes -- every mapping lead, any size | `postprocess.py`, `export.py` | [Segmentation & the building map](methods/segmentation.md) |
| density, calibration | Yes -- segmentation's ≥ 400 m² total, rooftop and ground-mount | `density.py`, `capacity_calibration.py` | [Capacity density](methods/density.md), [Calibration](methods/calibration.md) |
| roofclf | Yes -- < 400 m² rooftop, plus ≥ 400 m² rooftop inside the calibrated cells | `roofclf.py`, `sub400_capacity.py`, `roofclf_ge400_capacity.py` | [The rooftop classifier](methods/roofclf.md), [Calibration quadrats](methods/calibration-quadrats.md), this page's [Ranking is not a level](#ranking-is-not-a-level) |
| Plausibility gate | Yes | `plausibility.py` | this page's [Combine, rank, and gate](#combine-rank-and-gate) section |
| Atlas | Yes -- the evidence atlas, the primary output | `atlas.py` | [Capacity map](results/capacity.md), [Growth](results/growth.md) |
| Glint | Optional -- boosts leads ranking only | `glint.py` | [Solar glint](methods/glint.md), [Panel pose](results/pv-pose.md) |

## Methods

The stages above have their own deep-dive reference pages, kept separate from this
narrative overview because several of them (capacity density especially) are
substantial technical documents in their own right:

| Page | What it covers |
| --- | --- |
| [Detection model](methods/detection.md) | The TerraMind fine-tune, chip jitter and the tiling invariants that keep inference from gridding into false positives |
| [Capacity density](methods/density.md) | The four capacity metrics, recall correction and credible intervals, the sub-400 m² bracket, and the plausibility gate |
| [Solar glint](methods/glint.md) | The physical glint-corroboration signal, with an [image gallery](glint_examples.md) |
| [Calibration](methods/calibration.md) | How raw candidate area becomes a defended, probability-weighted capacity number |
| [Calibration quadrats overview](methods/calibration-quadrats.md) | Current status of every hand-mapped ground-truth quadrat |
| [Quadrat protocol](calibration-mapping-protocol.md) | How to map a new calibration quadrat to the standard the others were held to |

## Experiments

Most of what has been tried in this project did not ship, and the negative results are the
map of where Sentinel-2's 10 m resolution limit actually sits. That record has its own page
rather than a section here:

- **[Experiments](experiments.md)** -- the full register, with a verdict on each and the
  measurement behind it. Everything from the in-domain training chips that tripled recall to
  the three super-resolution variants that did nothing, plus links to every deep write-up.

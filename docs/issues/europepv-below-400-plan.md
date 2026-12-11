# EuropePV below 400 m²: closing the gap, plan, 2026-12-03

!!! note "A RELEASE PLAN, COUNTRY BY COUNTRY (2026-12-11)"

    `europepv-below-400-release-plan.md` turns this page into a release plan: a figure below
    400 m² on every member of the Europe atlas, in one of five stated forms, with the order of
    work. It also revises one finding here: with Pakistan's production model and no Hungarian
    labels, roofclf places Hungary's register total per settlement at a median error of 51.4%,
    where roof area errs by 88.3% (3,066 settlements, each left out). "roofclf does not help in
    Europe" holds where roof area is already good (Germany, the United Kingdom), not where it
    fails. The inventories on this page still stand.

!!! note "PLANNED (2026-12-03)"

    Nothing on this page has been built beyond what it names as built. It orders the work
    for the estimate below 400 m² across Europe in four parts: (1) the registers that already
    exist, (2) countries with only a national figure, (3) the estimator to aim for, (4)
    high-resolution imagery across Europe and the located datasets others have made, such as
    DeepPVMapper's OpenPVMapper for France. Measured for it on 2026-12-03: how many random
    areas set a level (Switzerland's register, `scripts/area_sample_size.py`) and
    OpenPVMapper priced against the French register per commune. The register, orthophoto
    and dataset inventories are desk research of 2026-12-03, to verify before use. Parent
    plan: `europepv-synchronous-area-plan.md`; open question 23.

## Where it stands

Above 400 m² every European atlas measures with its own localized Sentinel-2 model. Below
400 m², three atlases carry an estimate, roof area priced against a register: Germany
(MaStR), the United Kingdom (DESNZ) and Switzerland (the BFE plant register). Everywhere else
the page says "not measured", and in the countries with large residential markets that is
most of the capacity.

| Country | Best (MWp) | Official total (MW, as of) | Best / official | Below 400 m² on the page | Route |
|---|---:|---:|---:|---|---|
| Germany | 86,009.9 | 111,960.5 (2025-09-30) | 77% | roof area, MaStR | done |
| Spain | 41,776.7 | 49,900.0 (2025-12-31) | 84% | not measured | part 1 (Catalonia), part 2 |
| Italy | 19,972.6 | 43,687.0 (2025-12-31) | 46% | not measured | part 2 |
| Netherlands | 4,567.3 | 29,426.5 (2025-12-31) | 16% | not measured | part 1 |
| Poland | 9,110.2 | 27,105.5 (2026-08) | 34% | not measured | part 2 |
| Turkey | 17,598.4 | 25,926.7 (2025-12-31) | 68% | not measured | not inventoried |
| France | 13,447.1 | 24,433.1 (2024-12-31) | 55% | not measured | part 1 first, part 4a |
| United Kingdom | 21,228.7 | 23,402.1 (2026-09-30) | 91% | roof area, DESNZ, per nation | done |
| Belgium | 970.8 | 12,128.3 (2026-09-30) | 8% | not measured | part 1 |
| Greece | 7,292.4 | 12,033.0 (2026-08-31) | 61% | not measured | parts 2 and 3 |
| Austria | 938.2 | 10,885.1 (2026-09-30) | 9% | not measured | part 3, part 4a |
| Switzerland | 6,087.1 | 9,498.6 (2025-12-31) | 64% | roof area, BFE register | done |
| Hungary | 4,673.9 | 8,349.0 (2025-12-31) | 56% | not measured (fit fails) | part 2 |
| Portugal | 6,193.6 | 7,396.0 (2026-09-30) | 84% | not measured | part 1 |
| Denmark | 2,683.1 | 5,468.0 (2026-09-30) | 49% | not measured | part 1 |
| Czechia | 2,432.8 | 5,074.1 (2026-09-30) | 48% | not measured | part 2 |
| Slovenia | 140.9 | 1,571.0 (2025-12-31) | 9% | not measured | part 2 |
| Croatia | 369.0 | 1,184.7 (2025-12-31) | 31% | not measured | part 2 |
| Slovakia | 739.8 | 1,028.0 (2025-12-31, unofficial) | 72% | not measured | part 3 |
| Sweden | 769.2 | none in `official_capacity.yaml` | | not measured | part 1 |
| Luxembourg | 40.5 | 746.4 (2025-12-31) | 5% | not measured | part 2 (not inventoried below national) |

Best from `docs/assets/landing/earth.json`, official totals from
`configs/external/official_capacity.yaml` (first entry per country). Best over the official
total is not the gap below 400 m² alone: it also holds detection misses above 400 m², solar
farms above the merge cap still waiting for review, and differences of scope (DC against AC,
off-grid). But the lowest ratios (Belgium 8%, Austria and Slovenia 9%, the Netherlands 16%)
are the residential markets. Norway, Finland and the Baltic states are running (2026-12-02);
Bulgaria and Romania are not published from here.

## What has been measured (do not re-derive)

- **Roof area priced against a register works where the register exists.** Fitted with each
  municipality left out, the median error per municipality is 19.8% in the United Kingdom
  (one constant per nation, on the page since 2026-12-03; 20.4% at one constant), 23.0% in Switzerland and
  31.4% in Germany (35.6% for the half Germany publishes). It fails in Hungary (87.9%): a bias
  with settlement size, villages holding 0.58 of what one constant gives them and towns with
  over 1,000 band roofs 1.35 times, that no roof band or density stratum removes.
- **No constant transfers between countries.** kWp per m² of roof in the 200 to 400 m² band:
  Switzerland 0.0353, Germany 0.0321, Slovenia 0.0153, Hungary 0.0143, Czechia 0.0130,
  Romania 0.0082, Croatia 0.0030 (the United Kingdom 0.0034 on roofs of 25 to 400 m²). A
  level needs a national figure or a sample.
- **The rooftop classifier (roofclf) does not help in Europe.** It lost to roof area in
  Germany (48.4% against 37.8% median municipal error) and in the United Kingdom (22.2%
  against 20.2%), won by two points in Switzerland only with a register that labels every
  roof (20.0% against 22.1%), and fails at the sensor in France.
- **Sentinel-2 cannot see the arrays.** On France's 14 hand-mapped communes its recall is
  0.000 for arrays of 0 to 20 m² and 0.095 for 200 to 400 m², against OpenPVMapper's 0.58 to
  0.80 on the same arrays from sub-metre imagery; retraining on 17,059 French chips does not
  move it. The modal French array is 20 m², a fifth of one pixel.
- **Random areas set a level; densely mapped OSM areas do not.** On Switzerland's register,
  10, 20, 40 and 80 random 1.5 km areas give the national level to ±23%, ±16%, ±11% and ±8%
  (90%); boxes of 6 km vary less (CV 0.36 against 0.44), 35 of them for ±10%. The most densely
  mapped OSM boxes, even completely labelled, set the level 39 to 66% too high: dense mapping
  trains, it never prices.
- **A located dataset is not automatically a better geography.** OpenPVMapper's polygon area
  below 72 kWp, priced against the French register's units below 72 kWp with one national
  constant (0.1425 kW per m² of its polygons), errs by a median 36.2% per commune (44.9%
  weighted, Spearman 0.79, 21,490 communes; 32.4% where the register holds 200 kW or more).
  That is no better than roof area elsewhere. Its IGN flights differ in date by département
  and the comparison is not date-matched yet (part 4a).

## Part 1. Use the registers that already exist

**What.** For every country that publishes small PV per municipality or region: an entry in
`configs/external/pv_registers.yaml`, its preparation in `scripts/pv_register_prep.py`, the fit
with `scripts/sub400_band.py` (roof band chosen by the `bands` rule, error measured with each
municipality left out) and the atlas's `small_rooftop` block. It is the machinery that put the
half on the United Kingdom's and Switzerland's pages (034b224). The register prices roof area
in kW directly, so France's module-constant question (open question 6) does not arise.

Inventory of 2026-12-03 (desk research; "opened" means the dataset or its API was read):

| Country | Source (publisher) | Unit | Small class | Vintage | Licence | Note |
|---|---|---|---|---|---|---|
| **France** | registre national agrégé (ODRÉ: RTE and the DSOs) | IRIS (the commune where it has none) | below 36 kW, kW and count | 2026-09-30; year-ends 2020-2025 on disk | Licence Ouverte 2.0 | opened; almost all rooftop; France's imagery window is 2024, so interpolate the year-ends |
| **Netherlands** | StatLine 85005NED (CBS) | gemeente | up to 15 kWp, homes and businesses apart; above 15 kWp split roof and field | 2025, first half of 2026 provisional | CC BY 4.0 | opened (OData); 12.6 GWp of 29.4 is systems of 15 kWp or less |
| **Portugal** | Total UPAC mensal (E-REDES) | freguesia and postcode | 0-4, 4-20.7, 20.7-30, 30-1,000 kW | monthly, 2026-10 | CC BY 4.0 | opened (API); mainland only; self-consumption units, some ground-mounted; DC or AC not stated |
| **Belgium, Flanders** | list of decentralised production installations (Fluvius) | one row per installation, postcode | any (kVA per unit) | 2026-10-31, quarterly, 1.13 million rows | Fluvius's own open-data terms | opened; inverter kVA (AC), not kWp |
| **Belgium, Wallonia** | ORES decentralised production by locality (ODWB) | localité | up to 10 kVA | yearly, 2020-2025 | CC0 | opened; the ORES network only (not RESA's Liège); single-installation localities pooled |
| **Sweden** | EN0123 (Energimyndigheten) | kommun | below 20 kW | 2025 (51 kommuner suppressed), 2024 complete | to check | the atlas was built elsewhere (PR #53) |
| **Spain, Catalonia** | self-consumption register (Generalitat) | one row per installation, municipality | any (kW per unit, occupied area) | monthly | to check | the rest of Spain only per autonomous community (MITECO), no size split; the national RADNE sits behind a CAPTCHA |
| **Denmark** | CapacityPerMunicipality (Energinet, Energi Data Service) | kommune | none (all solar) | monthly | CC BY 4.0 | opened; ground parks must come out first (OSM plants and the segmentation's ground layer), or use Statistics Denmark's one-off table (up to 10 kW per kommune, November 2022) |

Not usable at municipal level, so part 2: **Italy** (GSE's report gives counts and MW per
province for all sizes, size classes only nationally; Atlaimpianti is offline "in
aggiornamento", covers incentivised plants only and forbids bulk download and commercial use),
**Poland** (microinstallations up to 50 kW, 1,636,673 units and 13,876.7 MW at the end of 2025,
reported per grid operator only), **Czechia** (all PV per kraj, size classes national only),
**Hungary** (the settlement register is on disk but its fit fails).

**Order:** France (largest absolute gap with a register on disk), the Netherlands and Belgium
(the lowest Best over official: 16% and 8%), Portugal, Sweden, Catalonia, Denmark. The
United Kingdom's constant per nation went on the page on 2026-12-03 (20.4% to 19.8% over 650
constituencies, Northern Ireland 112% to 23%).

**Gates before a page carries it** (proposed):

1. Median error per municipality, each left out, no worse than Germany's published 35.6%.
2. No settlement-size bias: register over estimate per quintile of settlement size within
   0.75 to 1.33 (Hungary's 0.58 to 1.35 fails).
3. Footprints checked for holes and filled from OSM where VIDA has them (Spain's and the
   Netherlands' had block-shaped holes).
4. The register's vintage stated, and moved to the imagery window only through the register's
   own dated vintages (France's ODRE year-ends, `france_validation.interpolate_to_date`).

A country that fails 1 or 2 gets its level only, with the geography marked unmeasured (part
2's page state), until part 2's model passes for it.

**France first.** The largest gap measured against a register on disk: ODRE's year-end
vintages 2020 to 2025 are already in `data/register/`, with units below 36 kW aggregated per
commune or IRIS and no rooftop flag (below 36 kW is taken as rooftop; to be checked against
the hand-mapped communes, where ground arrays below 36 kW are rare). France sits off the
global lattice like Germany. Its footprints are raw VIDA, never checked for holes; the DGFiP
cadastre gives footprints per INSEE code in about 2 s where VIDA has holes. Part 4 tests
OpenPVMapper as the way to place each commune's register total, against roof area.

**Effort.** About 1 to 2 days per register (download, adapter, fit, page); France 3 to 4 days
with the footprint check.

## Part 2. Countries with only a national figure

**Who.** Czechia (ERU, installations up to 100 kW, 2,559 MW), Slovenia (household self-supply,
815 MW) and Croatia (self-supply customers, 240.8 MW) have a national small-PV figure. Partial:
Greece (only the rooftop programme of up to 10 kW; net-metered systems in no register found),
Austria (E-Control's national figure up to 1 MW, which includes larger plants), Slovakia (an
industry estimate only), Bulgaria (a per-unit register with settlement codes but no licence,
and household systems largely missing), Hungary (a settlement register whose geography fails,
part 1). Italy (province totals of all sizes, size classes national only) and Poland
(microinstallations per grid operator only) join them, as does Spain outside Catalonia
(self-consumption per autonomous community). Romania's atlas is built elsewhere and is not
published from here.

**Method.** The level from the national figure, at its stated vintage. The geography from a
model fitted across the countries that do have municipal registers:

- response: log of register kW per m² of band roof, per municipality;
- covariates known everywhere: settlement size (Eurostat's LAU population), building density
  and the roof-size mix from the footprints, degree of urbanisation (DEGURBA), income (NUTS 3
  GDP per head, or finer where published), irradiance (the cached PVGIS probes);
- fitted on Germany, Switzerland, the United Kingdom and, once part 1 has them, France, the
  Netherlands, Belgium, Portugal and Sweden, with each country's level absorbed by rescaling;
- tested leaving one country out: its predictions rescaled to its true national total, median
  error per municipality against plain roof area (the null). Hungary is the hard case, since
  its failure is the settlement-size bias the model is meant to remove;
- shipped only if it beats roof area in most held-out countries and in Hungary. Otherwise
  the page shows roof area, labelled as a modelled geography, not a measured one.

This is the EuropePV plan's transfer test (fit Germany, predict the others), generalised from
one constant to covariates. The page also needs a "geography unmeasured" state, still to be
built (open question 23).

**Finer data that exists but is not open** (worth a request, each named in the 2026-12-03
inventory): Poland's "Mój Prąd" subsidy figures per gmina (the national fund has released them
to the press on request); Brussels per commune (Brugel shared them with a university thesis);
Hungary's household-plant database per district (MEKH, cited in a 2025 statistical article);
Lower Austria's PV counts per Gemeinde (eNu's "PV-Liga", ranked municipalities only);
Croatia's connected generation per substation (HEP ODS hosting-capacity annex); Denmark's
per-unit register map (Energistyrelsen); Italy's Atlaimpianti once it is back online (GSE);
Slovenia per občina (charts in a 2026 University of Ljubljana presentation, source unnamed).
Greece has rooftop and net-metering figures per island system only (HEDNO); Austria,
Slovakia, Bulgaria and Slovenia publish nothing below the national or Land level that was
found.

**Effort.** About 1.5 to 2 weeks: the covariate table (LAU boundaries and population, DEGURBA,
NUTS 3 GDP), the pooled fit and the leave-one-country-out test.

## Part 3. How to estimate it ideally

The target that parts 1, 2 and 4 approximate:

- **Estimand.** Count, module area and capacity of PV installations below 400 m² of modules
  (about 72 kWp at 0.18 kWp/m²) on roofs of any size, at a stated date, per municipality and
  per 0.1° cell. It is the roofrank Germany test's estimand.
- **Frame.** Every building (VIDA with OSM fill), with its roof area by band.
- **Registers as totals.** Wherever a register exists, the estimate is made to add up to it at
  the register's resolution (calibration weighting): a per-unit register needs only placing,
  a municipal one placing within each municipality, a regional or national one placing and a
  model.
- **A probability sample where no register exists**, and to audit registers, the module
  constant and any detector: blocks or roofs drawn with known chances, stratified by density
  band and roof size (and a detector's score, part 4), mapped in OpenStreetMap on open dated
  orthophotos. The map is the verdict and stays maintained there. From Switzerland's register:
  about 40 random 1.5 km areas for ±11%, 80 for ±8%; from the Germany design, 2,209 roofs for
  about ±9%. Expect 40 to 80 areas per country without a register for ±10 to 15%. A detector
  as the helper variable should cut that; by how much is what part 4 measures first.
- **Estimators.** A stratified ratio or regression estimator with roof area or a detector's
  count as the helper variable; small-area estimation (Fay-Herriot) for the municipal map;
  bootstrap intervals (normal ones under-cover in these simulations); count and area estimated
  apart, capacity from the module constant or the register's mean kW per unit.
- **Dates.** Each sample area is valid as of its flight date. It moves to the imagery window
  only through dated register vintages or official monthly statistics, stated on the page.
- **Where neither a register nor a sample exists**, the page says "not measured".

**Germany is the test of the machinery.** The roofrank draw (local branch `roofrank-germany`,
not pushed: 2,209 roofs and 166 hidden register units as controls on the mappers, open DOP
orthophotos per Land) checks the survey's level and intervals against MaStR, which no other
country can. Mapping its first batch of 300 roofs is the first step of this part; it also
measures time per roof, which sizes every other sample.

**Countries that need a sample:** Slovakia, Bulgaria and Austria (no usable register), Greece
(partial), the second ring (the western Balkans, Ukraine, Moldova), and Germany as the audit.

## Part 4. High-resolution imagery across Europe, and the datasets others have made

### 4a. Located datasets to integrate

Found on 2026-12-03 (web research; the first five records were opened). Only France has a
national, located, open rooftop layer with measured quality; Austria has a national layer
with none stated.

| Dataset | What | Imagery | Quality | Licence | Role here |
|---|---|---|---|---|---|
| **OpenPVMapper v3** (Kasmi, 2026-07-24, DOI 10.5281/zenodo.21534856) | 1,135,850 rooftop installations in mainland France, about 15.0 GWp; merges DeepPVMapper, OSM, FRPV and manual corrections; fields include surface, tilt, azimuth, kWp, the RNB building id, sources, first and last vintage seen | IGN BD ORTHO, 20 cm | its own review: precision about 74-75% (1,862 checked), 71.5% from one source, 96.9% from two, 98.2% from three (38% have two or more). This project's check on 14 hand-mapped communes: recall 0.67, precision 0.555-0.582 (optimistic: those communes are its correction layer); priced by the register, 36.2% per commune | CC BY 4.0 (its OSM rows come from ODbL data) | geography for France's register half (test first), training labels (two or more sources), leads |
| **DeepPVMapper** detections (Kasmi) | about 590,000 installations, about 2.9 GWp (2026 release), part of OpenPVMapper | IGN 2022-2025 | alone about 45% precise (OpenPVMapper's review) | data CC BY 4.0, code MIT | leads only |
| **FRPV** (Nerot and Thebault, v3.1) | probability that each building carries PV, 95 of 96 départements | 2024 aerial imagery | in its paper (Applied Energy 2025), not checked here | Etalab 2.0 | a per-building helper variable for France |
| **Austria, BOKU** (Wiesenhofer, v1, 2026-01-05, DOI 10.5281/zenodo.18152782) | PV panel polygons across Austria, rooftop and ground, with estimated Wp and modelled yearly output | BEV orthophotos, 20 cm, 2021-2023 | none stated | CC BY 4.0 | Austria has no small-PV register: a helper variable for part 3's sample there, once the sample has measured it; three to five years older than the imagery window |
| **BDAPPV** (Kasmi et al., 2023) | image thumbnails with PV masks and metadata (surface, kWp, tilt, azimuth, date) for over 28,000 installations; **not located** (city and département only) | Google 10 cm (under Google's terms: not usable here) and IGN 20 cm | n/a | compiled data CC BY 4.0, metadata CC0, IGN images Etalab 2.0 | training (IGN half only); its surface and kWp per installation could check France's module constant (open question 6) |
| Germany, KIT (Krikau and Keller, 2025) | rooftop and ground labels, automatic for all of Hesse, manual for parts of Hesse and NRW | state orthophotos, 20 cm | n/a | CC BY-SA 4.0 (share-alike) | training labels, if share-alike suits the release |
| Netherlands, Kadaster for CBS | PV detected per BAG building (false positives 8.4%, false negatives 10.6%) | aerial | as left | no open release found | ask CBS; training sets WP5 and Emmen are CC BY 4.0 |
| Denmark, SolarDK | segmentation and classification sets, labels from the building register | aerial | n/a | CC BY 4.0 | training labels |
| United Kingdom, UKPVGeo (Stowell, 2020) | 260,000+ installations, crowd-mapped | n/a | n/a | ODbL | it is OSM, so not independent |
| Global inventories (Kruitwagen 2021, Global Renewables Watch, TZ-SAM, Song and Feng 2026) | utility and commercial scale | SPOT, PlanetScope, Sentinel-2 | Global Renewables Watch recall 19.6% at object level | CC BY 4.0 or MIT; TZ-SAM CC BY-NC | not for below 400 m² |

**The method closest to part 3 is already published for France.** Kasmi, Saint-Drenan, Dubus
and Blanc, "Nationally Consistent, Locally Incomplete: A Bayesian Remote-Sensing Audit of
Rooftop Photovoltaic Registries" (arXiv 2609.16294, 2026-09-14), correct the detector's
capacity by its measured precision (people checking a subset of detections) and recall
(installations found independently, from OSM and manual annotation), and put French rooftop
PV up to 36 kWp at 4.03 GWp (99% interval 3.96 to 4.11), within 3.3% of the transmission
operator's connection data (3.90 GWp). Their recall sample is not purely random, which a
probability sample (part 3) would fix. Code and replication data are on Zenodo
(10.5281/zenodo.21925115, 10.5281/zenodo.22729786).

**Rules for any of them.** A model output is not validation (France's rule for OpenPVMapper):
it can place a total, train a model or point a mapper to a roof, but it is never Verified and
never judges an estimate. Every polygon carries its imagery date. Each dataset is
de-duplicated against OSM and the segmentation outlines before it enters an atlas, and its
licence is read before it is downloaded.

**OpenPVMapper (DeepPVMapper, France) first:**

1. Date-match it. OpenPVMapper carries the first and last vintage in which each array was
   seen, and its DeepPVMapper export a detection year, not a flight date; IGN's flight index
   gives the date per département. Interpolate the ODRE year-end vintages to it and measure
   the per-commune error again.
2. Compare it with roof area in France (part 1's fit), each commune left out.
3. If it wins, place each commune's register total onto its polygons (area-weighted, the
   polygons corroborated by two or more sources first; the dataset's own validation puts
   single-source precision at 71.5% against 96.9% for two sources), with roof area where a
   commune has no polygon (65 communes with register capacity have none).
4. Watch solar thermal: on the hand-mapped communes 137 of OpenPVMapper's 1,325 polygons
   without mapped PV underneath sit on hot-water collectors.
5. Ask its author, a volunteer partner of the project, for flight dates per polygon and a
   refresh on the newest IGN flights.

### 4b. An EarthPV detector on open orthophotos

**Why.** As the helper variable of part 3's sample, as located geography for the register
half, and as leads for mappers. Not as a total on its own: priced by the register,
OpenPVMapper is not yet better than roof area (36.2% per commune). A detector that sees
panels is a far stronger helper than anything from Sentinel-2: OpenPVMapper's recall is
0.67 and flat across sizes where Sentinel-2's is 0.01.

**Imagery: two kinds.** What an image's licence allows decides what it can do here, and there
are two kinds that matter:

| Kind | What the licence allows | Examples | What EarthPV may do with it |
|---|---|---|---|
| **Tracing into OSM only** | a permission for OpenStreetMap contributors to derive data into OSM, and nothing else | Esri World Imagery, Bing, Mapbox; Norway's Norge i bilder; Italy's PCN 2012; Hungary's FÖMI 2015-2016; many agencies' letters to OSM | open it in an OSM editor and map. What is mapped is OSM, which the 2026-11-20 rule admits. Never download or store it, never run a model on it, never put it on a review page |
| **May be processed outside OSM** | an open licence: download, automated processing, model training, publishing derived data with attribution | IGN's BD ORTHO and ORTHO HR (Licence Ouverte 2.0), the imagery OpenPVMapper is made on; the German Länder's DOP; the Netherlands, Czechia, Slovakia, Slovenia, Spain, Austria (CC BY 4.0); Luxembourg and Brussels (CC0); Poland (free by law) | everything the first kind allows, and also a detector, training labels and derived polygons, once the owner admits such imagery (decision 6) |

Two kinds sit in between. Some open licences carry conditions: share-alike (the Balearic
Islands under CC BY-SA, Bologna under ODbL) or non-commercial (EOX's Sentinel-2 mosaics, CC
BY-NC-SA). These are usable if the condition suits the release. Other layers state neither a
licence nor a permission (many Swiss, Polish and French municipal layers). Treat those as
tracing only where the OSM wiki records a permission, and otherwise leave them alone until
the licence has been read.

**What JOSM's list holds.** (The published version for mappers is
[Imagery you may use](../contribute/imagery.md).) JOSM's imagery list
([wiki](https://josm.openstreetmap.de/wiki/Maps), read from its machine-readable index on
2026-12-03) has 582 orthophoto layers, current and historic, for Europe and Pakistan.
`scripts/josm_imagery_inventory.py` sorts every layer by kind and writes
`results/josm_imagery_licences.csv`, one row per layer. Each row records the licence, its
source, and how the call was made: read on the publisher's own page (`agency`, 93 layers),
taken from a compiled list such as the OSM wiki's list of the German Länder (`secondary`,
119), or taken only from the index entry (`index`, 370). Of the 325 current layers, 100 may
be processed (12 of them with conditions), 175 are tracing only and 50 state nothing. Per
country, the best layer of each kind and the count of current layers:

| Country | May be processed outside OSM | Tracing only, or unclear | Current layers in JOSM (processed / tracing / not stated) |
|---|---|---|---|
| Germany | every Land's DOP, 20 cm: dl-de/zero in NRW, Berlin and Hesse; CC BY 4.0 in Lower Saxony, Mecklenburg-Vorpommern, Bavaria, Schleswig-Holstein and Bremen; dl-de/by-2.0 in the rest | city layers (Mainz, Worms, Freiburg, Erlangen, Stuttgart) with permission letters only; Bavaria, Schleswig-Holstein and Bremen are open but not in JOSM's list, so not for tracing | 25 / 12 / 1 |
| France | BD ORTHO and ORTHO HR, 20 cm; ORTHO Express 2025 and 2026, 20 cm (all Licence Ouverte 2.0); metropolitan layers of 4 to 10 cm (Licence Ouverte, as indexed) | IGN's Pléiades mosaic 2025-2026 (IGN's record says Licence Ouverte, but the satellite licence beneath is institutional and non-commercial: ask IGN); Mayotte's Pléiades Neo scenes | 19 / 9 / 6 |
| Spain | PNOA, 25 cm (CC BY 4.0); Catalonia, the Basque Country, Navarre, Aragon, Valencia and Madrid (CC BY, as indexed); the Balearic Islands (CC BY-SA) | Castile and León, the Canary Islands (permission letters only) | 8 / 2 / 0 |
| Italy | South Tyrol (CC0), Bologna (ODbL); Tuscany, Emilia-Romagna and Aosta Valley under CC BY 4.0, not in JOSM | PCN 2012, national, 50 cm: OSM only, local copies forbidden. AGEA's national set is for public bodies only, and Lombardy, Veneto, Piedmont and Sardinia pass on AGEA's terms | 4 / 2 / 1 |
| Netherlands | Beeldmateriaal, 7.5 to 8 cm, yearly (CC BY 4.0) | none | 2 / 0 / 0 |
| Poland | Geoportal's national orthophoto, true orthophoto and time series (free for any use under the 2020 geodetic law) | city layers, mostly unstated | 6 / 4 / 12 |
| Belgium | Flanders, 15 cm, yearly (free-reuse licence, attribution); Wallonia, 25 cm (CC BY 4.0; a physical copy of about 581 GB); Brussels UrbIS, 5 cm (CC0) | Flanders' preliminary imagery (unstated) | 3 / 0 / 1 |
| Austria | basemap.at Orthofoto, about 30 cm (CC BY 4.0); BEV's DOP, 20 cm RGBI, flights 2022 to 2025, bulk download (CC BY 4.0, not in JOSM) | Tyrol, Vienna, Vorarlberg and Styria (permission letters as indexed; probably open data, not read) | 1 / 7 / 1 |
| Switzerland | SWISSIMAGE, 10 cm (swisstopo open data, source named) | cantons and cities: 17 with permission letters, 17 unstated | 1 / 17 / 17 |
| Czechia | ČÚZK, 12.5 cm (CC BY 4.0) | Prague, Plzeň, Hradec Králové (unstated) | 4 / 0 / 6 |
| Portugal | DGT 2018, 25 cm, and 2021 north, 30 cm (CC BY 4.0) | OrtoSat 2023, 30 cm: Pléiades Neo under Airbus's licence, downloads for Portuguese public bodies only | 3 / 1 / 0 |
| Denmark | the spring orthophoto, from 15 cm, yearly (CC BY 4.0; the summer orthophoto is not free) | none | 2 / 0 / 0 |
| Slovakia | orthophoto mosaic, 15 to 20 cm (CC BY 4.0) | none | 3 / 0 / 0 |
| Slovenia | DOF025, 25 cm (CC BY 4.0) | Ljubljana (unstated) | 1 / 0 / 1 |
| Croatia | DGU's orthophoto 2023-2024 (Croatian open licence: attribution, date, changes marked; WMS only, no download service) | Zagreb 2018 | 2 / 1 / 0 |
| Luxembourg | 10 cm, winter 2025 (CC0) | two land-consolidation layers of 2015 | 2 / 2 / 0 |
| Sweden | Lantmäteriet, 16 cm (CC BY 4.0 as a high-value dataset, after applying on Geotorget, with a GDPR check; not in JOSM, not approved for OSM editors); Gothenburg (CC0); Lantmäteriet's historic orthophotos (CC0) | Stockholm (the index says CC0, the city's specification keeps its copyright); Kalmar, Linköping, Sollentuna | 2 / 7 / 0 |
| Finland | NLS, 0.5 m (CC BY 4.0; finer resolutions not open) | Helsinki and Turku regions (permission letters) | 1 / 6 / 0 |
| Estonia | Maa- ja Ruumiamet (its 2025 open licence; the 2025 imagery is public; a 2026 bill would cap the public resolution and delay it) | cadastre and forestry overlays | 1 / 2 / 0 |
| Latvia | cycles 1 to 6, to 2018, 25 cm (CC BY 4.0) | cycles 7 and 8, 2019 to 2024: a paid service, free to state bodies only | 0 / 1 / 0 |
| Lithuania | none found | ORT10LT: allowed in 2013 only as a background in OSM editors | 0 / 1 / 0 |
| Norway | none | Norge i bilder: a licensed product, traced from the viewing service only | 0 / 5 / 0 |
| Hungary | none (recent national imagery is sold) | FÖMI 2015-2016 and city layers | 0 / 12 / 1 |
| Bulgaria | none | the agriculture ministry's orthophoto: public access limited, copies sold with a non-distribution declaration | 0 / 4 / 0 |
| United Kingdom | none national (APGB is for the public sector; the Environment Agency's OGL photography is patchy) | Hampshire 2013, Surrey 2007-2009 | 0 / 2 / 1 |
| Greece, Romania | none: no local layer in JOSM's list | only the worldwide layers | 0 / 0 / 0 |
| Worldwide | OpenAerialMap (CC BY 4.0 per image, sparse); Landsat and EOX's Sentinel-2 mosaics, too coarse below 400 m² | Esri World Imagery and its Clarity beta, Bing, Mapbox, imagico.de | 10 / 4 / 0 |

Counts are current layers (category `photo`). Historic layers are in the file: 257 of them,
138 processable (5 with conditions), mostly yearly series from Flanders, Wallonia, Brussels, France and Germany,
useful for dating an array. The Ukrainian (66) and Moldovan layers are in the file but not in
the table.

**Three things the kind does not settle.**

- **Open is not traceable, and traceable is not open.** A CC BY 4.0 layer without an ODbL
  waiver may be processed but not traced into OSM. Bavaria and Schleswig-Holstein (no request
  made) and Bremen (answer outstanding) are open for EarthPV's own detector and training, but
  not for tracing; the roofrank test holds their uploads for that reason. The other way
  round, an `index` row marked tracing-only may be open data whose licence the entry does not
  name. It stays tracing-only until its licence is read.
- **The data licence is not the service's terms.** Bulk processing should use the publisher's
  download service (IGN's Géoplateforme, PDOK, the Länder's open-data portals, ČÚZK's ATOM
  feed, BEV's download, Flanders' download.vlaanderen.be), not thousands of requests to the
  tile service an editor reads, which many publishers limit. Rate limits were not checked.
- **The law is opening more of it.** Orthophotos are an EU high-value dataset: Implementing
  Regulation (EU) 2023/138 lists orthoimagery under earth observation and environment. Since
  9 June 2024, member states must publish their newest and historical orthophotos, at every
  level up to 1:5,000 (or finer where only finer exists), under CC BY 4.0 or freer, through
  an API and as a bulk download; the EEA, Norway included, follows from 1 August 2026. The
  regulation binds the states and is not itself a licence. Hungary, Romania, Greece,
  Bulgaria, Italy's AGEA, Latvia's cycles 7 and 8, Lithuania and Norway had not published so
  when read. Sweden's Lantmäteriet and Portugal's DGT already publish theirs as high-value
  datasets. Asking an agency for its high-value release is the cheapest route to imagery of
  the second kind where this plan has none.

What this means for the plan:

- **The countries without a register mostly have imagery of the second kind.** Austria (BEV,
  with a bulk download), Slovakia, Slovenia and Czechia can carry both a mapped sample
  (part 3) and a detector. Greece, Bulgaria, Hungary and Romania cannot carry a detector. Their
  samples are mapped into OSM from the editor's imagery (Esri, Bing), which the rule allows
  because the map is the verdict.
- **A detector cannot run on open imagery in the United Kingdom, Italy (outside a few
  regions), Hungary, Greece, Romania, Bulgaria, Norway or Lithuania**, nor on Latvia's
  imagery after 2018. Sweden needs an application to Lantmäteriet and a personal-data check.
  The United Kingdom has its register half already.
- **Flight dates are best in Flanders, Wallonia, Poland, Slovakia, Luxembourg and Brussels**,
  and per commune for France. Most mosaics mix dates: check the date of every sample area
  before drawing it, as for Pakistan's calibration areas.
- **Pakistan has no imagery of the second kind**: no local layer in JOSM's list, and about
  1 km² of 2025 drone imagery in Sindh on OpenAerialMap. Imagery that may be processed there
  has to be bought ([bought imagery](../bought-imagery-calibration.md#pakistan-a-random-sample-for-the-level-below-400-m2)).

**Labels.** Registers that place units on buildings (Switzerland's EGID, all sizes; Denmark's
BBR and the Netherlands' registers linked to BAG, where they can be had), MaStR's located
units of 30 kWp and up,
OpenPVMapper and BDAPPV for France, OSM rooftop PV (positives only), and solar-thermal tags as
hard negatives.

**This machine's limits.** One GTX 1060 and drives 88 to 100% full (the SD card has 234 GB):
orthophotos are streamed over buildings and never stored, and only vectors are kept. Order of
magnitude, not measured: at 20 cm a building and its margin are about 150 by 150 pixels, so
Slovakia's 2.7 million buildings are about 6 x 10^10 pixels, a few hours of inference, and
Germany's 27.9 million about a day and a half; the download, perhaps 10 to 25 GB of tiles for
Slovakia and 150 to 250 GB for Germany, is the bottleneck, as it is for compose.

**Order.**

1. Train on the label sources above; hold out whole regions.
2. Run it on part 3's sample areas only, and measure its precision and recall per stratum
   against the mapped truth. That measurement is what the model-assisted estimator needs.
3. Go wall to wall in a country only where the sample shows the helper variable shrinks the
   interval enough to be worth it, starting with a small country without a register
   (Slovakia or Slovenia).

**Effort.** About 2 weeks to a first detector (data loaders for a new imagery type, training,
the held-out check); per country, days of streaming.

### 4c. Sentinel-2 stays where it measures

Above 400 m² and for ground-mount at every size. The step-change signal that dated small
Pakistani arrays is not pursued for Europe: adoption here spans 2008 to 2026, much of it before
Sentinel-2, clouds thin the series, and in Pakistan its capacity estimate failed a control area
with no PV.

## Order of work

| # | Part | What | Effort | Waits on |
|---:|---|---|---|---|
| 1 | 1 | France's register half: ODRÉ below 36 kW per IRIS, footprint check, the gates | 3 to 4 days | nothing |
| 2 | 4a | OpenPVMapper date-matched against roof area in France | 2 to 3 days | 1 |
| 3 | 1 | Netherlands, Belgium (Flanders, Wallonia), Portugal, Sweden, Catalonia, Denmark | 1 to 2 days each | nothing |
| 4 | 1 | The United Kingdom's constant per nation on the page | done 2026-12-03 | |
| 5 | 3 | Germany's roofrank batch 1 (300 roofs) mapped, then `apply` and `gate` | mapper time | owner (mappers, OSM uploads in four Länder) |
| 6 | 2 | The covariate geography model and its leave-one-country-out test | 1.5 to 2 weeks | 1 and 3, for enough countries |
| 7 | 2 | The "geography unmeasured" page state; level-only halves for Czechia, Slovenia, Croatia, Poland, Italy | 2 to 3 days | 6, or the owner's call to ship roof area labelled as modelled |
| 8 | 3 | A random sample in one country without a register, Austria or Slovakia (open imagery, dates per area): draw, map in OSM, estimate | weeks of mapping | 5, owner |
| 9 | 4a | The Austrian BOKU layer measured against step 8's sample | 2 days | 8 |
| 10 | 4b | The orthophoto detector: labels, training, a run on step 8's areas | about 2 weeks, then days per country | owner (imagery rule, GPU time against country runs) |

Steps 1, 3 and 6 need no owner decision and no mapping, and between them reach every country
with a municipal register; steps 5 and 8 are where people's time goes.

## Decisions for the owner

1. The gates for a register half on a page (part 1), and whether such a half earns Silver
   (already open, open question 23).
2. France: the register half on roof area, or placed by OpenPVMapper once part 4a's test is
   in.
3. Whether to map random samples in the countries without a register, who maps, and on which
   open imagery.
4. Whether to build the orthophoto detector, given GPU time against the country runs and disk.
5. Contact with DeepPVMapper for flight dates and a refresh.
6. Whether open government orthophotos, and detections made on them (OpenPVMapper, the
   Austrian layer, an EarthPV detector), may feed capacity or training: an addition to the
   2026-11-20 rule, which names Sentinel-2 and OSM only. This concerns only imagery of the
   second kind in part 4b's table (an open licence); imagery licensed for tracing into OSM
   only (Esri, Bing, Mapbox and the like) stays inside the editor whatever is decided.
   Mapping into OSM from either kind, where its licence permits tracing, is already allowed.
7. Whether to ask the agencies that have not yet released their orthophotos as a high-value
   dataset (Hungary, Greece, Romania, Bulgaria, Italy's AGEA, Latvia, Lithuania) for that
   release, which EU law has required since 9 June 2024.

## Sources

Read on 2026-12-03 unless stated.

- Registers: ODRÉ, [registre national agrégé](https://odre.opendatasoft.com/explore/dataset/registre-national-installation-production-stockage-electricite-agrege/);
  CBS, [85005NED](https://opendata.cbs.nl/ODataApi/OData/85005NED); E-REDES,
  [Total UPAC mensal](https://e-redes.opendatasoft.com/explore/dataset/8-total-upac-mensal/);
  ODWB, [ORES decentralised production by locality](https://www.odwb.be/explore/dataset/ores-electricite-puissance-des-productions-decentralisees-par-localite-annuel/);
  Generalitat de Catalunya, [self-consumption installations](https://analisi.transparenciacatalunya.cat/d/2b4s-skfm);
  Statistics Sweden, [EN0123](https://www.scb.se/EN0123); URE,
  [microinstallation report](https://www.ure.gov.pl/download/3/20600/RaportPrezesaUREart6auOZE.pdf);
  ERÚ, [quarterly report Q1 2026](https://eru.gov.cz/sites/default/files/obsah/prilohy/ctvrtletnizprava2026iq.pdf).
- Imagery licences (2026-12-03): JOSM's [imagery list](https://josm.openstreetmap.de/wiki/Maps)
  and its [index](https://josm.openstreetmap.de/maps), sorted by `scripts/josm_imagery_inventory.py`
  into `results/josm_imagery_licences.csv`, whose `source` column gives the page read for each
  `agency` row; the high-value datasets regulation,
  [(EU) 2023/138](http://publications.europa.eu/resource/celex/32023R0138);
  [BEV DOP](https://data.bev.gv.at/geonetwork/srv/api/records/ba4b0a47-8349-44d7-86ff-2edeb7877783);
  Lantmäteriet's "Användningsvillkor för värdefulla datamängder" (2025-02-01) and its
  [STAC catalogue](https://api.lantmateriet.se/stac-bild/v1);
  [IGN ORTHO Express](https://data.geopf.fr/csw?service=CSW&version=2.0.2&request=GetRecordById&id=IGNF_ORTHO-EXPRESS&outputSchema=http://www.isotc211.org/2005/gmd&elementSetName=full);
  [Portugal's OrtoSat terms](https://www.dgterritorio.gov.pt/sites/default/files/ficheiros-dgt/Termo_de_utilizacao-OrtoSat2023.pdf);
  [Norway, Kartverket's terms](https://www.kartverket.no/en/api-and-data/terms-of-use) and
  [Geovekst's permission to OSM](https://community.openstreetmap.org/t/tillatelse-til-a-bruke-norge-i-bilder/82988);
  [Latvia's open data](https://www.lgia.gov.lv/en/atvertie-dati);
  [Italy's PCN and OSM](https://wiki.openstreetmap.org/wiki/Italy/PCN).
- Orthophotos: the [OSM editor-layer index](https://osmlab.github.io/editor-layer-index/imagery.geojson);
  [German Länder and OSM](https://wiki.openstreetmap.org/wiki/User:Mafeu/OpenGeoData_Services_der_Bundesl%C3%A4nder_in_Deutschland_und_Stand_der_Verwendbarkeit_f%C3%BCr_OSM);
  IGN, [BD ORTHO](https://geoservices.ign.fr/bdortho) and
  [flight dates per commune](https://www.data.gouv.fr/datasets/date-des-prises-de-vue-aeriennes-ign-bd-ortho-par-commune);
  [Netherlands 2026](https://data.overheid.nl/dataset/77581-luchtfoto-beeldmateriaal-2026-5cm---8cm-rgb-open-data);
  [swisstopo SWISSIMAGE](https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10);
  [BEV](https://www.bev.gv.at/en/Services/Products/Remote-Sensing.html);
  [ČÚZK](https://geoportal.gov.cz/php/micka/record/basic/CZ-CUZK-ORTOFOTO-R?dlang=eng);
  [Slovakia](https://www.skgeodesy.sk/geoportal-en/zbgis/orthophotomosaic);
  [Slovenia](https://www.e-prostor.gov.si/en/access-to-geodetic-data/);
  [Poland](https://www.geoportal.gov.pl/en/dane/ortofotomapa);
  [PNOA](https://pnoa.ign.es/pnoa-imagen);
  [Croatia and OSM](https://community.openstreetmap.org/t/dgu-spatial-data-under-open-license-compatible-with-odbl/110162);
  [Hungary](https://wiki.openstreetmap.org/wiki/Hungary/Ortofot%C3%B3k).
- Datasets: Kasmi, [OpenPVMapper](https://zenodo.org/doi/10.5281/zenodo.21534856) (v3,
  2026-07-24; [data.gouv](https://www.data.gouv.fr/datasets/openpvmapper-base-de-donnees-multi-sources-des-installations-photovoltaiques-en-toiture-en-france-1));
  [DeepPVMapper](https://deeppvmapper.fr/content/pipeline.html);
  Kasmi et al., [Bayesian audit of rooftop PV registries](https://arxiv.org/abs/2609.16294);
  Wiesenhofer, [PV polygons for Austria](https://zenodo.org/records/18152782);
  [BDAPPV](https://zenodo.org/records/7358126);
  [FRPV](https://b2find.eudat.eu/dataset/3d35c71f-9821-516d-b489-cd10d8618ede);
  [KIT labels](https://b2find.eudat.eu/dataset/a788c3e6-6a4a-529e-97cc-92829fac155d);
  [CBS PV detection note](https://www.cbs.nl/-/media/_pdf/2022/36/detectie-zonnepanelen-regionaal.pdf);
  [SolarDK](https://arxiv.org/abs/2212.01260); [UKPVGeo](https://zenodo.org/record/4059881).
- This project: `results/sub400_band/*_fit.json`, `results/france_validation_v5/`
  (`openpvmapper_by_commune.parquet`, `commune_capacity.parquet`),
  `results/switzerland_quadrat_simulation/`, `scripts/area_sample_size.py`,
  `docs/results/france.md`, `docs/methods/france-validation.md`,
  `configs/external/pv_registers.yaml`, `configs/external/official_capacity.yaml`.

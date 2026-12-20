# EuropePV below 400 m²: a release plan, country by country, 2026-12-11

!!! note "PARTLY BUILT (2026-12-17)"

    State 1 is built and published for seven countries on the
    [Europe atlas](../atlas-europe.md) (2026-12-17): the Netherlands, Belgium, Luxembourg,
    France and Greece by roofband, Portugal and Hungary by roofclf placement
    (`scripts/europepv_below400.py`, `configs/europepv.yaml` `below400:`), beside Germany,
    the United Kingdom and Switzerland, whose own atlases carry theirs. The rest of this page
    is the plan of 2026-12-11 and its measurements.

!!! note "STATE-3 LEVEL-ONLY TOTALS IMPLEMENTED (2026-12-20)"

    `level_only: true` now has a non-spatial path through `scripts/europepv_below400.py`,
    `scripts/europepv_layout.py` and the Europe page. It writes no cell inputs and needs no
    roofband fit or national classifier scoring. All seven records are control-tested in
    the isolated level-only port; publication follows integration.

    | Country | Gross register level, MW | Declared basis | Class |
    |---|---:|---|---|
    | Czechia | 2,559.3 | unstated | all PV up to 100 kW, national |
    | Croatia | 240.8 | unstated | household self-supply, national |
    | Norway | 934.2 | AC | Elhub prosumers up to 100 kW AC, national sum |
    | Slovenia | 815.0 | unstated | household self-supply, national |
    | Poland | 13,856.508 | DC | pure-PV microinstallations up to 50 kW, all placements, national, end-2025 |
    | Spain (Catalonia only) | 638.093658 | unstated | registered PV up to 72 kW, all placements, end-2023 |
    | Italy | 13,105.441144 | DC | all operating PV up to 50 kW, all placements, national, end-2025 |

    All seven stay `size_scope: register_class`: none is silently called a rooftop-sub-400
    measurement. The gross totals are shown **beside Best, not added to it**. No overlap is
    computed, so there is no net increment and no AC/DC conversion. Best, cells, placement,
    intervals and atlite are unchanged. DC, AC and declared-unstated totals stay in separate
    categories; their sums are display aggregates across mixed classes and vintages, not a
    like-for-like Europe total. Only an explicit `below400_scope: true` rooftop class with `capacity_basis: DC`
    at or below 72 kWp marks a separate below-400 total.

    Reconciliation now checks grand totals and below-400 components per country within the
    atlas's existing max(1 MWp, 2%) tolerance. Every-size register classes (Austria and
    Lithuania) and area-unknown splits are marked unreconciled, not certified as below-400.
    Sweden's page-only half keeps its gross
    2,297.116 MWp small-rooftop component and shows the **86.004 MWp floor absorption** as a
    separate negative adjustment; its component split is marked unreconciled because the
    published page lacks the matched-installation sizes needed to rebin that reduction.

    Italy's precise GSE total, **13,105.441144 MWp DC** for all PV up to 50 kW at end-2025,
    is enabled with GSE's **CC BY-NC-SA 3.0 IT** attribution, non-commercial and share-alike
    terms displayed beside it. The strict rooftop below-400 domain remains
    "not measured" for Italy, Poland, Spain and the other investigated countries: the enabled
    classes are all-placement partial levels, and Poland's 50-72 kW band, Catalonia's placement
    split and every cell below these totals remain unmeasured. Broader, inconsistent or
    restricted series for Spain outside Catalonia, Finland, Ireland, Latvia, Estonia and
    Slovakia are not substituted for that target.

!!! note "PLANNED (2026-12-11)"

    Nothing on this page is built beyond what it names as built. It turns the 2026-12-03 plan
    (`europepv-below-400-plan.md`) into a release plan: a below-400 m² figure on every
    member of the Europe atlas, in a stated form, with the order of work to get there. The
    2026-12-03 inventories (registers of the EU core, orthophoto licences, located datasets
    such as OpenPVMapper, sample sizes) still stand and are not repeated here. New since
    then and measured on 2026-12-10/11: roofclf with Pakistan's model places Hungary's
    register total far better than roofband, and a 20-country Sentinel-2 test of where
    reflectance carries a rooftop signal. The register inventory of the second ring is desk
    research of 2026-12-11, to verify before use. Parent: open question 23.

## The goal: what "comprehensive" means

Every member of the Europe atlas (`configs/combined/europe.yaml`; Ukraine left out by the
owner, Romania built and published elsewhere) carries a figure below 400 m² in one of five
named states. "Not measured" stays only where no figure of any kind exists.

| State | Level from | Geography from | The page says | Interval from |
|---|---|---|---|---|
| **1. Measured** | a register per municipality or unit | a placement that passes the gates below | "priced against <register>" (as Germany, the United Kingdom, Switzerland today) | leave-one-out error per municipality |
| **2. Geography modelled** | a register, or a national or regional figure | a placement that beats roofband but fails the gates, or the pooled model of method M4 | "level from <figure>, geography modelled" | the level's own spread plus the model's held-out error |
| **3. Level only** | a national or regional figure | none below the figure's unit | the total per region or country, no cells | the figure's scope and vintage |
| **4. Sampled** | a probability sample mapped in OSM | the sample's strata | "measured on N random areas" | bootstrap over areas |
| **5. Not measured** | none | none | "not measured" | none |

- **Release 1** (the Europe page with every member): no member in state 5 where a national
  or regional figure exists. States 2 and 3 need page states that do not exist yet (step 0.3).
- **Release 2**: every member in state 1, 2 or 4, with the countries that hold the largest
  gaps (below) in state 1.

The level and the geography are separate questions. A register or statistic gives the level
almost everywhere in the EU; the hard part is placing it on buildings. That is where
roofclf, roofband, located datasets and detectors compete, and the gates decide.

## Where the gap is

Official total minus Best, for the 27 published European atlases (Best from
`docs/assets/landing/earth.json`, official totals from `configs/external/official_capacity.yaml`,
first entry per country). It is an upper bound on what is missing below 400 m², since it also
holds detection misses above 400 m², solar farms waiting for review, and differences of
scope and date. Together: 428.2 GW official, 255.3 GW Best (60%), 172.9 GW apart, of which
141.3 GW in countries with no half below 400 m².

| Country | Official − Best (GW) | Best / official | Below 400 m² now |
|---|---:|---:|---|
| Germany | 26.0 | 77% | roofband, MaStR |
| Netherlands | 24.3 | 18% | not measured |
| Italy | 23.1 | 47% | not measured |
| Poland | 18.0 | 34% | not measured |
| Belgium | 11.2 | 8% | not measured |
| France | 11.0 | 55% | not measured |
| Austria | 9.9 | 9% | not measured |
| Turkey | 8.3 | 68% | not measured |
| Spain | 8.1 | 84% | not measured |
| Greece | 4.7 | 61% | not measured |
| Hungary | 3.7 | 56% | not measured (fit failed) |
| Switzerland | 3.4 | 64% | roofband, BFE |
| Bulgaria | 3.2 | 48% | not measured |
| Denmark | 2.8 | 49% | not measured |
| Czechia | 2.6 | 48% | not measured |
| Lithuania | 2.5 | 35% | not measured |
| United Kingdom | 2.2 | 91% | roofband, DESNZ, per nation |
| Slovenia | 1.4 | 9% | not measured |
| Portugal | 1.2 | 84% | not measured |
| Finland | 1.1 | 30% | not measured |
| Croatia | 0.8 | 31% | not measured |
| Latvia | 0.7 | 41% | not measured |
| Luxembourg | 0.7 | 5% | not measured |
| Ireland | 0.7 | 67% | not measured (official figure AC) |
| Norway | 0.7 | 26% | not measured |
| Estonia | 0.3 | 75% | not measured (official figure of 2025-01-01) |
| Slovakia | 0.3 | 72% | not measured (unofficial national figure) |

Sweden (published from PR #53, no official figure in the file) and the members not yet
published (the western Balkans, Cyprus, Malta, Moldova) are not in the table. Norway and
Ireland were published on 2026-12-11 (e746ec3).
The Netherlands, Italy, Poland and Belgium hold 76.6 GW of the 141.3; with France and Austria,
97.5 GW. Germany's 26.0 GW is a separate question (its half exists; the gap is in the
published Germany write-up) and is not planned here.

**With the register levels in hand (2026-12-16).** Each national small-class figure on disk or
recorded in the 2026-12-03 plan replaces Best's bin below 400 m² (Austria's figure up to 1 MW
also replaces the 400-5,000 m² bin). For the 25 published EU members this takes the sum from
214.2 GW (56% of the national figures' 383.0 GW) to 283.0 GW (74%). SolarPower Europe puts
the EU-27 at about 406 GW at the end of 2025, 445 GW at the end of June 2026 and 480 GW at
the end of 2026; the national figures are older in several countries (France's is of
2024-12-31) and partly AC. Italy's figure (below 10 kW, 8.8 GW) is GSE's report as quoted
in the press, and Spain's (residential self-consumption, 2.6 GW) is APPA's, an industry
association: both to be read from the source before use. The 100.0 GW still apart:

| Why it is still apart | GW | Largest |
|---|---:|---|
| the class reaches 50 kW or more, so what is left is above 400 m² or a date | 40.5 | Germany 26.0, France 7.5, Poland 4.2, Austria 1.7 |
| the class stops below 50 kW, or covers part of the country | 44.7 | Italy 14.4, the Netherlands 11.4, Spain 5.5, Belgium 4.2, Greece 4.1 |
| no small-class figure at all | 14.8 | Romania 5.7, Bulgaria 3.2, Denmark 2.8, Finland 1.1 |

Germany's half below 400 m² already matches its register (53.9 GW against MaStR's 54.3 GW of
rooftop units up to 100 kW), so its 26 GW sits in units above 100 kW: large roofs and parks
the detector misses, or a difference of date between MaStR and the imagery. That is the
largest single item, and it is a detector question, not this plan's.

## What was measured since 2026-12-03 (do not re-derive)

Scratch scripts and outputs of both tests: `/home/tobi/earthpv_data/roofclf_country_test_20261211/`
(not in the repo; step 0.1 makes a script of them).

**1. roofclf places Hungary's register total; roofband does not.** Every footprint of 25 to
400 m² (4,622,049), roofclf's production features from Hungary's own composite, priced against
MEKH's household-sized plants (HMKE, up to 50 kVA) per settlement, one constant, each
settlement left out (3,066 settlements):

| Placement | Median error per settlement | kW-weighted error | Spearman | Register over estimate, settlement-size quintiles |
|---|---:|---:|---:|---|
| roofband, 200-400 m² (the published fit) | 88.3% | 49.6% | 0.86 | 0.59 0.49 0.59 0.75 1.17 |
| roofband, 50-400 m² | 102.1% | 54.1% | 0.88 | 0.64 0.51 0.58 0.71 1.18 |
| roof size alone, as a logistic model | 92.1% | 58.6% | 0.78 | 0.61 0.50 0.58 0.72 1.18 |
| **Pakistan's roofclf, no Hungarian labels: sum of p × roof area** | **51.4%** | **42.2%** | **0.89** | **1.14 0.73 0.72 0.81 1.08** |
| roofclf fitted on Hungary's OSM rooftop PV (1,644 roofs), out of fold | 48.8% | 71.0% | 0.83 | 1.58 1.34 1.31 1.41 0.85 |

- Against the band, Pakistan's model cuts the median error by 37 points (paired bootstrap over
  settlements, 90% interval 33 to 41) and the weighted error by 7 points (5 to 10). Its mean
  score per settlement follows adoption (Spearman 0.49), where Germany's did not (-0.03).
- The Hungarian OSM fit is unstable on the weighted error (90% interval of the difference -7
  to +60 points): Hungary's OSM rooftop PV sits in the towns, and the model learns that skew.
- **It does not pass the 2026-12-03 gates**: 51% against the 35.6% ceiling, and the middle
  quintiles at 0.72 to 0.73 against the 0.75 floor. Under the states above it is a state 2
  placement today.
- What it does not show: whether the model sees panels or what comes with them (newer roofs,
  wealthier places). Its within-size AUC on Hungary's OSM labels is 0.63. If it reads wealth,
  the pattern can change as adoption spreads; the register vintages can check that over time.
- It revises the 2026-12-03 summary "roofclf does not help in Europe": roofclf lost where
  roofband was already good (Germany about 35%, United Kingdom 20%) and won where roofband fails
  (Hungary 88%). It has not been tried as a placement under any other register.

**2. Where Sentinel-2 reflectance carries a rooftop signal (20 countries).** Up to 30 random
0.1° boxes per country holding at least 15 OSM rooftop arrays below 400 m²; every footprint
of 50 to 400 m², roofclf's production features from the country's own composite, label = OSM
rooftop PV on the roof; logistic models on size alone, reflectance alone and both, five
spatial folds of boxes. Within-size AUC of both (0.5 is chance; OSM labels are positive and
unlabelled, so every AUC is a lower bound):

| Signal | Countries (within-size AUC, PV roofs) |
|---|---|
| the reference, roofclf works | Pakistan 0.82 (13,270; 30 of 30 boxes beat size) |
| signal, enough labels | Estonia 0.75 (576, mostly Tallinn), Belgium 0.70 (1,246), Switzerland 0.70 (1,511; its register-labelled test gave 0.707) |
| signal, too few labels to trust | Greece 0.91 (54), Portugal 0.76 (54), Bulgaria 0.74 (91), Spain 0.71 (80) |
| weak | Slovenia 0.68, United Kingdom 0.64, Poland 0.64, Norway 0.64, Denmark 0.63, Netherlands 0.63, Italy 0.61, Austria 0.60, Germany 0.58 |
| none | Hungary 0.46 (5 boxes only), Czechia 0.44, France 0.40 |

- **The signal does not predict the pricing.** Switzerland's 0.70 bought 2 points against its
  register; Hungary's 0.46 on five boxes came with 37 points. Only a register per settlement
  tests a placement. The roof-cover screen run the same night did not predict either: it put
  Belgium with the failures.
- **OSM "rooftop" arrays in southern Europe include solar-park rows.** The national pull maps
  `small` generators to rooftop, and 52% of the rooftop arrays below 400 m² in Spain, 68% in
  Portugal and 85% in Greece sit within 30 m of mapped ground PV (Pakistan 4.6%). Every number
  above drops them; any use of OSM rooftop PV there as labels, reference or Verified needs the
  same filter. How the atlas places such rows is unchecked (step 0.5).

## Steps 0.1, 0.2 and step 1 so far (2026-12-16)

Scripts: `scripts/register_placement_test.py` (`features` once per atlas, then `price` per
register), `scripts/pv_register_prep.py` (seven new registers, four aggregations of a register
to coarser units) and `scripts/size_class_bridge.py`. Summaries are in
`results/register_placement/<register>_summary.json`, the bridge in
`results/size_class_bridge/`, band choice and fits in `results/sub400_band/`. The feature files
(one parquet per cell, 0.1 to 22 million roofs per country) are on the removable drive
`/run/media/tobi/datatrav/earthpv/register_placement/`.

**The methods compared, defined.** Each is a way to share a register's small-PV capacity out
among municipalities. All are tested the same way.

- **Roofband (M1).** The owner's name for it since 2026-12-16; earlier text calls it "roof
  area". Take every building footprint (VIDA, filled from OSM where checked)
  whose footprint is inside a size band, for example 200 to 400 m². Add up their footprint
  area per municipality; this is A, in m². Fit one number k = the register's capacity summed
  over municipalities ÷ A summed over municipalities, in kW per m² of band roof. A
  municipality's prediction is k × A. k is not a panel density: at 0.003 (United Kingdom) to 0.08 kW/m² it
  folds in how few roofs carry PV and how much PV sits on roofs outside the band. M1 assumes
  only that small PV is spread **in proportion to the area of roofs in the band**. On the map,
  each roof in the band gets k × its own area, summed per 0.1° cell. Mapped OSM rooftop PV
  below 400 m² is combined with it per cell, not added. Germany, the United Kingdom and
  Switzerland are published this way.
- **Pakistan's roofclf as the placement (M2).** The same, but each roof counts with the
  probability p that Pakistan's production roofclf gives it from its Sentinel-2 reflectance.
  The sum per municipality is Σ p × area (or, in the "in the band" form, only over the band's
  roofs). No label from the country is used. M2 puts more capacity where roofs look like PV
  roofs, not just where roofs are.
- **roofclf on the country's OSM.** As M2, but the model is fitted on that country's own OSM
  rooftop PV, scored out of fold.
- **The test.** Each municipality is predicted from k fitted on all the others (leave one
  out). Reported for each method:
  - the median error |prediction - register| / register;
  - the capacity-weighted error, Σ|prediction - register| / Σ register;
  - the register over the prediction in five quintiles of settlement size (number of
    roofs), smallest first. Under 1 means the method puts too much in that size of place.
- **The states.** State 1: median error ≤ 35.6% (Germany's published fit) and every quintile
  within 0.75 to 1.33. State 2: beats roofband, with the 90% bootstrap interval of the
  difference excluding zero on both errors, and no worse bias with settlement size. State 3:
  neither.

Two changes to the test since 2026-12-11:

- A municipality enters only if at least 95% of its 50 to 400 m² roofs lie in cells the atlas
  composed. Norway composed only its settled cells, and 304 of its 357 kommuner fail this.
  Before the filter, those kommuner were priced on roofs the features never saw.
- A register may sit on another atlas (Wallonia on Belgium's, Catalonia on Spain's). It may
  also be summed to coarser units and priced on the same features (`--features-from`).

**Every register on disk, M1 against M2.** "Units" are the units fully imaged. Errors are
leave-one-out, one constant: the median and capacity-weighted error, then the register over
the estimate in settlement-size quintiles, smallest to largest. Paired differences are against
roofband in the register's own band, with 90% bootstrap intervals.

| Register (quantity, vintage) | Units | Median kW per unit | Roofband (M1) | Pakistan's roofclf (M2), best form | roofclf on the country's OSM | State, method |
|---|---|---:|---|---|---|---|
| Flanders: Fluvius per unit, ≤ 72 kVA, Nov 2026 | 282 gemeenten | 15,464 | 200-400 m²: 13.1%, 15.0%, 0.93-1.07 | 12.8% (p × area in the band), a tie | 14.7% | 1, M1 |
| Wallonia: ORES, ≤ 10 kVA, end 2025 | 190 communes | 6,297 | 50-400 m²: 13.4%, 17.9%, 0.97-1.03 (200-400: 19.3%) | 35.1%, worse by 17 points (11 to 21) | 18.8% | 1, M1 on 50-400 |
| Netherlands: CBS, ≤ 15 kWp, June 2026 | 335 gemeenten | 30,282 | 50-400 m²: 17.7%, 23.0%, 0.98-1.19 (200-400: 29.9%) | 20.1% | 17.0%, a tie | 1, M1 on 50-400 |
| Luxembourg: Leneda, ≤ 72 kW, Dec 2026 | 91 communes | 3,909 | 200-400 m²: 17.0%, 23.8%, 0.86-1.20 | 22.4%, worse | 40 labels, not run | 1, M1 |
| United Kingdom: DESNZ domestic (published) | 637 constituencies | 9,953 | 25-400 m²: 18.8%, 22.0%, 0.88-1.10 | 25.7%, worse by 6.8 (4.2 to 9.2) | 20.9% on 282,352 OSM roofs | 1, M1 (unchanged) |
| Switzerland: BFE, ≤ 100 kW on buildings (published) | 2,001 communes | 1,681 | 200-400 m²: 22.3%, 25.9%, 0.97-1.05 | 36.5%, worse by 14 | 26.3% | 1, M1 (unchanged) |
| Portugal: E-REDES, ≤ 30 kW, Sept 2026, summed to concelhos | 240 concelhos | 1,964 | 200-400 m²: 28.8%, 28.0%, 0.85-1.03 | 23.1%, 27.3%, 0.99-1.06 (p × area in the band): better on the median by 5.8 (1.6 to 9.8), a tie on the weighted error | 272 labels | 1; M2 by the rule below, M1 ties on the weighted error |
| Germany: MaStR (published) | 10,627 Gemeinden | 2,146 | 200-400 m²: 31.5%, 30.1%, 0.94-1.26 | 42.5%, worse by 11 | 38.4% on 33,892 OSM roofs | 1, M1 (unchanged) |
| **Hungary: MEKH HMKE, ≤ 50 kVA, end 2025, summed to districts** | 168 (járások and Budapest) | 9,789 | 200-400 m²: 43.0%, 38.0%, 0.72-1.25 | **32.7%, 33.0%, 0.76-1.21 (p × area)**: better by 8.9 (3.2 to 16.2) and 5.1 | not run | **1, M2** |
| Hungary per settlement | 2,972 | 198 | 87.6%, 49.2% | 50.9%, 41.8% | 48.2%, 70.2% weighted | 2, M2 |
| Portugal per parish | 2,886 | 142 | 46.2%, 39.1% | 38.9% | 53.2% | 3 |
| Catalonia: Generalitat register, ≤ 72 kW with ground, end 2023, summed to comarques | 43 comarques | 7,851 | 200-400 m²: 36.6%, 35.5%, 0.66-1.14 | 38.2%, worse | 56 labels | 3 |
| Catalonia per municipality | 927 | 249 | 61.9% | 60.7% | 67.6% | 3 |
| France: ODRE, ≤ 72 kW with ground, read back to July 2024, summed to départements | 84 | 36,259 | 200-400 m²: 33.8%, 33.0%, 0.87-1.20 | 43.3% (p × area in the band), worse by 7.9 (-0.7 to 15.6) on the median and 10.5 (5.2 to 16.4) weighted | not run | 1, M1, at a coarse unit |
| France per commune | 17,497 | 112 | 39.7%, 43.4%, 0.95-1.48 | 47.5%, worse | not run | 3 |
| Norway: Elhub prosumers, Sept 2026 | 53 of 357 kommuner | 7,314 | 39.1%, quintiles to 1.46 | 38.3%, a tie | 41.7% | 3 |

France per département was first summed from the commune-level table. Priced on its own
(`price --register france_departement`, 84 of the 96 départements fully imaged, holding 3,719
of the register's 4,005 MW) it gives the same 33.8%, now with intervals.

What this shows:

1. **Pakistan's roofclf helps only where roofband fails.** In Hungary it is the only method
   that passes, at district level. In Portugal it wins on the median. It loses by 5 to 17
   points in Germany, the United Kingdom, Switzerland, Wallonia and Luxembourg, ties in
   Flanders and Norway, and loses in Catalonia and France. In the Netherlands it beats the
   200-400 m² band but not every roof of 50-400 m² (20.1% against 17.7%). Where it helps, its
   mean score per municipality follows adoption: Spearman 0.49 to 0.51 in Hungary, 0.50 to 0.60
   in Portugal. The Netherlands' 0.47 shows that this is not enough. Elsewhere the correlation
   runs from -0.38 (Catalan comarques) to 0.39 (Flanders). The
   2026-12-11 reading holds: it lost where roofband was already good.
2. **A roofclf fitted on the country's own OSM rooftop PV never beats roofband.** At best it
   ties (the Netherlands, Wallonia). That includes the United Kingdom's 282,352 labelled roofs
   and Germany's 33,892.
3. **The unit size decides the test as much as the method does.** Every register whose median
   unit holds about 1.7 MW or more passes with some method. Every one at 250 kW or less fails
   with every method: Portuguese parishes, Catalan municipalities, Hungarian settlements and
   French communes (112 kW, and a third of the communes have no row). Summed to concelhos,
   Portugal goes from 46.2% to 28.8%. Summed to districts, Hungary's M2 goes from 50.9% to
   32.7% and passes. Summed to départements, France's roofband goes from 39.7% to 33.8%. The 35.6% gate was set on German Gemeinden (2,146 kW at the median), so a
   state 1 claim names the unit it was tested at: "measured per district", not per settlement.
4. **The best band follows the housing stock.** Every roof of 50 to 400 m² wins where houses
   are small: the Netherlands, Wallonia, and the United Kingdom's 25-400 since 2026-12-02.
   200-400 m² wins elsewhere. `sub400_band.py bands` picks the band per register; the
   Netherlands' entry now carries `band_m2: [50, 400]`.
5. **Ground in the small class blurs the test.** Catalonia's and France's registers count
   ground units up to 72 kW with roofs. Catalonia's is also three years older than the imagery.
   Both are the weakest fits among the larger units.

**The size-class bridge (step 0.2).** B(E) is the capacity up to 72 kW divided by the capacity
up to the register's edge E, national; per-municipality quartiles are in
`results/size_class_bridge/bridge.csv`. Germany's bins give only 10, 30 and 100 kW.

| Edge | Germany | Switzerland | Luxembourg | Flanders | Catalonia |
|---|---:|---:|---:|---:|---:|
| 10 kW | 2.73 | 5.68 | 3.55 | 1.11 | 1.48 |
| 15 kW | | 2.51 | 1.89 | 1.09 | 1.37 |
| 20 kW | | 1.80 | 1.50 | 1.08 | 1.30 |
| 30 kW | 1.15 | 1.32 | 1.05 | 1.05 | 1.21 |
| 36 kW | | 1.22 | 1.04 | 1.05 | 1.18 |
| 50 kW | | 1.10 | 1.03 | 1.03 | 1.08 |
| 100 kW | 0.90 | 0.92 | 0.97 | 0.97 | 0.75 |

- At edges of 30 kW and above, the bridge is small and narrow across municipalities.
  Portugal's 30 kW edge takes 1.05 to 1.32, Hungary's 50 kVA edge 1.03 to 1.10, and a 100 kW
  edge takes 0.75 to 0.97.
- At edges of 10 to 15 kW, the bridge follows the support scheme, not the market. Flanders is
  at 1.11 at 10 kVA, where its net metering stopped, and Switzerland is at 5.7. **The
  Netherlands' 15 kWp class cannot borrow a bridge** (1.09 to 2.51). CBS publishes 15 to 72
  kWp only inside the class above 15 kWp: 10.3 GW in 104,016 installations, with 6.3 GW in
  1,012 larger ones split off. Wallonia shares Flanders' 10 kVA scheme, so Flanders' 1.10 is
  its nearest bridge. That is a borrowing, and the page has to say so.
- Proposed: a page prices the register's own class and names it. The part between the edge
  and 72 kWp stays "not measured" unless a register under the same scheme gives the bridge.

**New registers (configs/external/pv_registers.yaml; raw files under
`data/registers/<name>/raw_20261216/`).**

| Register | Source | Unit | Class | Vintage | Licence |
|---|---|---|---|---|---|
| norway | Elhub per kommune (prosumers, E19); OSM admin_level=7 polygons | kommune (323) | all prosumers | 2026-09-30 | CC BY 4.0 |
| netherlands | CBS 85005NED, class A050176; PDOK gemeente 2026 | gemeente (342) | ≤ 15 kWp, DC | 2026-06-30, provisional | CC BY 4.0 |
| luxembourg | Leneda weekly, per installation with commune | commune (100) | ≤ 72 kW | 2026-12-14 | CC0 |
| belgium (Flanders) | Fluvius 1_20 per installation; postcodes from Fluvius 1_17; VRBG Refgem | gemeente (285) | ≤ 72 kVA, AC | 2026-11-30 | Fluvius open data |
| wallonia | ORES 024 on ODWB: power per localité by producer class, with the commune polygon | commune (199) | ≤ 10 kVA, AC | 2025-12-31 | CC0 |
| portugal | E-REDES 8-total-upac-mensal; DGT CAOP 2025 | freguesia (3,042), concelho (278) | UPAC ≤ 30 kW | 2026-09-30 | CC BY 4.0 |
| france | ODRE vintages through `france_validation.load_vintages` | commune (24,137) | ≤ 72 kW | read back to 2024-07-31 | Licence Ouverte |
| catalonia | Generalitat arbg-m6sq; ICGC divisions | municipi (932), comarca (43) | ≤ 72 kW | 2023-12-31 | portal terms, to confirm |

ORES's "localité" polygons are each commune's polygon repeated on every localité: 199
distinct shapes for 1,173 localités. A first run keyed by localité was wrong, and Wallonia is
priced per commune.

**What each country stands at (settled by the owner's answers of 2026-12-16 under "Decisions
for the owner"; nothing is on a page yet):**

- **Belgium**: Flanders and Wallonia are state 1 on M1. They become one register with a
  constant per region (`constant_per` on a key prefix, as the United Kingdom's nations) and a
  shared 50-400 m² band, on which Flanders fits at 14.0% against 12.8%. Brussels and the
  Walloon communes served by RESA, AIEG, AIESH or REW are in neither register and show "not
  measured" (decision 11).
- **Netherlands**: state 1 for installations up to 15 kWp. 15 to 72 kWp is not measured.
- **Luxembourg**: state 1, no bridge needed.
- **Portugal** (mainland, per concelho): state 1 on M2 (decision 13), with a bridge of 1.05 to
  1.32 for 30 to 72 kW. The Azores and Madeira are not measured.
- **Hungary**: state 1 per district on M2 (p × area). It was state 2 per settlement.
- **France**: state 1 per département on M1 (33.8%), state 3 per commune. A département is a
  coarse unit (36 MW at the median), and below it the geography is roofband's.
- **Catalonia**: state 3.
- **Norway**: state 3 until the rest of the country is composed.
- **Lithuania**: state 2 on M2 (p × area in the band), measured per municipality on 36 of 60.
  The level counts on-site prosumers of every size.
- **Austria**: Lower Austria is state 1 per Gemeinde on M1. Its level counts every size, less
  mapped parks. The other Länder have no municipal figure.
- **Greece**: state 1 per regional unit on M1, for net-metered roofs up to 72 kW. The old
  rooftop programme is added as a national figure.
- **Denmark**: no state from Energinet's table. The park-free check favours M2.
- **Sweden**: state 1 per kommun on M1 (roofband), for installations below 20 kW. The level
  is 3,013 MW at the end of 2025.
- **Germany, the United Kingdom, Switzerland**: unchanged. M1 is confirmed against M2 and a
  local roofclf.

**The rest of step 1 (2026-12-16, evening).** The four registers left over are priced the
same way: `pv_register_prep.py lithuania`, `denmark`, `lower_austria`, `greece` and their
subsets, then `register_placement_test.py`. The last column applies the release 1 rule
(`choose`, under "Decisions for the owner").

| Register (quantity, vintage) | Units | Median kW per unit | Roofband (M1), 200-400 m² | Pakistan's roofclf (M2), best form | roofclf on the country's OSM | State, method |
|---|---|---:|---|---|---|---|
| Lithuania: Lithuanian Energy Agency, on-site prosumers, end 2024 (MW per 1,000 inhabitants times population) | 36 of 60 municipalities | 9,168 | 52.5%, 40.8%, 0.49-1.29 | **19.7%, 21.5%, 0.61-1.14** (p × area in the band): better by 30.0 (17.3 to 44.7) and 19.4 (13.1 to 25.8) | 42.3% | **2, M2** |
| Denmark: Energinet, all solar, Sept 2026, less the parks mapped in OSM | 74 of 95 kommuner | 17,282 | 47.3%, 50.1% | 41.6% (p alone), a tie | 38.9%, a tie | 3 |
| Denmark, kommuner whose mapped parks are at most 10% of the figure | 40 of 46 | 9,783 | 31.6%, 35.5%, 0.80-1.13 | **19.5%, 29.2%, 0.79-1.15** (p alone): better by 11.9 (4.7 to 21.1) and 6.3 (0.7 to 11.7) | not run | 1, M2 (a check, below) |
| Lower Austria: eNu PV-Liga, every size, Dec 2024, less the parks mapped in OSM | 531 of 558 Gemeinden | 2,301 | **29.5%, 31.4%, 0.91-1.04** | 32.7%, worse by 3.4 (0.3 to 6.2) | 36.4% | **1, M1** |
| Lower Austria, Gemeinden whose mapped parks are at most 10% | 485 of 512 | 2,286 | 29.5%, 29.4%, 0.92-1.04 | 32.6%, worse | not run | 1, M1 |
| Greece: HEDNO net metering, PV on buildings up to 72 kW, activated by Sept 2026 | 222 of 286 dimoi | 634 | 35.6%, 38.7%, 0.87-1.07: above the 35.6% gate by 0.02 points | 45.0%, worse by 9.4 (4.2 to 13.8) | 62.8% on 220 labels | 3 |
| **Greece, summed to regional units** | 51 of 63 | 3,602 | **24.9%, 27.5%, 0.87-1.06** | 31.3%, worse by 8.1 (1.7 to 19.9) | not run | **1, M1** |
| **Sweden: Energimyndigheten (EN0123, via Kolada), below 20 kW, end 2024** | all 290 kommuner | 6,385 | **30.7%, 33.7%, 0.82-1.09** | not run (no composites here) | not run | **1, M1** |

How each register was read:

- **Lithuania.** Table 3A gives MW per 1,000 inhabitants to two decimals; the kW are that times
  the population at the start of 2025 (Statistics Lithuania). Rounding costs 1 to 3% per
  municipality, 25% in Visaginas. Only 36 of the 60 municipalities are fully imaged.
- **Denmark.** Energinet publishes no size or placement split, so the truth is each kommune's
  solar less its OSM-mapped ground PV, at the atlas's own constants. In some rural kommuner
  the mapped parks exceed Energinet's whole figure.
- **Lower Austria.** The PV-Liga is read from `pdftotext -raw`. Pages 2 to 14 carry a hidden
  copy of page 1's rows, and each rank must read the same wherever it appears.
- **Sweden.** Energimyndigheten's own database (`pxexternal.energimyndigheten.se`) did not
  answer on 2026-12-16. Kolada, the Swedish municipal statistics database, carries the same
  survey per kommun and size class (N45971, below 20 kW). 2024 is complete (290 kommuner,
  2,790.4 MW, equal to the national figure); 2025 suppresses 51 kommuner, but its national
  figure is 3,013.2 MW. Kommuner come from OpenStreetMap, joined by their SCB code. VIDA's
  footprints were filled from OSM as elsewhere (443,486 buildings in 22,286 empty 1 km
  blocks). Only roofband could be tested: the composites are not on this machine.
- **Greece.** HEDNO's file names private owners and states no licence (decision 6). It is read
  into memory from HEDNO's URL and only per-municipality sums are written, never a row.
  Capacity increases count as further rows.

What this adds:

1. **Pakistan's roofclf wins in Lithuania and in Denmark's kommuner without parks**, as in
   Hungary and Portugal. Roofband misplaces by settlement size there. In Lithuania the middle
   quintiles hold 0.49 and 0.69 of what roofband gives them, and the largest holds 1.29. The
   donor's mean score per municipality follows adoption: Spearman 0.65 in Lithuania and 0.56
   in the Danish subset, against 0.12 in Lower Austria and in Greece's regional units.
   Lithuania stays state 2: one quintile still gets 1.6 times what it holds (0.61).
2. **Denmark gets no state from this test.** Every method fails on the full table (39 to 47%),
   because unmapped parks stay in the truth. The 40 park-free kommuner pass, and M2 beats roof
   area there, but they are chosen on the register's own figure. They also still hold
   commercial roofs of every size, so they are a check, not a release figure. The
   per-unit register of Energistyrelsen, already on the request list, would settle it; M2 is
   the placement to try on it first.
3. **Lower Austria passes on roofband per Gemeinde** (median unit 2.3 MW), although the
   PV-Liga counts every size. Taking out the Gemeinden with mapped parks changes nothing.
   Pakistan's roofclf loses by 3 points. This is Austria's test region: the other Länder have no
   municipal figure.
4. **Greece passes on roofband per regional unit and sits on the gate per municipality.** By
   decision 9 it is state 1 per regional unit. Pakistan's roofclf ranks Greek PV roofs best of
   these four countries (AUC 0.75 within size, on 220 mapped roofs), yet it loses at both units:
   it finds PV roofs but does not follow where net metering was taken up.
5. **The unit size holds as the rule of thumb.** Where the truth is clean, units with a median
   of 2.3 MW or more reach state 1 or 2 with some method: Lower Austria, Greece's regional
   units and Lithuania. Greek municipalities, at 634 kW, sit exactly on the gate.
6. **The level is the open part of each new geography.** The PV-Liga, Energinet and Lithuania's
   on-site prosumers count every size. Greece's net metering covers only part of the small
   class: the old rooftop programme (up to 10 kW, a feed-in scheme, 375.4 MW nationally) is
   another register, and a page has to add it as a national figure. Each needs a size bridge
   or a second figure before its level is a below-400 level.

**Sweden passes on roofband per kommun** (200-400 m², the band `bands` keeps; 100-400 m² scores
30.0%, inside the noise). The constant is 0.0157 kW per m² of band roof (90% interval 0.0150
to 0.0164). The worst kommuner are in Norrbotten and Västerbotten, where roofband gives 10 to
20 times the few hundred kW they hold. M2 waits on Sweden's composites; the atlas was built
elsewhere (PR #53). The class stops at 20 kW, so 20 to 72 kW is not in it.

**Four more members (2026-12-17).** The owner asked for every remaining candidate to be
built into the Europe atlas: Romania, Sweden, Lithuania and Lower Austria.

| Register (quantity, vintage) | Units | Roofband (M1), 200-400 m² | Pakistan's roofclf (M2), best form | State, method |
|---|---|---|---|---|
| **Romania: ANRE, household (natural-person) prosumers, Sept 2026, table 6** | 40 of 42 counties | **21.8%, 27.9%, 0.93-1.12** | 40.2%, worse by 16.6 (3.3 to 25.9) | **1, M1** |
| **Sweden, on its page's imaged cells only** | 91 of 290 kommuner | **21.0%, 22.8%, 0.91-1.05** | not run (no composites here) | **1, M1** |

- **Romania** has a county table after all (the gap table above files it under "no
  small-class figure"): ANRE's table 6 splits every county's prosumers into natural persons
  (357,148, 2,273.5 MW, 6.4 kW each) and legal persons (37,720, 2,116.2 MW). The household
  class is priced; the firms' class is not measured. The donor ranks Romanian PV roofs no
  better than size within size (AUC 0.50 on 16 mapped roofs) and its mean score runs against
  adoption (Spearman -0.28).
- **Sweden** was re-tested on the cells its published page imaged (`register_placement_test.py
  features --page`, footprints only, OSM from the Geofabrik extract of 2026-12-15): 82% of its
  50-400 m² roofs. The 91 fully imaged kommuner pass; their constant (0.0186 kW per m²) is
  19% above the all-kommuner fit (0.0157), because they are the denser south.
- **Partly imaged units are priced at their own figure** (`partly_imaged: register`): at the
  constant, Sweden's 193 partly imaged kommuner got 1,595 MWp against 1,144 by their own
  register figures times the share of roofs imaged, and Lithuania's 23 municipalities 270
  against 191. Each such unit now gets its own figure x its imaged share, spread over its
  roofs by the method. The published seven keep the constant: there it would move Hungary by about
  -9, Portugal by -5 and the Netherlands by -2 MWp.
- **Every-size registers are combined, not added** (`level_overlap`): Lithuania's on-site
  prosumers and Lower Austria's PV league count every size, so the rooftop arrays of 400 m²
  and up that the atlas already counts inside the register's municipalities (and, for Lower
  Austria, the ground PV it credits beyond the mapped parks) come off the level first:
  6.9 of 1,020.3 MW in Lithuania, 16.0 of 1,937.6 MW in Lower Austria (no ground beyond the
  mapped parks). The rooftops of 72 kWp and up that the model missed stay in the half; the
  page says so.
- **Lithuania enters at state 2** (owner, 2026-12-17), the first state 2 member; the page
  names it and the gate it misses (a size quintile at 0.61).
- **Sweden's atlas was built elsewhere**, so the half is added to its page's own cells
  (`cutout_layout.add_page_half`): Best's per-cell floor absorbs it first, as on any page.
  No roof is dropped under a detection (elsewhere that removes 0.03-0.3%).

Halves after the OSM combination: Romania 2,264.7, Sweden 2,297.1, Lithuania 986.8, Lower
Austria 1,950.5 MWp; the per-cell floor absorbs 296, 86, 112 and 94 of them. The Europe
atlas's Best goes from 265,639.4 to 272,525.7 MWp (Poland's member was also refreshed onto
its republished page, -24.8), below 400 m² measured in 14 of 34 countries.

Step 0.5 has not started. The test drops OSM rooftop arrays within 30 m of mapped ground PV:
2,942 of 4,556 in Portugal, 323 of 22,549 in Belgium.

## Methods, in the order each country tries them

| # | Method | Gives | Built | Evidence |
|---|---|---|---|---|
| M1 | **Roofband**: roof area in a size band, priced by a register, per municipality (`sub400_band.py`, `band_roof`) | level and geography | yes | DE 31.4%, UK 19.8%, CH 23.0%; fails in HU 88% |
| M2 | **roofclf as the placement under a register total**: Pakistan's production model (no local labels), sum of p × roof area per municipality, priced like M1 | geography | scratch (`hu_test.py`) | HU 51% against 88%; DE and UK lost with their own fits; never tried as a donor elsewhere |
| M3 | **Regional splits of a national small-PV figure** by what the region publishes: unit counts per province, capacity per grid operator or autonomous community; then M1 or M2 inside each region | level per region | no | none yet |
| M4 | **The pooled geography model** (2026-12-03 part 2), now with roofclf's mean score per municipality among its covariates (settlement size, density, roof-size mix, DEGURBA, income, irradiance), fitted on every state 1 country, tested leaving one country out | geography where only a level exists | no | Hungary's quintile bias is the case it must remove |
| M5 | **Located datasets** as the placement: OpenPVMapper (France), the BOKU layer (Austria) | geography | no | OpenPVMapper 36.2% per commune, not date-matched |
| M6 | **A probability sample mapped in OSM** (random areas, dated imagery): open orthophotos where they exist; the editor's imagery for tracing; bought dated imagery where imagery date is the gate | level, and an audit of any other method | no (design in `docs/bought-imagery-calibration.md`) | Switzerland: 40 random areas ±11% |
| M7 | **A detector on open orthophotos** (2026-12-03 part 4b) | geography, and a helper for M6 | no | OpenPVMapper's recall 0.67 flat across sizes |
| M8 | **Independent checks**: grid load's midday dip (open question 18), Germany's roofrank draw against MaStR | audit of the level | no | none yet |

**Choosing among them.** For each country with a register below national level, M1 and M2
run side by side under the same leave-one-out fit, with M5 where a located dataset exists. The
one with the lowest median error that passes the gates is state 1; if none passes, the best
one that beats roofband (paired interval excluding zero on both median and weighted error)
is state 2; otherwise state 3. Countries with only a national figure enter at state 3 and
move to state 2 when M4 passes its leave-one-country-out test for them.

**Cross-cutting, before any new half is published:**

- **The size-class bridge.** The quantity priced is installations below 400 m² of modules
  (about 72 kWp at 0.18 kWp/m²), but registers cut their small class at 10 kVA (Wallonia), 15
  kWp (Netherlands), 20 kW (Sweden), 36 kW (France), 50 kVA (Hungary), 50 kW (Poland) or 100 kW
  (Switzerland, Czechia), and `pv_registers.yaml` prices "at or below about 100 kW" without
  correcting the edge. Measure the share of capacity between each edge and 72 kWp in the
  per-unit registers (MaStR, BFE, Fluvius, Catalonia's register, Australia's CER) and state the
  correction and its spread per country.
- **AC against DC**: Fluvius and MEKH count inverter kVA; state the DC/AC ratio applied.
- **Vintage**: move each register to the imagery window only through its own dated vintages or
  the national monthly series (France's `interpolate_to_date`), stated on the page.
- **Incremental**: subtract mapped OSM rooftop PV per cell, as `band_roof` does for M1; the same
  for M2.
- **Footprints**: check VIDA for holes per country before fitting (only Spain and the
  Netherlands are checked and filled).
- **The donor's composites**: Pakistan's model was fitted on the sibling project's composites
  and worked on Hungary's (medians, May to September 2026). Norway's and Ireland's are trimmed
  means of up to 36 scenes (`earthpv_reducer` tag); check M2 on one of them before trusting it
  there.

## Gates (revised from 2026-12-03)

- **State 1** keeps the 2026-12-03 gates: median error per municipality, each left out, no worse
  than Germany's published 35.6%; register over estimate within 0.75 to 1.33 in every quintile
  of settlement size; footprints checked; vintage stated.
- **State 2** (new): beats the country's own roofband fit with a paired 90% bootstrap interval
  excluding zero on the median and on the kW-weighted error, and no worse settlement-size bias
  than roofband. Hungary's M2 passes this today.
- **State 3** otherwise, or where no sub-national truth exists to test against.

## Country by country

Routes for release 1 and release 2. "Signal" is the within-size AUC of the 20-country test
(PV roofs in brackets); "imagery" is the best orthophoto that may be processed outside OSM
(2026-12-03 inventory). Sources new on 2026-12-11 are in the inventory below the table.

| Country | Level (best figure known) | Finest geography | Signal | Imagery | Release 1 | Release 2 |
|---|---|---|---|---|---|---|
| Netherlands | CBS, up to 15 kWp, homes and businesses apart | gemeente | 0.63 (1,974) | Beeldmateriaal, yearly | 1 (M1 or M2) | M7 on yearly imagery |
| Italy | GSE 2025 report: residential sector per region (9,605 MW, 1,782,028 systems, end 2025); province totals all sizes | region | 0.61 (602) | regional only | 3 per region (M3) | 2 (M4); GSE's monthly region by size class series, announced |
| Poland | URE, PV microinstallations up to 50 kW (13,856.5 MW, 1,635,499 units, end 2025) | grid operator | 0.64 (920) | Geoportal (free by law) | 3 per grid operator (M3) | 2 (M4); per gmina only on request |
| Belgium | Fluvius per unit (Flanders, kVA); ORES per localité up to 10 kVA (Wallonia) | unit, localité | 0.70 (1,246) | all three regions | 1 in Flanders and Wallonia (M1 or M2); Brussels 3 | Brussels per commune on request (Brugel) |
| France | ODRE below 36 kW | IRIS | 0.40 (375) | BD ORTHO | 1 (M1 or M5; M2 fails at the sensor) | OpenPVMapper date-matched |
| Austria | E-Control, up to 1 MW, national (larger plants included); installed PV per Land monthly (secondary); Lower Austria per Gemeinde, all sizes (eNu PV-Liga 2024) | Land; Gemeinde in Lower Austria | 0.60 (325) | BEV DOP, bulk | 3 per Land; Lower Austria as the M1/M2 test region | 4 (M6 on BEV, BOKU layer as helper) |
| Turkey | EPDK: unlicensed generation per province (24,032.7 MW, 2025), solar 96.7% of it, ground plants included, no rooftop split | province (all sizes) | not tested | none | 5 (no rooftop figure) | 3 once EPDK or the distribution companies give a rooftop split |
| Spain | Catalonia per unit; MITECO self-consumption per autonomous community | unit (Catalonia), community | 0.71 (80, rows) | PNOA | 1 in Catalonia; 3 per community | 2 (M4), or M7 on PNOA |
| Greece | HEDNO net-metering register per installation, building or ground: 761.8 MW on buildings (34,229 units, activations to 2026-09-28); the old rooftop programme up to 10 kW national only | municipality | 0.91 (54) | none | 1 or 2 for net-metered roofs (M1 or M2), the rooftop programme as a national add-on (3) | 4 only if M1 and M2 fail |
| Hungary | MEKH HMKE up to 50 kVA | settlement | register test: M2 51% against 88% | none | **2 (M2), ready** | 1 if M2 with M4's covariates passes |
| Bulgaria | nothing below the national total (5,984 MW, end 2025, no small-PV split); a per-unit register without a licence | national | 0.74 (91) | none | 5 | 4 (M6; the bought-imagery case) |
| Denmark | Energinet, all solar; Statistics Denmark up to 10 kW (Nov 2022) | kommune | 0.63 (288) | spring orthophoto | 1 (M1 or M2, parks removed first) | |
| Czechia | ERÚ up to 100 kW (2,559 MW), all PV per kraj | kraj | 0.44 (267) | ČÚZK | 3 per kraj (M3) | 2 (M4), 4 |
| Lithuania | Lithuanian Energy Agency's municipal review: on-site prosumers, MW per 1,000 inhabitants, remote prosumers apart (end 2024, yearly since 2019) | municipality (60) | not tested | none | 1 or 2 (M1 or M2 over 60 municipalities) | |
| Slovenia | household self-supply, 815 MW | national | 0.68 (138) | DOF025 | 3 | 2 (M4) |
| Portugal | E-REDES UPAC, four classes up to 1,000 kW | freguesia | 0.76 (54) | DGT 2018, 2021 | 1 (M1 or M2) | |
| Sweden | Energimyndigheten EN0123, below 20 kW (licence not stated; official statistics, free) | kommun | not tested | Lantmäteriet (on application) | 1 (M1), from the machine that built it | |
| Finland | Energy Authority, grid-connected below 1 MW (1,251 MW, end 2025) | national | not tested | NLS 0.5 m | 3 | municipal aggregates on request (Fingrid Datahub) |
| Croatia | self-supply customers, 240.8 MW | national | not tested | DGU (WMS only) | 3 | 2 (M4) |
| Latvia | micro-generators, about 168 MW (Q1 2024, press only) | national | not tested | cycles 1-6, to 2018 | 3, labelled as a press figure | per municipality on request (Sadales tīkls) |
| Luxembourg | Leneda (Creos) per installation with commune, weekly, CC0: 38,705 PV units, 833.0 MW; 457.0 MW up to 30 kW | commune | not tested | 10 cm, CC0 | 1 (M1 or M2) | |
| Estonia | about 9,000 micro-producers up to 15 kW (press only) | national | 0.75 (576) | Maa- ja Ruumiamet | 3 if an official figure is found, else 5 | M2 if Elektrilevi or Elering give municipal figures |
| Slovakia | industry estimate only; "small source" means up to 10.8 kW | national | not tested | 15-20 cm, CC BY 4.0 | 3, labelled unofficial | 4 (M6) |
| Norway | NVE on Elhub: per kommune, housing and commercial apart, below 20 kW (Power BI only) | kommune | 0.64 (116) | none | 1 or 2 once NVE's table is had | |
| Ireland | Census 2022: households with solar panels for electricity per county (35,603), solar water heating apart, CC BY 4.0; ESB Networks microgeneration per county (kVA, all rights reserved) | county | not tested | none | 3 per county, dated 2022 and moved with a national series | a small-area table on request (CSO) |
| Western Balkans, Cyprus, Malta, Moldova (not yet published) | national prosumer or self-consumption figures, mostly press only: Albania 398 MWp, North Macedonia 129.7 MW, Moldova 113.8 MW (net metering), Cyprus over 447 MW residential, Malta 268.0 MWp (districts, NSO), Serbia, Montenegro and Kosovo conflicting | national (Malta district) | not tested | none | 3 where official, else 5 | |
| Germany, United Kingdom, Switzerland | registers | municipality, constituency | 0.58, 0.64, 0.70 | DOP, none, SWISSIMAGE | 1 (done) | M2 tried as a placement (step 0.1); roofrank audit in Germany |

### The 2026-12-11 inventory

Desk research for the countries the 2026-12-03 inventory left out, and anything finer for the
rest. "Opened": the dataset, file or API was read; "secondary": press or report only. Verify
before use.

| Country | Source (publisher) | Unit | Class | Vintage | Licence | Status |
|---|---|---|---|---|---|---|
| Luxembourg | [Leneda production open data](https://data.public.lu/fr/datasets/la-production-denergie-electrique-au-luxembourg/) (Creos) | installation, with commune and canton, no coordinates | any; no rooftop flag | weekly, 2026-11-30; quarterly files from Q1 2025 | CC0 | opened |
| Greece | [Net-metering register](https://deddie.gr/wp-content/uploads/2026/10/NET-METERING-1.xlsx) (HEDNO) | installation, with municipality, regional unit, region | installed and export kW; on building or on ground | October 2026; snapshots since May 2022; virtual net metering in a separate file | not stated; **holds owners' names**: aggregate on reading, never store or publish rows | opened |
| Lithuania | [Municipal progress review 2024](https://ena.lt/uploads/PDF-AEI/savzhanga-2024/SAVIVALDYBIU-2024-PAZANGOS-APZVALGA.pdf), tables 2A and 3A (Lithuanian Energy Agency, from ESO) | municipality (60) | on-site prosumers, MW per 1,000 inhabitants; remote prosumers and commercial producers apart | end 2024, yearly since 2019 | not stated | opened |
| Italy | Solar PV statistical report 2025 (GSE, November 2026) | region | residential sector; ground and not-on-ground shares per region | end 2025, yearly | not checked | opened (a mirror of the PDF); Atlaimpianti still offline on 2026-12-11 |
| Norway | [Solar installations in Norway](https://www.nve.no/energi/energisystem/solkraft/oversikt-over-solkraftanlegg-i-norge/) (NVE, from Elhub) | kommune, fylke | housing and commercial apart; below and above 20 kW | ongoing, history from 2015 | free use, credited and unchanged | opened (Power BI only) |
| Austria | [PV-Liga Gemeinden 2024](https://www.energie-noe.at/downloads/PV-Liga-Gemeinden-2024.pdf) (eNu) | Gemeinde, Lower Austria only | all sizes: systems, kW, W per inhabitant | December 2024; 2022 and 2023 editions | not stated | opened |
| Ireland | [Census 2022, Profile 2, table 2.7](https://www.cso.ie/en/releasesandpublications/ep/p-cpp2/censusofpopulation2022profile2-housinginireland/occupieddwellings/) (CSO) | county; small areas carry only "any renewable source" | households with solar panels for electricity | April 2022, first time asked | CC BY 4.0 | opened |
| Turkey | Electricity market development report 2025, table 1.6 (EPDK) | province | all unlicensed generation; no rooftop or size split | 2025 and 2024 | all rights reserved, cite | opened |
| Poland | [Microinstallation report](https://www.ure.gov.pl/download/3/20600/RaportPrezesaUREart6auOZE.pdf) (URE) | national, per grid operator | PV up to 50 kW | end 2025 | not stated | opened; nothing per gmina or powiat found (Mój Prąd per voivodeship only) |
| Finland | Fingrid datasets 267 and 362 | national | capacity estimate; small-scale surplus production | 2026 | CC BY 4.0 | opened; nothing below national |
| Sweden | [EN0123](https://www.scb.se/EN0123) (Energimyndigheten) | kommun by power class | below 20 kW | reference year 2025 (5.5 GW, 314,600 plants); next 2027-04-01 | not stated | product page opened |

Press only: Estonia (about 9,000 micro-producers up to 15 kW), Latvia (micro-generators 168
MW, Q1 2024), Slovakia (SAPI estimate), Bulgaria (total only), Serbia (EDS prosumers per region
via press), Bosnia and Herzegovina (Federation solar total), Montenegro, North Macedonia,
Albania, Kosovo, Cyprus, Malta (NSO districts; census 2021 recorded PV per locality), Moldova
(ANRE quarterly). No census question on PV found in Cyprus or Greece.

## Order of work

| # | Phase | What | Effort | Waits on |
|---:|---|---|---|---|
| 0.1 | 0 | **M2 everywhere a register is on disk**: `hu_test.py` made a script (`scripts/register_placement_test.py`); run Pakistan's model as the placement under Germany's, the United Kingdom's and Switzerland's registers beside their published roofband fits | 1 to 2 days | nothing |
| 0.2 | 0 | **The size-class bridge** from the per-unit registers | 1 day | nothing |
| 0.3 | 0 | **Page states 2 and 3** in the shared template ("geography modelled", "level only"), per region where the level is regional; the Europe page sums them and says which | 2 to 3 days | owner: wording, and whether state 2 earns Silver |
| 0.4 | 0 | **Hungary to state 2** on M2, once 0.3 exists | 1 day | 0.3, owner |
| 0.5 | 0 | **Park rows in OSM's rooftop class**: how the atlas places them in Spain, Portugal and Greece | half a day | nothing |
| 1 | 1 | **Municipal registers, M1 against M2**, largest gap first: the Netherlands, Belgium (Flanders, Wallonia), France (with M5), Greece (net-metered roofs; rows aggregated on reading, names never stored), Denmark, Portugal, Lithuania, Luxembourg, Catalonia, Sweden, and Lower Austria as Austria's test region | 1 to 2 days each, France 3 to 4 | 0.1, 0.2 |
| 2 | 2 | **Level-only halves** (state 3) from national and regional figures, M3 where a region publishes them: Italy (residential per region), Poland (per grid operator), Czechia (per kraj), Spain outside Catalonia (per community), Austria (per Land), Slovenia, Croatia, Slovakia, Finland, Latvia, Estonia, Greece's old rooftop programme, and the second ring as each is published | 2 to 3 days in all | 0.3 |
| 3 | 2 | **The pooled geography model M4**, with roofclf's mean score as a covariate; leave one country out over every state 1 country; Hungary is the hard case | 1.5 to 2 weeks | 1, for enough countries |
| 4 | 3 | **Samples (M6)**: Bulgaria first (a rooftop signal on thin labels, no figure below the national total, no open imagery: the bought-imagery case), Greece only if step 1 fails there, Austria and Slovakia on open orthophotos; Germany's roofrank draw as the audit | weeks of mapping | owner: mappers, bought imagery, the imagery rule |
| 5 | 4 | **The orthophoto detector (M7)** where imagery may be processed | about 2 weeks, then days per country | owner: imagery rule, GPU time |

Release 1 needs phase 0, phase 1 and step 2: about four weeks of agent time and no mapping.
It moves the Netherlands, Belgium, France, Greece, Denmark, Portugal, Lithuania, Luxembourg,
Catalonia and Sweden to state 1 if the gates hold (state 2 where only "beats roofband"
holds), Hungary to state 2, and every country with a national or regional figure to state 3.
Of the published members only Bulgaria, Turkey and, unless an official figure turns up,
Estonia would stay in state 5. Release 2 is steps 3
to 5, and its pace is set by people's mapping time.

## Requests worth making

Finer data that exists but is not open. From 2026-12-03: Poland's Mój Prąd per gmina
(NFOŚiGW) and the grid operators' microinstallation lists per gmina, Brussels per commune
(Brugel), Hungary's household plants per district (MEKH), Croatia per substation (HEP ODS),
Denmark's per-unit register (Energistyrelsen), Italy per comune (GSE; Atlaimpianti still
offline), Slovenia per občina. New on 2026-12-11, most useful first: the table behind NVE's
Power BI report per kommune (Norway); a small-area table of households with solar panels for
electricity (CSO, Ireland; the variable was collected in 2022); municipal figures from
Elektrilevi or Elering (Estonia), Sadales tīkls (Latvia), Fingrid Datahub (Finland) and ESO
(Lithuania, the table behind the review); Netz NÖ and the other Austrian grid operators per
Gemeinde; a rooftop split per province (EPDK or the distribution companies, Turkey); SIEA and
the grid operators (Slovakia); EDS per municipality (Serbia); Malta's locality table (NSO).
New on 2026-12-16: installations of 15 to 100 kWp per gemeente (CBS, the Netherlands);
ORES's table 024 from the other Walloon grid operators (RESA, AIEG, AIESH, REW) and from
Sibelga (Brussels); a Catalan vintage after 2023 with rooftop and ground apart (Generalitat).
Orthophotos as an EU high-value dataset, required since 9 June 2024: Hungary, Greece, Romania,
Bulgaria, Italy's AGEA, Latvia, Lithuania. One letter each; the owner decides who sends them.

## Decisions for the owner

1. The five page states, their wording, and whether state 2 earns Silver (open question 23).
2. The revised gates, in particular state 2's "beats roofband" test.
3. Hungary on roofclf placement as "geography modelled" in release 1.
4. Whether release 1 ships with states 3 and 5 on the Europe page, or waits for release 2 in
   the largest gaps (the Netherlands, Italy, Poland, Belgium).
5. A sample in Bulgaria (and Greece, if its register test fails): who maps, and whether to
   buy dated imagery (about €2,000 buys 90 to 225 blocks at UP42's prices,
   `docs/bought-imagery-calibration.md`), which needs the 2026-11-20 imagery rule extended to
   licensed purchases. Greece's net-metering register replaces the sample there as the first
   route.
6. Greece's register holds owners' names under no stated licence: use it only as municipal
   totals computed on reading, after asking HEDNO, or not at all.
7. The data requests above.
8. Still open from 2026-12-03: decisions 3, 4, 6 and 7 there (samples without a register, the
   detector, open orthophotos feeding capacity, the high-value dataset requests).

New on 2026-12-16 (see "Steps 0.1, 0.2 and step 1 so far"):

9. **The gate names its unit.** Should a state 1 claim say the unit it was tested at ("measured
   per district")? Should registers with small units be priced at a coarser unit before the
   gate is read? Hungary passes per district and fails per settlement; Portugal passes per
   concelho and fails per parish.
10. **Hungary per district on M2** as state 1 (decision 3 above asked for state 2 per
    settlement).
11. **Belgium with a constant per region.** Brussels and the Walloon communes outside ORES are
    in neither register. Do they show "not measured", or the nearest region's constant
    labelled as borrowed?
12. **The Netherlands up to 15 kWp only**, with 15 to 72 kWp "not measured". The alternative is
    to ask CBS for the class split per gemeente.
13. **Portugal: M2 or M1.** The rule picks M2 (23.1% against 28.8% median). M2 ties M1 on the
    weighted error and needs roofclf scores for every roof in the half.

**Answered by the owner, 2026-12-16:** "Yes on all decisions to be made", and "for the European
atlas use for now the best scoring method". Read as:

- 9: yes. A state 1 claim names the unit it was tested at ("measured per district"), and a
  register whose units are too small is priced at a coarser unit before the gate is read.
- 10: yes. Hungary is state 1 per district on M2 (p × area, roofs of 50-400 m²).
- 11: Brussels and the Walloon communes outside ORES show "not measured" (the first option of
  an either-or question; it is also the standing rule that what no register measures is not
  measured). The owner may still choose the borrowed constant instead.
- 12: yes. The Netherlands is priced up to 15 kWp, and 15 to 72 kWp shows "not measured".
- 13: M2 for Portugal per concelho, the best-scoring method.

**The release 1 method per register** (`register_placement_test.py choose`, written to
`results/register_placement/release1_methods.csv`). "Best scoring" is read with a guard
against noise:

1. The default is roofband in the register's own band, which is the published method.
2. Another estimator a build can make becomes a candidate only if it beats that band on the
   median error with the paired 90% interval below zero. Those estimators are roofband in
   another band, or Pakistan's roofclf as the placement.
3. Among the candidates the best state wins, then the lowest median error.

The size-only null and a roofclf fitted on the country's own OSM are comparisons, not
methods. The rule changes no published country: Germany, Switzerland and the United Kingdom
keep their bands. Flanders' M2 leads by 0.1 points and Switzerland's 50-400 m² band by 1 point,
both inside the noise. It picks:

- roofband on 50-400 m² for the Netherlands and Wallonia;
- M2 for Portugal per concelho (p × area in the band);
- M2 for Hungary per district (p × area over 50-400 m²). The in-band form has the lower median
  (26.7%), but its smallest-settlement quintile sits at 0.746, just outside the state 1 gate;
- the 200-400 m² band everywhere else.

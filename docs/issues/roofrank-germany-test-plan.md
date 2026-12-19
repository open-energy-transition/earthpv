# roofrank in Germany: testing a sub-400 m² estimate without calibration areas against the register, plan, 2026-11-21

!!! note "PHASE 0 BUILT 2026-11-21; NO ROOF MAPPED YET"

    The test design for open question 27 ("roofrank"), with Germany as the test country because
    its register (MaStR) can check the result. Register figures below were read on 2026-11-21
    from `data/calibration/mastr_rooftop_counts.parquet` (cutoff 2025-09-30).

    **Owner, 2026-11-21:** implement as planned; review on the Laender's open orthophotos; map
    the suggested ~2,200 roofs. Phase 0 is built in `scripts/roofrank_germany.py` (truth, frame,
    imagery dates, design, draw, apply, gate, estimate, evaluate); the review package and its
    instructions are in `results/germany_roofrank/`. What implementing it decided or measured
    is in "Built 2026-11-21" at the end, and overrides the text above it where they differ.

## What is tested

roofrank splits roofclf's two jobs (open question 27):

- **A ranker** says *where* PV is. It is trained without calibration areas, on positive-only
  labels (OSM small arrays, confirmed leads) and later on the reviewed sample itself.
- **A random sample of roofs, stratified by the ranker's score and checked by people**, sets
  the *level*: a design-based (model-assisted survey) estimate of total PV below the floor, in
  place of the coverage ratio borrowed from purposive quadrats. Each sampled roof is mapped in
  JOSM under open question 26, so the OSM map is the verdict and also measures array area.

The test asks four questions, in order of importance:

1. **Level.** Does the survey estimate recover the register's sub-floor rooftop capacity within
   its own 90% interval, nationally and per Land, without the register being used anywhere in
   the estimate?
2. **Reviewers.** Do people mapping in JOSM find the arrays that are there? Without this the
   survey's zeros mean nothing.
3. **Geography.** Once the survey sets the level, does a ranker place capacity across Gemeinden
   better than roof area alone? Germany's earlier result says roof area wins: median municipal
   error 37.8% (roof area x constant) against 48.4% (roofclf on OSM labels), 9,674 Gemeinden,
   `results/germany_method_comparison.csv`.
4. **Training data.** Does adding the reviewed random roofs to the ranker's training (true
   negatives, which positive-only data lacks) improve the geography?

## Why Germany

- **Truth at every scale, with dates.** MaStR is legally complete: 4,411,015 rooftop units,
  74,822.7 MWp at 2025-09-30, of which **4,287,971 units and 49,011.6 MWp at or below 72 kWp**
  (65.5% of capacity). It gives counts and capacity for all 11,024 Gemeinden and each unit's
  commissioning date (`mastr.aggregate_gemeinden(cutoff=...)`), so truth can be read at the
  imagery date of each part of the sample. Pakistan and India have nothing to check against.
- **Per-roof positives for checking reviewers.** 108,443 rooftop units of 30-72 kWp carry
  coordinates (`scripts/build_mastr_labelled_quadrats.py`). Hidden among the sampled roofs,
  they measure how many arrays a mapper misses.
- **It is the target case.** Germany has no calibration areas; its sub-400 half today is roof
  area at a register-fitted constant (`build_germany_sub400_atlas_inputs.py --method
  size_band`). Countries in EuropePV (open question 23) without a municipal register would get
  nothing at all below the floor. A German pass would give them a route.
- **Dated imagery.** Many Länder publish open orthophotos (DOP) with known flight dates,
  usable in JOSM (Phase 0 checks each Land). That matches each roof to a date the register can
  be read at.
- **Most of the inputs exist.** National roofclf scoring (`data/roofclf_national_germany_prod/
  germany/prob`), VIDA footprints (`data/vida/DEU.parquet`, 27.9M), German composites, the
  Gemeinde polygons (`vg250_gem.parquet`), France's 14 hand-mapped communes
  (`data/labels/france/`) as a European source of fill per PV roof.

**What Germany cannot show.** PV is about twice as common per roof as in Pakistan's
calibration areas (4.29M units at or below 72 kWp over 27.9M footprints, against ~186 PV roofs
per 2,400 sampled in the Pakistan simulation), the imagery is far better, and roofs are pitched.
Each of these makes the survey easier. A German pass is necessary, not sufficient, for Pakistan
or India; the Pakistan JOSM pilot (open question 27, step 1) stays a separate test.

## Ground rules (fixed before anything is drawn)

1. **The register is sealed.** The estimate uses no MaStR data: not as a feature, prior, label,
   stratum or weight. The register is read only by the evaluation script, which refuses to run
   until the frozen estimate exists (its file hash written to the run log). One exception, in
   Phase 0 only: the register may shape the *synthetic* population used to choose the sample
   size. The estimator is design-based and does not depend on it.
2. **Strata, allocation and seed are frozen before the draw**, written in the draw script's
   header with the pass rules below, as for earlier tests (rule in the script header).
3. **Verdicts are OSM mapping in JOSM** (open question 26, owner rule 2026-11-20). No yes/no
   page on Esri or Mapbox. Arrays mapped go into OSM as `generator:method=photovoltaic`; solar
   hot water is tagged `thermal` and does not count. The register has no thermal units, and
   Germany has many.
4. **One imagery source per Gemeinde**, recorded per sample unit with its date. A unit with no
   dated imagery fails the gate and is replaced from the same stratum. The pass rate is logged.
5. **Long jobs run as their own `systemd-run --user` units** (linger incident).

## The truth, and how it is matched

- **Estimand: rooftop PV in arrays up to the floor, on roofs of any size.** The register counts
  units, not roofs. A 25 kWp unit on a 600 m² barn is in `kw_le_72` but outside a "roofs below
  400 m²" survey, and farm buildings commonly carry such units. So the frame takes every
  footprint, with roofs of 400 m² and up as their own strata, and the reviewer traces each
  array. Arrays up to 400 m² (72 kWp at 0.18 kWp/m²) are compared with `kw_le_72` and
  `n_le_72`. The roof-based sub-400 total the atlas uses is reported from the same sample.
  (Decision 1.)
- **Date.** Truth is `Σ_g C_g(d_g)`: each Gemeinde's register capacity commissioned by that
  Gemeinde's imagery date `d_g`. The gap between that and the 2025-09-30 total is reported as
  the epoch error a country without a register cannot see.
- **Exclusions** as `mastr.py` already applies: balcony units (Steckerfertige Solaranlage) and
  ground-mount out; `Gebäudesolaranlage` in.
- **Two comparisons.** Capacity (traced area x 0.18 kWp/m², the constant every country without
  a register would use; also at France's 0.150) and **count** (PV roofs against units at or
  below 72 kWp), which needs no module constant. Several units on one roof make counts read
  low; the coordinated controls bound that.

## Arms compared

Level (none may use the register):

| arm | what it is |
| --- | --- |
| L1 roofrank survey | stratified expansion estimator, bootstrap 90% interval |
| L2 borrowed European price | PV area per roof area by size bin and density band, measured in France's 14 hand-mapped communes, applied to German roofs |
| L0 published (reference) | size_band roof area x register-fitted 0.03493 kWp/m²; uses the register, so it is the ceiling, not a competitor |

Geography (each levelled by the same L1 factor per density band, so only the placement differs):

| arm | ranker |
| --- | --- |
| G0 | roof area only (every score = 1) |
| G1 | current production roofclf (OSM labels taken as complete) |
| G2 | positive-unlabelled ranker on German OSM arrays below 400 m² and confirmed leads; no register (the count-prior variant `roofclf_pu_known_prior.py` uses the register and is excluded) |
| G3 | G2 plus the reviewed sample as labelled data, cross-fitted by Land so no Land is scored by a model trained on its own roofs |

## Phases and gates

### Phase 0: offline, no mapping

1. **Truth table.** Rooftop counts and capacity per Gemeinde by commissioning month, up to and
   above 72 kWp, from the MaStR sqlite (`mastr.aggregate_gemeinden` with a moving cutoff);
   the list of coordinated 30-72 kWp units for controls. Sealed after it is written.
2. **Frame.** Every VIDA footprint in Germany with AGS, Land, density band, roof-size bin
   (including 400 m² and up) and the G1 score. Check the 1,218 scored files cover every
   frame cell; unscored footprints keep a stratum of their own rather than being dropped.
3. **Imagery inventory.** Per Land: open DOP layer in JOSM, licence, flight date per tile or
   campaign. Assign `d_g` per Gemeinde. Report the share of frame roofs with dated imagery from
   2023 on.
4. **German design simulation.** Extend `roofclf_survey_sim.py` with a German population:
   per-roof PV probability from the G1 score, scaled so each Gemeinde's expected unit count
   matches the register (design stage only, rule 1); array area per PV roof drawn from France's
   hand-mapped communes by roof-size bin. Outputs: sample size for a national 90% half-width
   of 15% and 20%, the Neyman allocation over Land x density band x score x roof size, and the
   design effect of 100 m blocks against single roofs, measured on the French communes and the
   Pakistan quadrats (open question 27, step 2). Scaled from Pakistan (about ±11% at 3,200
   roofs at 2.5x its prevalence), Germany should need **roughly 1,200-1,500 roofs for ±20% and
   ~2,200 for ±15%**; this step replaces that guess.
5. **Ranker G2.** Fresh German OSM pull first (the lead file is from 2026-09-04; mind the stale
   Overpass mirror guard and per-Land chunking). Train, score nationally, and run the offline
   geography check against a register-fitted constant, to compare with the 37.8% / 48.4% on
   record. Strata do **not** wait for G2: they use G1, since the ranker barely moves the
   level's precision (AUC 0.66 vs 0.86 gave ±19% vs ±17% in Pakistan).
6. **Tooling.** Generalise `roofclf_level_review.py` to the national frame: draw writes a JOSM
   task layer (footprint, `sample_id`, imagery layer and date, nothing else) in random order,
   with the coordinated controls interleaved blind at ~5%; `apply` reads the saved layer as
   `large-review apply --josm` does (checked, unclear, PV arrays clipped to the footprint,
   thermal kept apart). A random order means stopping after the first k units leaves a random
   subsample of every stratum, so the pilot is the head of the full draw and costs nothing
   extra.

**Gate 0:** go on if dated imagery covers at least 80% of frame roofs, the simulated sample for
±15% is at most ~3,000 roofs, and the frame has no unexplained gaps. Otherwise redesign.

### Phase 1: pilot, the first ~300 roofs plus ~15 hidden controls

Mapped in JOSM in the draw's order. Measured: minutes per roof, gate pass rate, unclear share,
thermal-vs-PV confusion (a second look at every thermal tag), PV rate per roof against Phase 0's
prior, and recall on the hidden controls.

**Gate 1:** recall on hidden controls at least 0.9, unclear share at most 10%, the PV rate
within 0.5-2x the prior (otherwise re-size from the pilot's rate), and the projected hours within
the owner's budget.

### Phase 2: the rest of the draw

Map to the sample size Gate 1 fixed. Re-map a 10% subsample after at least a week (or by a
second mapper) for consistency. Then freeze: write the L1 estimate, its bootstrap intervals
(national, per Land, per density band) and the L2 and G0-G2 outputs to one JSON, record its
hash. Only then open the register.

### Phase 3: evaluation against the register

- L1 and L2 against date-matched truth, nationally, per Land and per density band; capacity
  and count; at 0.18 and 0.150 kWp/m².
- Interval honesty: in how many of 16 Länder the 90% interval holds the truth.
- Geography: median absolute municipal error and Spearman for G0-G2, all levelled by L1.
- Side results that cost nothing extra: reviewer recall by array size (controls), the German
  module constant from traced controls against their registered kWp (open question 6), and the
  epoch gap between imagery date and 2025-09-30.

### Phase 4: the sample as training data

Train G3 (cross-fitted by Land), rescore, repeat the geography check. Report the design-weighted
AUC of G1, G2 and G3 on the sample. This is the only unbiased AUC Germany has ever had: every
earlier figure was measured against OSM labels that mark ~3.6% of registered units.

## Pass rules (to be copied into the draw script's header unchanged)

| rule | passes when |
| --- | --- |
| R1 level | the date-matched register total (capacity and count) lies inside L1's national 90% bootstrap interval, and that interval's half-width is at most 20% |
| R2 honest intervals | the truth lies inside the Land's 90% interval in at least 12 of 16 Länder (expected 14.4; 11 or fewer has ~2% chance if the intervals are right) |
| R3 reviewers | recall on hidden controls at least 0.9 |
| R4 ranker | a ranker replaces roof area for German geography only if its levelled median municipal error is at least 5 points below G0's |

L2 against L1 is reported, not a pass condition, but it decides whether the survey is worth
its cost in Europe (below).

## What each result means

- **R1-R3 pass:** a register-free sub-floor level works in a high-prevalence European country at
  a measured cost per roof. It becomes the candidate sub-400 instrument for EuropePV countries
  without municipal registers, and its cost table sizes the Pakistan and India surveys (open
  question 27, steps 3-5).
- **R1 passes and L2 is about as close:** borrowing France's price is enough in Europe; the
  survey is kept for countries with no comparable donor.
- **R3 passes, R1 or R2 fails:** the design is at fault (weights, strata, dates or frame), not
  the reviewers. Per-Gemeinde truth shows which strata miss.
- **R3 fails:** JOSM mapping on the available imagery misses small arrays; zeros cannot be
  trusted and the survey is not a level instrument at this imagery. Stop.
- **R4 fails for G2 and G3:** Germany keeps roof-area geography (as today); ranker work
  (open question 27, step 6) waits for a low-prevalence country, consistent with roofclf beating
  roof area in Pakistan and losing in Germany.

## Resources

- **People:** the pilot is ~315 roofs; the full run ~1,200-2,500. Mapping speed is unknown. At
  an assumed 1-2 minutes per roof (most answers are a quick "no"; ~1 roof in 6 needs tracing),
  that is 5-10 hours for the pilot and 40-80 hours in total. Phase 1 measures it.
- **Compute:** Phase 0 is CPU work on data already on disk, plus one national scoring pass for
  G2 and one for G3 (hours each, own systemd unit). No GPU needed unless the S2 feature tables
  have to be rebuilt.
- **Disk:** a few GB for the frame and truth tables, on `/home` beside the other German data.
- **Code (new or generalised; committed 2026-11-25 at the owner's request):** frame and truth builder,
  German population in `roofclf_survey_sim.py`, national draw and JOSM `apply` from
  `roofclf_level_review.py`, PU ranker trainer, sealed evaluation script.

## Owner decisions

1. **Estimand:** arrays up to 72 kWp-equivalent on roofs of any size (recommended; matches the
   register directly) or arrays on roofs below 400 m² (matches the atlas, but needs a bridge to
   the register that cannot be measured below 30 kWp).
2. **Imagery in JOSM:** the Länder's open DOP layers wherever they exist (recommended, for the
   flight dates). Separately: open DOP licences may allow a faster review page without JOSM.
   Keep JOSM for this test anyway, so it measures the procedure other countries would use?
3. **Who maps, and the hours available.** This sets the target interval (±20% or ±15%).
4. **Upload the mapped arrays to OSM** (as with the large installation review)?
5. **Roofs or blocks,** after Phase 0 has priced the block design's correlation.

## Risks

- **Solar thermal mistaken for PV** inflates L1; the register cannot catch it. Mitigated by
  the thermal tag and a second look at every thermal call in the pilot.
- **Small arrays missed.** Hidden controls are 30 kWp and up (roughly 165 m² and up), so they
  do not measure recall on 5-10 kWp arrays. The re-map subsample is the only check there.
- **Units are not roofs.** Multi-unit roofs (apartment blocks, extensions) make the count
  comparison read low; the capacity comparison does not have this problem.
- **Frame gaps.** VIDA misses or merges some German roofs (terraces, sheds). A PV roof outside
  the frame is invisible to the survey and shows up as a shortfall against the register.

## Built 2026-11-21

Code: `scripts/roofrank_germany.py`. Data: `data/roofrank_germany/` (on `/home`), register
tables under `sealed/`. Review package: `results/germany_roofrank/` (README there).

**Decided by the owner.** Estimand = arrays up to 72 kWp-equivalent on roofs of any size
(decision 1, as recommended). Review imagery = each Land's open orthophoto in JOSM (decision 2);
JOSM is kept, because the traced array is the measurement. Size = the suggested ~2,200 roofs
(decision 3). Single roofs, not blocks (decision 5): with an "open in JOSM" link per roof,
scattered roofs cost little, and roofs keep the design-based estimator free of a cluster effect
nobody has measured. Arrays go into OSM (decision 4), as the large installation review does.

**Measured while building.**

- Register: 4,765,134 `Gebaeudesolaranlage` units in the 2026-07-08 snapshot; at 2025-09-30,
  4,289,905 units and 49,023.9 MWp at or below 72 kWp under the "physically present" rule
  (the published table, which drops temporarily shut units: 4,287,971 / 49,011.6). 111,762
  coordinated 30-72 kWp units are control candidates.
- Frame: 27,898,279 footprints (55 outside every Gemeinde, dropped). 2,797,158 (10%) carry no
  roofclf score: 322 whole cells, concentrated in Saarland (37%), Rheinland-Pfalz (29%), NRW
  (18%) and Baden-Wuerttemberg (16%). They are their own stratum per Land x size, so the survey
  covers them; G1 gives them their Land x size mean score.
- Strata: 16 Laender x 4 roof sizes (<100, 100-200, 200-400, >=400 m2) x 4 score bins (national
  median and 90th percentile, plus unscored) = 248. Density bands (cell bldg/km2 quartiles
  60 / 100 / 170) are reporting domains and the levelling unit for geography, not strata.
- **The German design needs fewer roofs than the Pakistan scaling said.** Expected national
  90% half-width with 10% unclear: +-20% at ~955 roofs, +-15% at ~1,080, +-10% at ~1,640.
  The 2,209 roofs mapped to the target give about +-9%, and an interval at the end of every
  batch is in `design.json` (pilot 300: +-23%; 1,100: +-12%). The extra roofs go to the Land
  check: the minimum per Land was raised from 60 to 100 (national +-8.2% -> +-8.9%; the widest
  Land, Mecklenburg-Vorpommern, +-105% -> +-73%), and the minimum per stratum from 2 to 3.
- **Collapsed strata must keep their own weights.** A first estimator pooled strata with fewer
  than two answers; on synthetic populations from the design prior its national interval
  covered the truth in 2% of replicates. Each answered stratum now keeps N_h / n_h, and pooling
  only forms variance groups (Rao-Wu bootstrap within them). Re-run: bias +0.9%, national
  coverage 0.88, mean Land coverage 0.876 against a nominal 0.90 (200 replicates). At 0.876 per
  Land, R2 (12 of 16) still passes ~95% of the time when the method is right.
- Draw: 3,156 roofs (2,209 to the target, the rest in three reserve batches) plus 166 hidden
  controls; pilot batch 300 + 16, then batches of 400 + 21.
- An end-to-end run on simulated verdicts (scratch copy, mock imagery dates) exercised every
  subcommand; `evaluate` refuses an estimate whose hash does not match `seal.log`.

**Imagery** (`configs/roofrank/germany_dop.yaml`, inventory checked 2026-11-21 against every
service's live capabilities, the editor-layer-index and the JOSM imagery list). All 16 Laender
publish an open orthophoto (0.1-0.2 m). Flight dates per Gemeinde (`imagery-dates`):

- asked at two random roofs per Gemeinde by GetFeatureInfo in NI, NW, HE, RP, BY, BB, MV, SN and
  TH, and from the tile index in ST (whose 2026 tiles may not be in the open service yet, so their
  window reaches back to the 2025 campaign). RP's and TH's "creation" and BB's "Ersterstellung"
  are taken as flight dates (unconfirmed; BB's matched Berlin's flight day);
- one window per Land elsewhere: HH 2026 leaf-off (Feb-Apr 2026), BE 2026-03-05, SL
  2026-04-23 to 05-24, HB 2025 (dates unpublished), SH 2024-2025 (east 2025, west 2024, split
  not machine-readable);
- **Baden-Wuerttemberg has no date source** (no queryable layer, no tile index): a guessed
  2023-04 to 2025-09 window. It is the weakest date in the test; `evaluate` reports the truth
  at both ends of every window.

**OSM upload.** Arrays traced on CC BY 4.0 imagery without an OSM permission are saved, not
uploaded, until the owner decides: Schleswig-Holstein, Bremen, Bayern (no permission found) and
Thueringen (licence changed to CC BY 4.0 on 2026-09-14; whether its OSM permission carries over
is disputed). The survey reads the saved layer either way. The page marks those Laender.

**Flight dates and Gate 0 (2026-11-21).** 16,168 point queries, all answered: 75.8% of frame
roofs are dated by GetFeatureInfo, 4.1% by Sachsen-Anhalt's tile index, 8.6% by a Land window,
11.5% (Baden-Wuerttemberg) by the guess; 89 Gemeinden without roofs took a fallback. 88.3% of
roofs have a known flight date or window from 2023 on, 0.16% a window starting before 2023.
Every Land's orthophoto answered a GetMap at a drawn roof in EPSG:3857 with a real image.
**Gate 0 passes:** dated imagery 88% (>= 80%), +-15% at ~1,080 roofs (<= 3,000), no unexplained
frame gaps. The draw (seed 20261121) is final; the pilot is batch 1 (300 roofs, 12-43 per Land,
plus 16 hidden controls). Register snapshot 2026-07-07: Laender flown in spring 2026 (HH, BE,
SL, parts of NI, NW, BY, BB, ST) may lose a few weeks of late registrations from their truth.

**Changed from the plan above.**

- R1 judges capacity only; the PV-roof count is reported beside it (several units on one roof
  make it read low, a known bias, not a failure of the level).
- G2 (a positive-unlabelled ranker on a fresh OSM pull) is not trained before mapping. Under the
  usual positive-unlabelled assumption a classifier of labelled against unlabelled roofs ranks
  roofs the same way as the true classifier, which is what G1 already is; G2 would differ only
  in its label set. Both G2 and G3 need a national scoring pass (hours), so they are trained
  together after mapping, once the sample's labels exist, and enter `estimate --ranker`.

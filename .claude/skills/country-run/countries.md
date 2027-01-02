# Published countries: checkpoints and rerun notes

Moved from CLAUDE.md. Per-country write-ups are in `docs/results/<country>.md`.

Shipped checkpoints as of 2026-12-17. `results/<aoi>_checkpoint_decision.json` is authoritative
where it exists; Pakistan, Germany, France and Zambia predate it. Published totals are not kept
here: read each page's `totals` (`docs/assets/landing/earth.json` collects every Best). Queue
counts for the reviews come from `pixi run blob-review status` / `large-review status`.

| Country | Checkpoint | Notes |
| --- | --- | --- |
| Pakistan | `v16_combined_pakistan` | roofclf half; Silver |
| Germany | `v4_combined_all` ep 41 | register-calibrated sub-400 half; earns Silver, shows Bronze until retrained on its checked leads |
| France | `v5_combined_france` | precision floor, no roofclf; shows Bronze (leads unchecked) |
| India | `v5_combined_france` | `ring_cells: 3`; pinned Bronze |
| Vietnam | `v9_combined_vietnam` | |
| Egypt | `v12_combined_egypt` | thin Cairo holdout |
| Yemen | `v25_combined_yemen` | farm ground PV; earns Silver, shows Bronze |
| South Africa | `v14_combined_south_africa` | |
| Morocco | `v11_combined_morocco` | AOI stops at 27.7N |
| Poland | `v15_combined_poland` | |
| Zambia | `v4_combined_all` ep 41 | |
| Nigeria | `v45r_resnet50_nigeria` ep 11 at 0.3 | localized ResNet-50 and the 2026-11-14 pull since 2026-11-19 |
| Namibia | `v17_combined_namibia` | Cuvelai pans partly in Best |
| Turkey | `v19_combined_turkiye` ep 12 | dark open ground in Best |
| Spain | `v26_combined_spain` ep 21 | floor of 1 building per cell |
| Belgium | `v31_combined_belgium` ep 22 | published before owner review; calibration areas still owed |
| Portugal | `v30_combined_portugal` ep 19 | Azores and Madeira in |
| Netherlands | `v5_combined_france` ep 25 at 0.98 | v32 lost on recall; recall not corrected |
| Luxembourg | `v33_combined_luxembourg` ep 21 | 8.3 of the model's 21.3 MWp lies beyond the border |
| Italy | `v34_combined_italy` avg ep 21+29 at 0.7 | a map of the ground-mounted fleet |
| Denmark | `v37r_resnet50_denmark` ep 10 at 0.95 | localized ResNet-50 since 2026-11-19; thin Nordjylland holdout |
| Texas | `v39r_resnet50_texas` ep 18 at 0.3 | state AOI, counties as regions; localized ResNet-50 since 2026-11-20, OSM screen still v39's |
| California | `v38_combined_california` avg ep 32+40 at 0.95 | state AOI; small-scale PV unmeasured; ResNet v38r rejected (misses large parks) |
| Mexico | `v40r_resnet50_mexico` ep 10 at 0.3 | first iteration (2026-11-22), reviews open; thin Chihuahua holdout (21 installations) |
| Chile | `v44r_resnet50_chile` ep 15 at 0.3 | first iteration (2026-11-22), reviews open; Verified above IRENA's 12,032 MW |
| Australia | `v28_resnet50_south_africa` (general) at 0.2 | first iteration (2026-11-22), reviews open; local v46r lost on New South Wales (size split suspect); rooftops unmeasured |
| Indonesia | `v61r_resnet50_indonesia_ft28` ep 5 at 0.95 | v28 fine-tuned on Indonesia's chips and land-cover hard negatives (2026-11-27), reviews open; Cirata (floating) priced at the land constant |
| United Kingdom | `v49r_resnet50_united_kingdom` ep 19 at 0.98 | first iteration (2026-12-02), reviews open; 573k hand-mapped OSM rooftops in Verified; Mar-Oct window; roof area below 400 m² priced against DESNZ (earns Silver) |
| Austria | `v50r_resnet50_austria` ep 12 at 0.3 | first iteration (2026-12-02), reviews open; rooftops unmeasured (9% of E-Control) |
| Czechia | `v52r_resnet50_czechia` ep 20 at 0.3 | first iteration (2026-12-02), reviews open |
| Hungary | `v53r_resnet50_hungary` ep 11 at 0.3 | first iteration (2026-12-02), reviews open; MEKH HMKE register by county on the page |
| Slovenia | `v28_resnet50_south_africa` (general) at 0.98 | first iteration (2026-12-02); local v54r lost (holdout held half the labels); holdout precision 0.23 |
| Slovakia | `v55r_resnet50_slovakia` ep 5 at 0.3 | first iteration (2026-12-02), reviews open; thin Prešov holdout (51 installations) |
| Croatia | `v28_resnet50_south_africa` (general) at 0.85 | first iteration (2026-12-02), reviews open; local v56r lost by one of 24 on Istria |
| Greece | `v57r_resnet50_greece` ep 17 at 0.6 | first iteration (2026-12-02), reviews open; 4,475 large leads, holdout precision 0.57 |
| Switzerland | `v28_resnet50_south_africa` (general) at 0.98 | first iteration (2026-12-02), reviews open; local v51r lost on St. Gallen; holdout precision 0.17; Verified is 63k hand-mapped OSM features; roof area below 400 m² priced against the BFE register (earns Silver) |
| Lithuania | `v63r_resnet50_lithuania` ep 11 at 0.3 | first iteration (2026-12-04), reviews open; found 0.65 of Vilnius County's 229 installations of 500 m² and up, 0.51 of those of 1,000 m² and up |
| Latvia | `v64r_resnet50_latvia` ep 5 at 0.3 | first iteration (2026-12-04), reviews open; thin Bauska holdout (10 installations); 43 blobs hold half the model's area; Salaspils heating plant counted as 1.8 MW CSP (OSM tag) |
| Estonia | `v65r_resnet50_estonia` ep 31 at 0.3 | first iteration (2026-12-04), reviews open; holdout precision 0.51 on Tartu County |
| Bulgaria | `v58r_resnet50_bulgaria` average of ep 24 + 32 at 0.8 | first iteration (2026-12-09), reviews open; found 0.90 of Haskovo's 152 installations of 500 m² and up (v28 0.83); cells 0035_0009 and 0035_0010 inferred on the CPU after the disk filled on 2026-11-30 |
| Finland | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-10), reviews open; local v66r (ep 14) lost on Päijät-Häme, 40 of 61 installations of 500 m² and up against v28's 42, both at pixel precision 0.79; about three cells in four unimaged |
| Norway | `v67r_resnet50_norway` ep 26 at 0.3 | first iteration (2026-12-11), reviews open; tied v28 on Vestfold og Telemark (165 against 166 of 173 outlines of 500 m² and up), tie to local; most of its 26 blobs (25.8 km², two thirds of the model's area) are in the mountains, likely snow or rock; about five cells in six unimaged |
| Ireland | `v72r_resnet50_ireland` ep 4 at 0.3 | first iteration (2026-12-11), reviews open; tied v28 on Cork (2,224 against 2,233 of 2,241 outlines of 500 m² and up, both at pixel precision 0.92; parks are mapped in OSM as many blocks), tie to local; Best is mostly OSM farm outlines; check_density fails 6 of 26 counties on the ground-to-rooftop ratio |
| Romania | `v59r_resnet50_romania` ep 18 at 0.3 | first iteration (2026-12-12), reviews open; on Timiș recall tied v28 (163 against 161 of 167 outlines of 500 m² and up, at v28's best pixel precision of 0.79) and pixel IoU was 0.020 higher (0.765 against 0.745), so local; Best is mostly OSM park outlines; 117 blobs (42.3 km², a third of the model's area) and 641 large leads wait; check_density fails 17 of 42 regions on the ground-to-rooftop ratio; the oom-killer stopped the first chain in calibrate, the queue's relaunch finished |
| Japan | `v68r_resnet50_japan` ep 12 at 0.3 | first iteration (2026-12-12), reviews open; on Ibaraki the local model found 7,891 of 11,473 outlines of 500 m² and up against v28's 6,350 (pixel precision 0.61 and 0.62), whole-cell guard kept it (157 against 111 unmapped objects per 1,000 km², limit 168); composites are median/12, nearest (made before the 36-scene default); Best is mostly OSM park outlines (110,224 features); 504 blobs (135.5 km²) and 11,539 large leads wait; check_density fails 42 of 47 prefectures on the ground-to-rooftop ratio; a register-based half below 400 m² was tried on METI (2026-12-04) and is not on the page |
| Florida | `v81r_resnet50_florida` ep 16 at 0.3 | first iteration (2026-12-13), reviews open; owner's compose (trimmed/36, 20m-bilinear, Nov 2025-Apr 2026) topped up to 863 cells; holdout Orange County picked after `data/cells_cache/florida_cells.parquet` was written by hand (no `cell_selection: duckdb`); thin holdout: local 32 of 42 outlines of 500 m² and up against v28's 27 at pixel precision 0.80; whole-cell guard 11.3 against 20.9; Best is mostly OSM park outlines; 82 blobs (73.6 km²) wait; EIA-860M county names matched without punctuation |
| Oregon | `v82r_resnet50_oregon` ep 15 at 0.3 | first iteration (2026-12-16), reviews open; owner's compose (trimmed/36, bilinear, Apr-Sep 2026) topped up to 403 cells; Clackamas: recall tied v28 (551 against 555 of 610 outlines at pixel precision 0.91), IoU +0.058, so local; guard 7.1 against 4.7 (limit 8.1); Best about EIA-860M's utility fleet in DC terms |
| Washington | `v82r_resnet50_oregon` (Oregon's) ep 15 at 0.3 | first iteration (2026-12-16), reviews open; NO Washington model: 66 chips, 49 positives, no county gives 8 val + 50 train; every WA chip made val (index backed up as `index.parquet_PRE_allval_20261213`) and Oregon's pick written as the chain's pick (`na_run_20261211/washington_regional.sh`): 72 against v28's 28 of 88 outlines at pixel precision 0.97; Best 1.5x EIA's utility fleet in DC terms (Klickitat, Yakima mapped sites read high) |
| Serbia | `v28_resnet50_south_africa` (general) at 0.1 | first iteration (2026-12-16), reviews open; local v73r (ep 7) lost on Mačva, 6 of 7 outlines of 500 m² and up against v28's 7, both at pixel precision 0.75 (one installation decides); v28 ships at the matched 0.1; OSM maps only 73 features, so Best is thin; segmentation rooftop prices at about 0 (nothing mapped to calibrate against) |
| Bosnia and Herzegovina | `v28_resnet50_south_africa` (general) at 0.004 | first iteration (2026-12-16), reviews open; holdout the whole Federation (the ADM1 units are the two entities and Brčko); recall tied (87 of 101 outlines of 500 m² and up each), v28's pixel IoU 0.028 higher (0.613 against 0.585), so v28, at 0.004, its lowest threshold, still more precise than local at 0.3; check_density fails both entities on the ground-to-rooftop ratio |
| North Macedonia | `v28_resnet50_south_africa` (general) at 0.98 | first iteration (2026-12-16), reviews open; local v76r (ep 10) tied on Northeast (98 against 97 of 104 outlines of 500 m² and up) and won the holdout, then the whole-cell guard swapped it out (107.5 against 68.8 unmapped objects per 1,000 km², limit 104.2), so v28 at 0.98; ADM1 rebuilt from OSM municipalities (geoBoundaries ships 2 of 8 regions) |
| Canada | `v84r_resnet50_canada` ep 35 at 0.3 | first iteration (2026-12-16), reviews open; owner's compose (trimmed/36, bilinear, May-Sep 2026), 2,154 of 168,652 cells; holdout Alberta, recall tied (1,884 against v28's 1,879 of 1,891 outlines of 500 m² and up), IoU 0.840 against 0.824; guard kept (17.1 against 40.8); `map_view` opens on the south and `region_min_part_km2: 1` drops ~174,000 islets from the outlines (page 13.7 MB -> about 1 MB); the CSP scan failed on Overpass (the label filter's 99 thermal collectors are not in the OSM file): re-run `solar_thermal_plants.py --aoi canada` |
| Shandong | `v71r_resnet50_shandong` ep 3 at 0.3 | first iteration (2026-12-16), reviews open; data on datatrav; buildings CMAB (cities only), 619 of 1,500 cells; holdout Xintaishi, 88 against v28's 85 of 91 outlines, both at pixel precision 0.64 (local ships at its own 0.3, 0.68); epoch by val mIoU (too few installations to pick by recall); guard kept (261.5 against 572.5); 372 blobs (130 km², ~6.5 GWp if all solar); NEA 97.7 GW at 2026-09-30, Best 9.7% of it |
| Jiangsu | `v70r_resnet50_jiangsu` ep 18 at 0.3 | first iteration (2026-12-17), reviews open; data on datatrav; buildings CMAB (cities only), 528 of 998 cells; holdout Huaiyinxian (Nanjingshi gave 4 val chips; stale `index_prebuffer.parquet` undid each re-cut, fixed a729b13), tied: 80 against v28's 81 of 83 outlines, both at pixel precision 0.55 (v28 at 0.95), tie to local; guard kept (187.6 against 1,104.2); 294 blobs (96 km², ~4.8 GWp if all solar); NEA 102.5 GW at 2026-09-30, Best 3.9% of it |
| Albania | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-17), reviews open; no localized model: OSM too thin for a holdout (`winner: general_only` in the decision record, markers written by `/home/tobi/earthpv_data/v28_only_atlases_20261217/prepare_markers.sh`, which skip chips_checked..wholecell and added_review); labels re-pulled from Overpass on 12-17 (85 -> 190 features, 105 mapped that day from the leads); chips were 38 train / 8 val from the 12-08 labels: re-cut and train next |
| Montenegro | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-17), reviews open; no localized model: OSM too thin for a holdout (`winner: general_only` in the decision record, markers written by `/home/tobi/earthpv_data/v28_only_atlases_20261217/prepare_markers.sh`, which skip chips_checked..wholecell and added_review); labels re-pulled from Overpass on 12-17 (24 features, 4 parks, all in Podgorica) |
| Moldova | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-17), reviews open; no localized model: OSM too thin for a holdout (`winner: general_only` in the decision record, markers written by `/home/tobi/earthpv_data/v28_only_atlases_20261217/prepare_markers.sh`, which skip chips_checked..wholecell and added_review); labels re-pulled from Overpass on 12-17 (76 features); 36 train / 16 val chips; data on the SD card |
| Kosovo | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-17), reviews open; no localized model: no district qualifies as a holdout (`winner: general_only`, markers by `/home/tobi/earthpv_data/v28_only_atlases_20261217/prepare_markers.sh`); two OSM power=plant outlines named as planned (3.92 km2, ~196 MWp) are planned by the owner's decision in `configs/osm_lifecycle_overrides.yaml` (the general rule, `earthpv.osm_lifecycle`), so the standard `osm_solar` command leaves them out |
| Tunisia | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-22, contributor run on a fork, issue #58); blob review done (5 of 5: 4 parks mapped in OSM, 1 not solar) and large review done in JOSM (16 of 30 mapped, 11 not solar); localized retrain requested, holdout Ariana (15 of 101 positives) written; no calibration areas, so the ~543 MW of household rooftops (ONEM) is unmeasured; Best is mostly OSM park outlines |
| Singapore | `v88r_resnet50_singapore` ep 29 at 0.1 | first iteration (2026-12-24), reviews open; localized ResNet-50 shipped after the wholecell guard overrode the chip-holdout decision (v28 won the chips, drew too many false objects on whole cells); holdout EAST REGION (26 of 249 positives, core WEST REGION 192); no quadrats, rooftops below 400 m² unmeasured; check-density clean; data on datatrav |
| Malaysia | `v91r_resnet50_malaysia` ep 42 at 0.1 | first iteration (2026-12-27), reviews open; localized ResNet-50 shipped after the wholecell guard overrode the chip-holdout decision; holdout Penang (23 of 156 positives, core Selangor 25); check-density FAILS 6 regions (ground-mount 3-63x rooftop, single cells up to 59% of a region) — read docs/results/malaysia.md before quoting Best; data on datatrav |
| Brunei | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-30), reviews open; no region qualifies as a holdout (`winner: general_only`); data on datatrav |
| Cambodia | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-30), reviews open; no region qualifies as a holdout; check-density FAILS 3 regions, see docs/results/cambodia.md; data on datatrav |
| Laos | `v28_resnet50_south_africa` (general) at 0.3 | first iteration (2026-12-30), reviews open; no region qualifies as a holdout; OSM holds 6 features; data on datatrav |
| Myanmar | `v92r_resnet50_myanmar` ep 12 at 0.1 | first iteration (2026-12-30), reviews open; holdout test has only 5 installations; `_rings` crashed on a line in a region geometry (fixed); data on datatrav |
| Philippines | `v93r_resnet50_philippines` ep 23 at 0.004 | published 2027-01-02, blob review done (53 of 53, 38 solar), large review open; tied v28 on Central Luzon; check-density fails regions, see docs/results/philippines.md; Gigasol Alaminos and four panels mis-tagged thermal in OSM are in `drop_solar_thermal.KNOWN_PV`; Meralco Terra Solar is about 1,100 MWp of Verified; data on datatrav |

Country points still in force (write-ups in `docs/results/<country>.md`):
- **India**: Verified is almost all ground perimeters; Best counts the parks above the cap that
  the owner judged solar (verdicts in `results/india_oversize_review/`), and Verified credits the
  seven outlines above 5 km² that fail the screen at their detected share (Khavda). The register
  is MNRE via MoSPI eSankhyiki (`scripts/validate_india_mnre.py`, fetched through MoSPI's MCP
  server; the REST API needs TLS legacy renegotiation). The `ring_cells: 3` Himalayan cells add
  ~220 MWp of false positives on shaded slopes and snow edges, stated on the page, no veto yet.
- **Yemen**: segmentation finds almost none of its labels, so Best is the OSM map plus farm
  ground PV. v25 runs from `data/predictions_v25/yemen` (`data/predictions/yemen` is v13's) with
  its own precision table. Its holdout is a farm area where every model is blind, so model
  decisions rest on `scripts/yemen_v25_national_recall.py` (every mapped array >= 400 m², matched
  pixel precision). roofclf is fitted but left off (owner).
- **Egypt**: the rooftop estimate is ~0. Many leads are swimming pools and wastewater-plant
  basins; `earthpv osm-hard-negatives` (`osm_negatives.py`, `--pbf` reads a Geofabrik extract
  when Overpass is overloaded) cut 1,120 chips into `data/chips/egypt_hard_neg` (-> /home), 175 of
  them in the Cairo holdout, so score the sets apart. v20, trained with them, cut pool leads but
  is not shipped (owner decision, open question 19).
- **Morocco**: geoBoundaries MAR includes Western Sahara, so `atlas.build_evidence_atlas` clips
  region outlines to the AOI bbox.
- **Namibia**: v17 reads the Cuvelai basin's seasonal pans (oshanas) as ground PV, priced
  through the >50k m² ground bin; no filter, the page says so. geoBoundaries NAM ADM2 names are
  shuffled (ADM1 is right; boxes are named by region), and Esri serves most of Namibia only to
  zoom 17.
- **Turkey**: open-ground false positives (lava and rock north of Lake Van, shaded eastern
  slopes, dark fields) are priced through ground bins with a high mapped share; no filter, the
  page says so. `check-density` fails 42 provinces.
- **Spain**: **VIDA has block-shaped holes**, city centres included, so `data/vida/ESP.parquet` is
  VIDA plus OSM buildings in empty 0.01° blocks (`scripts/fill_vida_from_osm.py`; raw at
  `/home/tobi/earthpv_data/ESP.parquet`); the Netherlands is filled the same way, other
  countries are unchecked. Plastic greenhouses are not read as PV though footprints trace them.
  REE is national only on the page.
- **Portugal**: geoBoundaries PRT ADM1 garbles 6 of 20 names (UTF-8 read as Latin-1);
  `density._repair_mojibake` fixes them on read. DGEG's NUTS II regions do not nest with the
  districts, so the page compares the national figure only.
- **Netherlands**: ships v5 at 0.98, the only threshold where v5 reaches v32's precision.
  Zoneiland (Almere) counts 0.5 MW as CSP from its tags, unchecked.
- **Luxembourg**: 23 of its 40 cells straddle the border and are kept whole; ILR publishes no
  canton figures.
- **Italy**: the model outlines almost no rooftops, so against GSE's regional totals the
  macro-regions rank backwards and against its ground-mounted shares they agree.
  geoBoundaries ITA ADM1 is ISTAT's five macro-regions; `official_capacity.py` sums GSE's 21
  regions into them.
- **Denmark**: solar heating fields look like parks: model outlines inside mapped thermal
  polygons are dropped, unmapped ones count as PV. `Høng solvarmeanlæg` is tagged
  `plant:output:electricity=yes` and counts 1.7 MW CSP, probably mis-tagged.
- **Texas / California**: compared with EIA (Electric Power Monthly and EIA-860M by county,
  `data/external/eia/`, `official_capacity.eia860m_state`, which matches county names case-blind)
  at about 1.27-1.29x panel over inverter. Both review pages judged (owner, 2026-11-18): an
  EIA plant within 500 m predicts a park verdict (Texas 19 of 21 blobs, California 28 of 29),
  and Texas's roof leads are mostly not PV (37 of 180 solar; 95 of the rest bright roofs).
  Texas moved to its ResNet run (2026-11-20, `data/predictions_resnet_20261119/texas`): the
  verdicts were carried over by overlap (`scripts/carry_review_verdicts.py`, at least half of
  a new outline inside judged ones), leaving 93 blobs and 304 large leads unjudged. Before a
  localized model replaces another, compare the OSM ground screen of both runs by park size:
  California's ResNet won its holdout (no large park in it) but detects 140 of 276 km² of
  the parks above 3 km².
  Overpass refused Texas's CSP area scan; `solar_thermal_plants.py --pbf` read the Geofabrik
  extract. No Ember line (customs data are national).
- **Mexico / Chile / Australia** (published 2026-11-22 as first iterations, before any
  review): segmentation-only, Verified almost all OSM park outlines at the land constant.
  Official figures are IRENA's 2025 national PV (`IRENA_NATIONAL_PENDING` in
  `official_capacity.py`: the scope says the national figures are not typed in yet); owed
  are SENER/CRE, CNE/CEN and the Clean Energy Regulator. Mexico's and Australia's CSP scans
  failed on Overpass in the chain and were re-run with `solar_thermal_plants.py --pbf`
  (Geofabrik extracts on moreaidata). Australia's holdout comparison has an implausible size
  split (local v46r finds 99.7% of 250-500 m2 arrays, 0.3% of 500-1,000 m2), unresolved.
  Chile's blobs sit mostly in the northern desert (salt flats, evaporation ponds).
- **Indonesia** (published 2026-11-25 as a first iteration, before any review; rebuilt
  2026-11-27): segmentation only, on v61r at 0.95, v28 fine-tuned (`init_from`) on Indonesia's
  chips and land-cover hard negatives (oil palm, mines; `scripts/landcover_hard_negatives.py`),
  shipped by the owner on whole-cell false objects and recall (docs/experiments.md,
  "Indonesia's false leads"); the localized v48r had lost on East Java. Official figure IRENA 2025 (1,494 MW, `IRENA_NATIONAL_PENDING`: ESDM and
  PLN's PLTS Atap owed); Ember is **not a ceiling** (51.7 GW of Chinese cells against 5.7 GW of
  panels: domestic assembly). No `lead_water_screen` (Cirata floating PV); Cirata's outline
  prices at 92.8 MWp against its 192 MWp rating, since floating plants get the land constant.
  Equatorial Sumatra is cloudy in every window (Medan, Pekanbaru 4 clear days). Data on /home.
- **EuropePV wave 1 + United Kingdom** (Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia,
  Greece, Switzerland and the UK; published 2026-12-02 as first iterations, before any review):
  segmentation only, each on its own localized ResNet-50 except Slovenia, Croatia and
  Switzerland (general v28 won the holdout). Official figures are the national ones (E-Control,
  ERU by region, MEKH plus its HMKE register by county, MOPE, HEP ODS + HOPS, DAPEEP, DESNZ by
  nation, the BFE statistic plus the BFE plant register by canton); Slovakia
  shows IRENA 2025 (Eurostat 2024 is the latest official). Ember is a ceiling only in Greece
  and Croatia (`NOT_A_CEILING` gives the others' reasons: EU transit, Koper, pre-2017 fleets).
  Greece's CSP scan failed in the chain (GDAL could not read a node of the Geofabrik extract)
  and passed when re-run with `CPL_TMPDIR` on aidisc: no CSP. Switzerland's atlas step had
  failed on Basel-Stadt, which holds no cell centre and so has no row on the page;
  `switzerland_bfe` now leaves a canton the page does not draw out of the bars and names it in
  `regions_scope`. Bulgaria's postprocess had failed on two empty probability rasters (the disk
  filled during inference, 2026-11-30); both cells were inferred again on the CPU and it was
  published 2026-12-09 (ESO 6,104 MW at the end of 2025; Ember not a ceiling). Romania (not
  composed) is not published. The register
  half below 400 m2 (`small_rooftop: roof_area`) is on the UK page (DESNZ domestic PV by
  constituency, roofs 25-400 m², one constant per nation since 2026-12-03: 19.8% median error,
  20.4% at one UK constant, which priced Northern Ireland at 2x its register)
  and the Swiss page (BFE units <= 100 kW by commune, 23.0%); Czechia, Slovenia and Croatia
  have national figures only (no page support for an unmeasured geography yet); Hungary's
  settlement register (now joined at 100% on OSM's own border) fits at 87.9% and is held back.
- **EuropePV, the Baltics** (Lithuania, Latvia, Estonia; wave-2 members set up 2026-12-02 with
  Norway and Finland, published 2026-12-04 as first iterations, before any review): segmentation
  only, each on its own localized ResNet-50 (all three beat v28 on the holdout). Window May-Sep
  2026; data on the SD card (`setup_defaults` in configs/combined/europe.yaml). Official figures:
  LEA/EPSO-G (Lithuania, 2026-09-30), the CSP statistics bureau (Latvia, end of 2025; its PxWeb
  URL holds `__NOZ__EN__`, which failed Latvia's atlas step until `_assert_no_placeholders`
  stopped counting `__X__` inside a word), Elering plus Taastuvenergia Koda (Estonia). Ember is
  a ceiling in none (EU transit). Latvia's CSP scan counts Salaspils (osm-way/918453633,
  tagged `plant:output:electricity=yes`) at 1.8 MW, but it is a district-heating plant; dropping
  it needs the CSP filter to also clear the 1,724 PV-tagged collector rows inside a heating
  plant, or they come back as PV. Finland and Norway are not published.
- **Poland**: compose snaps the grid to the country's own lower-left, so the ground screen and
  `pick_val_region.py` use `density._grid_origin`, never the raw `grid_origin`.

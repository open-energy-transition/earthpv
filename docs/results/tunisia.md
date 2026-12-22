# Tunisia: the solar parks and what mappers have drawn, a first iteration

Tunisia was set up on 22 November 2026 by a contributor
([issue #58](https://github.com/open-energy-transition/earthpv/issues/58)) and composed on a
contributor's GPU from 17 to 19 December 2026, under the rules every recent country follows: no
calibration quadrats, no register used. It is published as a **first iteration on the general
model**: the segmentation has not been localized on Tunisia's labels yet (the retrain is
requested), but both review pages have been judged, and the installations judged solar have
been mapped in OpenStreetMap, so they count at their own outlines.

Interactive: [Tunisia under Countries](../atlas-tunisia.md).

## Headline

| | |
| --- | --- |
| Verified | **170.7 MWp** (90% 122 to 243) |
| Best estimate | **173.0 MWp** (90% 140 to 244) |
| Generation | 0.30 TWh/yr from Best (90% 0.24 to 0.42), 1,707 kWh/kWp |
| Grid | 848 imaged cells of 0.1&deg;, of the 1,572 that cover the country; 24 regions (the governorates, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, April to September 2026, median scene 18 July 2026 |
| Model | the general `v28` at threshold 0.3 |

!!! warning "A map of the solar parks and of what mappers have drawn"
    Tunisia has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 11.3 MWp rooftop and 161.7 MWp ground.
    848 of the 1,572 cells that cover Tunisia hold 1,000 buildings or a mapped installation and
    were imaged; most of the Sahara south of the chotts is not. The energy ministry's
    observatory lists **976 MW** of solar PV in service at the end of September 2026, the last
    day of the imagery window ([ONEM, *Conjoncture énergétique*, September
    2026](https://www.energiemines.gov.tn/fileadmin/docs-u1/Conjoncture_%C3%A9nerg%C3%A9tique__septembre_2026.pdf),
    pp. 34, 37 and 38), summed here from its rows since the bulletin prints no total, in MW
    without saying panel (DC) or inverter (AC). Best is about 18% of it. More than half, about
    543 MW, is low-voltage household rooftops, systems of a few kilowatts each, far below the
    floor. The parts the page can see are mostly the ground-mounted ones: 200 MW of concession
    plants, 63 MW under the authorization regime and the utility's 20 MW, 283 MW together,
    against Best's 161.7 MWp of ground; the 150 MW of medium- and high-voltage self-generation
    is not split by mounting. Panels imported from China from January 2017 to August 2026 come
    to **2,032 MWp** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), about
    twice the fleet in service.

None of these figures is ground truth for this map.

## Localizing the detector

Not done yet. The holdout is written: **Ariana**, 3 cells, 15 of the country's 101 dissolved
positives of 400 m&sup2; and up (14.9%), chosen by `pick_val_region.py` from the label map
before any training; Nabeul, with 31, is never the holdout. When the first pull was made
(November 2026) no region but one held 5 positives, so no holdout existed; the mapping rounds
behind this page made one. The retrain on v28's corpus plus Tunisia's chips is requested in
issue #58. Until it has run, the page uses the general model and its recall in Tunisia is not
measured.

## What the page holds

- **Verified** is 444 OpenStreetMap features: 125 of 400 m&sup2; and up hold 165.0 MWp and
  319 smaller ones 5.7 MWp. Best adds 2.3 MWp of model outlines; the per-cell floor (Verified
  plus whatever a person judged solar) lifts Best in 25 cells.
- By region, Kairouan (78.4 MWp, one park), Tozeur (20.3), Tataouine (18.4), Sidi Bouzid
  (17.6), Gabès (15.6) and Béja (4.6) lead; ONEM publishes no figure by governorate. The
  bulletin does name its concession plants: Kairouan 100 MW (in service December 2025),
  Sidi Bouzid 50 MW and Tozeur 50 MW (April 2026), and the utility's Tozeur 1 and 2 (10 MW
  each). Kairouan's park counts at its mapped area times the fixed density the page uses for
  parks.
- **Reviews**: the five model outlines above 100,000 m&sup2; were looked at on Sentinel-2: two
  judged solar, one not solar, two left unsure. The four that were not ruled out were then
  traced in OpenStreetMap (Kairouan, on the Sidi Bouzid and Gabès border, at Feriana and near
  Béja), so they count at their mapped outlines, which are smaller than the model's. The 30
  leads of 1 to 10 ha were looked at in JOSM while mapping: 16 are mapped, 11 were marked not
  solar in the editor, 2 left unsure and 1 not yet looked at. A mark made on the editor's
  imagery takes nothing out, so those 14 stay in the lead file and in the model's part of
  Best, which is 2.3 MWp in all. Two park outlines traced from coarse imagery carry an
  OpenStreetMap note asking for refinement.
- **Mapping leads**: 674 leads and no blob are left, none confirmed (every outline judged solar
  is mapped). The page links the lead file (release `pv-new-leads-2026-11-02`) and the polygons
  file (release `pv-polygons-2026-11-11`): 749 model outlines and 444 OpenStreetMap features.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Planned and disused parks**: OpenStreetMap holds none in Tunisia, so nothing is screened
  out.

## Open

- **Retrain**: the localized model, checked on Ariana.
- **Mapping gaps**: the page holds 20.3 MWp in Tozeur, where the bulletin lists 70 MW of
  plants; the 50 MW concession plant there is worth checking in OpenStreetMap.
- **Large installation review**: 2 unsure leads and 1 not yet looked at; the 11 marked not
  solar in JOSM still need a verdict on Sentinel-2 to leave the lead file.
- **Plausibility check**: none of the 24 regions fails and 4 are suspect (Tozeur, Sidi Bouzid,
  Sousse, Sfax), on the ground-to-rooftop ratio, as expected on a page with no rooftop
  estimate below the floor.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;; Monastir is
  planned first. Household rooftops are more than half of Tunisia's PV, so this is the step
  that matters most for the total.

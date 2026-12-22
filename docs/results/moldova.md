# Moldova: the solar parks, on the general model, a first iteration

Moldova was set up on 16 December 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation to be
**localized** on the country's own OpenStreetMap labels. OpenStreetMap maps too little solar
here for that (36 training chips and 16 held-out ones, below the chain's minimum of 50 to train
on), so no localized model was trained, and the page runs on the general `v28` at 0.3. It was
published on 17 December 2026 at the project owner's request as a **first iteration**: neither
review page has been judged yet, so every very large model outline is still out of the total.

Interactive: [Moldova under Countries](../atlas-moldova.md).

## Headline

| | |
| --- | --- |
| Verified | **98.7 MWp** (90% 69 to 143) |
| Best estimate | **137.4 MWp** (90% 121 to 175) |
| Generation | 0.17 TWh/yr from Best (90% 0.15 to 0.22), 1,253 kWh/kWp |
| Grid | 415 imaged cells of 0.1&deg;, of the 429 that cover the country; 37 regions (geoBoundaries ADM1: the districts, the municipalities of Chișinău, Bălți and Bender, Gagauzia and the left bank of the Dniester) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 28 July 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.3 |

!!! warning "A map of the solar parks"
    Moldova has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 2.2 MWp rooftop and 135.2 MWp ground.
    OpenStreetMap holds only 74 solar features in Moldova, 48 of them 400 m&sup2; and up, so
    the share of the model's unmapped outlines that is real can barely be measured here, and
    the model's rooftop outlines, with almost nothing mapped on roofs to compare them with,
    are priced at close to nothing. 415 of the 429 cells that cover Moldova hold 1,000
    buildings or a mapped installation and were imaged.
    The energy regulator counts **719.2 MW** of solar at the end of 2025, prosumers included
    (114.8 MW under net metering and 85.4 MW under net billing; [ANRE, activity report
    2025](https://anre.md/storage/upload/administration/reports/1645/Raportul%20de%20activitate%202025..pdf)),
    and the state centre for sustainable energy **793.4 MW** at the end of June 2026, 220.4 MW
    of it prosumers ([CNED](https://cned.gov.md/en/content/installed-capacities)). Neither
    says whether panel (DC) or inverter (AC) capacity, nor whether the left bank of the
    Dniester, which the page covers, is included. On the ground Best holds 135.2 MWp against
    about 520 MW that is not prosumers at the end of 2025. Panels imported directly from China
    from May 2017 to August 2026 come to only **175 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), so the page does not
    treat them as a ceiling: most of Moldova's Chinese supply arrives through other countries.

None of these figures is ground truth for this map.

## No localized detector

The holdout `pick_val_region.py` chose from the label map was Ialoveni (10 cells, 10 of 48
dissolved positives of 400 m&sup2; and up); the chips cut from it and from the rest of the
country, 16 held out and 36 to train on, fell below the chain's minimum of 50 to train on, so
no localized model was trained. The released `v28` runs as it shipped in Serbia, Bosnia and
Herzegovina and North Macedonia, at its default threshold of 0.3, and nothing measures how many
of Moldova's installations it misses. `results/moldova_checkpoint_decision.json` records this
(`winner: general_only`), and the page's quality checklist shows the localized model as not yet
done.

## What the page holds

- **Verified** is 74 OpenStreetMap features from a pull of 17 December 2026: 48 installations
  of 400 m&sup2; and up hold 98.5 MWp and 26 smaller ones 0.2 MWp. Best adds 38.7 MWp; the
  per-cell floor (Verified plus whatever a person judged solar) lifts Best in 15 cells.
- By region, Strășeni (46.2 MWp), Chișinău (15.5), Criuleni (13.5), Ungheni (13.4) and Ialoveni
  (12.8) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,525 leads and 28 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 28 model outlines above 100,000 m&sup2; (5.1 km&sup2;, about a third of the
  area the model outlined), in 19 regions; the largest is 0.65 km&sup2;. At the site density the
  page uses for parks they would come to roughly 0.26 GWp if all were solar. None counts until
  mapped or judged.
- **Large installation review**: 223 leads of 10,000 m&sup2; and up (7.7 km&sup2;), in JOSM.
- **Plausibility check**: none of the 37 regions fails and 36 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
- **Mapping**: with so little of Moldova mapped, every park traced from the leads both adds to
  Verified and brings a localized model closer.
- **Region names**: geoBoundaries spells them without diacritics, and two with a stray capital
  ("RIscani", "SIngerei"); the page shows them as the boundary file has them.

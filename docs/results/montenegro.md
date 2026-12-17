# Montenegro: the solar parks, on the general model, a first iteration

Montenegro was set up on 9 December 2026 as part of the Europe-wide build, under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation to be
**localized** on the country's own OpenStreetMap labels. OpenStreetMap maps too little solar
here for that: no region holds enough mapped installations to be held out, so no localized model
was trained, and the page runs on the general `v28` at 0.3, the setting of the lead files the
project owner checked before publishing. It was published on 17 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Montenegro under Countries](../atlas-montenegro.md).

## Headline

| | |
| --- | --- |
| Verified | **11.8 MWp** (90% 8 to 17) |
| Best estimate | **18.1 MWp** (90% 15 to 32) |
| Generation | 0.025 TWh/yr from Best (90% 0.021 to 0.044), 1,403 kWh/kWp |
| Grid | 81 imaged cells of 0.1&deg;, of the 156 that cover the country; 22 municipalities (geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 5 August 2026 |
| Model | `v28_resnet50_south_africa` (the released general model) at threshold 0.3 |

!!! warning "A map of the solar parks"
    Montenegro has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 0.4 MWp rooftop and 17.7 MWp ground.
    OpenStreetMap holds only 24 solar features in Montenegro, 4 of them 400 m&sup2; and up,
    all in Podgorica, so the share of the model's unmapped outlines that is real can barely be
    measured here. 81 of the 156 cells that cover Montenegro hold 1,000 buildings or a mapped
    installation and were imaged.
    The energy regulator counts **66.1 MW** of solar at the end of 2025, 31.9 MW of plants and
    34.3 MW of prosumers on its register ([REGAGEN, report on the energy sector
    2025](https://regagen.co.me/wp-content/uploads/2026/07/2026.07.27_Izvjestaj-energetika-2025.pdf));
    the ministry's report on the 2025 energy balance gives **about 110 MW**, about 80 MW of it
    prosumers and nearly 30 MW of plants ([Ministry of Energy and
    Mining](https://wapi.gov.me/download/ec51a16e-be1f-43bc-a8a9-970a75512ed7?version=1.0)).
    Neither says whether panel (DC) or inverter (AC) capacity. On the ground Best holds 17.7 MWp
    against about 30 MW of plants nine months before the window ends; the prosumers are almost
    all below the floor, so the page does not measure them. Panels imported from China from
    February 2018 to August 2026 come to **137 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), a ceiling on what was
    built since then; Best is 13% of it.

None of these figures is ground truth for this map.

## No localized detector

`pick_val_region.py` found no municipality that qualifies as a holdout: the label map has 4
dissolved positives of 400 m&sup2; and up, all in Podgorica. Without a holdout no localized
model can be trained and compared, so the released `v28` runs as it shipped in Serbia, Bosnia
and Herzegovina and North Macedonia, at its default threshold of 0.3, and nothing measures how
many of Montenegro's installations it misses. `results/montenegro_checkpoint_decision.json`
records this (`winner: general_only`), and the page's quality checklist shows the localized
model as not yet done.

## What the page holds

- **Verified** is 24 OpenStreetMap features from a pull of 17 December 2026: 4 installations of
  400 m&sup2; and up hold 11.8 MWp and 20 smaller ones close to nothing. Best adds 6.3 MWp; the
  per-cell floor (Verified plus whatever a person judged solar) lifts Best in 3 cells.
- By municipality, Podgorica (12.4 MWp), Nikšić (2.1) and Bijelo Polje (1.2) lead.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 156 leads and 3 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 3 model outlines above 100,000 m&sup2; (0.42 km&sup2;, about a quarter of the
  area the model outlined); the largest is 0.20 km&sup2;. At the site density the page uses for
  parks they would come to roughly 21 MWp if all were solar, more than Best. None counts until
  mapped or judged.
- **Large installation review**: 20 leads of 10,000 m&sup2; and up (0.79 km&sup2;), in JOSM.
- **Plausibility check**: none of the 22 municipalities fails and 9 are suspect, on the
  ground-to-rooftop ratio, which has almost no rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
- **Localized model**: once enough parks are mapped for a holdout, the country chain trains and
  compares one as for every other country.

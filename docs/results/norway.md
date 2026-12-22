# Norway: the largest roofs and what mappers have drawn, a first iteration

Norway was set up on 2 December 2026 as part of the second wave of the Europe-wide build,
under the rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on the country's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region, a tie going to the localized one. The two
tied, so the page runs on the localized `v67r`. It was published on 11 December 2026 as a
**first iteration**: neither review page has been judged yet, so every very large model
outline is still out of the total.

Interactive: [Norway under Countries](../atlas-norway.md).

## Headline

| | |
| --- | --- |
| Verified | **212.9 MWp** (90% 181 to 249) |
| Best estimate | **239.7 MWp** (90% 222 to 265) |
| Generation | 0.25 TWh/yr from Best (90% 0.23 to 0.27), 1,024 kWh/kWp |
| Grid | 982 imaged cells of 0.1&deg;, of the 6,208 that cover the country; 11 regions (the counties of 2020 to 2023, geoBoundaries ADM1) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 16 July 2026 |
| Model | `v67r_resnet50_norway` epoch 26 at threshold 0.3 |

!!! warning "A map of the largest roofs and of what mappers have drawn"
    Norway has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 214.3 MWp rooftop and 25.4 MWp ground.
    982 of the 6,208 cells that cover Norway hold 1,000 buildings or a mapped installation and
    were imaged; most of the mountains, the forests and the north are not. Statistics Norway
    counts **918 MW** of solar PV at the end of 2025, as the nominal rating of installed
    machines ([SSB, 8 May
    2026](https://www.ssb.no/energi-og-industri/energi/statistikk/elektrisitet/artikler/hoyeste-stromproduksjon-noensinne-05052026)),
    nine months before the imagery window ends, so Best is about 26% of it. SSB gives no split
    by size or by mounting, so how much of the gap sits below the floor is not known from the
    official figure; mappers have drawn about 4,500 installations below 400 m&sup2; in
    OpenStreetMap, which Best counts at 96.2 MWp. Panels imported from China from January 2017
    to August 2026 come to **600 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the page does not
    call that a ceiling: much of Norway's Chinese supply arrives through other European
    countries: its fleet at the end of 2025 was 1.7 times the panels it imported directly from
    China since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Vestfold og Telemark**: 73 cells, 99 of the country's 770 dissolved positives
of 400 m&sup2; and up (12.9%), chosen by `pick_val_region.py` from the label map before
training; Viken, with 392, is never the holdout.

| Both at pixel precision about 0.65 | Local `v67r_resnet50_norway` epoch 26 | General `v28` |
| --- | ---: | ---: |
| Threshold | 0.05 | 0.98 |
| Pixel precision | 0.657 | 0.646 |
| Recall, mapped outlines of 500 m&sup2; and up (of 173) | 0.954 | 0.960 |
| of 1,000 m&sup2; and up (of 35) | 1.000 | 1.000 |
| of 500 to 1,000 m&sup2; (of 138) | 0.942 | 0.949 |
| Pixel IoU | 0.599 | 0.600 |

The general model never reaches the precision the local one has at 0.3 (0.69), so both are
compared at the general model's best, 0.65. They tie within the 0.02 rule on recall (166
against 165 of 173) and on pixel IoU, and a tie goes to the localized model, which ships at
its own 0.3 (pixel precision 0.69, IoU 0.61). The 173 are mapped outlines; dissolved, the
holdout holds 99 installations. The decision is recorded in
`results/norway_checkpoint_decision.json`.

## What the page holds

- **Verified** is 5,227 OpenStreetMap features: 772 of 400 m&sup2; and up hold 116.8 MWp
  and 4,455 smaller ones 96.2 MWp. Best adds 26.8 MWp; the per-cell floor (Verified plus
  whatever a person judged solar) lifts Best in 109 cells.
- By region, Viken (98.0 MWp), Oslo (27.1), Vestfold og Telemark (23.7), Innlandet (21.8),
  Rogaland (15.4) and Vestland (13.0) lead; SSB publishes no figure by county.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.
- **Mapping leads**: 1,688 leads and 26 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 26 model outlines above 100,000 m&sup2; (25.8 km&sup2;, about two thirds of
  the area the model outlined). Most lie in the mountains of Innlandet, Viken, Trøndelag and
  Nordland, where snow, ice and bare rock can look like panels. At the site density the page
  uses for parks they would come to roughly 1.3 GWp if all were solar, more than the national
  fleet, so most of them are not. None counts until mapped or judged.
- **Large installation review**: 120 leads of 10,000 m&sup2; and up (3.3 km&sup2;), in JOSM.
- **Plausibility check**: none of the 11 regions fails and 2 are suspect, on the
  ground-to-rooftop ratio.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

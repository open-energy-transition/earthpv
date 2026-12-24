# Indonesia: the mapped parks and large roofs of an archipelago, a first iteration

Indonesia was added on the owner's request on 20 November 2026, behind Australia, under the
rules every recent country follows: no calibration quadrats, no register used, the
segmentation **localized** on Indonesia's own OpenStreetMap labels and shipped only if it
beats the general model on a held-out region. The first atlas, of 25 November 2026, ran on the
general `v28`, because the localized ResNet-50 lost. Most of its leads were false, so the page
was rebuilt on 27 November on `v61r`, `v28` fine-tuned on Indonesia's own map and false leads.
It is still a **first iteration**: neither review page has been judged yet.

Interactive: [Indonesia under Countries](../atlas-indonesia.md).

## Headline

| | |
| --- | --- |
| Verified | **1,003.7 MWp** (90% 826 to 1,257) |
| Best estimate | **1,125.5 MWp** (90% 1,048 to 1,290) |
| Generation | 1.54 TWh/yr from Best (90% 1.44 to 1.77), 1,372 kWh/kWp |
| Grid | 7,427 cells of 0.1&deg; (7,423 imaged, 4 holding only mapped solar), of the 16,366 that cover the country; 34 provinces (geoBoundaries ADM1, from before the 2022 split of Papua) |
| Imagery | Sentinel-2 L2A, April to October 2026, median scene 4 August 2026 |
| Model | `v61r_resnet50_indonesia_ft28` (the released general model, fine-tuned for Indonesia) at threshold 0.95 |

!!! warning "Small rooftop systems are out of sight here"
    Most of Indonesia's rooftop systems (PLTS Atap) are far below the 400 m&sup2;
    segmentation floor, and Indonesia has **no calibration quadrats**, so there is no
    `roofclf` half. Best is 577.4 MWp rooftop and 548.2 MWp ground. IRENA puts Indonesia's
    solar PV at **1,494 MW** at the end of 2025, from an unofficial source
    ([Renewable Capacity Statistics 2026](https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2026/Mar/IRENA_DAT_RE_Capacity_Statistics_2026.pdf)),
    so Best is about 75% of it. ESDM's statistics and PLN's rooftop figures are not on the
    page yet. Panels imported from China from January 2017 to August 2026 come to
    **5,705 MW** ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), but the
    page does not call that a ceiling: over the same months China shipped Indonesia
    51.7 GW of solar cells, 99% of it since 2024, so Indonesia assembles panels of its own.

None of these figures is ground truth for this map.

## Choosing the detector

The holdout is **East Java**: 377 cells, 110 of the country's 1,079 dissolved positives of
400 m&sup2; and up (10.2%), chosen by `pick_val_region.py` from the label map before training;
West Java, the region with the most (641), is never the holdout.

| Compared at equal pixel precision (0.60) | Local `v48r` epoch 7 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 224) | 0.759 | **0.844** |
| of 1,000 m&sup2; and up (of 143) | 0.853 | **0.958** |
| of 500 to 1,000 m&sup2; (of 81) | 0.531 | **0.691** |
| of 250 to 500 m&sup2; (of 22) | 0.545 | **0.864** |
| Pixel IoU | 0.476 | **0.507** |
| Pixel F1 | 0.646 | **0.666** |

The general model wins in every size class, so the first atlas ran on it. It never falls to
the localized model's pixel precision, so both are compared at the general model's best, 0.60,
which it reaches at a threshold of 0.98 (the local model at 0.1); 0.98 was also the threshold
that atlas ran at.

**The holdout chips could not show the false leads.** They were all cut around mapped solar,
while most of the first atlas's leads turned out false, on oil palm, mines, ponds and clearings
elsewhere. The owner mapped the real ones, 441 installations, and `v61r` starts from `v28`'s
weights and is fine-tuned on `v28`'s own chips, Indonesia's cut from those labels, and 2,422
hard negatives, most from oil palm, mines, ponds and clearings. On the holdout, compared at a
pixel precision of 0.556 (thresholds 0.3 and 0.2), it finds 201 of the 224 installations of
500 m&sup2; and up against `v28`'s 193. The page runs it at 0.95 instead, chosen over whole
cells: over 500 random ones it draws 3.8 unmapped objects per 1,000 km&sup2; there, against 8.0
for `v28` at 0.98
([register](../experiments.md#indonesias-false-leads-land-cover-hard-negatives-and-a-fine-tuned-v28-2026-11-26)).

## What the page holds

- **Verified** is 9,601 OpenStreetMap features of 26 November 2026: 1,516 of 400 m&sup2; and up
  hold 927.2 MWp, and 8,085 smaller ones, mostly rooftop arrays mappers have traced, hold 76.5
  MWp. It rose from the first atlas's 821.9 MWp with that mapping, not with the model, which
  adds 121.8 MWp above it. The
  per-cell floor lifts Best in 180 cells.
- **By province**: West Java 478.7 MWp, East Java 123.1, Banten 67.4, East Kalimantan 61.9,
  Central Java 57.0, West Nusa Tenggara 43.8 and North Sulawesi 31.7.
- **Cirata**, the floating plant on a reservoir in West Java and the largest mapped outline
  (1.86 km&sup2;), is priced like a park on land at 0.05 kWp per m&sup2; of site: 92.8 MWp
  against its rated 192 MWp. Floating plants pack their panels more densely than parks on land;
  no constant for them is measured yet.
- **Solar thermal**: none. The Geofabrik extract held 241 solar thermal elements, none of them in the atlas's OpenStreetMap file, and no concentrated solar power plant.
- **No surface-water screen** on the leads (`lead_water_screen` is off): floating plants such
  as Cirata would fail it.
- **Mapping leads**: 4,989 leads and 20 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11); 81 small leads on steep ground were dropped and 56 larger ones
  carry `steep_review`. The polygons file (5,835 model outlines and 9,601 OpenStreetMap
  features) is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 20 model outlines above 100,000 m&sup2; (3.9 km&sup2;); none counts until
  mapped or judged.
- **Large installation review**: 358 leads of 10,000 m&sup2; and up, in JOSM.
- **Plausibility check**: none of the 34 provinces fails; 12 are suspect. Nobody has looked at
  them yet.
- **Clouds**: central and northern Sumatra and the Riau Islands had only a handful of clear
  days in the window (Medan and Pekanbaru 4, Batam 6, on each city's best tile), and no window
  tried was better.
- **Official figures**: ESDM's capacity statistics and PLN's rooftop (PLTS Atap) figures into
  `scripts/official_capacity.py`.
- **Floating PV**: a site constant for floating plants, or a capacity tag on Cirata.
- **Calibration areas**: none drawn yet. The thousands of small rooftop arrays mapped in
  OpenStreetMap may hold areas complete enough to calibrate a rooftop classifier on; nobody
  has checked.

# Greece: the parks of the plains, a first iteration

Greece was set up on 25 November 2026 as part of the first wave of the Europe-wide build
(Austria, Czechia, Hungary, Slovenia, Slovakia, Croatia and Greece), under the rules every
recent country follows: no calibration quadrats, no register used, the segmentation
**localized** on the country's own OpenStreetMap labels and shipped only if it beats the
general model on a held-out region. It was published on 2 December 2026 as a **first
iteration**: neither review page has been judged yet, so every very large model outline is
still out of the total.

Interactive: [Greece under Countries](../atlas-greece.md).

## Headline

| | |
| --- | --- |
| Verified | **5,965.3 MWp** (90% 4,167 to 8,614) |
| Best estimate | **7,292.4 MWp** (90% 5,948 to 9,722) |
| Generation | 10.8 TWh/yr from Best (90% 8.8 to 14.4), 1,484 kWh/kWp |
| Grid | 1,421 imaged cells of 0.1&deg;, of the 1,629 that cover the country; 8 regions (geoBoundaries ADM1: the seven decentralized administrations and Mount Athos) |
| Imagery | Sentinel-2 L2A, May to September 2026, median scene 12 August 2026 |
| Model | `v57r_resnet50_greece` epoch 17 at threshold 0.6, a localized ResNet-50 |

!!! warning "A map of the parks and the largest roofs"
    Greece has **no calibration quadrats**, so there is no `roofclf` half and no instrument
    below the 400 m&sup2; segmentation floor. Best is 64.5 MWp rooftop and 7,227.9 MWp ground.
    DAPEEP's register counts **12,033.0 MW** of solar PV on the interconnected system at the end
    of August 2026, 370.7 MW of it the rooftop programme ([DAPEEP monthly
    bulletin](https://www.dapeep.gr/wp-content/uploads/2026/11/41_AUG_2026_min_DELTIO_ELAPE_v_2.0_13.11.2026.pdf));
    net-metered systems and the non-interconnected islands are not in it. Best is about 61% of
    it. Panels imported from China from January 2017 to August 2026, **26,810 MW**
    ([Ember](https://ember-energy.org/data/china-solar-exports-data/)), are a ceiling on what
    was built since 2017.

None of these figures is ground truth for this map.

## Localizing the detector

The holdout is **Epirus-Western Macedonia**: 150 cells, 1,227 of the country's 9,851
dissolved positives of 400 m&sup2; and up (12.5%), chosen by `pick_val_region.py` from the
label map before training; Thessaly-Central Greece, with 2,784, is never the holdout.

| Compared at equal pixel precision (0.57) | Local `v57r_resnet50_greece` epoch 17 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 2,740) | **0.824** | 0.642 |
| Pixel IoU | **0.516** | 0.469 |

The general model never reaches the local model's pixel precision, so both are compared at
the general model's best. The local model finds 18 points more of the held-out
installations, well past the 0.02 rule, so it ships, at 0.6, the threshold its checkpoint
pick chose. About two fifths of what it marks on the held-out region is not on the map. The
decision is recorded in `results/greece_checkpoint_decision.json`.

The same test with both models at threshold 0.3, split by installation size (the rule does
not read these):

| Both at threshold 0.3 | Local `v57r_resnet50_greece` epoch 17 | General `v28` |
| --- | ---: | ---: |
| Recall, installations of 500 m&sup2; and up (of 2,740) | 0.823 | 0.665 |
| of 1,000 m&sup2; and up (of 2,473) | 0.811 | 0.636 |
| of 500 to 1,000 m&sup2; (of 267) | 0.940 | 0.936 |
| Pixel IoU | 0.518 | 0.462 |
| Pixel F1 | 0.682 | 0.632 |

## What the page holds

- **Verified** is 12,408 OpenStreetMap features, 9,876 of them 400 m&sup2; and up holding
  5,935.2 MWp. Best adds 1,327.1 MWp; the per-cell floor (Verified plus whatever a person
  judged solar) lifts Best in 526 cells.
- By region, Thessaly-Central Greece (2,183.1 MWp), Macedonia-Thrace (1,839.6),
  Epirus-Western Macedonia (1,342.8) and the Peloponnese, Western Greece and the Ionian
  (1,197.2) hold 90% of Best; Attica has 237.7.
- **Solar thermal**: the chain's scan of the Geofabrik extract failed (GDAL could not read a
  node); run again on 2 December 2026 it found three solar thermal elements and no
  concentrated solar power plant with an electric output, so the page counts no CSP.
- **Mapping leads**: 10,283 leads and 156 blobs, none confirmed yet; the page links both files,
  unchecked (owner, 2026-12-11). The polygons file is in release `pv-polygons-2026-11-11`.

## Open

- **Blob review**: 156 model outlines above 100,000 m&sup2; (46.5 km&sup2;). None counts
  until mapped or judged.
- **Large installation review**: 4,475 leads of 10,000 m&sup2; and up (91.2 km&sup2;), in
  JOSM.
- **Plausibility check**: 6 regions fail and 2 are suspect of 8, on the ground-to-rooftop
  ratio, which has little rooftop capacity to divide by here.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.

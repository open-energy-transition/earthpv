# Philippines: a first-iteration Bronze atlas

The Philippines ran in the Southeast Asia campaign and was published on 2 January 2027. It has no
calibration quadrats and no register. Every model outline above 100,000 m² was judged by a person
on Sentinel-2 imagery before publication; the large installation review is open.

Interactive: [Philippines under Countries](../atlas-philippines.md).

## Headline

| | |
| --- | --- |
| Verified | **3,482.7 MWp** (8,757 OpenStreetMap features) |
| Best estimate | **4,853.8 MWp** (90% 3,990 to 6,241) |
| Grid | 2,691 of 3,089 cells of 0.1° imaged |
| Imagery | Sentinel-2 L2A, December 2025 to May 2026 |
| Plausibility gate | **fails in Central Luzon, Ilocos Region, Calabarzon, Western Visayas, Cagayan Valley and Eastern Visayas** (ground-mount far above rooftop, or one cell holding much of the region); 7 more regions are marked suspect. |

!!! warning "What this page does not measure"
    Rooftop systems below the 400 m² segmentation floor are **not measured**. None of these
    figures is ground truth for this map.

## What carries the total

- **Meralco Terra Solar** (OpenStreetMap relation 21111042, 21.9 km²) counts as about 1,100 MWp
  at the 0.05 kWp/m² used for solar parks. The model found panels on 74 percent of the outline.
  OpenStreetMap names 3,500 MW for the whole project and does not tag it as under construction.
- **The solar farm review**: 53 model outlines above 100,000 m², 38 judged solar (24.2 km²) and 15
  not. The largest judged solar covers 6.2 km². The 38 are not mapped yet and lead the files for
  mappers.
- **Gigasol Alaminos** is tagged `plant:method=thermal` in OpenStreetMap, as are four small panel
  outlines. The atlas counts them as photovoltaic (`KNOWN_PV` in `scripts/drop_solar_thermal.py`).

## Model

Localized ResNet-50 `v93r_resnet50_philippines` epoch 23 at threshold 0.004. On the held-out region,
Central Luzon, it tied the general model v28 on recall (99.9 against 99.8 percent of mapped outlines
of 500 m² and up) and on pixel IoU (0.708 against 0.710), and a tie goes to the local model. Most of
those outlines are single panel rows inside a few solar parks, and a row in several overlapping test
chips counts each time, so the test says little about separate roofs. Over 150
random cells it drew 12.3 unmapped objects per 1,000 km² against 11.5.

## Open work

The large installation review holds 585 leads from 10,000 m² up to 100,000 m². The lead files hold 38
confirmed outlines and 5,187 unchecked ones, linked from the page. The annual generation figure is
missing because the PVGIS service was offline on the day of the build.

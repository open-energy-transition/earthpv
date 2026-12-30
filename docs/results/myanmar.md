# Myanmar: a first-iteration Bronze atlas

Myanmar ran in the Southeast Asia campaign and was published on 30 December 2026. It has no
calibration quadrats and no register, and neither review page has been judged.

Interactive: [Myanmar under Countries](../atlas-myanmar.md).

## Headline

| | |
| --- | --- |
| Verified | **282.1 MWp** (71 OpenStreetMap features) |
| Best estimate | **315.8 MWp** (90% 272 to 430) |
| Grid | 2,022 of 5,905 cells of 0.1° imaged |
| Imagery | Sentinel-2 L2A, November 2025 to April 2026 |
| Plausibility gate | no region fails; all 11 are marked suspect, below the 50 MWp floor (almost no rooftop capacity is measured). |

!!! warning "What this page does not measure"
    Rooftop systems below the 400 m² segmentation floor are **not measured**. None of these
    figures is ground truth for this map.

## Model

Localized ResNet-50 `v92r_resnet50_myanmar` epoch 12 at threshold 0.1. It tied the general model v28 on recall over the holdout's five installations of 1,000 m² and up and beat it on pixel IoU. Five installations is a very small test.

## Open work

49 model outlines above 100,000 m² are outside capacity until mapped or judged. The large installation review holds 167 leads from 10,000 m² up to that size.
The lead file holds 1,330 leads and the blob file 43; both are linked from the page for
mappers, unchecked.

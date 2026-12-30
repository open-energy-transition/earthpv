# Cambodia: a first-iteration Bronze atlas

Cambodia ran in the Southeast Asia campaign and was published on 30 December 2026. It has no
calibration quadrats and no register, and neither review page has been judged.

Interactive: [Cambodia under Countries](../atlas-cambodia.md).

## Headline

| | |
| --- | --- |
| Verified | **421.7 MWp** (34 OpenStreetMap features) |
| Best estimate | **539.3 MWp** (90% 432 to 730) |
| Grid | 949 of 1,544 cells of 0.1° imaged |
| Imagery | Sentinel-2 L2A, November 2025 to April 2026 |
| Plausibility gate | **fails in Kampong Chhnang, Kampong Speu and Svay Rieng** (ground-mount 55 to 177 times rooftop, one cell 48 to 77 percent of the region); 10 more regions are marked suspect. Treat Best there with caution until the review pages are judged. |

!!! warning "What this page does not measure"
    Rooftop systems below the 400 m² segmentation floor are **not measured**. None of these
    figures is ground truth for this map.

## Model

The general model v28 (ResNet-50) at threshold 0.3, not retrained: no region holds enough mapped solar to hold out and test a local model (`winner: general_only`, owner 2026-12-30). Its recall here is unmeasured.

## Open work

13 model outlines above 100,000 m² (28 percent of all outlined area) are outside capacity until mapped or judged. The large installation review holds 174 leads from 10,000 m² up to that size.
The lead file holds 1,710 leads and the blob file 8; both are linked from the page for
mappers, unchecked.

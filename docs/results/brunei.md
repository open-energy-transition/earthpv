# Brunei: a first-iteration Bronze atlas

Brunei ran in the Southeast Asia campaign and was published on 30 December 2026. It has no
calibration quadrats and no register, and neither review page has been judged.

Interactive: [Brunei under Countries](../atlas-brunei.md).

## Headline

| | |
| --- | --- |
| Verified | **2.0 MWp** (51 OpenStreetMap features) |
| Best estimate | **3.1 MWp** (90% 2 to 7) |
| Grid | 24 of 55 cells of 0.1° imaged |
| Imagery | Sentinel-2 L2A, March to September 2026 |
| Plausibility gate | no region fails; three of four are marked suspect, below the 50 MWp floor (no measured rooftop capacity to compare with). |

!!! warning "What this page does not measure"
    Rooftop systems below the 400 m² segmentation floor are **not measured**. None of these
    figures is ground truth for this map.

## Model

The general model v28 (ResNet-50) at threshold 0.3, not retrained: no region holds enough mapped solar to hold out and test a local model (`winner: general_only`, owner 2026-12-30). Its recall here is unmeasured.

## Open work

2 model outlines above 100,000 m² (59 percent of all outlined area) are outside capacity until mapped or judged. The large installation review holds 5 leads from 10,000 m² up to that size.
The lead file holds 52 leads and the blob file 2; both are linked from the page for
mappers, unchecked.

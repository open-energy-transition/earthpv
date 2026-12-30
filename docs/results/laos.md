# Laos: a first-iteration Bronze atlas

Laos ran in the Southeast Asia campaign and was published on 30 December 2026. It has no
calibration quadrats and no register, and neither review page has been judged.

Interactive: [Laos under Countries](../atlas-laos.md).

## Headline

| | |
| --- | --- |
| Verified | **48.5 MWp** (6 OpenStreetMap features) |
| Best estimate | **100.2 MWp** (90% 72 to 149) |
| Grid | 991 of 2,004 cells of 0.1° imaged |
| Imagery | Sentinel-2 L2A, November 2025 to April 2026 |
| Plausibility gate | no region fails; 14 of 18 are marked suspect, below the 50 MWp floor. |

!!! warning "What this page does not measure"
    Rooftop systems below the 400 m² segmentation floor are **not measured**. None of these
    figures is ground truth for this map.

## Model

The general model v28 (ResNet-50) at threshold 0.3, not retrained: no region holds enough mapped solar to hold out and test a local model (`winner: general_only`, owner 2026-12-30). Its recall here is unmeasured.

## Open work

33 model outlines above 100,000 m² (66 percent of all outlined area) are outside capacity until mapped or judged. The large installation review holds 147 leads from 10,000 m² up to that size.
The lead file holds 757 leads and the blob file 31; both are linked from the page for
mappers, unchecked.

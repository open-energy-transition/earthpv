---
hide:
  - toc
---

# The pipeline, step by step

The default pipeline as one country runs it, in one diagram: the 28 numbered steps in the
order `scripts/run_country_queue.sh` and `scripts/run_country_compute.sh` run them, the
command behind each, the open data it reads and the files it writes, the review pages people
work through between the steps, and the loop that brings what they map in OpenStreetMap back
as training labels. [How it works](how-it-works.md) explains why the pipeline is built this
way; this page is the map of what runs, and [Setup New Country](reproduce.md) is the runbook.

Two detectors share the work at 400 m². The localized segmentation model outlines arrays
above that size and every ground-mounted plant. Below it, roofs are priced by the rooftop
classifier where calibration areas are mapped, or against a register by municipality, and
read "not measured" where neither exists, which is where every new country starts.

<div class="embed fit" markdown>
<iframe src="../assets/interactive/earthpv_pipeline_diagram.html" title="The EarthPV default pipeline: 28 numbered steps from Sentinel-2 imagery and OpenStreetMap labels to a published evidence atlas" loading="lazy"></iframe>
</div>
<p class="embed-note">
Select a phase in the overview to jump to its steps; "Fit to width" shrinks the whole
diagram into view.
<a href="../assets/interactive/earthpv_pipeline_diagram.html" target="_blank">Open full screen</a>.
</p>

## Reading it

- **The amber line** is the order a country runs in. Steps 3 to 6 run in the country
  queue's network lane and 7 to 27 in the country's compute unit, each behind a marker file
  so a killed run resumes where it stopped; steps 1, 2 and 28 are started by hand.
- **Left of the line** is the open data a step reads: Sentinel-2, OpenStreetMap, VIDA
  footprints, geoBoundaries, the v28 corpus and checkpoint, slope and surface water.
  **Right of it** are the review pages, the work only people do, and the outputs.
- **The rose dashed lines** carry verdicts. Blob and large-installation verdicts reach
  capacity at the next density run, and the outer loop is the flywheel: mappers trace the
  confirmed leads into OpenStreetMap, and the next label pull at step 3 brings them back.
- **Phase 7 has three routes**, chosen by the evidence a country holds. Only the middle one,
  segmentation-only, runs unattended; the roofclf route needs mapped
  [calibration areas](methods/calibration-quadrats.md) and the roof-area route a register
  by municipality.

## Where each phase is documented

| Phase | Steps | Read next |
| --- | --- | --- |
| Set up, labels and imagery | 1 to 6 | [Setup New Country](reproduce.md) |
| Localize the detector | 7 to 12 | [Detection model](methods/detection.md) |
| Detect and outline | 13 to 16 | [Segmentation & the building map](methods/segmentation.md) |
| Queue the largest for people | 17 to 19 | [Check large installations](contribute/review.md) |
| Price capacity ≥ 400 m² | 20 to 24 | [Calibration](methods/calibration.md), [Capacity density](methods/density.md) |
| Small rooftops < 400 m² | a branch | [Rooftop classifier (roofclf)](methods/roofclf.md), [Validation against MaStR](methods/mastr-validation.md) |
| Evidence atlas | 25 | [Quality levels](atlas-quality-levels.md) |
| Release and publish | 26 to 28 | [Map the leads](contribute/leads.md) |

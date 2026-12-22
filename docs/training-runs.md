---
hide:
  - navigation
  - toc
---

# Segmentation training runs

<div class="page-full-bleed" markdown>
<iframe src="../assets/interactive/training_runs.html" title="Interactive dashboard of EarthPV segmentation training runs, validation metrics and checkpoints"></iframe>
</div>

The dashboard combines the available Lightning event logs with segmentation configs,
checkpoint decisions and the release benchmark tables. It includes training-only runs as
well as runs with validation curves; a missing metric is shown as unavailable rather than
replaced with zero.

Use **Training history** to compare run-level validation metrics and inspect an individual
epoch curve, **Country models** to inspect checkpoint selection, and **Benchmarks** for the
held-out installation recall and pixel precision behind model comparisons. Validation sets
and label corpora differ between runs, so the charts are an inventory of experiments, not a
single leaderboard.

The reusable source data is in
[`segmentation_training_runs.json`](assets/registry/segmentation_training_runs.json).
Regenerate the dataset and page after a training run with:

```bash
pixi run -e ml training-dashboard
```

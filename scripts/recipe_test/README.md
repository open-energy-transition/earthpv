# Recipe test: France's fine-tune recipe in the next European countries (2026-11-28)

Owner, 2026-11-28, after the France loop ended ("Should we use this config per default?" ...
"Test it for the next European countries currently running"). The France loop's winner,
`a06_sizeweight` (v28 fine-tuned with the size-weighted Tversky loss and off-roof hard
negatives drawn three times as often), beat v28 on France's sealed test half (recall 0.900 vs
0.883 at matched precision) but found 11% more unmapped objects over whole cells, and the same
loss trained from scratch (v41) failed zero-shot on 2026-11-12. This test asks whether the
recipe should replace the per-country default, the localized ResNet-50 (v39r recipe) that
`run_country_compute.sh` trains for every new country.

**It changes nothing the chain ships.** The Europe queue trains, picks and publishes its own
localized model as before; this runs beside it, takes the GPU only through the same fair lock,
and writes only under `data/recipe_test/` (-> moreaidata) and `data/sheet_scan/<aoi>/rt_*`.

## Countries

Wave 1 from Hungary on, in queue order: hungary, slovenia, slovakia, croatia, greece,
bulgaria, romania. A country starts once its chain has merged its corpus
(`data/<aoi>_pipeline_markers/merge`); the comparison with its localized model waits for the
chain's `pick` marker.

## Arms (all fine-tune v28's EMA weights; France's budget)

Same corpus as the chain's localized run (`data/chips/combined_<aoi>/index.parquet`: v28's
corpus plus the country's chips at the chain's repeat factor), other countries' val chips set
aside. lr 3e-5, 4 epochs x 16,000 samples, warmup 100 + cosine, EMA 0.999, v28's jitter,
Tversky alpha 0.3 / beta 0.7. Two seeds each.

- **control**: plain Tversky, every training row equally likely.
- **candidate**: size-weighted Tversky (`size_power` 0.5), and the country's chips holding an
  off-roof v28 blob in the lower half of confidence (p >= 0.5, >= 4 px, touching no label;
  the France loop's `hardneg 3`) drawn three times as often.

Also scored: **v28** zero-shot at 0.3 (sets the precision every model is matched to) and the
chain's **local** model (its `pick` checkpoint).

## Measures

- **Holdout** (the country's val chips, `fair_score.py prep`): installation recall (all,
  rooftop 400-5,000 m2, ground >= 400 m2) at the lowest threshold reaching v28's pooled pixel
  precision at 0.3, on a fine grid up to 1 - 1e-7 (France loop scorer), McNemar per pair.
- **Whole cells**: 100 random cells of the country (seed 20261128; all if fewer), v28, local,
  control s1 and candidate s1 inferred as production does (uint8 rasters), `sheet_scan.py
  curve`: unmapped objects per 1,000 km2 at each model's holdout-matched threshold snapped to
  the curve grid (0.1 ... 0.99), and at 0.3. Whole-cell recall is in-sample for the three
  trained models (their training chips lie in those cells) and is not used.

## Decision rule (fixed 2026-11-28, before the first run)

Per country:

- **R1, recipe effect** (candidate vs control, seed by seed, France's rule): mean delta in
  recall (all) >= max(0.005, |control s1 - control s2|), both seeds' deltas > 0, rooftop
  400-5k and ground each losing no more than 0.01 on average.
- **R2, against the current default** (candidate, mean of two seeds, vs local): win if
  >= +0.005 recall (all), tie within 0.005, loss below.
- **R3, whole cells**: candidate s1's unmapped objects per 1,000 km2 at its operating threshold
  at most 1.10 x local's at local's.

**Default**: recommend the recipe as the per-country default only if, over the countries
tested, it wins R2 in at least two-thirds, loses R2 by more than 0.01 in none, and passes R3 in
at least two-thirds with no country above 1.25 x local's unmapped objects. Otherwise the
localized ResNet stays the default. A country with fewer than 50 holdout installations is
reported but not counted. The owner decides; nothing is switched by this script.

## Running

    systemd-run --user --unit=earthpv-recipe-test -p WorkingDirectory=<repo> \
      -p Restart=on-failure -p RestartSec=120 <repo>/.pixi/envs/ml/bin/python \
      scripts/recipe_test/rt.py run
    .pixi/envs/ml/bin/python scripts/recipe_test/rt.py report   # data/recipe_test/REPORT.md

Resumable: `state.json` and each run's `last.ckpt`. Log `data/recipe_test/run.log`. A run keeps
only a slim `model.ckpt`. Waits when moreaidata has under 5 GB free.

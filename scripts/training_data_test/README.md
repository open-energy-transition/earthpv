# Training-data test: roof-ignore in Slovenia, OSM confuser negatives in Greece (2026-12-03)

Owner, 2026-12-03, on the advice that followed the recipe test (scripts/recipe_test/): change
what each country's training chips say rather than the training knobs, and test it first in
two countries. The chain's switches for it are in `configs/country_training.yaml` (both off);
this test decides whether they should be on.

**It changes nothing the chain ships.** Slovenia ships v28 and Greece its local v57r; both
stay. The runs train the chain's own localized-ResNet recipe (the country's
`configs/terramind_pv_v5?r_resnet50_<aoi>.yaml`, unseeded, max 60 epochs, patience 8,
snapshots) on a changed corpus, take the GPU only through the fair lock (never ahead of a job
already waiting), and write only under `data/training_data_test/` (on the SD card) and
`data/sheet_scan/<aoi>/curve_tdt_*`.

## Arms (one seed each, in this order)

- **slovenia_ri**: v28's corpus plus Slovenia's chips x8 as the chain merged them, with v28's
  confident blobs on unlabelled roofs burned as ignore (`roof_ignore.py`: 200 blobs, 60 of
  168 training masks, 12,339 px). Plain Tversky. The question: did Slovenia's own chips, which
  hold 0.61 unlabelled roof-blob pixels per labelled PV pixel, make the local model v54r fail
  (holdout recall 0.336 against v28's 0.590)?
- **greece_hn**: v28's corpus plus Greece's chips x1, plus Greece's OSM confuser chips x1
  (`confuser_negatives.py`: water, greenhouses, farm tanks, barns and farmyards, quarries and
  bare rock, pools, wastewater, from the 2026-12-03 Geofabrik extract, about 1,800 chips).
  The question: do they cut the false objects (fields, rock, farm roofs, canals, ponds,
  greenhouses) without losing PV?
- **slovenia_ri_sw**: slovenia_ri with the size-weighted Tversky loss (size_power 0.5), the
  combination the `roof_ignore` switch trains with.

Each is picked as the chain picks (`pick_checkpoint_by_recall.py --average-best-last`) and put
through the chain's ship rule against v28 (`compare_local_vs_v5.py`), and Greece's also against
its local model.

## Measures

- **Holdout**: installation recall (all, rooftop 400-5,000 m2, ground >= 400 m2) on the
  country's val chips at the lowest threshold reaching v28's pooled pixel precision at 0.3
  (the recipe test's scorer, `rt.evaluate`; v28's and the local model's probabilities are the
  recipe test's own), McNemar against v28 and the local model.
- **Greece's held-out confuser chips**: false-positive pixels on the `greece_hard_neg` val
  chips (inside the holdout's cells), at each model's operating threshold and at 0.3, per class.
- **Whole cells**: the recipe test's 99 random cells per country (seed 20261128): unmapped
  objects per 1,000 km2 at each model's matched threshold snapped to the curve grid and at 0.3
  (`sheet_scan.py curve`), and `added_detections.py compare` of the arm against what ships
  (Slovenia: v28; Greece: local), with Sentinel-2-only pages of 30 random added and 30 random
  dropped objects.

## Decision rule (fixed 2026-12-03, before any arm trained)

**Slovenia, roof_ignore**
- S1, the failure is the labels: slovenia_ri's recall (all) >= the local model's + 0.10, and
  its rooftop 400-5,000 recall >= the local model's + 0.10.
- S2, it would ship: the chain's own rule (`compare_local_vs_v5.py` against v28) picks it.
- S1 and S2: roof_ignore is confirmed as the remedy for a flagged country (the audit flag plus
  the Sentinel-2 veto in `configs/country_training.yaml`). S1 only: it helps but does not
  beat v28; the switch stays available, flagged countries are still decided by hand. Neither:
  the hypothesis is wrong; the audit stays as a measurement only.
- Size weight: kept in the roof_ignore switch only if slovenia_ri_sw's recall (all) >=
  slovenia_ri's + 0.005, its rooftop recall is no more than 0.01 lower, and its unmapped
  objects per 1,000 km2 are at most 1.25 x slovenia_ri's. Otherwise roof_ignore trains plain
  Tversky.
- Whole cells and the pages are reported, not gated: in Slovenia an unmapped object may be
  real rooftop PV, which is the point of the test.

**Greece, osm_hardneg**
- G1: false-positive pixels on the held-out confuser chips at the operating threshold <=
  0.75 x the local model's.
- G2: recall (all) >= the local model's - 0.01; rooftop and ground each >= the local's - 0.02.
- G3: unmapped objects per 1,000 km2 on whole cells at the matched threshold <= the local's.
- All three: recommend `osm_hardneg: true` as the default for new countries (the owner
  decides). The dropped-object page (what the local model finds and greece_hn no longer
  does) is reported with the share judged PV on Sentinel-2.

One seed per arm: the margins (0.10, 25%) are set well above the France loop's seed noise
(0.006) and the recipe test's (0.0-0.03). The assistant's Sentinel-2 looks are labelled as
such; none uses other imagery (owner, 2026-11-20).

## Running

    systemd-run --user --unit=earthpv-training-data-test -p WorkingDirectory=<repo> \
      -p Restart=on-failure -p RestartSec=120 -p MemoryMax=14G \
      <repo>/.pixi/envs/ml/bin/python scripts/training_data_test/tdt.py run
    .pixi/envs/ml/bin/python scripts/training_data_test/tdt.py report  # -> REPORT.md

Resumable from `state.json` and each run's `last.ckpt`. Log `data/training_data_test/run.log`.

# Compose reducer check: median of 12 scenes against trimmed means of 12 and 36, through v28

`scripts/compose_reducer_check.py`, run 2026-12-03 to 2026-12-09. Since 2026-12-04 a country
composed for the first time takes a trimmed mean of up to 36 scenes (owner); every published
segmentation model was trained on medians of 12. This measures what that costs and what it
does to the released model, v28, before a country depends on it.

**Sample.** Per country, the 24 composited cells holding the most mapped arrays of 400 m2 and
up (Greece and Czechia, both composed as median of 12, window 2026-05-01 to 2026-09-30). Per
cell, two reads on the production composite's own grid, window and resampling: the 12
least-cloudy scenes, reduced by median and by trimmed mean (10th to 90th percentile) from the
one stack, and the 36 least-cloudy, reduced by trimmed mean. One Czech cell failed a read, so
47 cells hold all three. v28 ran over the three variants and the production composites
(`prob/prod`), on the CPU (a driver mismatch kept CUDA from starting; every variant on the same
device), then `sheet_scan.py curve` with a paired McNemar test against the median of 12.

## Cost

On the 44 cells timed both ways, 36 scenes took **3.1 times the wall time of 12** in total
(median per cell 3.6x, interquartile 2.3x to 4.7x; 566 s against 2,010 s per cell), with two
workers while Japan composed alongside. That is the scene count: the reads are the cost. The
first 8 cells, read at 1.2x, were not representative. File size does not change (about
11.6 MB a cell either way). A country of 2,000 cells at Japan's 108 cells/h for medians of 12
takes about 19 hours; at 3.1x, about 57.

## Failed reads darken whole bands

The check's own median of 12 reproduces production exactly (0 DN) in 18 of 24 Greek cells.
In Czechia it did not, and in four cells its bands B04 to B12 were 35% to 72% darker than
production's while B02 and B03 matched. Per band, against production's band medians:

| Cell | Variant | Worst band off | Pattern |
| --- | --- | --- | --- |
| GR 0015_0043 | trimmed 36 | 76% | B04 to B12 |
| GR 0032_0054 | trimmed 36 | 64% | B8A alone, every other band within 1% |
| CZ 0006_0012 | trimmed 36 | 74% | B04 to B12 |
| CZ 0006_0013 | trimmed 36 | 61% | B04 to B12 |
| CZ 0012_0012 | all three | 33% to 53% | B04 to B12 |
| CZ 0013_0013 | all three | 44% to 72% | B04 to B12 |
| CZ 0014_0019 | all three | 35% to 43% | B04 to B12 |
| CZ 0015_0014 | all three | 44% to 56% | B04 to B12 |

The cause is in `imagery._annual_composite_via`: `odc.stac.load(..., fail_on_error=False)`
fills a band read that failed with the band's nodata value, 0, and the stack is masked by the
scene classification only. A scene whose SCL loaded but whose B8A did not adds real zeros to
B8A's reduction. A few such scenes darken a band without emptying it, so the band-dropout
guard (a band EMPTY in the finished composite) never fires. B02 and B03 were intact in every
case. The 12-scene stack was hit in 4 of 47 cells and the
36-scene stack in 8: three times the reads, about twice the cells. The trimmed mean is also
less robust to it than the median, as it keeps the 10th to 90th percentile: of 12 scenes it
drops about one at each end, where the median tolerates up to five zeros (CZ 0042_0014, one
stack: median 6% off, trimmed mean 12%).

**Published composites carry it too.** `scripts/composite_band_audit.py` finds such cells
without a second composite: per cell and band of B04 to B12, the 90th percentile of the
per-pixel ratio to B03, against the cells within two rows and columns; below 0.6 flags it, and
a flagged cell that is mostly sea with normal land is set aside. On this check's variants it
flags none of the clean cells and 12 of the 16 darkened ones (it misses darkening near its
cut-off). On production: **Greece 28 of 1,394 cells (2.0%)**, Czechia 0 of 968. In those cells
the land reads at an NIR to green ratio of 0.95 to 1.05 where Greek summer land sits at 1.3 to
1.8, so `v28` sees little there, as it saw nothing in the four Czech cells above.

**Fixed 2026-12-09 (owner).** `imagery._mask_valid` masks DN 0 together with the scene
classification in the three loaders that call `odc.stac.load(..., fail_on_error=False)`. 0 is
the declared nodata of both providers' assets, and after the 2022 baseline offset a valid
Planetary Computer pixel never reads 0, so a composite changes only where a failed read had
leaked in. On a synthetic stack with four of twelve B08 reads failed (true level 3,001), the
old code gave a trimmed mean of 1,791 and a median of 2,968, the fixed code 3,001 and 3,002;
a band lost in every scene still empties, so the dropout guard still fires. Recomposed with
the fix, clean Greek cell 0004_0049 reproduces the published median and this check's trimmed
mean of 12 (the latter read through Earth Search) to a mean difference of 0.001 DN, with
100.00% of pixels identical. Composites made before keep their dark bands until recomposed;
the audit lists them.

## What the composites do to v28

Over the cells whose three variants all stay within 10% of production's band medians
(22 Greek, 15 Czech), at threshold 0.3 and at 0.97 (v28's matched threshold in several
countries). Recall is of mapped installations (rooftop 400 to 5,000 m2, ground 400 m2 and up);
unmapped objects are objects of 4 px or more touching no mapped solar, per 1,000 km2.

| | Thr | Median 12 | Trimmed 12 | Trimmed 36 |
| --- | --- | --- | --- | --- |
| GR ground recall (n = 1,603) | 0.3 | 0.731 | 0.735 | **0.749** |
| GR unmapped objects | 0.3 | 119.4 | 117.6 | 127.7 |
| GR ground recall | 0.97 | 0.681 | 0.689 | **0.714** |
| GR unmapped objects | 0.97 | 101.9 | 102.3 | 104.6 |
| CZ rooftop recall (n = 264) | 0.3 | 0.943 | 0.943 | 0.943 |
| CZ ground recall (n = 557) | 0.3 | 0.932 | 0.935 | 0.932 |
| CZ unmapped objects | 0.97 | 69.5 | 67.1 | 63.8 |

Paired at 0.3 against the median of 12: Greek ground, trimmed 36 +39 / -11 (p = 9e-5),
trimmed 12 +18 / -12 (p = 0.36); Czech, no installation changes either way. At matched
unmapped objects (Greece: trimmed 36 at 0.5, 119.9 per 1,000 km2, against the median at 0.3,
119.4) trimmed 36 still finds 0.740 against 0.731. Greece's 24 mapped rooftops are all found
by every variant.

**So on clean stacks the new default does not hurt v28 and helps it on Greek ground-mount**;
trimmed 12 is indistinguishable from the median. Over all 47 cells, contaminated ones
included, trimmed 36 lost: Greek ground 0.686 against 0.714 (p = 1.6e-5), Czech rooftop 0.895
against 0.951 (+0 / -17) and ground 0.710 against 0.762. That loss is the failed reads, and
it is what a country composed with 36 scenes gets until zeros are masked.

Production still finds 23 more Czech ground installations than the check's median of 12 in
the clean cells (0.973 against 0.932, +23 / -0): those cells' composites differ by 1% to 8% in
some band, read a week apart, so the check's paired comparison is between its own variants,
not against production.

## Files

On the SD card, `earthpv/compose_check/`: the variant composites, `prob/<variant>/<aoi>`,
`compose_log.csv` (timings), `cells_<aoi>.txt` (complete cells), `cells_<aoi>_clean.txt`,
`curve.txt` (Greece, all cells), `curve_czechia.txt`, `curve_clean_<aoi>.txt`. Curves and
per-installation tables: `data/sheet_scan/<aoi>/curve_{cmp,cln}_*`.

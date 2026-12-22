"""Whole-cell guard on the ship rule: the holdout chips cannot see false objects over open land.

The owner's ship rule (`compare_local_vs_v5.py`) scores the localized model and the general one
on the country's holdout chips, which are cut around mapped PV plus a few background chips. A
model that draws false objects over countryside no chip covers passes it unseen: Indonesia's
localized v48r drew 21.5 unmapped objects per 1,000 km2 over 500 random cells away from its
training chips at its threshold, 2.7 times v28's 8.0, while the holdout's 47 East Java chips
could not tell (2026-11-26, register "Indonesia's false leads"). `scripts/sheet_scan.py curve`
measures exactly that, and nothing in the country runs called it.

This runs after the ship rule and before national inference:

    sample  N seeded random composited cells holding none of the country's own training chips
            (`sheet_scan.sample_cells(away_from_training=True)`), so neither model saw a label
            there; with fewer than MIN_CELLS such cells, a sample of all cells instead (then in
            sample for the local model, which the record says).
    infer   both checkpoints over the sample (`earthpv infer --tiles`, GPU; resumable).
    measure `sheet_scan.curve_table`: per model and threshold, unmapped objects (>= 4 px,
            touching no mapped solar) per 1,000 km2, their area, and recall of mapped
            installations in the sample (paired, McNemar).
    rule    the shipped model may draw at most (1 + FA_RATIO_TOL) times the other model's
            unmapped objects per 1,000 km2, plus FA_ABS_TOL, each at its own ship threshold.
            If it draws more, the other model ships at its threshold instead. Both directions:
            a general model that wins the holdout but sheets the countryside loses to the
            local one just the same.

Writes results/<aoi>_wholecell_guard.json (the decision, both models' whole curves, so the
record also shows what the shipped model finds at 0.3 against its own threshold) and prints the
checkpoint and threshold to ship as the LAST TWO lines of stdout (`tail -2`), as the other
deciders do. Rasters go to data/sheet_scan/<aoi>/wholecell_guard/ and are deleted afterwards
unless --keep-rasters.

    pixi run python scripts/wholecell_guard.py --aoi norway --chosen <ckpt> --chosen-thr 0.3 \\
        --other data/models/v28_resnet50_south_africa/last.ckpt --other-thr 0.98
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from sheet_scan import SCAN, curve_table, paired_lines, sample_cells  # noqa: E402

ML_PY = REPO / ".pixi/envs/ml/bin/python"
N_CELLS, SEED, MIN_CELLS = 150, 20261210, 30
FA_RATIO_TOL = 0.5   # 1.5x the other model's unmapped objects ...
FA_ABS_TOL = 1.0     # ... plus one per 1,000 km2


def _at(cur, model: str, thr: float) -> dict:
    row = cur[(cur.model == model) & ((cur.thr - thr).abs() < 1e-6)]
    if row.empty:
        raise SystemExit(f"{model}: threshold {thr} missing from the curve")
    return {k: (float(v) if k != "model" else v) for k, v in row.iloc[0].to_dict().items()}


def guard(chosen: dict, other: dict) -> tuple[bool, float]:
    limit = other["unmapped_objects_per_1000km2"] * (1 + FA_RATIO_TOL) + FA_ABS_TOL
    return chosen["unmapped_objects_per_1000km2"] <= limit, limit


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--chosen", required=True, help="the checkpoint the ship rule chose")
    ap.add_argument("--chosen-thr", type=float, required=True)
    ap.add_argument("--other", required=True, help="the checkpoint it beat")
    ap.add_argument("--other-thr", type=float, required=True)
    ap.add_argument("--n", type=int, default=N_CELLS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--labels", type=Path, help="default: the AOI's newest Overpass pull")
    ap.add_argument("--out", type=Path, help="default results/<aoi>_wholecell_guard.json")
    ap.add_argument("--keep-rasters", action="store_true")
    ap.add_argument("--cells-file", type=Path,
                    help="use these cells instead of drawing a sample (e.g. an earlier scan's)")
    ap.add_argument("--train-index", type=Path, action="append", default=[],
                    help="extra chip index whose train/buffer chips also exclude cells (the "
                         "training corpus of a replay or merged run); repeatable")
    ap.add_argument("--chosen-prob-dir", type=Path,
                    help="existing rasters of the chosen model (e.g. a published national run's "
                         "data/predictions/<aoi>/prob), used when they hold every sampled cell")
    ap.add_argument("--other-prob-dir", type=Path, help="the same for the other model")
    a = ap.parse_args()

    work = SCAN / a.aoi / "wholecell_guard"
    work.mkdir(parents=True, exist_ok=True)
    if a.cells_file:
        cells = a.cells_file.read_text().split()
        info = dict(aoi=a.aoi, n=len(cells), cells_from=str(a.cells_file), away_from_training=None)
    else:
        cells, info = sample_cells(a.aoi, a.n, a.seed, away_from_training=True,
                                   train_index=a.train_index or None)
        info["away_from_training"] = True
    if not a.cells_file and len(cells) < MIN_CELLS:
        print(f"only {len(cells)} cells hold no training chip; sampling all cells instead "
              "(in sample for the local model)", flush=True)
        cells, info = sample_cells(a.aoi, a.n, a.seed)
        info["away_from_training"] = False
    (work / "cells.txt").write_text("\n".join(cells) + "\n")
    print(f"{len(cells)} cells ({json.dumps(info)})", flush=True)

    dirs, given = {}, {"chosen": a.chosen_prob_dir, "other": a.other_prob_dir}
    for name, ckpt in (("chosen", a.chosen), ("other", a.other)):
        if given[name] is not None and all((given[name] / f"{c}.tif").exists() for c in cells):
            dirs[name] = given[name]
            continue
        d = work / name
        pdir = d / a.aoi / "prob"
        if not all((pdir / f"{c}.tif").exists() for c in cells):
            t0 = time.time()
            subprocess.run([str(ML_PY), "-m", "earthpv.cli", "infer", "--aoi", a.aoi,
                            "--checkpoint", ckpt, "--out-dir", str(d), "--tiles", ",".join(cells)],
                           cwd=REPO, check=True)
            print(f"inferred {name} over {len(cells)} cells in {time.time() - t0:.0f} s", flush=True)
        dirs[name] = pdir

    cur, inst, groups, area_km2, labels = curve_table(
        a.aoi, cells, dirs, a.labels, [a.chosen_thr, a.other_thr], log_every=50)
    c, o = _at(cur, "chosen", a.chosen_thr), _at(cur, "other", a.other_thr)
    ok, limit = guard(c, o)
    if ok:
        ship, thr, verdict = a.chosen, a.chosen_thr, "kept"
        reason = (f"the shipped model draws {c['unmapped_objects_per_1000km2']:.2f} unmapped objects "
                  f"per 1,000 km2 over whole cells against {o['unmapped_objects_per_1000km2']:.2f}, "
                  f"within the limit {limit:.2f}")
    else:
        ship, thr, verdict = a.other, a.other_thr, "swapped"
        reason = (f"the shipped model draws {c['unmapped_objects_per_1000km2']:.2f} unmapped objects "
                  f"per 1,000 km2 over whole cells against {o['unmapped_objects_per_1000km2']:.2f}, "
                  f"above the limit {limit:.2f}: the other model ships at its threshold")
    paired = paired_lines(inst, groups, [f"other@{a.other_thr}", f"chosen@{a.chosen_thr}"])
    if abs(a.chosen_thr - 0.3) > 1e-6:
        paired += paired_lines(inst, groups, [f"chosen@{a.chosen_thr}", "chosen@0.3"])
    out = dict(
        aoi=a.aoi, decided_at=time.strftime("%F %T"),
        rule=(f"the shipped model's unmapped objects per 1,000 km2 over random whole cells away "
              f"from the country's training chips, at its threshold, may be at most "
              f"(1 + {FA_RATIO_TOL}) x the other model's at its threshold + {FA_ABS_TOL}"),
        verdict=verdict, reason=reason, ship_checkpoint=ship, ship_threshold=thr,
        chosen=dict(checkpoint=a.chosen, threshold=a.chosen_thr, at_threshold=c,
                    at_0_3=_at(cur, "chosen", 0.3)),
        other=dict(checkpoint=a.other, threshold=a.other_thr, at_threshold=o,
                   at_0_3=_at(cur, "other", 0.3)),
        sample=dict(info, cells_file=str(work / "cells.txt"), area_km2=round(area_km2, 1),
                    labels=str(labels),
                    mapped={g: int(m.sum()) for g, m in groups.items()}),
        paired_recall=paired, curve=cur.to_dict(orient="records"))
    path = a.out or REPO / "results" / f"{a.aoi}_wholecell_guard.json"
    path.write_text(json.dumps(out, indent=2))
    cur.to_csv(work / "curve.csv", index=False)
    inst.to_parquet(work / "installations.parquet")
    print(f"whole-cell guard {verdict}: {reason} -> {path}", flush=True)
    for line in paired:
        print(line, flush=True)
    if not a.keep_rasters:
        for name in dirs:
            if given[name] is None or dirs[name] != given[name]:
                shutil.rmtree(work / name, ignore_errors=True)
    print(ship)
    print(thr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

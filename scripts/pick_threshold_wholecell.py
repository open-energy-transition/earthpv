"""Choose each model's ship threshold on whole cells, before the ship decision.

The chip pick (pick_checkpoint_by_recall.py) chooses the operating threshold on holdout
chips, which are cut around mapped PV and cannot see false objects over open countryside.
Indonesia shipped v61r at 0.95 -- the whole-cell threshold, not the pick's 0.3 (owner,
2026-11-26) -- by hand; this script makes that the default (2026-12-22, open question 29).

    sample  the same seeded random cells the whole-cell guard uses (sheet_scan.sample_cells,
            away from the training chips; --train-index adds a replay or merged corpus's
            index so a fine-tuned model is out of sample too)
    infer   both checkpoints over the sample (earthpv infer --tiles, GPU, resumable;
            --local-prob-dir/--baseline-prob-dir reuse existing rasters, e.g. a published
            national run's data/predictions/<aoi>/prob)
    choose  the BASELINE is the reference standard: its threshold is an input (its ship or
            release threshold), never re-derived. The LOCAL model's threshold is the lowest
            curve value whose unmapped-object rate matches the baseline's rate at its
            threshold, within the FA budget ((1 + ratio) x rate + 1 per 1,000 km2; --ratio
            defaults to 0.0, matching the incumbent's rate -- the Indonesia v61r precedent,
            owner 2026-11-26; the guard's 1.5x + 1 remains the veto afterwards). Single
            pass, no iteration: a mutual fixed point drags both thresholds to the grid
            floor (measured on Italy, 2026-12-22). A local model that meets the budget at
            no curve threshold takes the highest one and is flagged cannot_meet_limit; the
            post-decide wholecell_guard.py still makes the final call.
    write   results/<aoi>_wholecell_thresholds.json (both curves, the fixed-point trace,
            the chosen thresholds with rates and recalls there) and print the two
            thresholds as the LAST TWO lines of stdout (local, then baseline), as the other
            deciders do.

Rasters stay in data/sheet_scan/<aoi>/wholecell_thr/{local,baseline}/<aoi>/prob so the
post-decide guard stage can reuse them (--cells-file/--chosen-prob-dir/--other-prob-dir);
the country-run script removes them once the guard has written its record.

    python scripts/pick_threshold_wholecell.py --aoi spain --local <ckpt> --local-threshold 0.3 \
        --baseline data/models/v28_resnet50_south_africa/last.ckpt --baseline-threshold 0.3
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from sheet_scan import SCAN, CURVE_GRID, curve_table, sample_cells  # noqa: E402
from wholecell_guard import FA_ABS_TOL, FA_RATIO_TOL, MIN_CELLS  # noqa: E402

ML_PY = REPO / ".pixi/envs/ml/bin/python"


def _row(cur, model: str, t: float) -> dict:
    row = cur[(cur.model == model) & ((cur.thr - t).abs() < 1e-6)]
    if row.empty:
        raise SystemExit(f"{model}: threshold {t} missing from the curve")
    return {k: (float(v) if k not in ("model",) else v) for k, v in row.iloc[0].to_dict().items()}


def _rate(cur, model: str, t: float) -> float:
    return float(_row(cur, model, t)["unmapped_objects_per_1000km2"])


def _lowest_meeting(cur, model: str, limit: float, grid: tuple[float, ...]) -> tuple[float, bool]:
    """Lowest grid threshold whose unmapped-object rate meets the limit; (threshold, ok)."""
    for t in grid:
        if _rate(cur, model, t) <= limit:
            return t, True
    return grid[-1], False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--local", required=True, help="the localized checkpoint")
    ap.add_argument("--local-threshold", type=float, default=0.3,
                    help="initial threshold (the chip pick's)")
    ap.add_argument("--baseline", required=True, help="the general model it is compared against")
    ap.add_argument("--baseline-threshold", type=float, default=0.3)
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=20261210)
    ap.add_argument("--cells-file", type=Path, help="use these cells instead of drawing a sample")
    ap.add_argument("--train-index", type=Path, action="append", default=[],
                    help="extra chip index whose train/buffer chips also exclude cells (the "
                         "training corpus of a replay or merged run); repeatable")
    ap.add_argument("--local-prob-dir", type=Path, help="existing rasters of the local model")
    ap.add_argument("--baseline-prob-dir", type=Path, help="existing rasters of the baseline")
    ap.add_argument("--labels", type=Path, help="default: the AOI's newest Overpass pull")
    ap.add_argument("--work-dir", type=Path,
                    help="default data/sheet_scan/<aoi>/wholecell_thr (the country-run script's path)")
    ap.add_argument("--out", type=Path, help="default results/<aoi>_wholecell_thresholds.json")
    ap.add_argument("--ratio", type=float, default=0.0,
                    help="FA budget ratio against the baseline's rate at its threshold "
                         "(0.0 = match the incumbent's false-alarm rate, the Indonesia v61r "
                         "precedent; the guard's 0.5 = 1.5x + 1 remains the veto afterwards)")
    a = ap.parse_args()
    ratio = a.ratio

    work = a.work_dir or SCAN / a.aoi / "wholecell_thr"
    work.mkdir(parents=True, exist_ok=True)
    if a.cells_file:
        cells = a.cells_file.read_text().split()
        info = dict(aoi=a.aoi, n=len(cells), cells_from=str(a.cells_file))
    else:
        cells, info = sample_cells(a.aoi, a.n, a.seed, away_from_training=True,
                                   train_index=a.train_index or None)
        info["away_from_training"] = True
        if len(cells) < MIN_CELLS:
            print(f"only {len(cells)} cells hold no training chip; sampling all cells instead "
                  "(in sample for the local model)", flush=True)
            cells, info = sample_cells(a.aoi, a.n, a.seed)
            info["away_from_training"] = False
    (work / "cells.txt").write_text("\n".join(cells) + "\n")
    print(f"{len(cells)} cells ({json.dumps(info)})", flush=True)

    dirs = {}
    for name, ckpt, given in (("local", a.local, a.local_prob_dir),
                              ("baseline", a.baseline, a.baseline_prob_dir)):
        if given is not None and all((given / f"{c}.tif").exists() for c in cells):
            dirs[name] = given
            continue
        d = work / name
        pdir = d / a.aoi / "prob"
        if not all((pdir / f"{c}.tif").exists() for c in cells):
            t0 = time.time()
            subprocess.run([str(ML_PY), "-m", "earthpv.cli", "infer", "--aoi", a.aoi,
                            "--checkpoint", ckpt, "--out-dir", str(d),
                            "--tiles", ",".join(cells)], cwd=REPO, check=True)
            print(f"inferred {name} over {len(cells)} cells in {time.time() - t0:.0f} s",
                  flush=True)
        dirs[name] = pdir

    inits = [a.local_threshold, a.baseline_threshold]
    cur, inst, groups, area_km2, labels = curve_table(
        a.aoi, cells, dirs, a.labels, inits, log_every=50)
    grid = tuple(sorted(set(CURVE_GRID) | {float(t) for t in inits}))

    # The baseline is the reference standard: its threshold is an input, not re-derived.
    # The local model's threshold is the lowest curve value meeting the FA budget against
    # the baseline's rate at that threshold. Single pass -- no mutual drift.
    base_rate = _rate(cur, "baseline", a.baseline_threshold)
    limit = (1 + ratio) * base_rate + FA_ABS_TOL
    tl, ok_l = _lowest_meeting(cur, "local", limit, grid)
    tb = a.baseline_threshold

    out = dict(
        aoi=a.aoi, decided_at=time.strftime("%F %T"),
        rule=(f"the baseline keeps its given threshold (the reference standard); the local "
              f"model's ship threshold is the lowest curve threshold whose unmapped objects "
              f"per 1,000 km2 over the sample meet (1 + {ratio}) x the baseline's rate at "
              f"its threshold + {FA_ABS_TOL}; a local model meeting the budget nowhere "
              f"takes the highest threshold and is flagged; the post-decide guard vetoes "
              f"at (1 + {FA_RATIO_TOL}) x + {FA_ABS_TOL}"),
        ratio=ratio, fa_budget=limit, baseline_rate_at_its_threshold=base_rate,
        local=dict(checkpoint=a.local, initial_threshold=a.local_threshold, threshold=tl,
                   meets_budget=ok_l, at_threshold=_row(cur, "local", tl)),
        baseline=dict(checkpoint=a.baseline, threshold=tb,
                      at_threshold=_row(cur, "baseline", tb)),
        sample=dict(info, cells_file=str(work / "cells.txt"), area_km2=round(area_km2, 1),
                    labels=str(labels),
                    mapped={g: int(m.sum()) for g, m in groups.items()}),
        prob_dirs={k: str(v) for k, v in dirs.items()},
        curve=cur.to_dict(orient="records"),
    )
    path = a.out or REPO / "results" / f"{a.aoi}_wholecell_thresholds.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2))
    print(f"whole-cell thresholds: local {tl} (meets budget {limit:.2f}: {ok_l}), "
          f"baseline {tb} (rate {base_rate:.2f}) -> {path}", flush=True)
    print(tl)
    print(tb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Decide which checkpoint ships for a country: its localized retrain, or v5 zero-shot.

The owner's rule (2026-09-23): **whichever scores better on the held-out local region**,
with a tie going to the localized model. Both checkpoints are scored by
`earthpv.evaluate.evaluate` on the SAME val chips -- the country's `val_tiles`, chosen
from geography before training -- against the SAME Overpass labels. v5 has never seen
those chips (Vietnam is in no corpus; India's holdout is Gujarat's old Surat-Bharuch-
Vadodara val box, which v5 held out too), so neither side is scored in-sample.

Decision, in order:
  1. Pooled per-installation recall over installations >= 500 m2 (evaluate's 500-1000 and
     1000-inf buckets; its bucket edges do not fall at the 400 m2 chip threshold). A
     difference above RECALL_TIE decides it. Recall first because the whole product is
     recall-first (CLAUDE.md): a detector that misses mapped arrays cannot be rescued
     downstream, while a false positive is priced by `calibrate-candidates`.
  2. Otherwise pixel IoU, which does see false positives, if it differs by more than
     IOU_TIE.
  3. Otherwise the localized model.

**Both sides are scored at the same pixel precision (2026-11-06).** Recall at one fixed
threshold rewards whichever checkpoint fires more: v14's epoch 49 "wins" by 5.6 points at 0.3
and by 2.5 at matched precision. The local model is scored at its own operating threshold
(`--local-threshold`, which `pick_checkpoint_by_recall.py` chose; 0.3 otherwise) and v5 at the
lowest threshold of a grid reaching the local model's precision there. If v5 cannot reach it,
both are scored at v5's most precise threshold (the local model at the lowest reaching that),
and the local model, should it win, still ships at its own threshold. The winner's threshold
is the one postprocess must use. `--fixed-threshold` restores the old comparison (both at 0.3,
as every decision up to 2026-11-06 was made).

Writes `results/<aoi>_checkpoint_decision.json` and prints the chosen checkpoint and its
threshold as the LAST TWO lines of stdout, so a shell caller can capture them with `tail -2`.

    python scripts/compare_local_vs_v5.py --aoi vietnam --local <ckpt> [--local-threshold T] [--v5 <ckpt>]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

V5 = "data/models/v5_combined_france/terramind-pv-epoch=25-step=37986.ckpt"
RECALL_TIE = 0.02
IOU_TIE = 0.01
FIXED_THRESHOLD = 0.3
# As pick_checkpoint_by_recall.GRID: saturated probabilities, uint8 rasters.
GRID = (0.004, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95,
        0.97, 0.98)  # 0.004 ~ 1/255, the lowest a uint8 raster resolves


def _summary(report) -> dict:
    big = report[report.bucket.isin(["500-1000", "1000-inf"])]
    n, d = int(big.installations.sum()), int(big.detected.sum())
    return {
        "pixel_iou": round(float(report.attrs["pixel_iou"]), 4),
        "pixel_f1": round(float(report.attrs["pixel_f1"]), 4),
        "installations_ge500": n,
        "detected_ge500": d,
        "recall_ge500": round(d / n, 4) if n else None,
        "by_bucket": report.to_dict(orient="records"),
    }


def _at(report, t: float) -> dict:
    """Pixel precision, IoU and recall >= 500 m2 at threshold `t` (one of the grid)."""
    v = report.attrs["by_threshold"][float(t)]
    tp, fp, fn = v["tp"], v["fp"], v["fn"]
    areas = [r["area_m2"] for r in report.attrs["installations"]]
    big = [h for h, a in zip(v["hits"], areas) if a >= 500]
    return {"threshold": float(t), "precision": round(tp / max(tp + fp, 1), 4),
            "pixel_iou": round(tp / max(tp + fp + fn, 1), 4),
            "installations_ge500": len(big), "detected_ge500": int(sum(big)),
            "recall_ge500": round(sum(big) / len(big), 4) if big else None}


def _lowest_reaching(report, target: float) -> float | None:
    return next((t for t in sorted(GRID) if _at(report, t)["precision"] >= target), None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--local", required=True, help="the localized checkpoint")
    ap.add_argument("--v5", default=V5)
    ap.add_argument("--local-threshold", type=float, default=FIXED_THRESHOLD,
                    help="the local checkpoint's operating threshold (pick_checkpoint_by_recall.py)")
    ap.add_argument("--out", type=Path, help="default results/<aoi>_checkpoint_decision.json")
    ap.add_argument("--fixed-threshold", action="store_true",
                    help="the comparison before 2026-11-06: both at 0.3, precision not matched")
    ap.add_argument("--v5-threshold", type=float, default=None,
                    help="the baseline's operating threshold chosen on whole cells "
                         "(scripts/pick_threshold_wholecell.py); with --local-threshold, scores "
                         "both there and skips precision matching")
    a = ap.parse_args()

    from earthpv.evaluate import evaluate

    grid = tuple(sorted(set(GRID) | {a.local_threshold, FIXED_THRESHOLD}
                        | ({a.v5_threshold} if a.v5_threshold is not None else set())))
    scores, reports = {}, {}
    for name, ckpt in (("local", a.local), ("v5", a.v5)):
        rep = evaluate(aoi=a.aoi, checkpoint=Path(ckpt), chips_dir=Path("data/chips"),
                       extra_thresholds=grid)
        reports[name] = rep
        scores[name] = {"checkpoint": ckpt, **_summary(rep)}
        print(f"{name}: {json.dumps({k: v for k, v in scores[name].items() if k != 'by_bucket'})}",
              flush=True)
    grouping = reports["local"].attrs.get("installation_grouping", "feature")

    ship = {"local": FIXED_THRESHOLD, "v5": FIXED_THRESHOLD}
    if a.fixed_threshold:
        matching = "fixed threshold 0.3 for both (pre-2026-11-06 comparison)"
    elif a.v5_threshold is not None:
        # Thresholds chosen on whole cells (pick_threshold_wholecell.py): score both there,
        # no precision matching -- the guard limit was applied when they were chosen.
        tl, tv = a.local_threshold, a.v5_threshold
        matching = f"thresholds chosen on whole cells: local {tl}, v5 {tv}"
        ship = {"local": tl, "v5": tv}
        for name, t in (("local", tl), ("v5", tv)):
            m = _at(reports[name], t)
            scores[name].update(recall_ge500=m["recall_ge500"], pixel_iou=m["pixel_iou"],
                                detected_ge500=m["detected_ge500"], matched=m,
                                at_fixed_threshold=_at(reports[name], FIXED_THRESHOLD))
        print(f"whole-cell thresholds: {matching}", flush=True)
    else:
        tl = a.local_threshold
        target = _at(reports["local"], tl)["precision"]
        tv = _lowest_reaching(reports["v5"], target)
        if tv is not None:
            matching = (f"local at {tl}, v5 at {tv}: both at pixel precision >= {target:.4f}")
            pv = _at(reports["v5"], tv)["precision"]
            if tv == min(GRID) and pv > target + 0.01:
                matching += (f"; v5 stays more precise even at its lowest threshold ({pv:.4f}), "
                             "which favours the local model's recall")
            ship = {"local": tl, "v5": tv}
        else:  # v5 is less precise than the local model at any threshold: meet at v5's best
            tv = max(GRID, key=lambda t: _at(reports["v5"], t)["precision"])
            target = _at(reports["v5"], tv)["precision"]
            tl_cmp = _lowest_reaching(reports["local"], target) or tl
            matching = (f"v5 never reaches the local model's precision; both compared at "
                        f"v5's best, {target:.4f} (local at {tl_cmp}, v5 at {tv}); local would "
                        f"ship at its own {tl}")
            ship = {"local": tl, "v5": tv}
            tl = tl_cmp
        for name, t in (("local", tl), ("v5", tv)):
            m = _at(reports[name], t)
            # The rule below reads recall_ge500 and pixel_iou: replace them with the matched ones.
            scores[name].update(recall_ge500=m["recall_ge500"], pixel_iou=m["pixel_iou"],
                                detected_ge500=m["detected_ge500"], matched=m,
                                at_fixed_threshold=_at(reports[name], FIXED_THRESHOLD))
        print(f"matched precision: {matching}", flush=True)

    L, V = scores["local"], scores["v5"]
    if L["recall_ge500"] is None or V["recall_ge500"] is None:
        rule, winner = "no >=500 m2 installations in the val chips; IoU only", None
    else:
        dr = L["recall_ge500"] - V["recall_ge500"]
        if abs(dr) > RECALL_TIE:
            winner = "local" if dr > 0 else "v5"
            rule = f"recall_ge500 differs by {dr:+.4f} (> {RECALL_TIE})"
        else:
            winner, rule = None, f"recall_ge500 tied ({dr:+.4f})"
    if winner is None:
        di = L["pixel_iou"] - V["pixel_iou"]
        if abs(di) > IOU_TIE:
            winner = "local" if di > 0 else "v5"
            rule += f"; pixel IoU differs by {di:+.4f} (> {IOU_TIE})"
        else:
            winner = "local"
            rule += f"; pixel IoU tied ({di:+.4f}); tie goes to the localized model"

    out = {
        "aoi": a.aoi, "decided_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rule": "owner 2026-09-23: whichever scores better on the held-out local region; "
                "tie -> localized",
        "reason": rule, "winner": winner, "chosen_checkpoint": scores[winner]["checkpoint"],
        "matching": matching, "thresholds": ship, "chosen_threshold": ship[winner],
        # How label features became installations (labels.installation_grouping): "feature",
        # or rows within N m grouped where the AOI sets `osm_row_cluster_m`.
        "installation_grouping": grouping,
        "scores": scores,
    }
    path = a.out or REPO / "results" / f"{a.aoi}_checkpoint_decision.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2))
    print(f"winner={winner}: {rule} -> {path}", flush=True)
    print(scores[winner]["checkpoint"])
    print(ship[winner])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

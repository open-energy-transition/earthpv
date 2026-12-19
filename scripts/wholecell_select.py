"""Select segmentation checkpoints and thresholds on random whole cells."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from sheet_scan import CURVE_GRID, SCAN, curve_table, paired_lines, sample_cells  # noqa: E402

ML_PY = REPO / ".pixi/envs/ml/bin/python"
FA_RATIO_TOL = 0.5
FA_ABS_TOL = 1.0
RECALL_TIE = 0.02
MIN_CELLS = 30
GRID = tuple(sorted(set(CURVE_GRID) | {
    0.004, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8,
    0.85, 0.9, 0.95, 0.97, 0.98,
}))


def _at(cur: pd.DataFrame, model: str, threshold: float) -> dict:
    rows = cur[(cur.model == model) & np.isclose(cur.thr, threshold)]
    if rows.empty:
        model_rows = cur[cur.model == model]
        if model_rows.empty:
            raise KeyError(f"{model}: no whole-cell curve rows")
        position = int(np.argmin(np.abs(model_rows.thr.to_numpy() - threshold)))
        rows = model_rows.iloc[[position]]
    return {k: (float(v) if k != "model" else v) for k, v in rows.iloc[0].to_dict().items()}


def _ensure_prob_dirs(
    aoi: str, models: dict[str, Path], cells: list[str], work: Path,
    given: dict[str, Path] | None = None,
) -> tuple[dict[str, Path], list[str]]:
    given = given or {}
    dirs, created = {}, []
    for name, checkpoint in models.items():
        supplied = given.get(name)
        if supplied is not None and all((supplied / f"{cell}.tif").exists() for cell in cells):
            dirs[name] = supplied
            continue
        directory = work / name
        prob = directory / aoi / "prob"
        if not all((prob / f"{cell}.tif").exists() for cell in cells):
            subprocess.run([
                str(ML_PY), "-m", "earthpv.cli", "infer", "--aoi", aoi,
                "--checkpoint", str(checkpoint), "--out-dir", str(directory),
                "--tiles", ",".join(cells),
            ], cwd=REPO, check=True)
        dirs[name] = prob
        created.append(name)
    return dirs, created


def _halves(cells: list[str]) -> tuple[list[str], list[str]]:
    select = [c for c in cells if int(hashlib.md5(c.encode()).hexdigest(), 16) % 2 == 0]
    select_set = set(select)
    confirm = [c for c in cells if c not in select_set]
    if not select or not confirm:
        return cells, cells
    return select, confirm


def _points(cur: pd.DataFrame, inst: pd.DataFrame, model: str, fa_limit: float) -> list[dict]:
    big = inst[inst.area_m2 >= 400]
    roof = big[(big.placement == "rooftop") & big.area_m2.between(400, 5000)]
    ground = big[big.placement == "ground"]
    points = []
    for row in cur[cur.model == model].itertuples(index=False):
        threshold = float(row.thr)
        hits = big[f"p_{model}"] >= threshold
        recall = float(hits.mean()) if len(big) else float("nan")
        roof_recall = float((roof[f"p_{model}"] >= threshold).mean()) if len(roof) else None
        ground_recall = float((ground[f"p_{model}"] >= threshold).mean()) if len(ground) else None
        fa = float(row.unmapped_objects_per_1000km2)
        point = {
            "thr": threshold,
            "recall_ge400": recall,
            "recall_rooftop_400_5000": roof_recall,
            "recall_ground_ge400": ground_recall,
            "unmapped_objects_per_1000km2": fa,
            "flagged_km2": float(row.flagged_km2),
            "eligible": bool(fa <= fa_limit and np.isfinite(recall)),
        }
        points.append(point)
    return points


def _best(points: list[dict]) -> dict | None:
    eligible = [p for p in points if p["eligible"]]
    if not eligible:
        return None
    return max(eligible, key=lambda p: (
        p["recall_ge400"],
        p["recall_rooftop_400_5000"] if p["recall_rooftop_400_5000"] is not None else -1.0,
        p["recall_ground_ge400"] if p["recall_ground_ge400"] is not None else -1.0,
        -p["unmapped_objects_per_1000km2"],
        -p["thr"],
    ))


def _at_point(points: list[dict], threshold: float) -> dict | None:
    return next((p for p in points if np.isclose(p["thr"], threshold)), None)


def _json_curve(cur: pd.DataFrame) -> list[dict]:
    return json.loads(cur.to_json(orient="records"))


def _json_safe(value):
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def select_whole_cell(
    aoi: str,
    models: dict[str, Path],
    thresholds: dict[str, float],
    n: int = 150,
    seed: int = 20261210,
    labels: Path | None = None,
    preferred: str | None = None,
    reference: str | None = None,
    cells_file: Path | None = None,
    given: dict[str, Path] | None = None,
    work: Path | None = None,
    keep_rasters: bool = False,
) -> dict:
    if reference is None:
        reference = next(iter(models))
    preferred = preferred or reference
    if reference not in models or preferred not in models:
        raise ValueError("reference and preferred must name models")
    work = work or SCAN / aoi / "wholecell_select"
    work.mkdir(parents=True, exist_ok=True)
    if cells_file:
        cells = cells_file.read_text().split()
        info = {"cells_from": str(cells_file), "away_from_training": None}
    else:
        cells, info = sample_cells(aoi, n, seed, away_from_training=True)
        info["away_from_training"] = True
        if len(cells) < MIN_CELLS:
            cells, info = sample_cells(aoi, n, seed)
            info["away_from_training"] = False
    if not cells:
        raise ValueError(f"{aoi}: no composited cells to scan")
    (work / "cells.txt").write_text("\n".join(cells) + "\n")
    dirs, created = _ensure_prob_dirs(aoi, models, cells, work, given)
    select_cells, confirm_cells = _halves(cells)
    curves, installations, groups = {}, {}, {}
    area = 0.0
    labels_used = None
    for split, subset in (("select", select_cells), ("confirm", confirm_cells)):
        cur, inst, grp, area_km2, labels_used = curve_table(
            aoi, subset, dirs, labels, list(GRID) + list(thresholds.values()), log_every=50
        )
        curves[split] = cur
        installations[split] = inst
        groups[split] = grp
        area += area_km2
    if any(not len(installations[split][installations[split].area_m2 >= 400])
           for split in ("select", "confirm")):
        cur, inst, grp, area_km2, labels_used = curve_table(
            aoi, cells, dirs, labels, list(GRID) + list(thresholds.values()), log_every=50
        )
        curves = {"select": cur, "confirm": cur}
        installations = {"select": inst, "confirm": inst}
        groups = {"select": grp, "confirm": grp}
        area = area_km2
        select_cells = confirm_cells = cells
    if any(not len(installations[split][installations[split].area_m2 >= 400])
           for split in ("select", "confirm")):
        raise ValueError(f"{aoi}: no mapped installations >=400 m2 in the whole-cell sample")
    fa_reference = _at(curves["select"], reference, thresholds[reference])[
        "unmapped_objects_per_1000km2"
    ]
    fa_limit = fa_reference * (1 + FA_RATIO_TOL) + FA_ABS_TOL
    selection = {}
    for name in models:
        select_points = _points(curves["select"], installations["select"], name, fa_limit)
        confirm_points = _points(curves["confirm"], installations["confirm"], name, float("inf"))
        selected = _best(select_points)
        selection[name] = {
            "select": selected,
            "confirm": _at_point(confirm_points, selected["thr"]) if selected else None,
            "eligible": selected is not None,
        }
    if selection[reference]["select"] is None:
        raise RuntimeError("the reference has no eligible whole-cell operating point")
    eligible = [name for name, row in selection.items() if row["select"] is not None]
    if not eligible:
        raise RuntimeError("no model reaches the whole-cell false-alarm budget")
    best = max(eligible, key=lambda name: selection[name]["select"]["recall_ge400"])
    chosen = best
    if selection[preferred]["select"] is not None:
        preferred_recall = selection[preferred]["select"]["recall_ge400"]
        if selection[best]["select"]["recall_ge400"] - preferred_recall <= RECALL_TIE:
            chosen = preferred
    reference_select = selection[reference]["select"]
    chosen_confirm = selection[chosen]["confirm"]
    reference_confirm = selection[reference]["confirm"]
    confirmed = bool(
        chosen_confirm and reference_confirm
        and chosen_confirm["recall_ge400"] >= reference_confirm["recall_ge400"] - RECALL_TIE
        and chosen_confirm["unmapped_objects_per_1000km2"] <= fa_limit
    )
    if not confirmed:
        chosen = reference
        chosen_confirm = reference_confirm
    threshold = selection[chosen]["select"]["thr"]
    reference_threshold = reference_select["thr"]
    paired = paired_lines(
        installations["select"], groups["select"],
        [f"{reference}@{reference_threshold}", f"{chosen}@{threshold}"],
    ) + paired_lines(
        installations["confirm"], groups["confirm"],
        [f"{reference}@{reference_threshold}", f"{chosen}@{threshold}"],
    )
    combined = pd.concat([
        curves["select"].assign(split="select"), curves["confirm"].assign(split="confirm")
    ], ignore_index=True)
    (work / "curve.csv").write_text(combined.to_csv(index=False))
    result = {
        "rule": "whole-cell recall >=400 m2 at a fixed unmapped-object budget; "
                "threshold and checkpoint chosen on select cells and checked on confirm cells",
        "chosen": chosen,
        "checkpoint": str(models[chosen]),
        "threshold": float(threshold),
        "reference": reference,
        "reference_threshold": float(reference_threshold),
        "false_alarm_limit_per_1000km2": float(fa_limit),
        "reason": (
            f"{chosen} at {threshold:.4g}: whole-cell recall "
            f"{selection[chosen]['select']['recall_ge400']:.3f} on select cells and "
            f"{chosen_confirm['recall_ge400'] if chosen_confirm else float('nan'):.3f} on confirm cells; "
            f"false-alarm limit {fa_limit:.2f} per 1,000 km2"
        ),
        "confirmed": confirmed,
        "selection": selection,
        "sample": {
            **info, "n": len(cells), "select_n": len(select_cells),
            "confirm_n": len(confirm_cells), "area_km2": round(area, 1),
            "labels": str(labels_used),
        },
        "paired_recall": paired,
        "curve": _json_curve(combined),
    }
    if not keep_rasters:
        for name in created:
            shutil.rmtree(work / name, ignore_errors=True)
    return _json_safe(result)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--model", action="append", required=True, help="name=checkpoint")
    ap.add_argument("--threshold", action="append", default=[], help="name=threshold")
    ap.add_argument("--given", action="append", default=[], help="name=probability-directory")
    ap.add_argument("--reference")
    ap.add_argument("--preferred")
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=20261210)
    ap.add_argument("--labels", type=Path)
    ap.add_argument("--cells-file", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--keep-rasters", action="store_true")
    a = ap.parse_args()
    models = dict(item.split("=", 1) for item in a.model)
    thresholds = {name: 0.3 for name in models}
    thresholds.update(dict(item.split("=", 1) for item in a.threshold))
    thresholds = {name: float(value) for name, value in thresholds.items()}
    given = {name: Path(value) for name, value in (item.split("=", 1) for item in a.given)}
    result = select_whole_cell(
        a.aoi, {name: Path(path) for name, path in models.items()}, thresholds,
        n=a.n, seed=a.seed, labels=a.labels, preferred=a.preferred,
        reference=a.reference, cells_file=a.cells_file, given=given,
        keep_rasters=a.keep_rasters,
    )
    out = a.out or REPO / "results" / f"{a.aoi}_wholecell_select.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    print(f"whole-cell selection: {result['reason']} -> {out}")
    print(result["checkpoint"])
    print(result["threshold"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

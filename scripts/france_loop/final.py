"""Close the France loop: open the sealed TEST half once, run the whole-cell scan, write REPORT.md.

The candidate is fixed by rule before the test half is read: seed 1 of the best spec (a single
model, one forward pass, like every shipped checkpoint). Its other seeds' ensemble and its
snapshot weight average are reported as options, never substituted after seeing the test half.
Nothing here changes a published atlas or a release: shipping is the owner's call.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime

import numpy as np
import pandas as pd

import score as S
from common import HOLD, LOOP, ML_PY, PROBS, REPO, RUNS, V28, gpu, load_state, log, run, \
    save_state, setup_logging

CELLS_N = 100
CURVE_GRID = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.96, 0.97, 0.98,
              0.99]


def _ev(name, ckpt, which, tta=""):
    if ckpt is not None:
        with gpu(f"final {name} {which}{tta}"):
            p = S.probs(name, ckpt, which, tta=tta)
    else:
        p = S.cached(name, which, tta)
    ev = S.evaluate(p, which)
    S.save_det(name + (f"_{tta}" if tta else ""), which, ev)
    return ev, p


def _row(label, ev, base_det=None):
    e = ev["standard"]
    r = {"model": label, "thr": e["thr"], "precision": e["precision"],
         **{f"recall_{k}": v for k, v in e["recall"].items()},
         "roof_ignore_recall_all": ev["roof_ignore"]["recall"]["all"],
         "roof_firing": ev["roof_ignore"]["roof_firing"]}
    if base_det is not None:
        m = S.mcnemar(e["det"], base_det)
        r.update(only_new=m["only_new"], only_v28=m["only_base"], p_mcnemar=m["p"])
    return r


def whole_cells(models: dict[str, str]) -> dict:
    """Unmapped objects and mapped-installation recall over whole cells of the test region."""
    cut = json.loads((HOLD / "split.json").read_text())["cut_lon"]
    c = pd.read_parquet(REPO / "data/france_cells.parquet")
    c = c[(c.lon0 >= cut) & (c.lon0 + 0.1 <= 3.1) & (c.lat0 >= 46.5) & (c.lat0 + 0.1 <= 48.4)]
    c = c.sample(min(CELLS_N, len(c)), random_state=20261125)
    names = [f"{ix:04d}_{iy:04d}" for ix, iy in zip(c.ix, c.iy)]
    d = LOOP / "cells"
    d.mkdir(parents=True, exist_ok=True)
    have = {p.parent.name for p in (REPO / "data/composites/france/composites").glob(
        "*/composite_0.tif")}
    names = [n for n in names if n in have]
    (d / "cells.txt").write_text("\n".join(names))
    dirs = {}
    for name, ckpt in models.items():
        out = d / name
        with gpu(f"whole cells {name}"):
            run([ML_PY, "-m", "earthpv.cli", "infer", "--aoi", "france", "--checkpoint", ckpt,
                 "--out-dir", out, "--tiles", ",".join(names)], d / f"infer_{name}.log")
        dirs[name] = out / "france" / "prob"
    present = [n for n in names if all((p / f"{n}.tif").exists() for p in dirs.values())]
    (d / "cells.txt").write_text("\n".join(present))
    return {"cells": present, "dirs": {k: str(v) for k, v in dirs.items()}}


def main() -> None:
    setup_logging()
    st = load_state()
    best, ctl = st["best_runs"], st["control_runs"]
    cand = best[0]
    log.info("FINAL: candidate %s (best spec %s); opening the sealed test half",
             cand, json.dumps(st["best_spec"]))
    res = {"candidate": cand, "best_spec": st["best_spec"], "at": f"{datetime.now():%F %T}"}
    rows = {}
    for which in ("sel", "test"):
        v28_ev, _ = _ev("v28", V28, which)
        b = v28_ev["standard"]["det"]
        rws = [_row("v28 (released, thr 0.3)", v28_ev)]
        for label, name in (("control (v28 fine-tuned, unchanged data) s1", ctl[0]),
                            ("CANDIDATE " + cand, cand)):
            ev, _ = _ev(name, RUNS / name / "model.ckpt", which)
            rws.append(_row(label, ev, b))
        # options, reported only
        probs = []
        for n in best:
            ck = RUNS / n / "model.ckpt"
            if ck.exists():
                _, p = _ev(n, ck, which)
                probs.append(p)
        if len(probs) > 1:
            ens = np.mean(probs, axis=0)
            rws.append(_row(f"option: ensemble of {len(probs)} seeds", S.evaluate(ens, which), b))
        ev_f, _ = _ev(cand, RUNS / cand / "model.ckpt", which, tta="flip")
        rws.append(_row("option: candidate + flip TTA", ev_f, b))
        snaps = sorted((RUNS / cand / "snapshots").glob("epoch=*.ckpt"))
        if len(snaps) >= 2:
            avg = RUNS / cand / "snapshot_avg.ckpt"
            if not avg.exists():
                subprocess.run([ML_PY, REPO / "scripts/average_checkpoints.py", *snaps,
                                "--out", avg], cwd=REPO, check=False)
            if avg.exists():
                ev_a, _ = _ev(cand + "_snapavg", avg, which)
                rws.append(_row(f"option: weight average of last {len(snaps)} epochs", ev_a, b))
        rows[which] = pd.DataFrame(rws)
        rows[which].to_csv(LOOP / f"final_{which}.csv", index=False)
        log.info("FINAL %s:\n%s", which, rows[which].to_string(index=False))
    res["tables"] = {k: v.to_dict("records") for k, v in rows.items()}

    # whole cells of the test region: false objects the chip holdout cannot see
    try:
        wc = whole_cells({"v28": str(V28), "candidate": str(RUNS / cand / "model.ckpt")})
        t_c = float(rows["test"].iloc[2]["thr"])
        snap = min(CURVE_GRID, key=lambda x: abs(x - t_c))
        out = LOOP / "cells" / "curve.log"
        (REPO / "data/sheet_scan/france").mkdir(parents=True, exist_ok=True)  # curve writes there
        paired = ["v28@0.3", *dict.fromkeys([f"candidate@{snap}", "candidate@0.3"])]
        run([REPO / ".pixi/envs/default/bin/python", REPO / "scripts/sheet_scan.py", "curve",
             "--aoi", "france", "--cells-file", LOOP / "cells/cells.txt",
             "--model", f"v28={wc['dirs']['v28']}", "--model",
             f"candidate={wc['dirs']['candidate']}", "--paired", *paired], out)
        res["whole_cells"] = {"n_cells": len(wc["cells"]), "candidate_thr_snapped": snap,
                              "log": str(out)}
    except Exception as e:  # noqa: BLE001 - the report must still be written
        log.warning("whole-cell scan failed: %s", e)
        res["whole_cells"] = {"error": str(e)}
    st["final"] = res
    save_state(st)
    subprocess.run([ML_PY, REPO / "scripts/france_loop/report.py"], cwd=REPO)
    log.info("FINAL DONE")


if __name__ == "__main__":
    main()

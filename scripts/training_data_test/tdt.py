"""Training-data test (README.md): roof-ignore in Slovenia, OSM confuser negatives in Greece.
Nothing here changes what run_country_compute.sh trains or ships.

    tdt.py run       work through ARMS (resumable; Greece waits for its OSM extract)
    tdt.py report    data/training_data_test/REPORT.md from state.json
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "recipe_test"))

import rt  # noqa: E402  the recipe test's GPU lock, scorer and holdout

OUT = REPO / "data" / "training_data_test"  # -> SD card .../earthpv/training_data_test
rt.OUT = OUT  # rt.gpu's wait file, rt.probs' cache and rt.wait_for_disk now live here
STATE, LOG = OUT / "state.json", OUT / "run.log"
RT = REPO / "data" / "recipe_test"
ML_PY, PY, V28 = rt.ML_PY, rt.PY, rt.V28
SD = Path("/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv")
GREECE_PBF = SD / "geofabrik/greece_20261203/greece-261203.osm.pbf"
BASE_CORPUS = ["germany", "punjab", "pakistan", "gujarat", "france", "south_africa"]
ARMS = [
    dict(name="slovenia_ri", aoi="slovenia", prep="roof", size_weight=False, ref="v28",
         config="configs/terramind_pv_v54r_resnet50_slovenia.yaml"),
    dict(name="greece_hn", aoi="greece", prep="hardneg", size_weight=False, ref="local",
         config="configs/terramind_pv_v57r_resnet50_greece.yaml"),
    dict(name="slovenia_ri_sw", aoi="slovenia", prep="roof", size_weight=True, ref="v28",
         config="configs/terramind_pv_v54r_resnet50_slovenia.yaml"),
]
STAGES = ["prep", "merge", "train", "pick", "decide", "score", "hardneg_fp", "cells"]
CURVE_GRID = rt.CURVE_GRID

log = logging.getLogger("training_data_test")


def setup_logging() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    if not root.handlers:
        for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(LOG)):
            h.setFormatter(fmt)
            root.addHandler(h)
        root.setLevel(logging.INFO)
    for noisy in ("rasterio", "fiona", "urllib3", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(s: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, default=str))
    tmp.replace(STATE)


def repeat(aoi: str) -> tuple[int, int]:
    ntrain = int((REPO / f"data/{aoi}_pipeline_markers/chips_checked").read_text().split()[0])
    return ntrain, max(1, min(8, round(7000 / max(1, ntrain))))  # run_country_compute.sh's


def local_ckpt(aoi: str) -> str:
    return (RT / aoi / "probs" / "local.ckpt.txt").read_text().strip()


def out_lines(cmd: list, logfile: Path) -> list[str]:
    """Run, stderr to the log, stdout returned as lines (the chain reads the last two)."""
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "a") as lf:
        lf.write(f"\n# {datetime.now():%F %T} {' '.join(map(str, cmd))}\n")
        lf.flush()
        p = subprocess.run([str(c) for c in cmd], cwd=REPO, stdout=subprocess.PIPE, stderr=lf,
                           text=True)
        lf.write(p.stdout)
    return p.stdout.strip().splitlines() if p.returncode == 0 else []


# --------------------------------------------------------------------------- stages

def st_prep(arm: dict, a: dict) -> bool:
    aoi = arm["aoi"]
    ntrain, rep = repeat(aoi)
    if arm["prep"] == "roof":
        d = REPO / f"data/{aoi}_training/roof"
        if not (d / "blobs.parquet").exists():
            with rt.gpu(f"{arm['name']} roof mine"):
                rt.run([ML_PY, REPO / "scripts/roof_ignore.py", "mine", "--aoi", aoi],
                       OUT / arm["name"] / "prep.log")
        if not (d / "apply.json").exists():
            rt.run([PY, REPO / "scripts/roof_ignore.py", "apply", "--aoi", aoi, "--chips", aoi],
                   OUT / arm["name"] / "prep.log")
        a["sets"] = [f"{aoi}_roofign:{rep}"]
        a["prep"] = json.loads((d / "apply.json").read_text())
        return (d / "apply.json").exists()
    summary = REPO / f"data/{aoi}_training/hardneg_summary.json"
    if not summary.exists():
        if not GREECE_PBF.exists():
            a["status"] = f"waiting for {GREECE_PBF.name}"
            return False
        rc = rt.run([PY, REPO / "scripts/confuser_negatives.py", "--aoi", aoi, "--train-rows",
                     ntrain * rep, "--pbf", GREECE_PBF, "--chips-root", SD / "training_data_test"
                     / "chips"], OUT / arm["name"] / "prep.log")
        if rc or not summary.exists():
            raise RuntimeError(f"confuser_negatives.py rc={rc}; see prep.log")
    a["sets"] = [f"{aoi}:{rep}", f"{aoi}_hard_neg:1"]
    a["prep"] = json.loads(summary.read_text())
    a["prep"].pop("chunks_failed", None)
    return True


def st_merge(arm: dict, a: dict) -> bool:
    d = OUT / arm["name"]
    rc = rt.run([PY, REPO / "scripts/merge_chip_index.py", "--out", d / "index.parquet",
                 *BASE_CORPUS, *a["sets"]], d / "merge.log")
    if rc:
        raise RuntimeError(f"merge rc={rc}")
    cfg = yaml.safe_load((REPO / arm["config"]).read_text())
    cfg["data"]["index_path"] = f"data/training_data_test/{arm['name']}/index.parquet"
    cfg["checkpoint_dir"] = f"data/training_data_test/{arm['name']}/model"
    if arm["size_weight"]:
        cfg["task"]["loss"] = "size_weighted_tversky"
        cfg["task"].setdefault("tversky_args", {})["size_power"] = 0.5
    (d / "config.yaml").write_text(f"# {arm['config']}, corpus and run dir changed "
                                   "(scripts/training_data_test)\n"
                                   + yaml.safe_dump(cfg, sort_keys=False))
    return True


def st_train(arm: dict, a: dict) -> bool:
    d = OUT / arm["name"]
    for attempt in range(3):
        rt.wait_for_disk()
        t0 = time.time()
        with rt.gpu(f"{arm['name']} train"):
            rc = rt.run([ML_PY, "-m", "earthpv.cli", "train", "--config", d / "config.yaml"],
                        d / "train.log")
        a["train_min"] = round(a.get("train_min", 0) + (time.time() - t0) / 60, 1)
        if rc == 0 and list((d / "model" / "snapshots").glob("epoch=*.ckpt")):
            return True
        log.warning("%s: train rc=%s, attempt %d (resumes from last.ckpt)", arm["name"], rc,
                    attempt + 1)
    raise RuntimeError("train failed three times")


def st_pick(arm: dict, a: dict) -> bool:
    d = OUT / arm["name"]
    with rt.gpu(f"{arm['name']} pick"):
        lines = out_lines([ML_PY, REPO / "scripts/pick_checkpoint_by_recall.py", "--aoi",
                           arm["aoi"], "--run-dir", d / "model", "--average-best-last",
                           "--out", d / "pick.json"], d / "pick.log")
    if len(lines) >= 2 and Path(lines[-2]).exists():
        a["checkpoint"], a["pick_threshold"] = lines[-2], float(lines[-1])
    else:  # the chain's fallback: the val/mIoU pick at 0.3
        lines = out_lines([ML_PY, REPO / "scripts/pick_best_checkpoint.py", d / "model"],
                          d / "pick.log")
        a["checkpoint"], a["pick_threshold"] = lines[0], 0.3
        a["pick_fallback"] = True
    return Path(a["checkpoint"]).exists()


def st_decide(arm: dict, a: dict) -> bool:
    d = OUT / arm["name"]
    vs = {"v28": str(V28)} | ({"local": local_ckpt(arm["aoi"])} if arm["ref"] == "local" else {})
    a["decide"] = {}
    for name, ck in vs.items():
        with rt.gpu(f"{arm['name']} decide vs {name}"):
            out_lines([ML_PY, REPO / "scripts/compare_local_vs_v5.py", "--aoi", arm["aoi"],
                       "--local", a["checkpoint"], "--local-threshold", a["pick_threshold"],
                       "--v5", ck, "--out", d / f"decision_vs_{name}.json"], d / "decide.log")
        j = json.loads((d / f"decision_vs_{name}.json").read_text())
        a["decide"][name] = {"winner": "arm" if j["winner"] == "local" else name,
                             "reason": j.get("reason"), "thresholds": j.get("thresholds"),
                             "recall_ge500": {k: v.get("recall_ge500")
                                              for k, v in j.get("scores", {}).items()}}
    return True


def _models(arm: dict, a: dict) -> dict[str, str]:
    return {"v28": str(V28), "local": local_ckpt(arm["aoi"]), arm["name"]: a["checkpoint"]}


def st_score(arm: dict, a: dict) -> bool:
    aoi = arm["aoi"]
    pdir = OUT / aoi / "probs"
    pdir.mkdir(parents=True, exist_ok=True)
    for m in ("v28", "local"):  # the recipe test's own probabilities of the same models
        for ext in (".npy", ".ckpt.txt"):
            src, dst = RT / aoi / "probs" / f"{m}{ext}", pdir / f"{m}{ext}"
            if src.exists() and not dst.exists():
                shutil.copy2(src, dst)
    models = _models(arm, a)
    base = rt.probs(aoi, "v28", V28)
    ev = {m: rt.evaluate(aoi, rt.probs(aoi, m, ck), base) for m, ck in models.items()}
    inst = rt.holdout(aoi)["inst"]
    a["holdout"] = {"chips": len(rt.holdout(aoi)["chips"]), "installations": len(inst),
                    **{f"n_{s}": int(f(inst).sum()) for s, f in rt.SUBSETS.items()}}
    a["eval"] = {m: {k: {kk: vv for kk, vv in e[k].items() if kk != "det"}
                     for k in ("standard", "roof_ignore")} for m, e in ev.items()}
    me = ev[arm["name"]]["standard"]["det"]
    a["mcnemar"] = {f"vs_{m}": rt.mcnemar(me, ev[m]["standard"]["det"]) for m in ("v28", "local")}
    return True


def st_hardneg_fp(arm: dict, a: dict) -> bool:
    """False-positive pixels on the held-out confuser chips (Greece only)."""
    if arm["prep"] != "hardneg":
        return True
    import rasterio

    from roof_ignore import predict_chips

    idx = pd.read_parquet(REPO / f"data/chips/{arm['aoi']}_hard_neg/index.parquet")
    val = idx[idx.split == "val"].reset_index(drop=True)
    masks = []
    for p in val["mask"]:
        with rasterio.open(p if str(p).startswith("/") else REPO / p) as s:
            masks.append(s.read(1))
    masks = np.stack(masks)
    res = {"val_chips": len(val), "by_class_chips": val.osm_class.value_counts().to_dict()}
    for m, ck in (("local", local_ckpt(arm["aoi"])), (arm["name"], a["checkpoint"])):
        cache = OUT / arm["aoi"] / "probs" / f"hardneg_val_{m}.npy"
        if cache.exists():
            p = np.load(cache)
        else:
            with rt.gpu(f"{arm['name']} hard-negative val {m}"):
                p = np.stack(list(predict_chips(ck, val.image.tolist()))).astype("float32")
            np.save(cache, p)
        bg = masks == 0
        thr = a["eval"][m]["standard"]["thr"]
        row = {}
        for tname, t in (("operating", thr), ("at_0.3", 0.3)):
            fp = (p >= t) & bg
            per_chip = fp.reshape(len(val), -1).sum(1)
            row[tname] = {"threshold": round(float(t), 6), "fp_px": int(fp.sum()),
                          "chips_with_fp": int((per_chip > 0).sum()),
                          "fp_px_by_class": {c: int(per_chip[(val.osm_class == c).to_numpy()].sum())
                                             for c in sorted(val.osm_class.unique())}}
        res[m] = row
    a["hardneg_fp"] = res
    return True


def st_cells(arm: dict, a: dict) -> bool:
    from added_detections import compare

    aoi = arm["aoi"]
    cells = (RT / aoi / "cells" / "cells_present.txt").read_text().split()
    d = OUT / aoi / "cells"
    dirs = {}
    for m, ck in _models(arm, a).items():
        pdir = d / m / aoi / "prob"
        if not all((pdir / f"{c}.tif").exists() for c in cells):
            rt.wait_for_disk()
            with rt.gpu(f"{arm['name']} whole cells {m}"):
                rt.run([ML_PY, "-m", "earthpv.cli", "infer", "--aoi", aoi, "--checkpoint", ck,
                        "--out-dir", d / m, "--tiles", ",".join(cells)], d / f"infer_{m}.log")
        dirs[m] = pdir
    (d / "cells.txt").write_text("\n".join(cells))
    thr = {m: a["eval"][m]["standard"]["thr"] for m in dirs}
    snap = {m: min(CURVE_GRID, key=lambda x: abs(x - t)) for m, t in thr.items()}
    (rt.SCAN / aoi).mkdir(parents=True, exist_ok=True)
    names = list(dirs)
    rc = rt.run([PY, REPO / "scripts/sheet_scan.py", "curve", "--aoi", aoi, "--cells-file",
                 d / "cells.txt", *sum((["--model", f"tdt_{m}={dirs[m]}"] for m in names), []),
                 "--paired", *[f"tdt_{m}@{snap[m]}" for m in [arm["ref"]] +
                               [x for x in names if x != arm["ref"]]]],
                OUT / arm["name"] / "curve.log")
    csv = rt.SCAN / aoi / f"curve_{'_'.join(f'tdt_{m}' for m in names)}.csv"
    if rc or not csv.exists():
        raise RuntimeError(f"sheet_scan curve rc={rc}")
    cur = pd.read_csv(csv)
    res = {"cells": len(cells), "thr_snapped": snap, "unmapped_per_1000km2": {},
           "unmapped_per_1000km2_at_0.3": {}}
    for m in names:
        rows = cur[cur.model == f"tdt_{m}"]
        for key, t in (("unmapped_per_1000km2", snap[m]), ("unmapped_per_1000km2_at_0.3", 0.3)):
            r = rows.iloc[(rows.thr - t).abs().argmin()]
            res[key][m] = round(float(r.unmapped_objects_per_1000km2), 2)
    ref, me = arm["ref"], arm["name"]
    s = compare(aoi, (me, dirs[me], snap[me]), (ref, dirs[ref], snap[ref]), cells,
                OUT / me / "added", both=True)
    res["added_vs_ref"] = {k: s[k] for k in ("per_1000km2", "counts", "area_km2")}
    res["added_vs_ref"].update({k: v for k, v in s.items() if k.endswith(("_page", "_share",
                                                                          "_median"))})
    a["cells"] = res
    shutil.rmtree(d / me, ignore_errors=True)  # the arm's rasters; v28's and local's stay
    return True


FUNCS = {"prep": st_prep, "merge": st_merge, "train": st_train, "pick": st_pick,
         "decide": st_decide, "score": st_score, "hardneg_fp": st_hardneg_fp, "cells": st_cells}


def advance(st: dict, arm: dict) -> bool:
    a = st.setdefault("arms", {}).setdefault(arm["name"], {"done": [], "status": "new"})
    for stage in STAGES:
        if stage in a["done"]:
            continue
        a["status"] = f"{stage}"
        save_state(st)
        log.info("%s: %s", arm["name"], stage)
        if not FUNCS[stage](arm, a):
            save_state(st)
            return False
        a["done"].append(stage)
        a.pop("status", None)
        save_state(st)
    a["status"] = "done"
    a["finished"] = f"{datetime.now():%F %T}"
    save_state(st)
    log.info("%s: DONE", arm["name"])
    return True


# --------------------------------------------------------------------------- verdicts + report

def _rec(a: dict, m: str, s: str = "all") -> float | None:
    return a.get("eval", {}).get(m, {}).get("standard", {}).get("recall", {}).get(s)


def verdicts(st: dict) -> dict:
    A = st.get("arms", {})
    out = {}
    ri, sw, hn = A.get("slovenia_ri", {}), A.get("slovenia_ri_sw", {}), A.get("greece_hn", {})
    if ri.get("status") == "done":
        s1 = (_rec(ri, "slovenia_ri") >= _rec(ri, "local") + 0.10 and
              _rec(ri, "slovenia_ri", "rooftop_400_5000") >=
              _rec(ri, "local", "rooftop_400_5000") + 0.10)
        s2 = ri["decide"]["v28"]["winner"] == "arm"
        out["slovenia"] = {"S1_labels_were_the_failure": bool(s1), "S2_would_ship": bool(s2),
                           "verdict": ("roof_ignore confirmed for flagged countries" if s1 and s2
                                       else "roof_ignore helps but loses to v28" if s1
                                       else "hypothesis not supported")}
        if sw.get("status") == "done":
            u_ri = ri["cells"]["unmapped_per_1000km2"]["slovenia_ri"]
            u_sw = sw["cells"]["unmapped_per_1000km2"]["slovenia_ri_sw"]
            keep = (_rec(sw, "slovenia_ri_sw") >= _rec(ri, "slovenia_ri") + 0.005 and
                    _rec(sw, "slovenia_ri_sw", "rooftop_400_5000") >=
                    _rec(ri, "slovenia_ri", "rooftop_400_5000") - 0.01 and
                    u_sw <= 1.25 * u_ri)
            out["slovenia"]["size_weight_kept"] = bool(keep)
    if hn.get("status") == "done":
        fp = hn["hardneg_fp"]
        g1 = fp["greece_hn"]["operating"]["fp_px"] <= 0.75 * fp["local"]["operating"]["fp_px"]
        g2 = (_rec(hn, "greece_hn") >= _rec(hn, "local") - 0.01 and all(
            (_rec(hn, "greece_hn", s) or 0) >= (_rec(hn, "local", s) or 0) - 0.02
            for s in ("rooftop_400_5000", "ground_ge400")))
        u = hn["cells"]["unmapped_per_1000km2"]
        g3 = u["greece_hn"] <= u["local"]
        out["greece"] = {"G1_fewer_confuser_fp": bool(g1), "G2_no_recall_loss": bool(g2),
                         "G3_fewer_unmapped_objects": bool(g3),
                         "verdict": ("recommend osm_hardneg as the default" if g1 and g2 and g3
                                     else "osm_hardneg stays off by default")}
    return out


def report() -> Path:
    st = load_state()
    A = st.get("arms", {})
    L = [f"# Training-data test report ({datetime.now():%F %H:%M})", "",
         "Rule: scripts/training_data_test/README.md. Recall = installations found on the "
         "country's holdout chips at v28's pooled pixel precision at 0.3 (the recipe test's "
         "scorer). Unmapped objects: whole cells, per 1,000 km², at each model's matched "
         "threshold snapped to the curve grid.", "",
         "| arm | status | holdout inst. | v28 | local | arm | rooftop v28 / local / arm | "
         "ground v28 / local / arm | chain rule vs v28 | unmapped v28 / local / arm |",
         "|---|---|---:|---:|---:|---:|---|---|---|---|"]
    for arm in ARMS:
        a, n = A.get(arm["name"], {}), arm["name"]
        if "eval" not in a:
            L.append(f"| {n} | {a.get('status', 'not started')} | | | | | | | | |")
            continue

        def f(m, s="all"):
            v = _rec(a, m, s)
            return "" if v is None else f"{v:.3f}"

        u = a.get("cells", {}).get("unmapped_per_1000km2", {})
        L.append(f"| {n} | {a.get('status')} | {a['holdout']['n_all']} | {f('v28')} | "
                 f"{f('local')} | {f(n)} | {f('v28', 'rooftop_400_5000')} / "
                 f"{f('local', 'rooftop_400_5000')} / {f(n, 'rooftop_400_5000')} | "
                 f"{f('v28', 'ground_ge400')} / {f('local', 'ground_ge400')} / "
                 f"{f(n, 'ground_ge400')} | {a.get('decide', {}).get('v28', {}).get('winner', '')} | "
                 f"{u.get('v28', '')} / {u.get('local', '')} / {u.get(n, '')} |")
    hn = A.get("greece_hn", {})
    if "hardneg_fp" in hn:
        fp = hn["hardneg_fp"]
        L += ["", "## Greece: held-out confuser chips", "",
              f"{fp['val_chips']} val chips ({fp['by_class_chips']}). False-positive pixels at "
              "the operating threshold (at 0.3):", ""]
        for m in ("local", "greece_hn"):
            o, z = fp[m]["operating"], fp[m]["at_0.3"]
            L.append(f"- {m}: {o['fp_px']:,} at {o['threshold']} ({z['fp_px']:,} at 0.3), "
                     f"{o['chips_with_fp']} chips; by class {o['fp_px_by_class']}")
    L += ["", "## Added and dropped objects against what ships", ""]
    for arm in ARMS:
        c = A.get(arm["name"], {}).get("cells", {}).get("added_vs_ref")
        if c:
            L.append(f"- {arm['name']} vs {arm['ref']}: per 1,000 km² {c['per_1000km2']}; pages "
                     f"{c.get('added_review_page')}, {c.get('dropped_review_page')}")
    L += ["", "## Verdicts", "", "```", json.dumps(verdicts(st), indent=1), "```", "",
          f"State: `{STATE}`; log: `{LOG}`."]
    out = OUT / "REPORT.md"
    out.write_text("\n".join(L) + "\n")
    return out


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arms", nargs="+", default=[x["name"] for x in ARMS])
    sub.add_parser("report")
    a = ap.parse_args()
    if a.cmd == "report":
        print(report())
        return
    arms = [x for x in ARMS if x["name"] in a.arms]
    log.info("training-data test: %s", [x["name"] for x in arms])
    while True:
        st = load_state()
        finished = []
        for arm in arms:
            try:
                finished.append(advance(st, arm))
            except Exception:  # noqa: BLE001 - one arm's failure must not stop the rest
                log.exception("%s: stage failed; retried on the next pass", arm["name"])
                finished.append(False)
            save_state(st)
            report()
        if all(finished):
            log.info("TRAINING-DATA TEST DONE")
            report()
            return
        time.sleep(600)


if __name__ == "__main__":
    main()

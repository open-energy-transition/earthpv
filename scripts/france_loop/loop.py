"""The France improvement loop: greedy, seed-paired search over France's training data and the
fine-tuning recipe, judged on the SELECTION half of France's holdout, with the TEST half sealed
until the end. README.md states the rules; they were fixed before the first run.

    .pixi/envs/ml/bin/python scripts/france_loop/loop.py     (as unit earthpv-france-loop)
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import time
from datetime import datetime

import numpy as np
import yaml

import score as S
import variants as V
from common import (FINAL_RESERVE_H, GLINT_DIR, LOOP, ML_PY, MINE, REPO, RUNS, V28, V28_CONFIG,
                    gpu, hours_left, load_state, log, run, save_state, setup_logging,
                    wait_for_disk)

SPEC0 = {
    "data": {"ign": "none", "hardneg": 1, "glint": False, "fr_share": None},
    "train": {"init": "v28", "lr": 3e-5, "epochs": 4, "spe": 16000, "loss": "tversky",
              "alpha": 0.3, "beta": 0.7, "size_power": 0.5, "ema": 0.999, "jitter": True,
              "warmup": 100},
}
# Tried in this order, each on top of the current best spec (README, "Arms").
ARMS = [
    ("ign_roof", {"data.ign": "roof"}),
    ("ign_all", {"data.ign": "all"}),
    ("hardneg3", {"data.hardneg": 3}),
    ("fr80", {"data.fr_share": 0.8}),
    ("lr1e-4", {"train.lr": 1e-4}),
    ("budget2x", {"train.spe": 32000}),
    ("sizeweight", {"train.loss": "size_weighted_tversky"}),
    ("beta08", {"train.alpha": 0.2, "train.beta": 0.8}),
    ("epochs8", {"train.epochs": 8}),
    ("lr1e-5", {"train.lr": 1e-5}),
    ("no_jitter", {"train.jitter": False}),
    # ("glint", {"data.glint": True}) dropped 2026-11-26 on the owner's request: no glint pull,
    # no glint arm. The pull (run_glint.sh) is stopped; its 548 series stay on disk.
]
MIN_GLINT = 60          # strict-confirmed targets before the glint arm can run
MIN_DELTA = 0.005       # smallest recall gain that counts, whatever the seed noise
GUARD = -0.01           # rooftop / ground may not lose more than this
BATCH = 16              # 8 per step x 2 accumulated: one optimizer step


def _set(spec: dict, path: str, value):
    a, b = path.split(".")
    spec[a][b] = value


def apply(spec: dict, over: dict) -> dict:
    s = copy.deepcopy(spec)
    for k, v in over.items():
        _set(s, k, v)
    return s


def expected_steps(t: dict) -> int:
    return t["epochs"] * t["spe"] // BATCH


def make_config(spec: dict, seed: int, index_path: str, rd) -> dict:
    base = yaml.safe_load(V28_CONFIG.read_text())
    t = spec["train"]
    task = copy.deepcopy(base["task"])
    task["loss"] = t["loss"]
    task["tversky_args"] = {"alpha": t["alpha"], "beta": t["beta"], "gamma": 1.0}
    if t["loss"] == "size_weighted_tversky":
        task["tversky_args"]["size_power"] = t["size_power"]
    task["lr"] = t["lr"]
    steps, w = expected_steps(t), t["warmup"]
    task["scheduler"] = "SequentialLR"
    task["scheduler_hparams"] = {
        "interval": "step",
        "schedulers": {"LinearLR": {"start_factor": 0.01, "end_factor": 1.0, "total_iters": w},
                       "CosineAnnealingLR": {"T_max": steps - w, "eta_min": 1.0e-6}},
        "milestones": [w]}
    data = {"index_path": index_path, "batch_size": 8, "num_workers": 4,
            "samples_per_epoch": t["spe"]}
    if t["jitter"]:
        data["jitter"] = base["data"]["jitter"]
    return {"data": data, "task": task,
            "trainer": {"max_epochs": t["epochs"], "accumulate_grad_batches": 2},
            "seed": seed, "early_stopping": False, "ema": {"decay": t["ema"]},
            "snapshots": {"keep_last": 3}, "checkpoint_dir": str(rd), "monitor": "val/mIoU",
            "monitor_mode": "max", "resume": True, "init_from": str(V28)}


def _slim(src, dst) -> int:
    import torch

    from earthpv.infer import _allow_custom_losses
    from earthpv.train import SNAPSHOT_KEEP

    _allow_custom_losses()
    ck = torch.load(src, map_location="cpu", weights_only=False)
    step = int(ck.get("global_step", 0))
    slim = {k: ck[k] for k in SNAPSHOT_KEEP if k in ck}
    if "model_args" in slim.get("hyper_parameters", {}):
        slim["hyper_parameters"]["model_args"]["backbone_pretrained"] = False
    torch.save(slim, dst)
    return step


def train_and_score(st: dict, name: str, spec: dict, seed: int) -> dict | None:
    r = st["runs"].setdefault(name, {"spec": spec, "seed": seed, "status": "new"})
    if r["status"] == "scored":
        return r
    rd = RUNS / name
    rd.mkdir(parents=True, exist_ok=True)
    model = rd / "model.ckpt"
    if not model.exists():
        index_path, vstats = V.build(spec["data"])
        r["variant"] = vstats
        cfg = make_config(spec, seed, index_path, rd)
        (rd / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
        want = expected_steps(spec["train"])
        for attempt in range(3):
            wait_for_disk()
            r.update(status="training", started=r.get("started") or f"{datetime.now():%F %T}")
            save_state(st)
            t0 = time.time()
            with gpu(f"train {name}"):
                rc = run([ML_PY, REPO / "scripts/france_loop/train_wrap.py", rd / "config.yaml"],
                         rd / "train.log")
            r["train_min"] = round(r.get("train_min", 0) + (time.time() - t0) / 60, 1)
            last = rd / "last.ckpt"
            step = _slim(last, model) if last.exists() else 0
            if step >= want * 0.98:
                break
            model.unlink(missing_ok=True)
            log.warning("%s: rc=%s, %d of %d steps; attempt %d resumes", name, rc, step, want,
                        attempt + 1)
        else:
            r["status"] = "failed"
            save_state(st)
            return None
        for f in rd.glob("*.ckpt"):
            if f.name != "model.ckpt":
                f.unlink()
    with gpu(f"score {name}"):
        p = S.probs(name, model, "sel")
    ev = S.evaluate(p, "sel")
    S.save_det(name, "sel", ev)
    r.update(status="scored", eval=S.strip(ev), finished=f"{datetime.now():%F %T}")
    save_state(st)
    e = ev["standard"]
    log.info("%s: thr %.4f  recall all %.4f  rooftop %.4f  ground %.4f  (%.0f min)", name,
             e["thr"], e["recall"]["all"], e["recall"]["rooftop_400_5000"],
             e["recall"]["ground_ge400"], r.get("train_min", 0))
    return r


def _rec(st, name, kind="standard", sub="all") -> float:
    return st["runs"][name]["eval"][kind]["recall"][sub]


def compare(st: dict, arm_runs: list[str], ctl_runs: list[str], data_arm: bool) -> dict:
    """Seed-paired deltas, arm minus control (README, "Decision rule")."""
    out = {}
    for kind in ("standard", "roof_ignore"):
        d = {s: [round(_rec(st, a, kind, s) - _rec(st, c, kind, s), 4)
                 for a, c in zip(arm_runs, ctl_runs)] for s in S.SUBSETS}
        out[kind] = {s: {"per_seed": v, "mean": round(float(np.mean(v)), 4)} for s, v in d.items()}
    # pooled McNemar over the seeds (installations x seeds)
    a = np.concatenate([S.det(n, "sel") for n in arm_runs])
    c = np.concatenate([S.det(n, "sel") for n in ctl_runs])
    out["mcnemar"] = S.mcnemar(a, c)
    delta = max(MIN_DELTA, st.get("noise", 0.0))
    sd, fd = out["standard"], out["roof_ignore"]
    k = len(arm_runs)
    pos_needed = k if k <= 2 else k - 1

    def reached(kind):  # a run that cannot reach the target precision cannot be compared
        return all(st["runs"][n]["eval"][kind]["reached"] for n in arm_runs)

    def passes(m, kind="standard"):
        return (reached(kind) and m["all"]["mean"] >= (delta if k <= 2 else 0.8 * delta)
                and sum(x > 0 for x in m["all"]["per_seed"]) >= pos_needed
                and m["rooftop_400_5000"]["mean"] >= GUARD and m["ground_ge400"]["mean"] >= GUARD)

    fire_a = np.mean([st["runs"][n]["eval"]["roof_ignore"]["roof_firing"] for n in arm_runs])
    fire_c = np.mean([st["runs"][n]["eval"]["roof_ignore"]["roof_firing"] for n in ctl_runs])
    fair_ok = (data_arm and passes(fd, "roof_ignore") and sd["all"]["mean"] >= -0.003
               and fire_a <= 1.3 * max(fire_c, 1e-6))
    out["accept"] = bool(passes(sd) or fair_ok)
    out["via"] = "standard" if passes(sd) else ("roof_ignore" if fair_ok else None)
    m = sd["all"]["mean"]
    out["borderline"] = bool(not out["accept"] and k <= 2 and (
        m >= delta / 2 or (data_arm and fd["all"]["mean"] >= delta / 2)))
    out["delta_rule"] = delta
    out["reached"] = {kd: reached(kd) for kd in ("standard", "roof_ignore")}
    return out


def rescore_old(st: dict) -> None:
    """Re-score every kept run whose probabilities sit in the old float16 cache (2026-11-26 fix:
    saturating models could not be matched in float16), then the seed noise from the control."""
    for name, r in st["runs"].items():
        model = RUNS / name / "model.ckpt"
        if r.get("status") != "scored" or not model.exists() or (S.PROBS / name / S.FMT).exists():
            continue
        old = r["eval"]["standard"]
        with gpu(f"rescore {name}"):
            p = S.probs(name, model, "sel")
        ev = S.evaluate(p, "sel")
        S.save_det(name, "sel", ev)
        r["eval_fp16"] = {"standard": {k: old[k] for k in ("thr", "reached", "precision", "recall")}}
        r["eval"] = S.strip(ev)
        e = ev["standard"]
        log.info("rescored %s (fp32): thr %.7f reached %s recall all %.4f (fp16: %.4f at %s)",
                 name, e["thr"], e["reached"], e["recall"]["all"], old["recall"]["all"], old["thr"])
        save_state(st)
    c = st.get("control_runs", [])
    if len(c) >= 2 and all((S.PROBS / n / S.FMT).exists() for n in c[:2]):
        st["noise"] = round(abs(_rec(st, c[0]) - _rec(st, c[1])), 4)
        log.info("seed noise after rescoring: %.4f", st["noise"])
        save_state(st)


def cleanup(st: dict) -> None:
    """Keep weights only for the current best's runs and the control's; probabilities stay."""
    keep = set(st["best_runs"]) | set(st["control_runs"])
    for name, r in st["runs"].items():
        rd = RUNS / name
        if name in keep or not rd.exists():
            continue
        (S.PROBS / name / "sel.npy").unlink(missing_ok=True)  # det arrays + eval json stay
        for f in list(rd.glob("*.ckpt")) + [rd / "snapshots"]:
            if f.is_dir():
                shutil.rmtree(f, ignore_errors=True)
            elif f.exists():
                f.unlink()


def glint_refresh(st: dict, force: bool = False) -> dict:
    if not (GLINT_DIR / "targets.parquet").exists():
        return {}
    if not force and time.time() - st.get("glint_t", 0) < 3 * 3600:
        return st.get("glint", {})
    rc = run([REPO / ".pixi/envs/default/bin/python", REPO / "scripts/glint_pose_survey.py",
              "analyze", "--name", "france_loop"], LOOP / "glint_analyze.log")
    if rc == 0:
        st["glint"] = V.glint_status()
        st["glint_t"] = time.time()
        log.info("glint: %s", st["glint"])
        save_state(st)
    return st.get("glint", {})


def run_seeds(st, prefix, spec, seeds) -> list[str] | None:
    names = []
    for s in seeds:
        # a run of this exact spec and seed already exists (e.g. before a restart that changed
        # the queue order): reuse it, never retrain it under a new name
        n = next((k for k, r in st["runs"].items() if r.get("spec") == spec
                  and r.get("seed") == s and r.get("status") != "failed"), f"{prefix}_s{s}")
        if train_and_score(st, n, spec, s) is None:
            return None
        names.append(n)
    return names


def est_arm_hours(st, spec, n=2) -> float:
    mins = [r.get("train_min", 40) for r in st["runs"].values() if r.get("train_min")]
    per = (np.median(mins) if mins else 40) / 60
    return n * per * spec["train"]["epochs"] * spec["train"]["spe"] / (4 * 16000) + 0.1 * n


def main() -> None:
    setup_logging()
    import logging
    logging.getLogger("rasterio").setLevel(logging.WARNING)
    st = load_state()
    st.setdefault("runs", {})
    st.setdefault("arms", [])
    st.setdefault("started", f"{datetime.now():%F %T}")
    if not (MINE / "blobs.parquet").exists():
        raise SystemExit("run prep.py mine first")
    if S.cached("v28", "sel") is None:  # no lock just to read a cache (keeps the queue place)
        with gpu("v28 baseline on sel"):
            S.probs("v28", V28, "sel")
    S.save_det("v28", "sel", S.evaluate(S.probs("v28", V28, "sel"), "sel"))
    rescore_old(st)
    for a in st["arms"]:  # the accepted arms whose runs were rescored: does the decision hold?
        if a.get("accept") and all((S.PROBS / n / S.FMT).exists() for n in a["runs"]):
            c = compare(st, a["runs"], a["vs"], any(k.startswith("data.") for k in a["over"]))
            log.info("recheck ARM %s after rescoring: %s, standard mean %+.4f %s, reached %s",
                     a["arm"], "holds" if c["accept"] else "WOULD NOW FAIL",
                     c["standard"]["all"]["mean"], c["standard"]["all"]["per_seed"], c["reached"])

    # ---- control: v28 fine-tuned on its own corpus, two seeds -> the seed noise
    if "control_runs" not in st:
        names = run_seeds(st, "ctl", SPEC0, (1, 2))
        if names is None:
            raise SystemExit("control failed")
        st["control_runs"] = st["best_runs"] = names
        st["best_spec"] = SPEC0
        st["noise"] = round(abs(_rec(st, names[0]) - _rec(st, names[1])), 4)
        v28 = json.loads((S.PROBS / "v28" / "eval_sel.json").read_text())
        log.info("control vs v28 (recall all): %s vs %.4f; seed noise %.4f",
                 [_rec(st, n) for n in names], v28["standard"]["recall"]["all"], st["noise"])
        save_state(st)

    queue = [a for a in ARMS if a[0] not in {x["arm"] for x in st["arms"]}]
    deferrals: dict = st.setdefault("deferrals", {})
    while queue:
        arm, over = queue.pop(0)
        spec = apply(st["best_spec"], over)
        if spec == st["best_spec"]:
            st["arms"].append({"arm": arm, "skipped": "already the best spec"})
            save_state(st)
            continue
        if hours_left() - FINAL_RESERVE_H < est_arm_hours(st, spec):
            log.info("no time left for %s (%.1f h left)", arm, hours_left())
            break
        if arm == "glint":
            g = glint_refresh(st, force=True)
            if g.get("confirmed", 0) < MIN_GLINT:
                deferrals[arm] = deferrals.get(arm, 0) + 1
                if deferrals[arm] <= 3 and queue:
                    log.info("glint: %d confirmed (< %d); deferred", g.get("confirmed", 0),
                             MIN_GLINT)
                    queue.insert(min(2, len(queue)), (arm, over))
                    save_state(st)
                    continue
                if g.get("confirmed", 0) == 0:
                    st["arms"].append({"arm": arm, "skipped": "no glint confirmations"})
                    save_state(st)
                    continue
        data_arm = any(k.startswith("data.") for k in over)
        if data_arm:
            _, vs = V.build(spec["data"])
            _, vb = V.build(st["best_spec"]["data"])
            same = all(vs.get(k) == vb.get(k) for k in
                       ("ignored", "confirmed", "masks_changed", "new_chips", "fr_share"))
            if same and (arm != "hardneg3" or vs.get("hardneg_chips", 0) == 0):
                st["arms"].append({"arm": arm, "skipped": "variant identical to the best's"})
                save_state(st)
                continue
        names = run_seeds(st, f"a{len(st['arms']):02d}_{arm}", spec, (1, 2))
        if names is None:
            st["arms"].append({"arm": arm, "failed": True})
            save_state(st)
            continue
        ctl = st["best_runs"][:2]
        cmp = compare(st, names, ctl, data_arm)
        if cmp["borderline"] and hours_left() - FINAL_RESERVE_H > est_arm_hours(st, spec, 2):
            log.info("%s borderline (mean %.4f): a third seed for it and the control", arm,
                     cmp["standard"]["all"]["mean"])
            n3 = run_seeds(st, f"a{len(st['arms']):02d}_{arm}", spec, (3,))
            c3 = (st["best_runs"][2:3] or run_seeds(
                st, st["best_runs"][0].rsplit("_s", 1)[0], st["best_spec"], (3,)))
            if n3 and c3:
                if len(st["best_runs"]) < 3:
                    st["best_runs"] = st["best_runs"] + c3
                names, ctl = names + n3, ctl + c3
                cmp = compare(st, names, ctl, data_arm)
        rec = {"arm": arm, "over": over, "runs": names, "vs": ctl, **cmp,
               "at": f"{datetime.now():%F %T}"}
        st["arms"].append(rec)
        log.info("ARM %s: %s (standard mean %+.4f %s, roof_ignore mean %+.4f, McNemar %s)",
                 arm, "ACCEPTED via " + cmp["via"] if cmp["accept"] else "rejected",
                 cmp["standard"]["all"]["mean"], cmp["standard"]["all"]["per_seed"],
                 cmp["roof_ignore"]["all"]["mean"], cmp["mcnemar"])
        if cmp["accept"]:
            st["best_spec"], st["best_runs"] = spec, names
        cleanup(st)
        save_state(st)

    # ---- spare time: more seeds of the best (ensemble material, a firmer final estimate)
    seed = 3
    while hours_left() - FINAL_RESERVE_H > est_arm_hours(st, st["best_spec"], 1):
        prefix = st["best_runs"][0].rsplit("_s", 1)[0]
        if f"{prefix}_s{seed}" not in st["best_runs"]:
            n = run_seeds(st, prefix, st["best_spec"], (seed,))
            if n:
                st["best_runs"] = st["best_runs"] + n
                save_state(st)
        seed += 1
        if seed > 6:
            break
    subprocess.run([ML_PY, REPO / "scripts/france_loop/final.py"], cwd=REPO)


if __name__ == "__main__":
    main()

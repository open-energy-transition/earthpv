"""Recipe test (README.md): France's fine-tune recipe against the localized ResNet-50 in the next
European countries. Nothing here changes what run_country_compute.sh trains or ships.

    rt.py run       work through COUNTRIES as their chains make chips and pick a model (resumable)
    rt.py report    data/recipe_test/REPORT.md from state.json
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import fcntl
import json
import logging
import os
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

OUT = REPO / "data" / "recipe_test"  # -> /run/media/tobi/moreaidata/earthpv/recipe_test
STATE = OUT / "state.json"
LOG = OUT / "run.log"
V28 = REPO / "data/models/v28_resnet50_south_africa/last.ckpt"
V28_CONFIG = REPO / "configs/terramind_pv_v28_resnet50_south_africa.yaml"
ML_PY = REPO / ".pixi/envs/ml/bin/python"
PY = REPO / ".pixi/envs/default/bin/python"
GPU_LOCK = REPO / "data/.gpu.lock"
PREP = REPO / "data/fair_score/prep"
SCAN = REPO / "data/sheet_scan"

COUNTRIES = ["hungary", "slovenia", "slovakia", "croatia", "greece", "bulgaria", "romania"]
SEEDS = (1, 2)
TRAIN = dict(lr=3e-5, epochs=4, spe=16000, alpha=0.3, beta=0.7, size_power=0.5, ema=0.999,
             warmup=100)
BATCH = 16  # 8 per step x accumulate 2
ARMS = {"control": dict(loss="tversky", hardneg=1.0),
        "candidate": dict(loss="size_weighted_tversky", hardneg=3.0)}
CELLS_N, CELLS_SEED = 100, 20261128
CURVE_GRID = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.96, 0.97, 0.98,
              0.99]  # sheet_scan.CURVE_GRID
MIN_FREE_GB = 5.0
MIN_INST = 50
BASE_THR = 0.3
GRID = np.unique(np.concatenate([
    np.round(np.geomspace(1e-4, 0.95, 80), 6), np.round(np.linspace(0.95, 0.9995, 60), 6),
    1 - np.geomspace(5e-4, 1e-7, 40), [0.3, 0.5]]))  # France loop scorer: saturating models
SUBSETS = {
    "all": lambda d: np.ones(len(d), bool),
    "rooftop_400_5000": lambda d: ((d.placement == "rooftop") & (d.area_m2 >= 400)
                                   & (d.area_m2 < 5000)).to_numpy(),
    "ground_ge400": lambda d: ((d.placement == "ground") & (d.area_m2 >= 400)).to_numpy(),
}

log = logging.getLogger("recipe_test")


# --------------------------------------------------------------------------- plumbing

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


def wait_for_disk() -> None:
    while (f := shutil.disk_usage(OUT.resolve()).free / 1e9) < MIN_FREE_GB:
        log.warning("only %.1f GB free under %s (< %.0f): waiting 15 min", f, OUT.resolve(),
                    MIN_FREE_GB)
        time.sleep(900)


def run(cmd: list, logfile: Path) -> int:
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "a") as lf:
        lf.write(f"\n# {datetime.now():%F %T} {' '.join(map(str, cmd))}\n")
        lf.flush()
        p = subprocess.Popen([str(c) for c in cmd], cwd=REPO, stdout=lf, stderr=subprocess.STDOUT)
        try:
            return p.wait()
        except BaseException:
            p.terminate()
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()
            raise


def _proc_start(p: Path) -> float:
    btime = next(int(x.split()[1]) for x in Path("/proc/stat").read_text().splitlines()
                 if x.startswith("btime"))
    fields = (p / "stat").read_text().rsplit(")", 1)[1].split()
    return btime + int(fields[19]) / os.sysconf("SC_CLK_TCK")


def _waiting_flocks(before: float | None = None) -> list[int]:
    """Processes blocked in `flock data/.gpu.lock` (no child yet); with `before`, only those
    that began waiting earlier (first come, first served)."""
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            if (p / "comm").read_text().strip() != "flock":
                continue
            if b"gpu.lock" not in (p / "cmdline").read_bytes():
                continue
            children = (p / "task" / p.name / "children").read_text().split()
            if children or (before is not None and _proc_start(p) >= before):
                continue
        except (OSError, StopIteration, IndexError, ValueError):
            continue
        out.append(int(p.name))
    return out


def _foreign_gpu_mb() -> int:
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=used_memory",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=60)
        return max([int(x) for x in r.stdout.split() if x.strip().isdigit()] or [0])
    except Exception:  # noqa: BLE001
        return 0


@contextlib.contextmanager
def gpu(what: str):
    """data/.gpu.lock as the France loop takes it: never ahead of a job already waiting when this
    one began, never beside a foreign process holding more than 1 GB of GPU memory."""
    since = OUT / "gpu_wait_since"
    try:
        t0 = float(since.read_text())
    except (OSError, ValueError):
        t0 = time.time()
        since.write_text(str(t0))
    last_note = 0.0
    with open(GPU_LOCK, "a") as fh:
        while True:
            earlier = _waiting_flocks(before=t0)
            why = f"yielding to earlier waiting flock {earlier}" if earlier else None
            if why is None:
                if _waiting_flocks():
                    fcntl.flock(fh, fcntl.LOCK_EX)
                    got = True
                else:
                    try:
                        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        got = True
                    except BlockingIOError:
                        got, why = False, "lock held by another job"
                if got:
                    if _foreign_gpu_mb() > 1024:
                        fcntl.flock(fh, fcntl.LOCK_UN)
                        why = "a foreign process holds > 1 GB of GPU memory"
                    else:
                        break
            if time.time() - last_note > 1800:
                log.info("GPU wait for %s: %s (%.0f min so far)", what, why,
                         (time.time() - t0) / 60)
                last_note = time.time()
            time.sleep(60)
        since.unlink(missing_ok=True)
        if (waited := (time.time() - t0) / 60) > 2:
            log.info("GPU taken for %s after %.0f min", what, waited)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def iso3(aoi: str) -> str:
    cfg = yaml.safe_load((REPO / "configs/aoi.yaml").read_text())
    blocks = cfg.get("aois", cfg)
    return blocks[aoi]["division"]["iso3"]


def marker(aoi: str, name: str) -> Path:
    return REPO / "data" / f"{aoi}_pipeline_markers" / name


def local_ckpt(aoi: str) -> str | None:
    m = marker(aoi, "pick")
    if not m.exists() or not m.read_text().strip():
        return None
    return m.read_text().splitlines()[0].strip()


# --------------------------------------------------------------------------- inference + score

def predict(ckpt, image_paths: list[str]):
    """float32 PV probability per chip, as fair_score/evaluate compute it."""
    import rasterio
    import torch
    from torch.utils.data import DataLoader, Dataset

    from earthpv.infer import load_model

    class DS(Dataset):
        def __len__(self):
            return len(image_paths)

        def __getitem__(self, i):
            with rasterio.open(image_paths[i]) as s:
                return torch.from_numpy(s.read().astype("float32") / 10000.0)

    task, device, _ = load_model(Path(ckpt), task_type="segmentation")
    for x in DataLoader(DS(), batch_size=16, num_workers=4):
        x = x.to(device)
        with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
            out = task(x)
            logits = out.output if hasattr(out, "output") else out
            p = torch.softmax(logits.float(), 1)[:, 1]
        yield from p.float().cpu().numpy()
    del task
    torch.cuda.empty_cache()


_HOLD: dict = {}


def holdout(aoi: str) -> dict:
    if aoi not in _HOLD:
        d = PREP / aoi
        idx = pd.read_parquet(REPO / "data" / "chips" / aoi / "index.parquet")
        val = idx[idx.split == "val"].reset_index(drop=True)
        assert json.loads((d / "chip_ids.json").read_text()) == val.chip_id.tolist(), \
            f"{aoi}: fair_score prep order != val chips"
        m = np.load(d / "masks.npy")
        r = np.load(d / "roofs.npz")
        roof = np.unpackbits(r["roof"], axis=-1, count=tuple(r["shape"])[-1]).astype(bool)
        valid, pos = m != -1, m == 1
        neg = valid & ~pos
        _HOLD[aoi] = dict(chips=val, inst=pd.read_parquet(d / "installations.parquet"),
                          cats={"pos": pos, "neg_off": neg & ~roof, "neg_roof": neg & roof})
    return _HOLD[aoi]


def probs(aoi: str, name: str, ckpt) -> np.ndarray:
    out = OUT / aoi / "probs" / f"{name}.npy"
    if out.exists():
        return np.load(out)
    h = holdout(aoi)
    with gpu(f"{aoi} score {name}"):
        p = np.stack(list(predict(ckpt, h["chips"].image.tolist()))).astype("float32")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.save(out.with_suffix(".tmp.npy"), p)
    out.with_suffix(".tmp.npy").rename(out)
    (out.parent / f"{name}.ckpt.txt").write_text(str(ckpt))
    return p


def _curve(aoi: str, p: np.ndarray) -> pd.DataFrame:
    c = holdout(aoi)["cats"]

    def counts(mask):
        s = np.sort(p[mask])
        return len(s) - np.searchsorted(s, GRID, side="left")

    n = {k: counts(m) for k, m in c.items()}
    df = pd.DataFrame({"thr": GRID, "tp": n["pos"], "fp_off": n["neg_off"],
                       "fp_roof": n["neg_roof"]})
    df["standard"] = df.tp / (df.tp + df.fp_off + df.fp_roof).clip(lower=1)
    df["roof_ignore"] = df.tp / (df.tp + df.fp_off).clip(lower=1)
    df["roof_firing"] = df.fp_roof / max(int(c["neg_roof"].sum()), 1)
    return df


def evaluate(aoi: str, p: np.ndarray, base: np.ndarray) -> dict:
    """Each model at the lowest threshold reaching v28's pooled precision at 0.3."""
    h = holdout(aoi)
    bc = _curve(aoi, base)
    b3 = bc.iloc[(bc.thr - BASE_THR).abs().argmin()]
    cv = _curve(aoi, p)
    flat = p.reshape(len(p), -1)
    mp = np.array([flat[c, px].max() for c, px in zip(h["inst"].chip, h["inst"].px)], "float32")
    res = {"maxprob": mp}
    for kind in ("standard", "roof_ignore"):
        ok = cv[cv[kind] >= float(b3[kind])]
        row = ok.iloc[0] if len(ok) else cv.iloc[-1]
        det = mp >= float(row.thr)
        res[kind] = dict(thr=float(row.thr), reached=bool(len(ok)),
                         precision=round(float(row[kind]), 4),
                         roof_firing=round(float(row.roof_firing), 5),
                         recall={s: round(float(det[f(h["inst"])].mean()), 4)
                                 if f(h["inst"]).any() else None for s, f in SUBSETS.items()},
                         det=det)
    return res


def mcnemar(a: np.ndarray, b: np.ndarray) -> dict:
    from scipy.stats import binomtest

    x, y = int((a & ~b).sum()), int((~a & b).sum())
    return dict(only_new=x, only_base=y,
                p=round(float(binomtest(x, x + y, 0.5).pvalue), 4) if x + y else 1.0)


# --------------------------------------------------------------------------- steps

def step_prep(aoi: str) -> None:
    if (PREP / aoi / "done").exists():
        return
    log.info("%s: fair_score prep (holdout masks, roofs, installations)", aoi)
    import fair_score

    # fair_score's own ISO3 table predates the European AOIs; add the AOI's from aoi.yaml here
    # rather than editing the shared script
    fair_score.ISO3.setdefault(aoi, iso3(aoi))
    fair_score.cmd_prep(argparse.Namespace(aois=[aoi], force=False))
    if not (PREP / aoi / "done").exists():
        raise RuntimeError(f"{aoi}: fair_score prep wrote no done marker")


def step_mine(aoi: str) -> Path:
    """v28 over the country's training chips: confident blobs (p >= 0.5, >= 4 px) touching no
    label or ignore pixel, with their share on a VIDA footprint (France loop's `mine`)."""
    out = OUT / aoi / "mine" / "blobs.parquet"
    if out.exists():
        return out
    import geopandas as gpd
    import rasterio
    import rasterio.features
    from scipy import ndimage
    from shapely.geometry import shape as shp_shape
    from shapely.ops import unary_union

    from earthpv.buildings import fetch_vida_near

    idx = pd.read_parquet(REPO / "data" / "chips" / aoi / "index.parquet")
    tr = idx[idx.split == "train"].reset_index(drop=True)
    four = ndimage.generate_binary_structure(2, 1)
    rows = []
    with gpu(f"{aoi} mine v28 over {len(tr)} training chips"):
        for i, prob in enumerate(predict(V28, tr.image.tolist())):
            c = tr.iloc[i]
            with rasterio.open(c["mask"]) as s:
                mask, t, crs = s.read(1), s.transform, s.crs
            lab, n = ndimage.label(prob >= 0.5, structure=four)
            touched = ndimage.binary_dilation(mask != 0, structure=four)
            for k in range(1, n + 1):
                comp = lab == k
                if comp.sum() < 4 or (comp & touched).any():
                    continue
                geoms = [shp_shape(g) for g, v in rasterio.features.shapes(
                    comp.astype("uint8"), mask=comp, transform=t, connectivity=4) if v == 1]
                rows.append(dict(chip_id=c.chip_id, k=k, n_px=int(comp.sum()),
                                 meanprob=float(prob[comp].mean()), crs=str(crs),
                                 geometry=unary_union(geoms)))
    out.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        pd.DataFrame(columns=["chip_id", "k", "n_px", "meanprob", "on_roof"]).to_parquet(out)
        log.info("%s: mine found no unlabelled blobs in %d chips", aoi, len(tr))
        return out
    b = pd.DataFrame(rows)
    parts = [gpd.GeoDataFrame(g, geometry="geometry", crs=crs).to_crs(4326)
             for crs, g in b.groupby("crs")]
    b = gpd.GeoDataFrame(pd.concat(parts).sort_index(), geometry="geometry", crs=4326)
    bld = fetch_vida_near(b.geometry, iso3(aoi), buffer_m=0.0, progress=False)
    utm = b.estimate_utm_crs()
    bl = gpd.GeoDataFrame(geometry=bld.geometry, crs=bld.crs or 4326).to_crs(utm)
    bb = b.to_crs(utm)
    share = np.zeros(len(bb))
    for j, g in enumerate(bb.geometry):
        cand = bl.geometry.iloc[bl.sindex.query(g, predicate="intersects")]
        if len(cand):
            share[j] = cand.intersection(g).area.sum() / max(g.area, 1.0)
    b["on_roof"] = np.clip(share, 0, 1) >= 0.3
    b.drop(columns=["crs"]).to_parquet(out)
    log.info("%s: mined %d unlabelled blobs in %d training chips (%d on a roof)", aoi, len(b),
             len(tr), int(b.on_roof.sum()))
    return out


def step_variant(aoi: str, arm: str, st: dict) -> Path:
    out = OUT / aoi / "variants" / f"{arm}.parquet"
    if out.exists():
        return out
    idx = pd.read_parquet(REPO / "data" / "chips" / f"combined_{aoi}" / "index.parquet")
    idx.loc[(idx.aoi != aoi) & (idx.split == "val"), "split"] = "val_other"
    stats = {"train_rows": int((idx.split == "train").sum()),
             "country_train_rows": int(((idx.split == "train") & (idx.aoi == aoi)).sum())}
    k = ARMS[arm]["hardneg"]
    if k != 1:
        b = pd.read_parquet(OUT / aoi / "mine" / "blobs.parquet")
        off = b[~b.on_roof.astype(bool)] if len(b) else b
        hn = set(off[off.meanprob < off.meanprob.median()].chip_id) if len(off) else set()
        idx["weight"] = 1.0
        sel = (idx.split == "train") & (idx.aoi == aoi) & idx.chip_id.isin(hn)
        idx.loc[sel, "weight"] *= k
        stats.update(hardneg_chips=len(hn), hardneg_rows=int(sel.sum()))
    out.parent.mkdir(parents=True, exist_ok=True)
    idx.to_parquet(out)
    st.setdefault("variants", {})[arm] = stats
    log.info("%s: variant %s %s", aoi, arm, stats)
    return out


def make_config(arm: str, seed: int, index_path: Path, rd: Path) -> dict:
    base = yaml.safe_load(V28_CONFIG.read_text())
    t = TRAIN
    task = copy.deepcopy(base["task"])
    task["loss"] = ARMS[arm]["loss"]
    task["tversky_args"] = {"alpha": t["alpha"], "beta": t["beta"], "gamma": 1.0}
    if task["loss"] == "size_weighted_tversky":
        task["tversky_args"]["size_power"] = t["size_power"]
    task["lr"] = t["lr"]
    steps, w = t["epochs"] * t["spe"] // BATCH, t["warmup"]
    task["scheduler"] = "SequentialLR"
    task["scheduler_hparams"] = {
        "interval": "step",
        "schedulers": {"LinearLR": {"start_factor": 0.01, "end_factor": 1.0, "total_iters": w},
                       "CosineAnnealingLR": {"T_max": steps - w, "eta_min": 1.0e-6}},
        "milestones": [w]}
    data = {"index_path": str(index_path), "batch_size": 8, "num_workers": 4,
            "samples_per_epoch": t["spe"], "jitter": base["data"]["jitter"]}
    return {"data": data, "task": task,
            "trainer": {"max_epochs": t["epochs"], "accumulate_grad_batches": 2},
            "seed": seed, "early_stopping": False, "ema": {"decay": t["ema"]},
            "checkpoint_dir": str(rd), "monitor": "val/mIoU", "monitor_mode": "max",
            "resume": True, "init_from": str(V28)}


def _slim(src: Path, dst: Path) -> int:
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


def step_train(aoi: str, arm: str, seed: int, st: dict) -> Path | None:
    name = f"{arm}_s{seed}"
    rd = OUT / aoi / "runs" / name
    model = rd / "model.ckpt"
    r = st.setdefault("runs", {}).setdefault(name, {"status": "new"})
    if model.exists():
        return model
    rd.mkdir(parents=True, exist_ok=True)
    cfg = make_config(arm, seed, step_variant(aoi, arm, st), rd)
    (rd / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    want = TRAIN["epochs"] * TRAIN["spe"] // BATCH
    for attempt in range(3):
        wait_for_disk()
        t0 = time.time()
        with gpu(f"{aoi} train {name}"):
            rc = run([ML_PY, "-m", "earthpv.cli", "train", "--config", rd / "config.yaml"],
                     rd / "train.log")
        r["train_min"] = round(r.get("train_min", 0) + (time.time() - t0) / 60, 1)
        last = rd / "last.ckpt"
        step = _slim(last, model) if last.exists() else 0
        if step >= want * 0.98:
            break
        model.unlink(missing_ok=True)
        log.warning("%s %s: rc=%s, %d of %d steps; attempt %d resumes", aoi, name, rc, step,
                    want, attempt + 1)
    else:
        r["status"] = "failed"
        return None
    for f in rd.rglob("*.ckpt"):
        if f != model:
            f.unlink()
    r["status"] = "trained"
    log.info("%s: trained %s in %.0f min", aoi, name, r["train_min"])
    return model


def step_cells(aoi: str, models: dict[str, str], thr: dict[str, float], st: dict) -> dict | None:
    """Unmapped objects over a seeded random sample of the country's composited cells."""
    d = OUT / aoi / "cells"
    cf = d / "cells.txt"
    if not cf.exists():
        comp = REPO / "data" / "composites" / aoi / "composites"
        have = sorted({p.parent.name for p in comp.glob("*/composite_0.tif")})
        if not have:
            return None
        rng = np.random.default_rng(CELLS_SEED)
        pick = sorted(rng.choice(have, size=min(CELLS_N, len(have)), replace=False).tolist())
        d.mkdir(parents=True, exist_ok=True)
        cf.write_text("\n".join(pick))
    cells = cf.read_text().split()
    dirs = {}
    for name, ckpt in models.items():
        out = d / name
        pdir = out / aoi / "prob"
        if not all((pdir / f"{c}.tif").exists() for c in cells):
            wait_for_disk()
            with gpu(f"{aoi} whole cells {name}"):
                run([ML_PY, "-m", "earthpv.cli", "infer", "--aoi", aoi, "--checkpoint", ckpt,
                     "--out-dir", out, "--tiles", ",".join(cells)], d / f"infer_{name}.log")
        dirs[name] = pdir
    present = [c for c in cells if all((p / f"{c}.tif").exists() for p in dirs.values())]
    if len(present) < len(cells):
        log.warning("%s: %d of %d cells lack a raster for some model; scanning the rest", aoi,
                    len(cells) - len(present), len(cells))
    (d / "cells_present.txt").write_text("\n".join(present))
    snap = {m: min(CURVE_GRID, key=lambda x: abs(x - t)) for m, t in thr.items()}
    (SCAN / aoi).mkdir(parents=True, exist_ok=True)  # sheet_scan writes there, never creates it
    specs = [f"rt_{m}={dirs[m]}" for m in models]
    paired = [f"rt_local@{snap['local']}"] + [f"rt_{m}@{snap[m]}" for m in models if m != "local"]
    rc = run([PY, REPO / "scripts/sheet_scan.py", "curve", "--aoi", aoi, "--cells-file",
              d / "cells_present.txt", *sum((["--model", s] for s in specs), []), "--paired",
              *paired], d / "curve.log")
    tag = "_".join(f"rt_{m}" for m in models)
    csv = SCAN / aoi / f"curve_{tag}.csv"
    if rc or not csv.exists():
        raise RuntimeError(f"{aoi}: sheet_scan curve failed (rc={rc}), see {d / 'curve.log'}")
    cur = pd.read_csv(csv)
    res = {"cells": len(present), "thr_snapped": snap, "unmapped_per_1000km2": {},
           "unmapped_per_1000km2_at_0.3": {}}
    for m in models:
        rows = cur[cur.model == f"rt_{m}"]
        for key, t in (("unmapped_per_1000km2", snap[m]), ("unmapped_per_1000km2_at_0.3", 0.3)):
            r = rows.iloc[(rows.thr - t).abs().argmin()]
            res[key][m] = round(float(r.unmapped_objects_per_1000km2), 2)
    # the curve CSV and its installations file keep everything the decision reads; the rasters
    # (~1 MB a cell and model) are freed for the next country
    for name in models:
        shutil.rmtree(d / name, ignore_errors=True)
    return res


# --------------------------------------------------------------------------- per country

def country(st: dict, aoi: str) -> bool:
    """Advance one country as far as its chain allows; True when finished."""
    cs = st.setdefault("countries", {}).setdefault(aoi, {"status": "waiting for chips"})
    if cs.get("status") == "done":
        return True
    if not marker(aoi, "merge").exists():
        return False
    if cs["status"] == "waiting for chips":
        cs["status"] = "running"
        cs["started"] = f"{datetime.now():%F %T}"
        log.info("%s: chips merged, starting", aoi)
    step_prep(aoi)
    step_mine(aoi)
    models = {"v28": str(V28)}
    for seed in SEEDS:
        for arm in ARMS:
            m = step_train(aoi, arm, seed, cs)
            save_state(st)
            if m is None:
                cs["status"] = f"failed: {arm}_s{seed} did not train"
                return True
            models[f"{arm}_s{seed}"] = str(m)
    loc = local_ckpt(aoi)
    if loc is None:
        cs["status"] = "waiting for the chain's pick"
        return False
    models["local"] = loc
    base = probs(aoi, "v28", V28)
    ev = {m: evaluate(aoi, probs(aoi, m, ck), base) for m, ck in models.items()}
    inst = holdout(aoi)["inst"]
    cs["holdout"] = {"chips": len(holdout(aoi)["chips"]), "installations": len(inst),
                     **{f"n_{s}": int(f(inst).sum()) for s, f in SUBSETS.items()}}
    cs["eval"] = {m: {k: {kk: vv for kk, vv in e[k].items() if kk != "det"}
                      for k in ("standard", "roof_ignore")} for m, e in ev.items()}
    b = ev["v28"]["standard"]["det"]
    cs["mcnemar_vs_v28"] = {m: mcnemar(e["standard"]["det"], b) for m, e in ev.items() if m != "v28"}
    loc_det = ev["local"]["standard"]["det"]
    cs["mcnemar_vs_local"] = {m: mcnemar(ev[m]["standard"]["det"], loc_det)
                              for m in ev if m.startswith("candidate")}
    cs["mcnemar_cand_vs_ctrl"] = {f"s{s}": mcnemar(ev[f"candidate_s{s}"]["standard"]["det"],
                                                   ev[f"control_s{s}"]["standard"]["det"])
                                  for s in SEEDS}
    save_state(st)
    if "cells" not in cs:
        thr = {"v28": BASE_THR, "local": ev["local"]["standard"]["thr"],
               "control_s1": ev["control_s1"]["standard"]["thr"],
               "candidate_s1": ev["candidate_s1"]["standard"]["thr"]}
        cm = {k: models[k] for k in ("v28", "local", "control_s1", "candidate_s1")}
        res = step_cells(aoi, cm, thr, cs)
        if res is None:
            cs["status"] = "waiting for composites"
            return False
        cs["cells"] = res
    cs["decision"] = decide(cs)
    cs["status"] = "done"
    cs["finished"] = f"{datetime.now():%F %T}"
    save_state(st)
    log.info("%s: DONE %s", aoi, json.dumps(cs["decision"]))
    return True


def decide(cs: dict) -> dict:
    e = cs["eval"]

    def rec(m, s="all"):
        return e[m]["standard"]["recall"][s]

    d_all = [rec(f"candidate_s{s}") - rec(f"control_s{s}") for s in SEEDS]
    noise = abs(rec("control_s1") - rec("control_s2"))
    d_sub = {s: np.mean([(rec(f"candidate_s{k}", s) or 0) - (rec(f"control_s{k}", s) or 0)
                         for k in SEEDS]) for s in ("rooftop_400_5000", "ground_ge400")}
    r1 = (np.mean(d_all) >= max(0.005, noise) and all(x > 0 for x in d_all)
          and all(v >= -0.01 for v in d_sub.values()))
    cand = float(np.mean([rec(f"candidate_s{s}") for s in SEEDS]))
    d_loc = cand - rec("local")
    r2 = "win" if d_loc >= 0.005 else "tie" if d_loc > -0.005 else "loss"
    c = cs.get("cells", {}).get("unmapped_per_1000km2", {})
    ratio = (c["candidate_s1"] / c["local"]) if c.get("local") else None
    r3 = ratio is not None and ratio <= 1.10
    return {"R1_recipe_effect": bool(r1), "R1_mean_delta": round(float(np.mean(d_all)), 4),
            "R1_seed_deltas": [round(x, 4) for x in d_all], "R1_noise": round(noise, 4),
            "R1_sub_deltas": {k: round(float(v), 4) for k, v in d_sub.items()},
            "R2_vs_local": r2, "R2_delta": round(d_loc, 4), "candidate_mean": round(cand, 4),
            "local": rec("local"), "v28": rec("v28"),
            "R3_unmapped_ratio": round(ratio, 3) if ratio is not None else None,
            "R3_pass": bool(r3),
            "counted": cs["holdout"]["n_all"] >= MIN_INST}


# --------------------------------------------------------------------------- report

def report() -> Path:
    st = load_state()
    cs_all = st.get("countries", {})
    L = [f"# Recipe test report ({datetime.now():%F %H:%M})", "",
         "France's fine-tune recipe (size-weighted Tversky + off-roof hard negatives x3, v28 "
         "init) against a plain v28 fine-tune (control) and the chain's localized ResNet-50 "
         "(local). Rule: scripts/recipe_test/README.md. Recall = installations found at v28's "
         "pooled precision at 0.3 on the country's holdout chips.", "",
         "| country | status | holdout inst. | v28 | local | control s1/s2 | candidate s1/s2 | "
         "R1 recipe vs control | R2 vs local | unmapped /1,000 km² local / cand. | R3 |",
         "|---|---|---:|---:|---:|---|---|---|---|---|---|"]
    for aoi in COUNTRIES:
        cs = cs_all.get(aoi, {"status": "not started"})
        e, dd = cs.get("eval"), cs.get("decision")
        if not e:
            runs = cs.get("runs", {})
            done = sum(1 for r in runs.values() if r.get("status") == "trained")
            L.append(f"| {aoi} | {cs['status']} ({done}/4 runs) | | | | | | | | | |")
            continue

        def rr(m):
            return f"{e[m]['standard']['recall']['all']:.3f}"

        c = cs.get("cells", {}).get("unmapped_per_1000km2", {})
        L.append(
            f"| {aoi} | {cs['status']} | {cs['holdout']['n_all']} | {rr('v28')} | {rr('local')} | "
            f"{rr('control_s1')} / {rr('control_s2')} | {rr('candidate_s1')} / {rr('candidate_s2')} | "
            + (f"{'pass' if dd['R1_recipe_effect'] else 'fail'} ({dd['R1_mean_delta']:+.3f}) | "
               f"{dd['R2_vs_local']} ({dd['R2_delta']:+.3f}) | "
               f"{c.get('local', '')} / {c.get('candidate_s1', '')} | "
               f"{'pass' if dd['R3_pass'] else 'fail'} ({dd['R3_unmapped_ratio']}) |"
               if dd else " | | | |"))
    done = [cs_all[a] for a in COUNTRIES if cs_all.get(a, {}).get("status") == "done"
            and cs_all[a]["decision"]["counted"]]
    L += ["", "## Default verdict", ""]
    if done:
        n = len(done)
        wins = sum(c["decision"]["R2_vs_local"] == "win" for c in done)
        big_loss = sum(c["decision"]["R2_delta"] < -0.01 for c in done)
        r3 = sum(c["decision"]["R3_pass"] for c in done)
        worst = max((c["decision"]["R3_unmapped_ratio"] or 0) for c in done)
        ok = wins >= 2 * n / 3 and big_loss == 0 and r3 >= 2 * n / 3 and worst <= 1.25
        L.append(f"{n} counted countries: R2 wins {wins}, losses beyond 0.01 {big_loss}, R3 passes "
                 f"{r3}, worst unmapped ratio {worst:.2f}. "
                 + ("**Recommend the recipe as the default (owner decides).**" if ok and
                    n == len(COUNTRIES) else
                    "Rule met so far; not all countries are in." if ok else
                    "**Rule not met: the localized ResNet stays the default.**"))
    else:
        L.append("No country finished yet.")
    L += ["", f"State: `{STATE}`; log: `{LOG}`."]
    out = OUT / "REPORT.md"
    out.write_text("\n".join(L) + "\n")
    return out


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--aois", nargs="+", default=COUNTRIES)
    sub.add_parser("report")
    a = ap.parse_args()
    if a.cmd == "report":
        print(report())
        return
    log.info("recipe test: %s", a.aois)
    while True:
        st = load_state()
        finished = []
        for aoi in a.aois:
            try:
                finished.append(country(st, aoi))
            except Exception:  # noqa: BLE001 - one country's failure must not stop the rest
                log.exception("%s: step failed; retried on the next pass", aoi)
                finished.append(False)
            save_state(st)
            report()
        if all(finished):
            log.info("RECIPE TEST DONE")
            report()
            return
        time.sleep(600)


if __name__ == "__main__":
    main()

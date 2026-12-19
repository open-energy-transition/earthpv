"""Score a checkpoint on a holdout half the way fair_score does, against v28.

The operating point is matched, never fixed: v28 at its production threshold 0.3 sets the
pooled pixel precision on the half, and a candidate is read at the lowest threshold reaching it
("standard"; also "roof_ignore", where predicted pixels on an unlabelled VIDA roof are not
counted as false, with the roof firing rate as its guard). An installation is detected when any
pixel of its outline reaches the threshold (as `evaluate` and fair_score score them).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from common import HOLD, PROBS, V28, log

BASE_THR = 0.3
# Up to 1 - 1e-7: size-weighted / high-beta models saturate, and a float16 cache (used until
# 2026-11-26 07:00) could not tell 0.9995 from 1.0, so their precision could not be matched.
GRID = np.unique(np.concatenate([
    np.round(np.geomspace(1e-4, 0.95, 80), 6), np.round(np.linspace(0.95, 0.9995, 60), 6),
    1 - np.geomspace(5e-4, 1e-7, 40), [0.3, 0.5]]))
FMT = "fp32"  # cache format marker: a probs dir without it holds the old float16 cache
SUBSETS = {
    "all": lambda d: np.ones(len(d), bool),
    "rooftop_400_5000": lambda d: ((d.placement == "rooftop") & (d.area_m2 >= 400)
                                   & (d.area_m2 < 5000)).to_numpy(),
    "ground_ge400": lambda d: ((d.placement == "ground") & (d.area_m2 >= 400)).to_numpy(),
}
_HALF: dict = {}


def half(name: str) -> dict:
    if name not in _HALF:
        d = HOLD / name
        m = np.load(d / "masks.npy")
        roof = np.load(d / "roof.npy")
        valid, pos = m != -1, m == 1
        neg = valid & ~pos
        _HALF[name] = dict(
            chips=pd.read_parquet(d / "chips.parquet"),
            inst=pd.read_parquet(d / "installations.parquet"),
            cats={"pos": pos, "neg_off": neg & ~roof, "neg_roof": neg & roof})
    return _HALF[name]


def probs(name: str, ckpt: str | Path, which: str, tta: str = "") -> np.ndarray:
    """A checkpoint's PV probabilities on a half, cached (float32) under probs/<name>/."""
    out = PROBS / name / f"{which}{'_' + tta if tta else ''}.npy"
    if out.exists() and (out.parent / FMT).exists():
        return np.load(out).astype("float32")
    from prep import predict

    h = half(which)
    p = np.stack(list(predict(Path(ckpt), h["chips"].image.tolist(), tta=tta)))
    out.parent.mkdir(parents=True, exist_ok=True)
    np.save(out.with_suffix(".tmp.npy"), p.astype("float32"))
    out.with_suffix(".tmp.npy").rename(out)
    (out.parent / "checkpoint.txt").write_text(str(ckpt))
    (out.parent / FMT).touch()
    return p.astype("float32")


def cached(name: str, which: str, tta: str = "") -> np.ndarray | None:
    p = PROBS / name / f"{which}{'_' + tta if tta else ''}.npy"
    ok = p.exists() and (p.parent / FMT).exists()
    return np.load(p).astype("float32") if ok else None


def _counts(p: np.ndarray, mask: np.ndarray) -> np.ndarray:
    s = np.sort(p[mask])
    return len(s) - np.searchsorted(s, GRID, side="left")


def _curve(p: np.ndarray, which: str) -> pd.DataFrame:
    c = half(which)["cats"]
    n = {k: _counts(p, m) for k, m in c.items()}
    df = pd.DataFrame({"thr": GRID, "tp": n["pos"], "fp_off": n["neg_off"],
                       "fp_roof": n["neg_roof"]})
    df["fn"] = int(c["pos"].sum()) - df.tp
    df["standard"] = df.tp / (df.tp + df.fp_off + df.fp_roof).clip(lower=1)
    df["roof_ignore"] = df.tp / (df.tp + df.fp_off).clip(lower=1)
    df["roof_firing"] = df.fp_roof / max(int(c["neg_roof"].sum()), 1)
    df["pixel_recall"] = df.tp / max(int(c["pos"].sum()), 1)
    return df


def _maxprob(p: np.ndarray, inst: pd.DataFrame) -> np.ndarray:
    flat = p.reshape(len(p), -1)
    return np.array([flat[c, px].max() for c, px in zip(inst.chip, inst.px)], "float32")


def targets(which: str) -> dict:
    b = cached("v28", which)
    if b is None:
        b = probs("v28", V28, which)
    cv = _curve(b, which)
    r = cv.iloc[(cv.thr - BASE_THR).abs().argmin()]
    return {"standard": float(r.standard), "roof_ignore": float(r.roof_ignore)}


def evaluate(p: np.ndarray, which: str) -> dict:
    """Matched operating points + per-installation detection (bool arrays, for pairing)."""
    h = half(which)
    tg = targets(which)
    cv = _curve(p, which)
    mp = _maxprob(p, h["inst"])
    res = {}
    for kind, target in tg.items():
        ok = cv[cv[kind] >= target]
        row = ok.iloc[0] if len(ok) else cv.iloc[-1]
        thr = float(row.thr)
        det = mp >= thr
        res[kind] = dict(thr=thr, reached=bool(len(ok)), precision=round(float(row[kind]), 4),
                         standard_precision=round(float(row.standard), 4),
                         roof_firing=round(float(row.roof_firing), 5),
                         pixel_recall=round(float(row.pixel_recall), 4),
                         recall={s: round(float(det[f(h["inst"])].mean()), 4)
                                 for s, f in SUBSETS.items()},
                         det=det)
    r3 = cv.iloc[(cv.thr - BASE_THR).abs().argmin()]
    res["at_0.3"] = dict(standard_precision=round(float(r3.standard), 4),
                         recall_all=round(float((mp >= BASE_THR).mean()), 4))
    return res


def mcnemar(a: np.ndarray, b: np.ndarray) -> dict:
    from scipy.stats import binomtest

    only_a, only_b = int((a & ~b).sum()), int((~a & b).sum())
    p = binomtest(only_a, only_a + only_b, 0.5).pvalue if only_a + only_b else 1.0
    return dict(only_new=only_a, only_base=only_b, p=round(float(p), 4))


def strip(ev: dict) -> dict:
    """evaluate() without the detection arrays, for JSON."""
    return {k: ({kk: vv for kk, vv in v.items() if kk != "det"} if isinstance(v, dict) else v)
            for k, v in ev.items()}


def save_det(name: str, which: str, ev: dict) -> None:
    d = PROBS / name
    d.mkdir(parents=True, exist_ok=True)
    for kind in ("standard", "roof_ignore"):
        np.save(d / f"det_{which}_{kind}.npy", ev[kind]["det"])
    (d / f"eval_{which}.json").write_text(json.dumps(strip(ev), indent=1))


def det(name: str, which: str, kind: str = "standard") -> np.ndarray:
    return np.load(PROBS / name / f"det_{which}_{kind}.npy")


def subset_masks(which: str) -> dict:
    h = half(which)
    return {s: f(h["inst"]) for s, f in SUBSETS.items()}


if __name__ == "__main__":
    import sys

    from common import gpu, setup_logging

    setup_logging()
    which = sys.argv[1] if len(sys.argv) > 1 else "sel"
    with gpu("score v28 baseline"):
        p = probs("v28", V28, which)
    ev = evaluate(p, which)
    save_det("v28", which, ev)
    log.info("v28 on %s: %s", which, json.dumps(strip(ev)))

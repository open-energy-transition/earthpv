"""Ireland initialisation test: which of the starting weights or the recipe makes a country model.

Helper for scripts/run_ireland_init_test.sh, whose header holds the rule. Three arms on the same
corpus (data/chips/combined_ireland), v28 zero-shot as reference:

    v72r  the chain's own model: SSL4EO-S12 start, constant lr 1e-4, patience 8
    v79r  SSL4EO-S12 start, v28's recipe (warmup-cosine, 42 epochs, EMA, jitter)
    v80r  v28's weights, v61r's fine-tuning scale of that recipe (6 epochs)

    check-schedule  refuse to train when a config's cosine T_max no longer matches the corpus
    sample          the whole-cell samples: the 92 holdout cells (val_tiles) and a seeded random
                    draw from cells no Irish chip touches, outside the holdout
    verdict         apply the declared rule to the two sheet_scan curves and the chip-holdout
                    scores; writes results/ireland_init_test/verdict.{json,txt}
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

AOI = "ireland"
OUT = REPO / "results" / "ireland_init_test"
SCAN = REPO / "data" / "sheet_scan" / AOI
MARK = REPO / "data" / "ireland_init_test_markers"
CHIP_HALF_M = 1_120  # 224 px x 10 m / 2
ARMS = ["v72r", "v79r", "v80r"]
MODELS = ARMS + ["v28"]
ALPHA = 0.05
MIN_DIFF = 0.01  # one point of recall


def cmd_check_schedule(a) -> int:
    import yaml

    bad = 0
    for cfg_path in a.configs:
        cfg = yaml.safe_load(open(cfg_path))
        idx = pd.read_parquet(REPO / cfg["data"]["index_path"])
        n = int((idx.split == "train").sum())
        batches = math.ceil(n / cfg["data"]["batch_size"])
        per = math.ceil(batches / cfg["trainer"].get("accumulate_grad_batches", 1))
        sh = cfg["task"]["scheduler_hparams"]
        warm = int(sh["milestones"][0])
        want = cfg["trainer"]["max_epochs"] * per - warm
        have = int(sh["schedulers"]["CosineAnnealingLR"]["T_max"])
        ok = want == have
        bad += not ok
        print(f"{cfg_path}: {n:,} train rows, {per:,} steps an epoch, T_max {have:,} "
              f"({'ok' if ok else f'WRONG: the corpus needs {want:,}'})")
    return 1 if bad else 0


def _cell_bounds() -> dict[str, tuple[float, float, float, float]]:
    import rasterio
    import rasterio.warp

    out = {}
    for p in sorted((REPO / "data" / "composites" / AOI / "composites").glob("*/composite_0.tif")):
        with rasterio.open(p) as r:
            out[p.parent.name] = rasterio.warp.transform_bounds(r.crs, "EPSG:4326", *r.bounds)
    return out


def cmd_sample(a) -> int:
    import yaml

    aois = yaml.safe_load(open(REPO / "configs" / "aoi.yaml"))
    aois = aois.get("aois", aois)
    val = set(aois[AOI]["val_tiles"])
    bounds = _cell_bounds()
    holdout = sorted(val & set(bounds))

    idx = pd.read_parquet(REPO / "data" / "chips" / f"combined_{AOI}" / "index.parquet")
    chips = idx[idx.aoi == AOI]
    dlat = CHIP_HALF_M / 111_320.0
    dlon = CHIP_HALF_M / (111_320.0 * np.cos(np.radians(chips.lat.to_numpy())))
    cx0, cx1 = chips.lon.to_numpy() - dlon, chips.lon.to_numpy() + dlon
    cy0, cy1 = chips.lat.to_numpy() - dlat, chips.lat.to_numpy() + dlat
    touched = set()
    for cell, (x0, y0, x1, y1) in bounds.items():
        if np.any((cx0 < x1) & (cx1 > x0) & (cy0 < y1) & (cy1 > y0)):
            touched.add(cell)
    pool = sorted(set(bounds) - touched - set(holdout))
    rng = np.random.default_rng(a.seed)
    random = sorted(rng.choice(pool, size=min(a.n, len(pool)), replace=False).tolist())

    SCAN.mkdir(parents=True, exist_ok=True)
    (SCAN / "init_cells_holdout.txt").write_text("\n".join(holdout) + "\n")
    (SCAN / "init_cells_random.txt").write_text("\n".join(random) + "\n")
    allc = sorted(set(holdout) | set(random))
    (SCAN / "init_cells_all.txt").write_text("\n".join(allc) + "\n")
    (SCAN / "init_cells_all.csv").write_text(",".join(allc))
    meta = dict(aoi=AOI, seed=a.seed, composite_cells=len(bounds), holdout=len(holdout),
                chip_touched=len(touched), random_pool=len(pool), random=len(random),
                note="holdout: every val_tiles cell with a composite; random: seeded from cells "
                     "with a composite, excluding every cell an Irish chip of combined_ireland "
                     "touches (any split, 2.24 km chip footprint) and the holdout",
                drawn=time.strftime("%F %T"))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sample.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return 0


def _marker(arm: str) -> tuple[str, float]:
    lines = (MARK / f"pick_{arm}").read_text().split("\n")
    thr = float(lines[1]) if len(lines) > 1 and lines[1].strip() else 0.3
    return lines[0].strip(), thr


def _curve(which: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = OUT / f"curve_{which}"
    tag = "_".join(f"ie_{m}" for m in MODELS)
    cur = pd.read_csv(d / f"curve_{tag}.csv")
    cur["model"] = cur.model.str.removeprefix("ie_")
    inst = pd.read_parquet(d / f"curve_{tag}_installations.parquet")
    inst.columns = [c.replace("p_ie_", "p_") for c in inst.columns]
    return cur, inst


def _groups(inst: pd.DataFrame, roof_band) -> dict[str, pd.Series]:
    return {"ground_ge400": (inst.placement == "ground") & (inst.area_m2 >= 400),
            "rooftop_400_5000": (inst.placement == "rooftop") & inst.area_m2.between(*roof_band)}


def _call(gain: int, loss: int, p: float, n: int) -> str:
    # Seed spread is not in McNemar (v22's two seeds differ by about half a point), so a
    # significant difference under one point of recall is read as a tie.
    if n == 0 or abs(gain - loss) / n < MIN_DIFF:
        return "tie"
    if p < ALPHA and gain > loss:
        return "better"
    if p < ALPHA and loss > gain:
        return "worse"
    return "tie"


def cmd_verdict(a) -> int:
    from compare_backbones import mcnemar_exact
    from sheet_scan import CURVE_GRID, ROOF_BAND

    picks = {arm: _marker(arm) for arm in ARMS}
    picks["v28"] = ("data/models/v28_resnet50_south_africa/last.ckpt", 0.3)
    rand, rand_inst = _curve("random")
    hold, hold_inst = _curve("holdout")

    def fa(m: str, t: float) -> float:
        return float(rand[(rand.model == m) & np.isclose(rand.thr, t)].unmapped_objects_per_1000km2.iloc[0])

    # The reference false-alarm rate: v72r over the random cells at its own picked threshold
    # (the curve grid's nearest value if the picker's grid point is not on it).
    t1 = min(CURVE_GRID, key=lambda t: abs(t - picks["v72r"][1]))
    fa_ref = fa("v72r", t1)
    matched = {"v72r": {"thr": t1, "matched": True}}
    for m in ["v79r", "v80r", "v28"]:
        ok = [t for t in CURVE_GRID if fa(m, t) <= fa_ref]
        matched[m] = {"thr": min(ok), "matched": True} if ok else {"thr": max(CURVE_GRID), "matched": False}
    for m in MODELS:
        t = matched[m]["thr"]
        matched[m].update(fa_random=fa(m, t),
                          flagged_km2_random=float(rand[(rand.model == m) & np.isclose(rand.thr, t)].flagged_km2.iloc[0]))

    own = {}
    for m in MODELS:
        t = min(CURVE_GRID, key=lambda x: abs(x - picks[m][1]))
        own[m] = {"picked_thr": picks[m][1], "curve_thr": t, "fa_random": fa(m, t)}

    out_pairs = {}
    for which, inst in (("holdout", hold_inst), ("random", rand_inst)):
        groups = _groups(inst, ROOF_BAND)
        hits = {m: inst[f"p_{m}"] >= matched[m]["thr"] for m in MODELS}
        res = {}
        for x, y in [("v79r", "v72r"), ("v80r", "v79r"), ("v80r", "v72r"),
                     ("v72r", "v28"), ("v79r", "v28"), ("v80r", "v28")]:
            r = {}
            for g, msk in groups.items():
                gain = int((hits[x] & ~hits[y])[msk].sum())
                loss = int((~hits[x] & hits[y])[msk].sum())
                p = mcnemar_exact(gain, loss)
                r[g] = dict(n=int(msk.sum()), recall_a=round(float(hits[x][msk].mean()), 4) if msk.any() else None,
                            recall_b=round(float(hits[y][msk].mean()), 4) if msk.any() else None,
                            gain=gain, loss=loss, p=p, call=_call(gain, loss, p, int(msk.sum())))
            g_, r_ = r["ground_ge400"]["call"], r["rooftop_400_5000"]["call"]
            r["outcome"] = (f"{x} beats {y}" if g_ == "better" and r_ != "worse"
                            else f"{y} beats {x}" if g_ == "worse" and r_ != "better" else "tie")
            res[f"{x} vs {y}"] = r
        out_pairs[which] = res

    m1 = {}
    for arm in ARMS:
        p = OUT / f"m1_{arm}.json"
        if p.exists():
            d = json.loads(p.read_text())
            sc = d.get("scores", {})
            m1[arm] = dict(winner=d.get("winner"),
                           arm_recall_ge500=sc.get("local", {}).get("matched", {}).get("recall_ge500"),
                           v28_recall_ge500=sc.get("v5", {}).get("matched", {}).get("recall_ge500"))

    hp = out_pairs["holdout"]
    verdict = {
        "recipe (v79r vs v72r)": hp["v79r vs v72r"]["outcome"],
        "starting weights (v80r vs v79r)": hp["v80r vs v79r"]["outcome"],
        "country-run change (v80r vs v72r)": hp["v80r vs v72r"]["outcome"],
        "passes the ship rule against v28 (chip holdout)": {a_: m1.get(a_, {}).get("winner") == "local" for a_ in ARMS},
    }
    res = dict(rule="scripts/run_ireland_init_test.sh header", picks={k: list(v) for k, v in picks.items()},
               fa_reference=dict(model="v72r", thr=t1, unmapped_objects_per_1000km2=fa_ref),
               matched=matched, own_threshold=own, pairs=out_pairs, chip_holdout=m1, verdict=verdict,
               written=time.strftime("%F %T"))
    (OUT / "verdict.json").write_text(json.dumps(res, indent=2))

    lines = [f"False-alarm reference: v72r at {t1} over the random cells, "
             f"{fa_ref:.2f} unmapped objects per 1,000 km2", "",
             "Matched thresholds (random-cell unmapped objects <= reference):"]
    for m in MODELS:
        mm = matched[m]
        lines.append(f"  {m:5s} thr {mm['thr']:<5} objects {mm['fa_random']:.2f}  flagged {mm['flagged_km2_random']:.2f} km2"
                     + ("" if mm["matched"] else "  (CANNOT MATCH: its most precise threshold)"))
    lines += ["", "At each model's own picked threshold, random cells:"]
    for m in MODELS:
        lines.append(f"  {m:5s} picked {own[m]['picked_thr']} -> objects {own[m]['fa_random']:.2f}")
    for which in ("holdout", "random"):
        lines += ["", f"{which.capitalize()} cells, recall at the matched thresholds:"]
        for pair, r in out_pairs[which].items():
            for g in ("ground_ge400", "rooftop_400_5000"):
                q = r[g]
                if q["n"]:
                    lines.append(f"  {pair:14s} {g:17s} n={q['n']:4d} {q['recall_a']:.3f} vs {q['recall_b']:.3f} "
                                 f"(+{q['gain']}/-{q['loss']}, p={q['p']:.2g}) {q['call']}")
            lines.append(f"  {pair:14s} -> {r['outcome']}")
    lines += ["", "Chip holdout, the chain's ship score against v28 (recall >= 500 m2 at matched precision):"]
    for arm, d in m1.items():
        lines.append(f"  {arm}: {d['arm_recall_ge500']} vs v28 {d['v28_recall_ge500']} -> winner {d['winner']}")
    lines += ["", "VERDICT (holdout cells decide):"] + [f"  {k}: {v}" for k, v in verdict.items()]
    (OUT / "verdict.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check-schedule")
    c.add_argument("configs", nargs="+")
    s = sub.add_parser("sample")
    s.add_argument("--n", type=int, default=300)
    s.add_argument("--seed", type=int, default=20261210)
    sub.add_parser("verdict")
    a = ap.parse_args()
    return {"check-schedule": cmd_check_schedule, "sample": cmd_sample, "verdict": cmd_verdict}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

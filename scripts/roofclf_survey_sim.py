#!/usr/bin/env python
"""Simulate a score-stratified roof review as the LEVEL instrument for roofclf's sub-400 half.

Question (owner, 2026-11-20): positive-only data (OSM small arrays outside the quadrats,
confirmed leads) cannot set the level: mappers' selection biases fill 1.4-2.5x (experiments
register). Could that data train the ranker while a random sample of roofs, stratified by
the ranker's score and reviewed by people, sets the level (model-assisted survey
estimation), in place of the coverage ratio borrowed from purposive calibration quadrats?
This measures it offline, before anyone reviews a roof. Nothing here is a pipeline step and
nothing is written outside `--out`.

A. **National precision against sample size.** The frame is every scored building below
   400 m2 in the density domain, counted per stratum (density band x score bin x size bin)
   from the national scoring. A synthetic national population fills each stratum with the
   calibration-table buildings of the same stratum (weights = national count / donors), so
   PV prevalence and array area per stratum are the quadrats'. `k` scales prevalence in
   every stratum (0.4 / 1 / 2.5: the national level the quadrats would mis-state), and
   rankers with AUC ~0.78 (India's PU AUC) and ~0.66 (Nigeria's) are made by adding noise
   to roofclf's logit. Designs: simple random sample, band x size, band x score,
   band x score x size, Neyman-allocated from the k = 1 population (the quadrats as the
   pilot), at least 2 per stratum. Estimators: stratified expansion (HT) and the separate
   ratio estimator on x = score x roof area. Reported: relative error of the total, its
   90% band, and how often the nominal 90% interval covers the truth.

B. **Real populations, no transfer assumed.** Each calibration area's own roofs below
   400 m2 are a finite population with a mapped truth. A score-stratified sample of n
   roofs (Neyman prior from the OTHER areas) estimates its PV area; set against the
   production coverage-ratio price fitted leave-one-area-out on the pinned 19
   (`sub400_capacity.coverage_ratio_by_size_and_density` / `area_recall_by_size_and_density`,
   probability weighting), the instrument the survey would replace.

C. **Count-only review with borrowed array area.** If reviewers only say yes/no, PV area
   per PV roof must come from elsewhere. Per area, the census count of PV roofs per size
   bin times the other areas' mean PV area per PV roof in that bin, against the truth.

Not simulated: the imagery gate (82% pass in the 2026-10-28 draw), reviewer misses and
"unclear" answers, the dedupe against segmentation and OSM. Positive-only data enters only
through the ranker's quality (the degraded-AUC rows).

    pixi run python scripts/roofclf_survey_sim.py --out results/roofclf_survey_sim
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SCORE_EDGES = np.array([0.0, 0.01, 0.02, 0.05, 0.1, 0.247, 0.5, 1.0])
SIZE_EDGES = np.array([0.0, 25.0, 50.0, 100.0, 200.0, 400.0])
N_SCORE, N_SIZE = len(SCORE_EDGES) - 1, len(SIZE_EDGES) - 1
KWP_PER_M2 = 0.18
Z90 = 1.6449
MIN_DONORS = 20
N_MIN_STRATUM = 2
THRESHOLD = 0.247


def bin_of(x: np.ndarray, edges: np.ndarray) -> np.ndarray:
    return np.clip(np.searchsorted(edges, x, side="right") - 1, 0, len(edges) - 2)


def auc(y: np.ndarray, s: np.ndarray) -> float:
    r = pd.Series(s).rank().to_numpy()
    n1 = y.sum()
    n0 = len(y) - n1
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


# ---------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------

def quadrat_profile(aoi: str) -> Path:
    """The per-quadrat profile table (the rule of `sub400_capacity.quadrat_profile_for`):
    Pakistan's is `results/calibration_quadrats.csv`, every other AOI's
    `results/<aoi>_calibration_quadrats.csv`."""
    name = "calibration_quadrats.csv" if aoi == "pakistan" else f"{aoi}_calibration_quadrats.csv"
    return Path("results") / name


def band_edge_for(aoi: str, pinned: tuple[str, ...]) -> float:
    from earthpv import sub400_capacity as sc
    dens = sc.quadrat_building_density_km2(quadrat_profile(aoi), list(pinned))
    return float(sc._density_band_edges(dens, sc.DEFAULT_N_DENSITY_STRATA)[1])


def national_strata(prob_dir: Path, cell_density: Path, dom: tuple[float, float],
                    band_edge: float, cache: Path) -> pd.DataFrame:
    if cache.exists():
        return pd.read_parquet(cache)
    cd = pd.read_parquet(cell_density)
    dens = dict(zip(cd.cell, cd.density))
    files = sorted(prob_dir.glob("*.parquet"))
    K = N_SCORE * N_SIZE

    def one(f: Path):
        d = dens.get(f.stem)
        if d is None or not (dom[0] <= d <= dom[1]):
            return None
        t = pq.read_table(f, columns=["roof_area_m2", "p_roofclf"])
        a = t.column("roof_area_m2").to_numpy().astype(float)
        p = t.column("p_roofclf").to_numpy().astype(float)
        m = (a < 400) & np.isfinite(p)
        a, p = a[m], p[m]
        key = bin_of(p, SCORE_EDGES) * N_SIZE + bin_of(a, SIZE_EDGES)
        out = np.stack([np.bincount(key, minlength=K).astype(float),
                        np.bincount(key, p, K), np.bincount(key, a, K),
                        np.bincount(key, p * a, K)])
        return int(d >= band_edge), out

    acc = np.zeros((2, 4, K))
    n_cells = [0, 0]
    with ThreadPoolExecutor(8) as ex:
        for r in ex.map(one, files):
            if r is None:
                continue
            acc[r[0]] += r[1]
            n_cells[r[0]] += 1
    rows = [dict(band=b, sbin=k // N_SIZE, abin=k % N_SIZE, N=acc[b, 0, k],
                 sum_p=acc[b, 1, k], sum_a=acc[b, 2, k], sum_pa=acc[b, 3, k])
            for b in range(2) for k in range(K)]
    df = pd.DataFrame(rows)
    df.to_parquet(cache)
    (cache.parent / "national_frame.json").write_text(json.dumps({
        "files": len(files), "cells_in_domain_lower_upper": n_cells,
        "domain": dom, "band_edge": band_edge, "n_roofs_lt400": float(acc[:, 0].sum()),
    }, indent=2))
    return df


def calibration_table(path: Path, aoi: str) -> tuple[pd.DataFrame, pd.Series]:
    df = pd.read_parquet(path, columns=["quadrat", "roof_area_m2", "p_oof", "has_pv",
                                        "pv_area_true_m2"])
    prof = pd.read_csv(quadrat_profile(aoi)).set_index("label")
    area = prof.area_km2.reindex(df.quadrat.unique())
    nb = prof.n_buildings.reindex(area.index)
    counted = df.groupby("quadrat").size().reindex(area.index)
    dens = (nb.fillna(counted) / area).rename("density")
    return df, dens


# ---------------------------------------------------------------------------------------
# A. Synthetic national population
# ---------------------------------------------------------------------------------------

def build_population(frame: pd.DataFrame, small: pd.DataFrame, qband: pd.Series) -> tuple[pd.DataFrame, dict]:
    """Rows = donor buildings per national stratum, weight = N / donors."""
    small = small.assign(band=small.quadrat.map(qband).astype(int),
                         sbin=bin_of(small.p_oof.to_numpy(), SCORE_EDGES),
                         abin=bin_of(small.roof_area_m2.to_numpy(), SIZE_EDGES))
    small["bid"] = np.arange(len(small))
    parts, pooled, dropped = [], 0, 0.0
    for r in frame[frame.N > 0].itertuples():
        d = small[(small.band == r.band) & (small.sbin == r.sbin) & (small.abin == r.abin)]
        if len(d) < MIN_DONORS:
            d = small[(small.sbin == r.sbin) & (small.abin == r.abin)]
            pooled += r.N
        if len(d) == 0:
            dropped += r.N
            continue
        parts.append(pd.DataFrame({
            "bid": d.bid.to_numpy(), "band": r.band, "sbin": r.sbin, "abin": r.abin,
            "w": r.N / len(d), "y": d.pv_area_true_m2.to_numpy(float),
            "pv": d.has_pv.to_numpy(bool), "p": d.p_oof.to_numpy(float),
            "a": d.roof_area_m2.to_numpy(float),
        }))
    pop = pd.concat(parts, ignore_index=True)
    pop["cell"] = pop.band * 100 + pop.sbin * 10 + pop.abin
    return pop, {"N_pooled_across_bands": pooled, "N_dropped_no_donor": dropped,
                 "N_total": float(frame.N.sum())}


def scale_prevalence(pop: pd.DataFrame, k: float) -> np.ndarray:
    """Weights with PV prevalence x k in every national stratum (capped at 1), N kept."""
    w = pop.w.to_numpy().copy()
    g = pop.groupby("cell")
    Wc = g.w.transform("sum").to_numpy()
    Wpv = pop.w.where(pop.pv, 0.0).groupby(pop.cell).transform("sum").to_numpy()
    pi = np.where(Wc > 0, Wpv / Wc, 0.0)
    pi_new = np.minimum(1.0, k * pi)
    pv = pop.pv.to_numpy()
    f_pv = np.where(Wpv > 0, pi_new / np.where(pi > 0, pi, 1), 1.0)
    f_no = np.where(pi < 1, (1 - pi_new) / np.where(pi < 1, 1 - pi, 1), 1.0)
    return w * np.where(pv, f_pv, f_no)


def allocate(n: int, W: np.ndarray, S: np.ndarray, n_min: int = N_MIN_STRATUM) -> np.ndarray | None:
    H = len(W)
    rest = n - n_min * H
    if rest < 0:
        return None
    share = W * S
    if share.sum() <= 0:
        share = W.copy()
    x = rest * share / share.sum()
    alloc = n_min + np.floor(x).astype(int)
    rem = n - alloc.sum()
    alloc[np.argsort(-(x - np.floor(x)))[:rem]] += 1
    return alloc


def wstd(y: np.ndarray, w: np.ndarray) -> float:
    if w.sum() <= 0:
        return 0.0
    m = np.average(y, weights=w)
    return float(np.sqrt(np.average((y - m) ** 2, weights=w)))


def survey_reps(rng, strata: list[dict], alloc: np.ndarray, R: int) -> dict:
    """Stratified draws with replacement (N in the millions), R replicates at once."""
    T_ht = np.zeros(R)
    V_ht = np.zeros(R)
    T_r = np.zeros(R)
    V_r = np.zeros(R)
    for s, nh in zip(strata, alloc):
        draws = rng.choice(len(s["y"]), size=(R, nh), p=s["prob"])
        ys, xs = s["y"][draws], s["x"][draws]
        ybar = ys.mean(1)
        T_ht += s["W"] * ybar
        V_ht += s["W"] ** 2 * ys.var(1, ddof=1) / nh
        xbar = xs.mean(1)
        Rh = np.where(xbar > 0, ybar / np.where(xbar > 0, xbar, 1), 0.0)
        e = ys - Rh[:, None] * xs
        T_r += np.where(xbar > 0, s["X"] * Rh, s["W"] * ybar)
        V_r += s["W"] ** 2 * e.var(1, ddof=1) / nh
    return {"HT": (T_ht, V_ht), "ratio": (T_r, V_r)}


def summarise(T: np.ndarray, V: np.ndarray, truth: float) -> dict:
    rel = T / truth - 1
    half = Z90 * np.sqrt(V)
    return {
        "rel_err_median": float(np.median(rel)), "rel_err_q05": float(np.quantile(rel, 0.05)),
        "rel_err_q95": float(np.quantile(rel, 0.95)),
        "abs_rel_err_median": float(np.median(np.abs(rel))),
        "rmse_rel": float(np.sqrt(np.mean(rel ** 2))),
        "ci90_coverage": float(np.mean(np.abs(T - truth) <= half)),
        "ci90_halfwidth_rel_median": float(np.median(half / truth)),
    }


def experiment_a(pop: pd.DataFrame, rankers: dict[str, np.ndarray], ks: list[float],
                 ns: list[int], R: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    y = pop.y.to_numpy()
    a = pop.a.to_numpy()
    band = pop.band.to_numpy()
    abin = pop.abin.to_numpy()
    w1 = pop.w.to_numpy()
    rows = []
    for rname, p in rankers.items():
        sbin = bin_of(p, SCORE_EDGES)
        x = p * a
        designs = {
            "srs": np.zeros(len(pop), int),
            "band_size": band * 10 + abin,
            "band_score": band * 10 + sbin,
            "band_score_size": band * 100 + sbin * 10 + abin,
        }
        if rname != "roofclf":
            designs = {k: v for k, v in designs.items() if "score" in k}
        for dname, lab in designs.items():
            ids = np.unique(lab)
            idx = [np.flatnonzero(lab == h) for h in ids]
            S1 = np.array([wstd(y[i], w1[i]) for i in idx])
            W1 = np.array([w1[i].sum() for i in idx])
            for k in ks:
                wk = scale_prevalence(pop, k)
                truth = float((wk * y).sum())
                strata = []
                for i in idx:
                    W = wk[i].sum()
                    strata.append({"y": y[i], "x": x[i], "prob": wk[i] / W, "W": W,
                                   "X": float((wk[i] * x[i]).sum())})
                for n in ns:
                    alloc = allocate(n, W1, S1)
                    if alloc is None:
                        continue
                    out = survey_reps(rng, strata, alloc, R)
                    for ename, (T, V) in out.items():
                        if dname == "srs" and ename == "ratio":
                            continue
                        rows.append({"ranker": rname, "auc": None, "design": dname,
                                     "n_strata": len(ids), "estimator": ename, "k": k, "n": n,
                                     "truth_m2": truth,
                                     "truth_mwp": truth * KWP_PER_M2 / 1000.0,
                                     **summarise(T, V, truth)})
                print(f"A {rname} {dname} k={k} done", flush=True)
    return pd.DataFrame(rows)


def degrade(p: np.ndarray, sigma: float, eps: np.ndarray) -> np.ndarray:
    lp = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
    return 1 / (1 + np.exp(-(lp + sigma * eps)))


def sigma_for_auc(p: np.ndarray, y: np.ndarray, eps: np.ndarray, target: float) -> float:
    lo, hi = 0.0, 8.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if auc(y, degrade(p, mid, eps)) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------------------------------------------------------------------------------------
# B / C. Real calibration areas as finite populations
# ---------------------------------------------------------------------------------------

def production_loqo(df: pd.DataFrame, dens: pd.Series, pinned: tuple[str, ...], q: str) -> float:
    """The published sub-400 price for area q, fitted on the pinned areas without q."""
    from earthpv import sub400_capacity as sc
    train = [t for t in pinned if t != q]
    qd = dens.loc[train]
    cov = sc.coverage_ratio_by_size_and_density(None, train, THRESHOLD, qd, df=df,
                                                weighting="probability")
    rec = sc.area_recall_by_size_and_density(None, train, THRESHOLD, qd, df=df,
                                             weighting="probability")
    s = df[(df.quadrat == q) & (df.roof_area_m2 < 400)]
    a = s.roof_area_m2.to_numpy(float)
    d = np.full(len(a), float(dens.loc[q]))
    est = s.p_oof.to_numpy(float) * a * sc.apply_stratified_coverage_ratio(a, d, cov) \
        / sc.apply_stratified_area_recall(a, d, rec)
    return float(est.sum())


def experiment_bc(df: pd.DataFrame, dens: pd.Series, pinned: tuple[str, ...],
                  ns: list[int], R: int, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    import logging
    logging.getLogger("earthpv").setLevel(logging.WARNING)
    rng = np.random.default_rng(seed)
    small = df[df.roof_area_m2 < 400].copy()
    small["has_pv"] = small.has_pv.astype(bool)
    small["sbin"] = bin_of(small.p_oof.to_numpy(), SCORE_EDGES)
    small["abin"] = bin_of(small.roof_area_m2.to_numpy(), SIZE_EDGES)
    rows_b, rows_c = [], []
    for q in sorted(small.quadrat.unique()):
        s = small[small.quadrat == q]
        o = small[small.quadrat != q]
        y = s.pv_area_true_m2.to_numpy(float)
        truth = float(y.sum())
        npv = int(s.has_pv.sum())
        # C: census count x borrowed fill per size bin.
        fill = (o[o.has_pv].groupby("abin").pv_area_true_m2.mean()
                .reindex(range(N_SIZE)).fillna(o[o.has_pv].pv_area_true_m2.mean()))
        cnt = s[s.has_pv].groupby("abin").size().reindex(range(N_SIZE), fill_value=0)
        est_c = float((cnt * fill).sum())
        try:
            est_prod = production_loqo(df, dens, pinned, q)
        except Exception as e:  # noqa: BLE001
            print(f"production LOQO failed for {q}: {e}", flush=True)
            est_prod = np.nan
        base = {"quadrat": q, "pinned": q in pinned, "density": float(dens.loc[q]),
                "n_roofs": len(s), "n_pv": npv, "truth_m2": truth}
        rows_c.append({**base, "count_x_borrowed_fill_m2": est_c,
                       "rel_err": est_c / truth - 1 if truth > 0 else np.nan})
        prod_err = est_prod / truth - 1 if truth > 0 else np.nan
        if truth <= 0:
            rows_b.append({**base, "production_loqo_m2": est_prod, "production_rel_err": np.nan})
            continue
        # B: score-stratified sample, Neyman prior from the other areas.
        ids = np.arange(N_SCORE)
        idx = [np.flatnonzero(s.sbin.to_numpy() == h) for h in ids]
        keep = [i for i, ix in enumerate(idx) if len(ix) >= N_MIN_STRATUM]
        S_prior = np.array([o.pv_area_true_m2[o.sbin == h].std() for h in ids])[keep]
        S_prior = np.nan_to_num(S_prior)
        Nh = np.array([len(idx[i]) for i in keep])
        x_all = (s.p_oof * s.roof_area_m2).to_numpy(float)
        for n in ns:
            if n > len(s) / 2:
                continue
            alloc = allocate(n, Nh.astype(float), S_prior)
            if alloc is None:
                continue
            alloc = np.minimum(alloc, Nh)
            T = np.zeros(R)
            V = np.zeros(R)
            Tr = np.zeros(R)
            Vr = np.zeros(R)
            for i, nh, N in zip(keep, alloc, Nh):
                ix = idx[i]
                pick = np.argpartition(rng.random((R, N)), nh - 1, axis=1)[:, :nh]
                ys, xs = y[ix][pick], x_all[ix][pick]
                fpc = 1 - nh / N
                ybar = ys.mean(1)
                T += N * ybar
                V += N ** 2 * fpc * ys.var(1, ddof=1) / nh
                xbar = xs.mean(1)
                Rh = ybar / xbar
                Tr += Rh * x_all[ix].sum()
                Vr += N ** 2 * fpc * (ys - Rh[:, None] * xs).var(1, ddof=1) / nh
            # Roofs in strata too small to sample are counted whole (census).
            for i in set(ids) - set(keep):
                T += y[idx[i]].sum()
                Tr += y[idx[i]].sum()
            for ename, (TT, VV) in {"HT": (T, V), "ratio": (Tr, Vr)}.items():
                rows_b.append({**base, "production_loqo_m2": est_prod,
                               "production_rel_err": prod_err, "n": n, "estimator": ename,
                               **summarise(TT, VV, truth)})
        print(f"B/C {q} done (truth {truth:.0f} m2, production LOQO err {prod_err:+.2f})",
              flush=True)
    return pd.DataFrame(rows_b), pd.DataFrame(rows_c)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", default="pakistan")
    ap.add_argument("--buildings", type=Path, default=Path("data/roofclf/buildings.geoparquet"))
    ap.add_argument("--prob-dir", type=Path,
                    default=Path("data/roofclf_national_with_sppi/pakistan/prob"))
    ap.add_argument("--cell-density", type=Path,
                    default=Path("data/roofclf/national_cell_density.parquet"))
    ap.add_argument("--out", type=Path, default=Path("results/roofclf_survey_sim"))
    ap.add_argument("--reps", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261120)
    ap.add_argument("--skip-a", action="store_true")
    ap.add_argument("--skip-bc", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    from earthpv import density as dmod
    from earthpv import sub400_capacity as sc
    pinned = sc.PINNED_COVERAGE_QUADRATS[args.aoi]
    dom = dmod.calibrated_density_range(args.aoi)
    band_edge = band_edge_for(args.aoi, pinned)
    df, dens = calibration_table(args.buildings, args.aoi)
    small = df[df.roof_area_m2 < 400]
    meta = {"aoi": args.aoi, "band_edge_bldg_km2": band_edge, "domain": dom,
            "pinned": list(pinned), "score_edges": SCORE_EDGES.tolist(),
            "size_edges": SIZE_EDGES.tolist(), "reps": args.reps, "seed": args.seed,
            "auc_roofclf_lt400": auc(small.has_pv.to_numpy(bool), small.p_oof.to_numpy())}

    if not args.skip_a:
        frame = national_strata(args.prob_dir, args.cell_density, dom, band_edge,
                                args.out / "national_strata.parquet")
        qband = (dens >= band_edge).astype(int)
        pop, popmeta = build_population(frame, small, qband)
        meta["population"] = popmeta
        eps = np.random.default_rng(args.seed + 1).standard_normal(len(small))
        yb = small.has_pv.to_numpy(bool)
        pb = small.p_oof.to_numpy(float)
        rankers = {"roofclf": pop.p.to_numpy()}
        meta["degraded_rankers"] = {}
        for target in (0.78, 0.66):
            sig = sigma_for_auc(pb, yb, eps, target)
            name = f"auc{int(target * 100)}"
            rankers[name] = degrade(pop.p.to_numpy(), sig, eps[pop.bid.to_numpy()])
            meta["degraded_rankers"][name] = {"sigma_logit": sig,
                                              "auc_lt400": auc(yb, degrade(pb, sig, eps))}
        a_rows = experiment_a(pop, rankers, [0.4, 1.0, 2.5],
                              [100, 200, 400, 800, 1600, 3200], args.reps, args.seed)
        a_rows.to_csv(args.out / "a_national_precision.csv", index=False)

    if not args.skip_bc:
        b_rows, c_rows = experiment_bc(df, dens, pinned, [50, 100, 200, 400],
                                       min(args.reps, 1000), args.seed + 2)
        b_rows.to_csv(args.out / "b_area_populations.csv", index=False)
        c_rows.to_csv(args.out / "c_count_borrowed_fill.csv", index=False)

    meta_path = args.out / "meta.json"
    if meta_path.exists():  # a partial rerun (--skip-a / --skip-bc) keeps the other half's
        meta = {**json.loads(meta_path.read_text()), **meta}
    meta_path.write_text(json.dumps(meta, indent=2, default=float))
    print(json.dumps(meta, indent=2, default=float))


if __name__ == "__main__":
    main()

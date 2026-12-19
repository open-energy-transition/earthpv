"""Does roofclf price roofs under 50 m2 better than roof area alone? (2026-12-02)

Pakistan's sub-400 half floors the dense density band at 50 m2 and the sparse band not at
all (`sub400-capacity --size-floor-m2` default "0,50", set 2026-08-10 under THRESHOLD
weighting on the argument "13-14k flagged roofs, < 0.5% of capacity"). Under probability
weighting that floor removes 2.8M roofs and was never re-measured, while the sparse band,
which prices 2,937 of 2,957 in-domain cells, prices its smallest roofs at the largest
multiplier (area recall 0.22-0.26, so x3.8-4.5). This test decides one rule for both bands.

Method. The production calibration (`data/roofclf/buildings.geoparquet`, out-of-fold
`p_oof` from the 41-area LOQO fit, parcel label) and the production pricing functions,
called directly: `coverage_ratio_by_size_and_density` and `area_recall_by_size_and_density`
with `weighting="probability"`, applied per building as p x roof x coverage / recall, the
formula `probability_weighted_population` uses. Before anything else the tables fitted on
the 19 pinned areas at the deployment threshold must reproduce the published run's tables
(`--published-summary`) to 1e-4.

Each of the 19 pinned pricing areas (`PINNED_COVERAGE_QUADRATS["pakistan"]`) is held out in
turn: its labels never enter the precision threshold (which fixes the size-bin edges), the
density band edges or either table. The held-out area is priced at its own building
density. The null prices roof area alone through the same functions (every roof weight 1,
so recall is 1 and the coverage ratio is PV area per roof area by decile of all roofs): the
project's standing test that a ranking is also a level.

Strata by a building's own roof area: S = under 50 m2, M = 50-400 m2.

RULE, fixed before any result was read. Roofs under 50 m2 are MEASURED iff all hold, over
the 19 pinned areas, LOQO:
  R1  at least 10 areas carry mapped PV on roofs under 50 m2 (a price that cannot be tested
      on enough areas is not measured);
  R2  over those areas, roofclf's per-area |log(estimate / truth)| on S is smaller than the
      roof-area null's: one-sided Wilcoxon signed-rank p < 0.05;
  R3  roofclf's pooled ratio on S, sum of estimates / sum of truth, lies in [2/3, 3/2].
MEASURED     -> one rule for both bands: no floor (`--size-floor-m2 0,0`).
NOT MEASURED -> floor both bands at 50 m2 (`--size-floor-m2 50,50`), and the page says roofs
                under 50 m2 are not measured (never 0).
Reported, not deciding: the same numbers on M, every one of the 41 areas (non-pinned areas
priced from all 19), the areas with no mapped PV on S, and the same test at 25 and 75 m2.

    pixi run python scripts/roofclf_size_floor_test.py
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from earthpv.sppi import _precision_threshold
from earthpv.sub400_capacity import (DEFAULT_EXCLUDE, PINNED_COVERAGE_QUADRATS,
                                     apply_stratified_area_recall,
                                     apply_stratified_coverage_ratio,
                                     area_recall_by_size_and_density,
                                     coverage_ratio_by_size_and_density,
                                     quadrat_building_density_km2)

log = logging.getLogger("size_floor_test")
FLOOR = 50.0
SENSITIVITY_FLOORS = (25.0, 50.0, 75.0)
R1_MIN_AREAS = 10
R2_P = 0.05
R3_BAND = (2 / 3, 3 / 2)
EPS_M2 = 0.01


def fit(d: pd.DataFrame, quads: list[str], thr: float, qdens: pd.Series) -> tuple[dict, dict]:
    cov = coverage_ratio_by_size_and_density(None, quads, thr, qdens, df=d,
                                             weighting="probability")
    rec = area_recall_by_size_and_density(None, quads, thr, qdens, df=d,
                                          weighting="probability")
    return cov, rec


def price(roof: np.ndarray, w: np.ndarray, dens: float, cov: dict, rec: dict) -> np.ndarray:
    """Per-building predicted PV area, the production formula without the kWp factor."""
    dd = np.full(len(roof), dens)
    return w * roof * apply_stratified_coverage_ratio(roof, dd, cov) / \
        apply_stratified_area_recall(roof, dd, rec)


def reproduce(d: pd.DataFrame, pinned: list[str], thr: float, qdens: pd.Series,
              published: Path) -> float:
    cov, rec = fit(d, pinned, thr, qdens)
    pub = json.loads(published.read_text())
    worst = 0.0
    for key, mine, col in (("calibration_coverage_ratio_by_size_and_density", cov,
                            ("coverage_table", "coverage_ratio")),
                           ("calibration_area_recall_by_size_and_density", rec,
                            ("recall_table", "area_recall"))):
        for a, b in zip(mine["bands"], pub[key]["bands"]):
            x = pd.DataFrame(a[col[0]])[col[1]].to_numpy(float)
            y = pd.DataFrame(b[col[0]])[col[1]].to_numpy(float)
            worst = max(worst, float(np.max(np.abs(x - y))))
        worst = max(worst, float(np.max(np.abs(np.array(mine["band_edges"][1:-1])
                                                - np.array(pub[key]["band_edges"][1:-1])))))
    return worst


def per_area(d: pd.DataFrame, pinned: list[str], qdens: pd.Series) -> pd.DataFrame:
    y = d.has_pv.to_numpy().astype(bool)
    p = d.p_oof.to_numpy(float)
    q = d.quadrat.to_numpy()
    roof = d.roof_area_m2.to_numpy(float)
    pv = d.pv_area_true_m2.to_numpy(float)
    dn = d.assign(p_oof=1.0)  # the roof-area null through the same functions
    rows = []
    for name in sorted(d.quadrat.unique()):
        te = q == name
        thr = _precision_threshold(y[~te], p[~te], min_precision=0.5)
        cal = [c for c in pinned if c != name]
        cov, rec = fit(d, cal, thr, qdens)
        cov0, rec0 = fit(dn, cal, 0.0, qdens)
        dens = float(qdens[name])
        est = price(roof[te], p[te], dens, cov, rec)
        nul = price(roof[te], np.ones(te.sum()), dens, cov0, rec0)
        r_te, pv_te = roof[te], pv[te]
        band = int(np.searchsorted(np.array(cov["band_edges"]), dens, side="right") - 1)
        row = {"quadrat": name, "pinned": name in pinned, "density": dens,
               "band": "sparse" if band == 0 else "dense", "threshold": thr}
        for f in SENSITIVITY_FLOORS:
            for lab, m in ((f"lt{int(f)}", r_te < f), (f"{int(f)}to400", (r_te >= f) & (r_te < 400))):
                row[f"truth_{lab}"] = float(pv_te[m].sum())
                row[f"n_pv_{lab}"] = int((pv_te[m] > 0).sum())
                row[f"n_roofs_{lab}"] = int(m.sum())
                row[f"est_{lab}"] = float(est[m].sum())
                row[f"null_{lab}"] = float(nul[m].sum())
        rows.append(row)
        log.info("%s done", name)
    return pd.DataFrame(rows).set_index("quadrat")


def stratum_stats(e: pd.DataFrame, lab: str) -> dict:
    """roofclf against the roof-area null on one stratum, over areas with truth > 0."""
    t = e[f"truth_{lab}"]
    ok = t > 0
    ee, nn, tt = e.loc[ok, f"est_{lab}"], e.loc[ok, f"null_{lab}"], t[ok]
    le = np.abs(np.log(np.maximum(ee, EPS_M2) / tt))
    ln = np.abs(np.log(np.maximum(nn, EPS_M2) / tt))
    out = {"n_areas_with_pv": int(ok.sum()), "n_areas": int(len(e)),
           "n_pv_roofs": int(e.loc[ok, f"n_pv_{lab}"].sum()),
           "truth_m2": round(float(tt.sum()), 1),
           "roofclf": {"median_abs_rel_err": round(float((ee / tt - 1).abs().median()), 4),
                       "median_abs_log": round(float(le.median()), 4),
                       "pooled_ratio": round(float(ee.sum() / tt.sum()), 4),
                       "spearman": round(float(stats.spearmanr(ee, tt).statistic), 4)
                       if ok.sum() > 2 else None},
           "null": {"median_abs_rel_err": round(float((nn / tt - 1).abs().median()), 4),
                    "median_abs_log": round(float(ln.median()), 4),
                    "pooled_ratio": round(float(nn.sum() / tt.sum()), 4),
                    "spearman": round(float(stats.spearmanr(nn, tt).statistic), 4)
                    if ok.sum() > 2 else None}}
    if ok.sum() >= 2:
        dl = (ln - le).to_numpy()  # positive: roofclf closer to truth
        nb = int((dl > 0).sum())
        out["roofclf_vs_null"] = {
            "roofclf_better": f"{nb}/{len(dl)}",
            "median_dlog": round(float(np.median(dl)), 4),
            "wilcoxon_p_one_sided": round(float(stats.wilcoxon(dl, alternative="greater").pvalue), 4),
            "sign_p_one_sided": round(float(stats.binomtest(nb, len(dl), alternative="greater").pvalue), 4)}
    zero = e[~ok]
    if len(zero):
        out["areas_without_pv"] = {
            "n": int(len(zero)),
            "roofclf_est_m2": round(float(zero[f"est_{lab}"].sum()), 1),
            "null_est_m2": round(float(zero[f"null_{lab}"].sum()), 1)}
    return out


def decide(s: dict) -> dict:
    r1 = s["n_areas_with_pv"] >= R1_MIN_AREAS
    r2 = r1 and s["roofclf_vs_null"]["wilcoxon_p_one_sided"] < R2_P
    pr = s["roofclf"]["pooled_ratio"]
    r3 = R3_BAND[0] <= pr <= R3_BAND[1]
    measured = bool(r1 and r2 and r3)
    return {"R1_enough_areas": bool(r1), "R2_beats_roof_area": bool(r2),
            "R3_pooled_ratio_in_band": bool(r3), "measured": measured,
            "size_floor_m2": "0,0" if measured else "50,50"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", type=Path, default=Path("data/roofclf/buildings.geoparquet"))
    ap.add_argument("--summary", type=Path, default=Path("data/roofclf/summary.json"))
    ap.add_argument("--profile", type=Path, default=Path("results/calibration_quadrats.csv"))
    ap.add_argument("--published-summary", type=Path, default=Path(
        "data/roofclf_national_with_sppi/pakistan/density/sub400_central_summary.json"))
    ap.add_argument("--out", type=Path, default=Path("results/roofclf_size_floor_test"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    log.setLevel(logging.INFO)

    d = pd.read_parquet(args.table, columns=["quadrat", "roof_area_m2", "pv_area_true_m2",
                                             "has_pv", "p_oof"])
    d = d[~d.quadrat.isin(DEFAULT_EXCLUDE)].reset_index(drop=True)
    pinned = [c for c in PINNED_COVERAGE_QUADRATS["pakistan"]]
    prof = set(pd.read_csv(args.profile)["label"].astype(str))
    no_profile = sorted(set(d.quadrat) - prof)
    if set(pinned) - prof:
        raise SystemExit(f"pinned areas without a density row: {sorted(set(pinned) - prof)}")
    # farm areas and gap boxes registered after the profile was written have no building
    # density, so they cannot be placed in a band; they are no pricing area either
    d = d[~d.quadrat.isin(no_profile)].reset_index(drop=True)
    qdens = quadrat_building_density_km2(args.profile, sorted(d.quadrat.unique()))
    thr = float(json.loads(args.summary.read_text())["deployment_threshold"])

    worst = reproduce(d, pinned, thr, qdens, args.published_summary)
    print(f"reproduction of the published tables: max |diff| {worst:.2e}")
    if worst > 1e-4:
        raise SystemExit("the shipped functions do not reproduce the published tables")

    e = per_area(d, pinned, qdens)
    args.out.mkdir(parents=True, exist_ok=True)
    e.to_csv(args.out / "by_area.csv")

    pin = e[e.pinned]
    res = {"rule": {"floor_m2": FLOOR, "R1_min_areas": R1_MIN_AREAS, "R2_p": R2_P,
                    "R3_band": [round(x, 4) for x in R3_BAND]},
           "reproduction_max_abs_diff": worst,
           "areas_without_density_row_left_out": no_profile,
           "pinned": {}, "all_areas": {}, "pinned_by_band": {}}
    for f in SENSITIVITY_FLOORS:
        for lab in (f"lt{int(f)}", f"{int(f)}to400"):
            res["pinned"][lab] = stratum_stats(pin, lab)
            res["all_areas"][lab] = stratum_stats(e, lab)
    for b in ("sparse", "dense"):
        sub = pin[pin.band == b]
        res["pinned_by_band"][b] = {lab: stratum_stats(sub, lab) for lab in ("lt50", "50to400")}
    res["decision"] = decide(res["pinned"]["lt50"])
    for f in (25.0, 75.0):
        res[f"sensitivity_decision_at_{int(f)}"] = decide(res["pinned"][f"lt{int(f)}"])
    (args.out / "summary.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps({"decision": res["decision"], "lt50": res["pinned"]["lt50"],
                      "50to400": res["pinned"]["50to400"]}, indent=2))


if __name__ == "__main__":
    main()

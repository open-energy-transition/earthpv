"""Below which roof size does roofclf stop pricing PV better than roof area alone?

Runs for any country whose rooftop half below 400 m2 roofclf prices from mapped calibration
areas (`sub400-capacity`), and writes the size floor that `sub400-capacity` then applies by
default: `results/roofclf_size_floor_test/<aoi>/summary.json`. A register-priced half
(`scripts/sub400_band.py`, Germany, the UK, Switzerland) needs none of this: its band's lower
edge is a stand-in whose constant carries the roofs below it, not a domain boundary.

Method. The country's calibration table (`<calib-dir>/buildings.geoparquet`, out-of-fold
`p_oof`) and the production pricing functions, called directly:
`coverage_ratio_by_size_and_density` and `area_recall_by_size_and_density` with
`weighting="probability"`, applied per building as p x roof x coverage / recall, the formula
`probability_weighted_population` uses. Fitted on the pricing areas at the deployment
threshold, the tables must reproduce the country's last `sub400-capacity` run
(`--published-summary`) to 1e-4 before anything else is read; a country with no run yet
skips that check and the summary says so.

The pricing areas are the ones `sub400-capacity` prices with: the owner's pinned set
(`PINNED_COVERAGE_QUADRATS`) or, without one, the rate-ratio rule
(`select_calibrated_quadrats`). Every area with a density row is held out in turn: its labels
never enter the precision threshold (which fixes the size-bin edges), the density band edges
or either table, and it is priced at its own building density. The null prices roof area
alone through the same functions (every roof weight 1, so recall is 1 and the coverage ratio
is PV area per roof area by decile of all roofs): the project's standing test that a ranking
is also a level (`scripts/roofclf_yemen_pricing.py`).

RULE (owner, 2026-12-03). A band of roofs is MEASURED iff all hold over the pricing areas,
each held out in turn:
  R1  at least 10 areas carry mapped PV in it (a price that cannot be tested on enough areas
      is not measured);
  R2  over those areas, roofclf's per-area |log(estimate / truth)| is smaller than the
      roof-area null's: one-sided Wilcoxon signed-rank p < 0.05;
  R3  roofclf's pooled ratio, sum of estimates / sum of truth, lies in [2/3, 3/2].
The bands are fixed: under 25, 25-50, 50-100, 100-200 and 200-400 m2. The floor is the lowest
of 0, 25, 50, 100 and 200 m2 from which every band up to 400 m2 is measured. If even 200-400
m2 is not, roofclf prices nothing below 400 m2 in that country (Yemen's case) and
`sub400-capacity` refuses to run. One floor for every density band: no band holds enough
areas on its own.

How the rule got here, recorded so nobody mistakes it for a rule fixed before any data. On
2026-12-02 Pakistan was decided by one question fixed before that run: do roofs under 50 m2
beat roof area? (No: 50 m2.) The first general form, fixed on 2026-12-03 before it ran,
tested ALL roofs under each rung (under 25, under 50, under 100, ...) and took the rung below
the first that passed; on Pakistan it gave 100 m2, because roofs under 100 m2 as a block
include the roofs under 50 m2 already shown not to beat roof area, while 50-100 m2 on its own
does (13 of 19 areas, p 0.014). Testing each band on its own was chosen after seeing that
result, by the owner. The summary records both earlier decisions beside this one.

Reported, not deciding: every band and every cumulative stratum on the pricing areas and on
all areas (non-pricing areas priced from the pricing set), the decided floor's roofs by
density band and pooled, the areas with no mapped PV in a stratum, and 50-75 and 75-100 m2.

    pixi run python scripts/roofclf_size_floor_test.py --aoi pakistan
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
from earthpv.sub400_capacity import (DEFAULT_EXCLUDE,
                                     SIZE_FLOOR_TEST_DIR, apply_stratified_area_recall,
                                     apply_stratified_coverage_ratio,
                                     area_recall_by_size_and_density,
                                     coverage_ratio_by_size_and_density,
                                     quadrat_building_density_km2, select_calibrated_quadrats)

log = logging.getLogger("size_floor_test")
EDGES = (0.0, 25.0, 50.0, 100.0, 200.0, 400.0)   # the bands; the floor is one of EDGES[:-1]
REPORTED_BANDS = ((50.0, 75.0), (75.0, 100.0))
PAKISTAN_RUNG = 50.0  # the 2026-12-02 decision, made on roofs under 50 m2 alone
R1_MIN_AREAS = 10
R2_P = 0.05
R3_BAND = (2 / 3, 3 / 2)
EPS_M2 = 0.01
# roof-classifier's deployment threshold is the pooled cut at this precision
# (roofclf.evaluate); each held-out fold recomputes it without the held-out area.
DEPLOYMENT_MIN_PRECISION = 0.5


def lab(lo: float, hi: float) -> str:
    return f"{lo:g}to{hi:g}"


BANDS = [(EDGES[i], EDGES[i + 1]) for i in range(len(EDGES) - 1)]
STRATA = sorted({*BANDS, *REPORTED_BANDS,
                 *[(0.0, f) for f in EDGES[1:]],          # every roof under a rung
                 *[(f, 400.0) for f in EDGES[:-1]]})      # every roof a floor keeps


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


def reproduce(cov: dict, rec: dict, published: Path) -> float:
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


def per_area(d: pd.DataFrame, pricing: list[str], qdens: pd.Series) -> pd.DataFrame:
    y = d.has_pv.to_numpy().astype(bool)
    p = d.p_oof.to_numpy(float)
    q = d.quadrat.to_numpy()
    roof = d.roof_area_m2.to_numpy(float)
    pv = d.pv_area_true_m2.to_numpy(float)
    dn = d.assign(p_oof=1.0)  # the roof-area null through the same functions
    rows = []
    for name in sorted(d.quadrat.unique()):
        te = q == name
        thr = _precision_threshold(y[~te], p[~te], min_precision=DEPLOYMENT_MIN_PRECISION)
        cal = [c for c in pricing if c != name]
        cov, rec = fit(d, cal, thr, qdens)
        cov0, rec0 = fit(dn, cal, 0.0, qdens)
        dens = float(qdens[name])
        est = price(roof[te], p[te], dens, cov, rec)
        nul = price(roof[te], np.ones(te.sum()), dens, cov0, rec0)
        r_te, pv_te = roof[te], pv[te]
        band = int(np.searchsorted(np.array(cov["band_edges"]), dens, side="right") - 1)
        row = {"quadrat": name, "pricing": name in pricing, "density": dens,
               "band": band, "threshold": thr}
        for lo, hi in STRATA:
            m = (r_te >= lo) & (r_te < hi)
            k = lab(lo, hi)
            row[f"truth_{k}"] = float(pv_te[m].sum())
            row[f"n_pv_{k}"] = int((pv_te[m] > 0).sum())
            row[f"n_roofs_{k}"] = int(m.sum())
            row[f"est_{k}"] = float(est[m].sum())
            row[f"null_{k}"] = float(nul[m].sum())
        rows.append(row)
        log.info("%s done", name)
    return pd.DataFrame(rows).set_index("quadrat")


def stratum_stats(e: pd.DataFrame, k: str) -> dict:
    """roofclf against the roof-area null on one stratum, over areas with truth > 0."""
    t = e[f"truth_{k}"]
    ok = t > 0
    ee, nn, tt = e.loc[ok, f"est_{k}"], e.loc[ok, f"null_{k}"], t[ok]
    out = {"n_areas_with_pv": int(ok.sum()), "n_areas": int(len(e)),
           "n_pv_roofs": int(e.loc[ok, f"n_pv_{k}"].sum()),
           "n_roofs": int(e[f"n_roofs_{k}"].sum()),
           "truth_m2": round(float(tt.sum()), 1)}
    if ok.sum() == 0:
        return out
    le = np.abs(np.log(np.maximum(ee, EPS_M2) / tt))
    ln = np.abs(np.log(np.maximum(nn, EPS_M2) / tt))
    for key, v, lg in (("roofclf", ee, le), ("null", nn, ln)):
        out[key] = {"median_abs_rel_err": round(float((v / tt - 1).abs().median()), 4),
                    "median_abs_log": round(float(lg.median()), 4),
                    "pooled_ratio": round(float(v.sum() / tt.sum()), 4),
                    "spearman": round(float(stats.spearmanr(v, tt).statistic), 4)
                    if ok.sum() > 2 else None}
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
            "roofclf_est_m2": round(float(zero[f"est_{k}"].sum()), 1),
            "null_est_m2": round(float(zero[f"null_{k}"].sum()), 1)}
    return out


def measured(s: dict) -> dict:
    """R1-R3 on one stratum's statistics."""
    r1 = s["n_areas_with_pv"] >= R1_MIN_AREAS
    r2 = bool(r1 and s["roofclf_vs_null"]["wilcoxon_p_one_sided"] < R2_P)
    pr = s.get("roofclf", {}).get("pooled_ratio")
    r3 = pr is not None and R3_BAND[0] <= pr <= R3_BAND[1]
    return {"R1_enough_areas": bool(r1), "R2_beats_roof_area": r2,
            "R3_pooled_ratio_in_band": bool(r3), "measured": bool(r1 and r2 and r3)}


def band_floor(st: dict) -> tuple[float | None, list[dict]]:
    """The lowest floor from which every band up to 400 m2 is measured (None: not even
    200-400 m2), and each band's verdict."""
    verdicts = [{"band_m2": [lo, hi], **measured(st[lab(lo, hi)])} for lo, hi in BANDS]
    floor = None
    for i in range(len(BANDS) - 1, -1, -1):        # from the top down while bands pass
        if not verdicts[i]["measured"]:
            break
        floor = BANDS[i][0]
    return floor, verdicts


def cumulative_floor(st: dict) -> float:
    """The first general form (2026-12-03, superseded the same day): the rung below the first
    rung whose roofs, all of them under it, are measured. Recorded, not applied."""
    below = 0.0
    for f in EDGES[1:-1]:
        if measured(st[lab(0.0, f)])["measured"]:
            return below
        below = f
    return EDGES[-2]


def floor_string(floor: float, n_bands: int) -> str:
    return ",".join([f"{floor:g}"] * n_bands)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--calib-dir", type=Path, default=Path("data/roofclf"),
                    help="roof-classifier's output, the same directory sub400-capacity prices "
                    "with (both default to data/roofclf)")
    ap.add_argument("--profile", type=Path, default=None,
                    help="per-area building density (default results/calibration_quadrats.csv "
                    "for Pakistan, results/<aoi>_calibration_quadrats.csv otherwise)")
    ap.add_argument("--published-summary", type=Path, default=None,
                    help="the last sub400-capacity run's sub400_central_summary.json (default "
                    "data/roofclf_national_with_sppi/<aoi>/density/)")
    ap.add_argument("--out", type=Path, default=None,
                    help=f"default {SIZE_FLOOR_TEST_DIR}/<aoi>")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    log.setLevel(logging.INFO)
    aoi = args.aoi
    calib = args.calib_dir
    profile = args.profile or (Path("results/calibration_quadrats.csv") if aoi == "pakistan"
                               else Path("results") / f"{aoi}_calibration_quadrats.csv")
    published = args.published_summary or (
        Path("data/roofclf_national_with_sppi") / aoi / "density" / "sub400_central_summary.json")
    out = args.out or SIZE_FLOOR_TEST_DIR / aoi
    table = calib / "buildings.geoparquet"

    d = pd.read_parquet(table, columns=["quadrat", "roof_area_m2", "pv_area_true_m2",
                                        "has_pv", "p_oof"])
    d = d[~d.quadrat.isin(DEFAULT_EXCLUDE)].reset_index(drop=True)
    pricing, _ = select_calibrated_quadrats(calib / "folds.csv", aoi=aoi)
    prof = set(pd.read_csv(profile)["label"].astype(str))
    if set(pricing) - prof:
        raise SystemExit(f"pricing areas without a density row in {profile}: "
                         f"{sorted(set(pricing) - prof)}")
    # areas registered after the profile was written have no building density, so they
    # cannot be placed in a band; they are no pricing area either
    no_profile = sorted(set(d.quadrat) - prof)
    d = d[~d.quadrat.isin(no_profile)].reset_index(drop=True)
    qdens = quadrat_building_density_km2(profile, sorted(d.quadrat.unique()))
    thr = float(json.loads((calib / "summary.json").read_text())["deployment_threshold"])

    cov, rec = fit(d, pricing, thr, qdens)
    n_bands = len(cov["band_edges"]) - 1
    if published.exists():
        worst = reproduce(cov, rec, published)
        print(f"reproduction of {published}: max |diff| {worst:.2e}")
        if worst > 1e-4:
            raise SystemExit("the shipped functions do not reproduce that run's tables")
    else:
        worst = None
        print(f"no sub400-capacity run at {published}: reproduction not checked")

    e = per_area(d, pricing, qdens)
    out.mkdir(parents=True, exist_ok=True)
    e.to_csv(out / "by_area.csv")

    pr = e[e.pricing]
    labs = [lab(lo, hi) for lo, hi in STRATA]
    st = {k: stratum_stats(pr, k) for k in labs}
    floor, verdicts = band_floor(st)
    measured_any = floor is not None
    decision = {"sub400_measured": measured_any,
                "size_floor_m2_value": floor,
                "size_floor_m2": floor_string(floor, n_bands) if measured_any else None,
                "bands": verdicts}
    if measured_any:
        decision["kept_roofs_reported"] = {"from_m2": floor, **measured(st[lab(floor, 400.0)])}
    cum = cumulative_floor(st)
    res = {"aoi": aoi,
           "rule": {"bands_m2": [list(b) for b in BANDS], "R1_min_areas": R1_MIN_AREAS,
                    "R2_p": R2_P, "R3_band": [round(x, 4) for x in R3_BAND]},
           # what sub400-capacity checks before it applies the floor: the same table, cut
           # and pricing areas it prices with
           "fingerprint": {"table": str(table), "deployment_threshold": thr,
                           "pricing_areas": sorted(pricing), "density_bands": n_bands},
           "reproduction_max_abs_diff": worst,
           "areas_without_density_row_left_out": no_profile,
           "decision": decision,
           "superseded_first_form_2026_12_03": {
               "rule": "rung below the first rung whose roofs, all of them under it, are measured",
               "size_floor_m2": floor_string(cum, n_bands)},
           "pricing_areas": st,
           "all_areas": {k: stratum_stats(e, k) for k in labs}}
    if measured_any:
        lo_band = lab(floor, next(hi for lo, hi in BANDS if lo == floor))
        res["pricing_areas_by_density_band"] = {
            str(b): {k: stratum_stats(pr[pr.band == b], k)
                     for k in (lo_band, lab(floor, 400.0))}
            for b in sorted(pr.band.unique())}
    if aoi == "pakistan":
        m = measured(st[lab(0.0, PAKISTAN_RUNG)])
        res["pakistan_rule_2026_12_02"] = {
            "under_m2": PAKISTAN_RUNG, **m,
            "size_floor_m2": floor_string(0.0 if m["measured"] else PAKISTAN_RUNG, n_bands)}
    (out / "summary.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps({k: res[k] for k in ("decision", "superseded_first_form_2026_12_03",
                                          "pakistan_rule_2026_12_02") if k in res}, indent=2))
    for k in labs:
        s = st[k]
        v = s.get("roofclf_vs_null", {})
        print(f"{k:>10}: areas {s['n_areas_with_pv']:>2}/{s['n_areas']}, PV roofs "
              f"{s['n_pv_roofs']:>6}, roofclf closer {v.get('roofclf_better', '-'):>6}, "
              f"p {v.get('wilcoxon_p_one_sided', float('nan')):.3f}, median |log| "
              f"{s.get('roofclf', {}).get('median_abs_log', float('nan')):.2f} vs "
              f"{s.get('null', {}).get('median_abs_log', float('nan')):.2f}, pooled "
              f"{s.get('roofclf', {}).get('pooled_ratio', float('nan')):.2f}")


if __name__ == "__main__":
    main()

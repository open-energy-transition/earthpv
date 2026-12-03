#!/usr/bin/env python
"""Yemen's household-roof level, priced the way `sub400-capacity` prices it, one building
area held out at a time.

The donor test (`roofclf_yemen_donor.py`) settled ranking: Yemen's own fit ranks its areas
at median AUC 0.833. A capacity figure needs the level too. For each building area this
fits the coverage ratio and area recall on the other areas with the shipped functions
(`coverage_ratio_by_size_and_density`, `area_recall_by_size_and_density`, two density
strata, pooled fallbacks) and prices the held-out area's PV on roofs below 400 m2 as the
chain does: score x roof area x coverage / recall (`probability`, the default since
2026-10-25), flag x roof area x coverage / recall (`threshold`), and roof area x ratio with
no classifier (`null`, every score set to 1). Yemen's precision-0.5 threshold flags only 1
to 13 calibration roofs, and the chain's fallbacks count flagged roofs even under
probability weighting, so `probability` collapses to one pooled ratio while `null` keeps
its strata; `probability_strat` gives the score the same strata (threshold 0: size deciles
of every roof, weights still p). Truth is the area's mapped PV area on roofs below 400 m2
(parcel label).

Scores are the own fit's held-out `p_oof` (`data/roofclf_yemen_nobf`, 25 areas, the
16-feature model). A building box registered after that fit (Ghayl Bawazir, 2026-10-31,
no PV) joins as a target and as calibration: its table is built here (cached beside the
output) and scored by the fit's deployment model, which never saw it; the other areas'
scores stay those of fits without it. `--fitted-only` keeps to the fit's 25. `--fit DIR`
prices another fit's held-out scores instead: the 29-area refit (`data/roofclf_yemen_q29`,
2026-11-27) or its cell-normalised scores (`data/roofclf_yemen_q29/analysis/cellnorm`, from
`roofclf_yemen_cellnorm.py`, with `--fitted-only` since it has no deployment model here).
The threshold
is the precision-0.5 cut on every other area's scores, as in
`roofclf_soft_capacity_check.py`. Calibration sets, the held-out area always left out:

  shipped   every registered area, building and farm, with rate_ratio in [0.5, 2]: what
            `sub400-capacity` would select for Yemen
  building  every building box, no rate_ratio gate
  towns     the other town boxes only (>= 800 bldg/km2, all 1 km)
  sampled   the other boxes drawn at random by density stratum (`_s<k>`, `_s<k>w<n>`)
            only: the level fitted on a random sample (2026-11-27)

Areas with no mapped PV are priced too and reported as predicted m2 against a truth of 0.

    pixi run python scripts/roofclf_yemen_pricing.py results/yemen_roofclf_transfer/pricing_loqo.csv
    pixi run python scripts/roofclf_yemen_pricing.py \
        results/yemen_roofclf_transfer/pricing_loqo_fitted.csv --fitted-only
    pixi run python scripts/roofclf_yemen_pricing.py data/roofclf_yemen_q29/analysis/pricing_cellnorm.csv \
        --fitted-only --fit data/roofclf_yemen_q29/analysis/cellnorm
"""
import re
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from earthpv import overture  # noqa: E402
from earthpv import roofclf as rc  # noqa: E402
from earthpv.labels import geodesic_area_m2  # noqa: E402
from earthpv.sppi import _precision_threshold  # noqa: E402
from earthpv.sub400_capacity import (DEFAULT_RATIO_HI, DEFAULT_RATIO_LO,  # noqa: E402
                                     apply_stratified_area_recall,
                                     apply_stratified_coverage_ratio,
                                     area_recall_by_size_and_density,
                                     coverage_ratio_by_size_and_density)

OUT = Path(sys.argv[1])
LABELS = Path("data/labels/yemen")
FIT = Path(sys.argv[sys.argv.index("--fit") + 1] if "--fit" in sys.argv else "data/roofclf_yemen_nobf")
SAMPLED = re.compile(r".*_s[1-8](?:w\d+)?[b-h]?$")   # a box drawn at random by density stratum
COLS = ["quadrat", "roof_area_m2", "pv_area_true_m2", "has_pv", "p_oof"]
d = pd.read_parquet(FIT / "buildings.geoparquet", columns=COLS)
fitted = set(d.quadrat.unique())
if "--fitted-only" not in sys.argv:
    model, feats = rc.load_model(FIT / "model_full.json")
    for stem in rc.discover_quadrats(LABELS, farm=False):
        if (name := rc.quadrat_label(stem)) in fitted:
            continue
        cache = OUT.with_name(f"{name}_buildings.parquet")
        if not cache.exists():
            t = rc.building_table(stem, "YEM", Path("data/composites/yemen"), None, None,
                                  LABELS, overture.connect(), parcel_label=True)
            t.drop(columns="geometry").to_parquet(cache)
        t = pd.read_parquet(cache)
        t["p_oof"] = rc.predict_proba(model, rc.design_matrix(t, feats))
        d = pd.concat([d, t[COLS]], ignore_index=True)
areas = sorted(d.quadrat.unique())
farm = {a for a in areas if "_farm" in a}
building = [a for a in areas if a not in farm]

# each area's own building density (all sizes) over its boundary's geodesic area
km2 = {}
for a in areas:
    f = next(LABELS.glob(f"{a}_calib_*_boundary.geojson"))
    km2[a] = geodesic_area_m2(gpd.read_file(f).geometry.union_all()) / 1e6
qdens = d.groupby("quadrat").size() / pd.Series(km2)
towns = [a for a in building if qdens[a] >= 800]
g = d.groupby("quadrat")
rate_ratio = g.p_oof.mean() / g.has_pv.mean().clip(lower=1e-9)
y = d.has_pv.to_numpy(bool)
p = d.p_oof.to_numpy(float)
q = d.quadrat.to_numpy()
roof, pv = d.roof_area_m2.to_numpy(float), d.pv_area_true_m2.to_numpy(float)


def price(cal: list[str], target: str, thr: float, weighting: str, score: np.ndarray) -> float:
    df = d.assign(p_oof=score)
    cov = coverage_ratio_by_size_and_density(None, cal, thr, qdens, df=df, weighting=weighting)
    rec = area_recall_by_size_and_density(None, cal, thr, qdens, df=df, weighting=weighting)
    t = (q == target) & (roof < 400)
    w = score[t] if weighting == "probability" else (score[t] >= thr).astype(float)
    dens = np.full(t.sum(), qdens[target])
    return float((w * roof[t] * apply_stratified_coverage_ratio(roof[t], dens, cov)
                  / apply_stratified_area_recall(roof[t], dens, rec)).sum())


rows = []
for a in building:
    te = q == a
    thr = _precision_threshold(y[~te], p[~te], min_precision=0.5)
    sets = {"shipped": [c for c in areas if c != a
                        and DEFAULT_RATIO_LO <= rate_ratio[c] <= DEFAULT_RATIO_HI],
            "building": [c for c in building if c != a],
            "towns": [c for c in towns if c != a],
            "sampled": [c for c in building if c != a and SAMPLED.match(c)]}
    truth = pv[te & (roof < 400)].sum()
    for cs, cal in sets.items():
        r = {"area": a, "town": a in towns, "density": round(qdens[a], 1), "calset": cs,
             "n_cal": len(cal), "truth_m2": truth, "threshold": thr,
             "n_flagged_cal": int((d.quadrat.isin(cal) & (d.p_oof >= thr)).sum())}
        r["probability"] = price(cal, a, thr, "probability", p)
        r["probability_strat"] = price(cal, a, 0.0, "probability", p)
        r["threshold_m2"] = price(cal, a, thr, "threshold", p)
        r["null"] = price(cal, a, 0.5, "probability", np.ones_like(p))
        rows.append(r)
e = pd.DataFrame(rows).rename(columns={"threshold_m2": "thresholded"})
e.to_csv(OUT, index=False)

pd.set_option("display.width", 200)
print("rate_ratio of every area:", rate_ratio.round(2).to_dict())
PRICINGS = ("null", "thresholded", "probability", "probability_strat")
show = e.assign(**{k: e[k].round(0) for k in ("truth_m2",) + PRICINGS})
print(show.drop(columns=["threshold"]).to_string(index=False))
for cs in ("shipped", "building", "towns", "sampled"):
    s = e[(e.calset == cs) & (e.truth_m2 > 0)]
    print(f"\n== {cs}")
    for scope, m in (("towns", s.town), ("all with PV", s.town | ~s.town)):
        ss = s[m]
        line = []
        for k in PRICINGS:
            err = (ss[k] - ss.truth_m2).abs() / ss.truth_m2
            lg = np.abs(np.log(np.maximum(ss[k], 1.0) / ss.truth_m2))
            closer = int((lg < np.abs(np.log(np.maximum(ss["null"], 1.0) / ss.truth_m2))).sum())
            line.append(f"    {k:<17} median err {err.median():.3f}, closer than null "
                        f"{closer}/{len(ss)}, est/truth "
                        f"{', '.join(f'{v:.2f}' for v in ss[k] / ss.truth_m2)}")
        print(f"  {scope} ({len(ss)}: {', '.join(ss.area)}):\n" + "\n".join(line))
    z = e[(e.calset == cs) & (e.truth_m2 == 0)]
    print(f"  no-PV areas ({', '.join(z.area)}), predicted m2: "
          + "; ".join(f"{k} {z[k].round(0).astype(int).tolist()}" for k in PRICINGS))

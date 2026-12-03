#!/usr/bin/env python
"""Yemen's roofclf with a donor: leave one Yemeni area out, as `roofclf.evaluate` does with
`--extra-table`, for Pakistan and France at 25% and 50% of the likelihood, on the model
without `bf_confidence` (`MODEL_FEATURES` since 2026-10-30).

Inputs are the `roof-classifier` runs of 2026-10-30: `data/roofclf_yemen_nobf` (Yemen's 25
areas, own fit), `data/roofclf_nobf` (Pakistan's 30 quadrats) and `data/roofclf_france_nobf`
(France's 13 communes); the `_pk25`/`_pk50` runs' out-of-fold scores check this
re-implementation (max |p| difference 1e-3 to 3e-3). Writes one row per Yemeni area with PV
and variant (AUC, within-size AUC, level = sum p / PV roofs below 400 m2) and caches the
out-of-fold scores beside it (`*_oof.npz`).

Measured 2026-10-30 (docs/experiments.md, "One roofclf for every country?"): Yemen's own fit
wins over its 18 areas with PV (median AUC 0.833); Pakistan as donor adds +0.005 to +0.007
to the 6 towns (5 of 6 better, p = 0.44) and costs 0.035 to 0.076 in the 12 farm areas;
France ties in the farm areas and costs 0.026 to 0.045 in the towns.

    python scripts/roofclf_yemen_donor.py results/yemen_roofclf_transfer/donor_loqo_nobf.csv
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, "src")
from earthpv import roofclf as rc  # noqa: E402

OUT = sys.argv[1]
F = rc.MODEL_FEATURES
ye = gpd.read_parquet("data/roofclf_yemen_nobf/buildings.geoparquet").drop(columns="geometry")
don = {"PK": "data/roofclf_nobf/buildings.geoparquet",
       "FR": "data/roofclf_france_nobf/buildings.geoparquet"}
EX = {k: (rc.design_matrix(t, F), t.has_pv.to_numpy(float))
      for k, t in ((k, gpd.read_parquet(p).drop(columns="geometry")) for k, p in don.items())}
VARIANTS = {"own": None, "PK25": ("PK", 0.25), "PK50": ("PK", 0.5),
            "FR25": ("FR", 0.25), "FR50": ("FR", 0.5)}


def oof(variant):
    v = VARIANTS[variant]
    out = np.full(len(ye), np.nan)
    for name in ye.quadrat.unique():
        te = (ye.quadrat == name).to_numpy()
        tr = ~te
        if ye.loc[tr, "has_pv"].nunique() < 2:
            continue
        m = rc.fit_with_extra(rc.design_matrix(ye[tr], F), ye.loc[tr, "has_pv"].to_numpy(float),
                              None if v is None else EX[v[0]], 0.5 if v is None else v[1])
        out[te] = rc.predict_proba(m, rc.design_matrix(ye[te], F))
    return variant, out


CACHE = OUT.replace(".csv", "_oof.npz")
try:
    P = dict(np.load(CACHE))
except FileNotFoundError:
    with ProcessPoolExecutor(5) as ex:
        P = dict(ex.map(oof, VARIANTS))
    np.savez(CACHE, **P)

# the production runs' own out-of-fold scores, as a check on this re-implementation
for v, d in (("own", "roofclf_yemen_nobf"), ("PK25", "roofclf_yemen_pk25"),
             ("PK50", "roofclf_yemen_pk50")):
    ref = pd.read_parquet(f"data/{d}/buildings.geoparquet", columns=["p_oof"]).p_oof.to_numpy()
    print(f"check {v}: max |p - p_oof({d})| = {np.nanmax(np.abs(P[v] - ref)):.2e}")

rows = []
for q, g in ye.groupby("quadrat"):
    if not 0 < g.has_pv.sum() < len(g):
        continue
    idx = g.index.to_numpy()
    small = (g.roof_area_m2 < 400).to_numpy()
    y = g.has_pv.to_numpy()
    for v, p in P.items():
        pq = p[idx]
        rows.append({"area": q, "kind": "farm" if q.endswith("_farm") else "town",
                     "variant": v, "n_pv": int(y.sum()), "auc": rc.auc(y, pq),
                     "auc_within": rc.auc_within_size(y, pq, g.roof_area_m2.to_numpy())[0],
                     "level_sub400": pq[small].sum() / max(y[small].sum(), 1)})
r = pd.DataFrame(rows)
r.to_csv(OUT, index=False)
pd.set_option("display.width", 200)
print(r.pivot(index=["kind", "area", "n_pv"], columns="variant", values="auc").round(3)
      .to_string())
for kind in ("town", "farm", None):
    x = r if kind is None else r[r.kind == kind]
    w = x.pivot(index="area", columns="variant", values="auc")
    lv = x.pivot(index="area", columns="variant", values="level_sub400")
    print(f"\n== {kind or 'all'} ({len(w)} areas): median AUC",
          w.median().round(4).to_dict())
    for v in ("PK25", "PK50", "FR25", "FR50"):
        d = (w[v] - w["own"]).dropna()
        nz = d[d != 0]
        p = stats.wilcoxon(nz).pvalue if len(nz) >= 6 else float("nan")
        print(f"  {v} - own: median {d.median():+.4f}, better {(d > 0).sum()}/{len(d)}, "
              f"wilcoxon p={p:.3g}; median |log2 level| {np.log2(lv[v]).abs().median():.2f} "
              f"(own {np.log2(lv['own']).abs().median():.2f})")

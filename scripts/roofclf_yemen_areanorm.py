#!/usr/bin/env python
"""Does roofclf keep its ranking, and lose its between-area level errors, when every spectral
feature is expressed relative to its own area (median / IQR within the area, a stand-in for
within-cell normalisation at deployment)? LOQO over the 29 Yemeni areas, roofclf's own
logistic fit. Writes a table with the new p_oof for the pricing check.

The first test of 2026-11-27; `roofclf_yemen_cellnorm.py` is the deployable form (the cell,
not the calibration area, sets the median and IQR).

    pixi run python scripts/roofclf_yemen_areanorm.py <out.parquet>
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.path.insert(0, "src")
from earthpv import roofclf as rc  # noqa: E402

SRC = Path("data/roofclf_yemen_q29/buildings.geoparquet")
OUT = Path(sys.argv[1])
d = pd.read_parquet(SRC)
d = d.drop(columns=[c for c in d.columns if c == "geometry"])
feats = rc.MODEL_FEATURES
X = rc.design_matrix(d, feats)
y = d.has_pv.to_numpy(bool).astype(float)
q = d.quadrat.to_numpy()

Xn = X.copy()
for a in np.unique(q):
    m = q == a
    med = np.median(X[m], axis=0)
    iqr = np.subtract(*np.percentile(X[m], [75, 25], axis=0))
    iqr = np.where(iqr > 0, iqr, 1.0)
    Xn[m] = (X[m] - med) / iqr
k = feats.index("log_roof_area")
Xn[:, k] = X[:, k]  # roof size stays absolute


def loqo(M):
    p = np.zeros(len(y))
    for a in np.unique(q):
        te = q == a
        p[te] = rc.predict_proba(rc.fit_logistic(M[~te], y[~te]), M[te])
    return p


res = {}
for name, M in (("raw", X), ("area_normalised", Xn)):
    p = loqo(M)
    d[f"p_{name}"] = p
    rows = []
    for a, g in d.assign(p=p).groupby("quadrat"):
        s = g[g.roof_area_m2 < 400]
        rows.append(dict(area=a, auc=rc.auc(g.has_pv, g.p) if 0 < g.has_pv.sum() < len(g) else np.nan,
                         mean_p=s.p.mean(),
                         pv_per_roof=(s.pv_area_roof_m2 + s.pv_area_yard_overhang_m2).sum() / s.roof_area_m2.sum()))
    r = pd.DataFrame(rows).set_index("area")
    b = r[~r.index.str.contains("farm")]
    rho = spearmanr(b.mean_p, b.pv_per_roof)[0]
    res[name] = r
    print(f"{name:16s} median AUC {r.auc.median():.3f} (building {b.auc.median():.3f}); "
          f"Ghayl Bawazir mean p {r.loc['ghayl_bawazir_fa1', 'mean_p']:.4f}, median of PV towns "
          f"{b.loc[b.pv_per_roof > 0.005, 'mean_p'].median():.4f}; between-box Spearman {rho:.2f}")
print(pd.concat({k: v[["auc", "mean_p"]] for k, v in res.items()}, axis=1).round(4).to_string())
OUT.parent.mkdir(parents=True, exist_ok=True)
d.assign(p_oof=d.p_area_normalised)[["quadrat", "roof_area_m2", "pv_area_true_m2", "has_pv", "p_oof"]].to_parquet(OUT)

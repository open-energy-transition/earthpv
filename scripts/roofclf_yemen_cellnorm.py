#!/usr/bin/env python
"""roofclf on features normalised WITHIN THE 0.1 deg CELL (median/IQR over every VIDA building
the national pass sees in that cell), as deployment would do it. LOQO over the 29 areas;
writes the p_oof table for the pricing check and the cell statistics for deployment.

2026-11-27 on the 29-area refit (`data/roofclf_yemen_q29`): median AUC 0.833 (0.845 raw),
Ghayl Bawazir's mean score falls from about 7 times the PV towns' to 1.6 times. Needs every
calibration cell in `roofclf_yemen_feature_dump.py`'s output. Not in `roofclf.py`: deploying
it would need the normalisation in `building_table`, national scoring and a guard.

    pixi run python scripts/roofclf_yemen_cellnorm.py \
        data/roofclf_yemen_q29/analysis/cellnorm/buildings.geoparquet
"""
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.path.insert(0, "src")
from earthpv import roofclf as rc  # noqa: E402

FEAT = Path("data/roofclf_yemen_features/cells")
OUT = Path(sys.argv[1])
feats = rc.MODEL_FEATURES
NORM = [f for f in feats if f != "log_roof_area"]


def cell_stats(cells):
    rows = []
    for c in cells:
        p = FEAT / f"{c}.parquet"
        if not p.exists():
            continue
        x = pd.read_parquet(p)
        x["bf_confidence"] = 0.0
        if x.empty:
            continue
        X = pd.DataFrame(rc.design_matrix(x, feats), columns=feats)[NORM].dropna()
        q1, med, q3 = (X.quantile(v) for v in (0.25, 0.5, 0.75))
        rows.append(pd.concat({"med": med, "iqr": (q3 - q1).replace(0, 1.0)}).rename(c))
    return pd.DataFrame(rows)


man = pd.read_parquet(FEAT / "_manifest.parquet")
d = gpd.read_parquet("data/roofclf_yemen_q29/buildings.geoparquet")
rp = d.geometry.representative_point()
ix = np.floor((rp.x.to_numpy()[:, None] - man.lon0.to_numpy()[None, :]) / 0.1)
iy = np.floor((rp.y.to_numpy()[:, None] - man.lat0.to_numpy()[None, :]) / 0.1)
hit = (ix == 0) & (iy == 0)
assert (hit.sum(1) == 1).all(), f"{(hit.sum(1) != 1).sum()} buildings without exactly one cell"
d["cell"] = man.cell.to_numpy()[hit.argmax(1)]
st = cell_stats(sorted(d.cell.unique()))
missing = set(d.cell) - set(st.index)
assert not missing, f"cells not dumped yet: {sorted(missing)}"
st.to_parquet(OUT.with_name("cell_stats_calibration.parquet"))

X = rc.design_matrix(d.drop(columns="geometry"), feats)
Xn = X.copy()
cols = [feats.index(f) for f in NORM]
med = st.loc[d.cell, [("med", f) for f in NORM]].to_numpy()
iqr = st.loc[d.cell, [("iqr", f) for f in NORM]].to_numpy()
Xn[:, cols] = (X[:, cols] - med) / iqr
y = d.has_pv.to_numpy(bool).astype(float)
q = d.quadrat.to_numpy()


def loqo(M):
    p = np.zeros(len(y))
    for a in np.unique(q):
        te = q == a
        p[te] = rc.predict_proba(rc.fit_logistic(M[~te], y[~te]), M[te])
    return p


for name, M in (("raw", X), ("cell_normalised", Xn)):
    p = loqo(M)
    t = d.assign(p=p)
    rows = []
    for a, g in t.groupby("quadrat"):
        s = g[g.roof_area_m2 < 400]
        rows.append(dict(area=a, auc=rc.auc(g.has_pv, g.p) if 0 < g.has_pv.sum() < len(g) else np.nan,
                         mean_p=s.p.mean(),
                         pv_per_roof=(s.pv_area_roof_m2 + s.pv_area_yard_overhang_m2).sum() / s.roof_area_m2.sum()))
    r = pd.DataFrame(rows).set_index("area")
    b = r[~r.index.str.contains("farm")]
    print(f"{name:16s} median AUC {r.auc.median():.3f} (building {b.auc.median():.3f}); Ghayl Bawazir "
          f"mean p {r.loc['ghayl_bawazir_fa1', 'mean_p']:.4f}, PV towns median "
          f"{b.loc[b.pv_per_roof > 0.005, 'mean_p'].median():.4f}; between-box Spearman "
          f"{spearmanr(b.mean_p, b.pv_per_roof)[0]:.2f}; Huth s1 AUC {r.loc['huth_s1', 'auc']:.3f}")
    if name == "cell_normalised":
        OUT.parent.mkdir(parents=True, exist_ok=True)
        d.drop(columns="geometry").assign(p_oof=p)[
            ["quadrat", "roof_area_m2", "pv_area_true_m2", "has_pv", "p_oof"]].to_parquet(OUT)
        model = rc.fit_logistic(Xn, y)
        import json
        json.dump({"w": model["w"].tolist(), "mu": model["mu"].tolist(), "sd": model["sd"].tolist(),
                   "features": feats, "normalised": NORM, "normalisation": "cell median / IQR",
                   "area_weighted_zonal": True},
                  open(OUT.with_name("model_cellnorm.json"), "w"), indent=1)

#!/usr/bin/env python
"""National household-roof PV for Yemen (buildings < 400 m2), three ways, from the per-building
feature dump of every cell (data/roofclf_yemen_features/cells):

  design      the eight stratified random boxes alone: per-building PV rate of each density
              stratum's box x that stratum's buildings (Hansen-Hurwitz, one draw per stratum)
  null        roof area x the chain's coverage ratio and area recall (size decile x density
              band), fitted on the random boxes, every score set to 1
  roofclf     the 29-area model on CELL-NORMALISED features, priced by the chain
              (`probability` and `probability_strat`), coverage ratio and recall fitted on
              the random boxes only

Estimand: PV area on parcels of buildings < 400 m2 (`pv_area_true_m2`, roof + yard), as the
chain prices it, and the rooftop share (roof + overhang) for the design estimate.
Intervals: the chain's boxes resampled with replacement (B draws); the design estimate by
the collapsed-strata pair bootstrap.

2026-11-27 (B 200), level from the eight wave-1 boxes: null 526 MWp (90% 102 to 1,506),
cell-normalised roofclf 544 (0 to 671), design rooftop 479 (119 to 839), design parcel 824
(285 to 1,363). Later waves' boxes (`<place>_s<k>w<n>`) join the random set and their
stratum's mean once mapped and in the table.

    pixi run python scripts/roofclf_yemen_national.py data/roofclf_yemen_q29/national_b200 200
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from earthpv import roofclf as rc  # noqa: E402
from earthpv.labels import geodesic_area_m2  # noqa: E402
from earthpv.sppi import _precision_threshold  # noqa: E402
from earthpv.sub400_capacity import (apply_stratified_area_recall,  # noqa: E402
                                     apply_stratified_coverage_ratio,
                                     area_recall_by_size_and_density,
                                     coverage_ratio_by_size_and_density)

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
B = int(sys.argv[2]) if len(sys.argv) > 2 else 200
KWP = 0.18
A = Path("data/roofclf_yemen_q29/analysis/cellnorm")   # roofclf_yemen_cellnorm.py's output
FEAT = Path("data/roofclf_yemen_features/cells")
feats = rc.MODEL_FEATURES
NORM = [f for f in feats if f != "log_roof_area"]
m = json.load(open(A / "model_cellnorm.json"))
model = {"w": np.array(m["w"]), "mu": np.array(m["mu"]), "sd": np.array(m["sd"])}
cols = [feats.index(f) for f in NORM]

# ---- national per-building arrays (roofs < 400 m2) ---------------------------------------
from shapely.geometry import box  # noqa: E402

man = pd.read_parquet(FEAT / "_manifest.parquet")
grid = pd.read_parquet("data/predictions/yemen/density/grid.geoparquet",
                       columns=["cell", "n_buildings", "bldg_density_km2"]).set_index("cell")
c = grid.sort_values("bldg_density_km2")
share = c.n_buildings.cumsum() / c.n_buildings.sum()
edges = [0.0] + [float(c.bldg_density_km2[share >= i / 8].iloc[0]) for i in range(1, 8)] + [np.inf]
grid["stratum"] = np.digitize(grid.bldg_density_km2, edges[1:-1]) + 1
roof, p, dens, cell_ix = [], [], [], []
for k, r in enumerate(man.itertuples()):
    f = FEAT / f"{r.cell}.parquet"
    x = pd.read_parquet(f)
    if x.empty:
        continue
    x["bf_confidence"] = 0.0
    X = rc.design_matrix(x, feats)
    ok = ~np.isnan(X).any(1)
    Xn = X.copy()
    med = np.nanmedian(X[ok][:, cols], axis=0)
    q1, q3 = np.nanpercentile(X[ok][:, cols], [25, 75], axis=0)
    iqr = np.where(q3 - q1 > 0, q3 - q1, 1.0)
    Xn[:, cols] = (X[:, cols] - med) / iqr
    pp = np.full(len(x), np.nan)
    pp[ok] = rc.predict_proba(model, Xn[ok])
    small = x.roof_area_m2.to_numpy() < 400
    km2 = geodesic_area_m2(box(r.lon0, r.lat0, r.lon0 + 0.1, r.lat0 + 0.1)) / 1e6
    roof.append(x.roof_area_m2.to_numpy()[small]); p.append(pp[small])
    dens.append(np.full(small.sum(), len(x) / km2)); cell_ix.append(np.full(small.sum(), k))
roof, p, dens, cell_ix = map(np.concatenate, (roof, p, dens, cell_ix))
p = np.nan_to_num(p, nan=0.0)
print(f"{len(roof):,} buildings < 400 m2 nationally, {roof.sum() / 1e6:.1f} km2 of roof", flush=True)

# ---- calibration ---------------------------------------------------------------------------
d = pd.read_parquet(A / "buildings.geoparquet")   # cell-normalised p_oof, 29 areas
full = pd.read_parquet("data/roofclf_yemen_q29/buildings.geoparquet",
                       columns=["quadrat", "pv_area_roof_m2", "pv_area_yard_overhang_m2"])
LABELS = Path("data/labels/yemen")
import geopandas as gpd  # noqa: E402
km2 = {a: geodesic_area_m2(gpd.read_file(next(LABELS.glob(f"{a}_calib_*_boundary.geojson")))
                           .geometry.union_all()) / 1e6 for a in d.quadrat.unique()}
qdens = d.groupby("quadrat").size() / pd.Series(km2)
SAMPLED = sorted(a for a in d.quadrat.unique() if re.match(r".*_s[1-8](?:w\d+)?[b-h]?$", a))
print("random boxes:", SAMPLED)
thr_all = _precision_threshold(d.has_pv.to_numpy(bool), d.p_oof.to_numpy(float), min_precision=0.5)
print(f"precision-0.5 cut on all 29 areas' held-out scores: {thr_all:.4f}")


def chain(cal, weighting, thr, score_nat, score_cal):
    df = d.assign(p_oof=score_cal)
    cov = coverage_ratio_by_size_and_density(None, cal, thr, qdens, df=df, weighting=weighting)
    rec = area_recall_by_size_and_density(None, cal, thr, qdens, df=df, weighting=weighting)
    w = score_nat if weighting == "probability" else (score_nat >= thr).astype(float)
    per = w * roof * apply_stratified_coverage_ratio(roof, dens, cov) / apply_stratified_area_recall(roof, dens, rec)
    return np.nan_to_num(per)


variants = {
    "null": ("probability", 0.5, np.ones_like(p), np.ones(len(d))),
    "roofclf_probability": ("probability", thr_all, p, d.p_oof.to_numpy()),
    "roofclf_probability_strat": ("probability", 0.0, p, d.p_oof.to_numpy()),
}
res, per_cell = {}, {}
rng = np.random.default_rng(20261127)
draws = [list(rng.choice(SAMPLED, size=len(SAMPLED), replace=True)) for _ in range(B)]
for name, (wt, thr, sn, sc) in variants.items():
    per = chain(SAMPLED, wt, thr, sn, sc)
    tot = per.sum()
    per_cell[name] = np.bincount(cell_ix, weights=per, minlength=len(man))
    boots = []
    for dr in draws:
        # duplicate boxes enter the fit once each time they are drawn
        dd = pd.concat([d[d.quadrat == a].assign(quadrat=f"{a}#{j}") for j, a in enumerate(dr)])
        qd = pd.Series({f"{a}#{j}": qdens[a] for j, a in enumerate(dr)})
        cov = coverage_ratio_by_size_and_density(None, list(qd.index), thr, qd,
                                                 df=dd.assign(p_oof=sc[dd.index] if len(sc) == len(d) else 1.0),
                                                 weighting=wt)
        rec = area_recall_by_size_and_density(None, list(qd.index), thr, qd,
                                               df=dd.assign(p_oof=sc[dd.index] if len(sc) == len(d) else 1.0),
                                               weighting=wt)
        w = sn if wt == "probability" else (sn >= thr).astype(float)
        boots.append(np.nansum(w * roof * apply_stratified_coverage_ratio(roof, dens, cov)
                               / apply_stratified_area_recall(roof, dens, rec)))
    lo, hi = np.nanpercentile(boots, [5, 95])
    res[name] = dict(m2=tot, mwp=tot * KWP / 1e3, ci90_mwp=(lo * KWP / 1e3, hi * KWP / 1e3))
    print(f"{name:28s} {tot / 1e6:7.3f} km2 PV -> {tot * KWP / 1e3:8,.0f} MWp  "
          f"(90% {lo * KWP / 1e3:,.0f}-{hi * KWP / 1e3:,.0f}, {B} box resamples)", flush=True)

# ---- design-based, with geography by building count within each stratum ---------------------
tab = pd.read_parquet("data/roofclf_yemen_q29/buildings.geoparquet",
                      columns=["quadrat", "roof_area_m2", "pv_area_true_m2", "pv_area_roof_m2",
                               "pv_area_yard_overhang_m2"])
tab = tab[tab.quadrat.isin(SAMPLED)]
s_of = {a: int(re.match(r".*_s([1-8])", a).group(1)) for a in SAMPLED}
n_box = tab.groupby("quadrat").size()
for lab, expr in (("rooftop", lambda t: t.pv_area_roof_m2 + t.pv_area_yard_overhang_m2),
                  ("parcel", lambda t: t.pv_area_true_m2)):
    pv = tab.assign(v=expr(tab).where(tab.roof_area_m2 < 400, 0.0)).groupby("quadrat").v.sum()
    # m2 per building (all sizes), the mean over a stratum's boxes
    rate = (pd.Series({a: pv[a] / n_box[a] for a in SAMPLED}).groupby(s_of).mean().to_dict())
    cellrate = grid.stratum.map(rate)
    est_cell = grid.n_buildings * cellrate
    tot = est_cell.sum()
    per_cell[f"design_{lab}"] = est_cell.reindex(man.cell).fillna(0).to_numpy()
    T_h = np.array([rate[h] * grid.n_buildings[grid.stratum == h].sum() for h in range(1, 9)])
    pick = rng.integers(0, 2, size=(20000, 4))
    boots = np.array([sum(2 * T_h[2 * j + pk[j]] for j in range(4)) for pk in pick])
    lo, hi = np.percentile(boots, [5, 95])
    res[f"design_{lab}"] = dict(m2=tot, mwp=tot * KWP / 1e3, ci90_mwp=(lo * KWP / 1e3, hi * KWP / 1e3),
                                by_stratum_mwp=[round(v * KWP / 1e3, 1) for v in T_h])
    print(f"design_{lab:21s} {tot / 1e6:7.3f} km2 PV -> {tot * KWP / 1e3:8,.0f} MWp  "
          f"(90% {lo * KWP / 1e3:,.0f}-{hi * KWP / 1e3:,.0f}, collapsed-pair bootstrap); by stratum "
          f"{res[f'design_{lab}']['by_stratum_mwp']}", flush=True)

pc = pd.DataFrame(per_cell, index=man.cell) * KWP / 1e3   # MWp per cell
pc.to_parquet(OUT / "per_cell_mwp.parquet")
top = pc.sum().to_dict()
print("\nshare of each estimate in its top 20 cells:",
      {k: round(float(pc[k].nlargest(20).sum() / max(pc[k].sum(), 1e-9)), 2) for k in pc})
print("Spearman between per-cell maps:\n", pc.corr(method="spearman").round(2).to_string())
json.dump(res, open(OUT / "national.json", "w"), indent=1, default=float)

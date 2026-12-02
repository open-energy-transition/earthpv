#!/usr/bin/env python
"""Would calibration areas mapped panel by panel improve roofclf in Europe, and can densely
mapped OpenStreetMap boxes serve as them? Simulated on Switzerland's register (2026-12-02).

The federal plant register places 95% of Switzerland's small rooftop capacity on a building
(scripts/switzerland_roofclf_register_test.py), so any 1.5 km box can be treated as a
Rule-1-complete calibration area whose labels and capacity are the register's. That turns
the two questions into measurements:

1. **OSM completeness per box, without imagery.** Share of the register's PV buildings in a
   box that also carry a mapped OSM solar feature (point inside the footprint or within
   5 m). Which boxes are already complete, and does the mapped-solar heatmap
   (scripts/heatmap_quadrat_candidates.py: mapped PV buildings per 1,000 buildings) find
   them?
2. **roofclf calibrated on K boxes, Pakistan's way.** A logistic roofclf (MODEL_FEATURES)
   fitted on the boxes' buildings scores every other building; the level is the boxes' own
   register kW over their score total (the count form that won the register test). Roof area
   (all, and 200-400 m2) is priced on the same boxes. All are scored against the register's
   1,970 covered communes. Designs: (a) random building-weighted boxes, repeated; (b) the
   densest-mapped boxes with complete labels; (c) the same boxes with OSM's own labels and
   OSM-mapped capacity as their level, which is what a mapper would actually hand over.

    python scripts/switzerland_quadrat_simulation.py

Reads data/roofclf_register_test/switzerland/ (features, labels) and
results/switzerland_roofclf_register_test/communes.csv; writes
results/switzerland_quadrat_simulation/.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import geopandas as gpd  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import switzerland_roofclf_register_test as T  # noqa: E402

log = logging.getLogger("ch_quadrats")
OUT = REPO / "results" / "switzerland_quadrat_simulation"
BOX_M = 1500.0
MIN_BLDG = 150
SNAP_M = 5.0
KWP_MODULE = 0.18
SEED = 20261203


def building_points() -> pd.DataFrame:
    """Representative point (lon/lat and LV95) of every building, in load_table's order."""
    lab = pd.read_parquet(T.WORK / "labels.parquet")
    parts = []
    for f, grp in lab.groupby("file", sort=True):
        g = gpd.read_parquet(T.FEAT / f"{f}.parquet", columns=["geometry"])
        rp = g.geometry.iloc[grp.row.to_numpy()].representative_point()
        lv = rp.to_crs("EPSG:2056")
        parts.append(pd.DataFrame({"lon": rp.x.to_numpy(), "lat": rp.y.to_numpy(),
                                   "x": lv.x.to_numpy(), "y_lv": lv.y.to_numpy()}))
    return pd.concat(parts, ignore_index=True)


def osm_on_buildings() -> tuple[np.ndarray, np.ndarray]:
    """Per building, in load_table's order: whether a mapped OSM solar feature below 400 m2
    (heatmap_quadrat_candidates._small_pv: rooftop or unclassified polygons, and points)
    sits on it (representative point inside the footprint, else within SNAP_M), and the
    capacity Verified credits it (polygon area x 0.18; a point carries none)."""
    import shapely

    from heatmap_quadrat_candidates import _small_pv

    osm = gpd.read_parquet(REPO / "data" / "labels" / "switzerland_national_osm_solar.parquet")
    small = _small_pv(osm).to_crs("EPSG:4326")
    rp = small.geometry.representative_point()
    ox, oy = rp.x.to_numpy(), rp.y.to_numpy()
    okw = np.where(small.geom_type == "Point", 0.0, small["area_m2"].fillna(0.0).to_numpy() * KWP_MODULE)
    opts = rp.to_numpy()
    taken = np.zeros(len(small), dtype=bool)
    lab = pd.read_parquet(T.WORK / "labels.parquet")
    flags, kws = [], []
    for f, grp in lab.groupby("file", sort=True):
        g = gpd.read_parquet(T.FEAT / f"{f}.parquet", columns=["geometry"]).iloc[grp.row.to_numpy()]
        g = g.reset_index(drop=True)
        hasf = np.zeros(len(g), dtype=bool)
        kw = np.zeros(len(g))
        minx, miny, maxx, maxy = g.total_bounds
        pad = SNAP_M / 70000.0
        near = np.flatnonzero(~taken & (ox >= minx - pad) & (ox <= maxx + pad)
                              & (oy >= miny - pad) & (oy <= maxy + pad))
        if near.size:
            tree = shapely.STRtree(g.geometry.to_numpy())
            hit = tree.query(opts[near], predicate="within")
            ui, first = np.unique(hit[0], return_index=True)
            bi = hit[1][first]
            hasf[bi] = True
            np.add.at(kw, bi, okw[near[ui]])
            taken[near[ui]] = True
            rest = np.setdiff1d(np.arange(near.size), ui)
            if rest.size:
                utm = g.estimate_utm_crs()
                t2 = shapely.STRtree(g.geometry.to_crs(utm).to_numpy())
                up = gpd.GeoSeries(opts[near[rest]], crs="EPSG:4326").to_crs(utm).to_numpy()
                q = t2.query_nearest(up, max_distance=SNAP_M, return_distance=False)
                si, first = np.unique(q[0], return_index=True)
                sb = q[1][first]
                hasf[sb] = True
                np.add.at(kw, sb, okw[near[rest[si]]])
                taken[near[rest[si]]] = True
        flags.append(hasf)
        kws.append(kw)
    log.info("OSM small solar features: %d, %d placed on a building", len(small), int(taken.sum()))
    return np.concatenate(flags), np.concatenate(kws)


def commune_index(bfs: pd.Series, communes: list[str]) -> np.ndarray:
    pos = {c: i for i, c in enumerate(communes)}
    return bfs.map(lambda b: pos.get(b, -1) if b is not None else -1).to_numpy()


def evaluate(pred_kw: np.ndarray, truth: np.ndarray) -> dict:
    ape = np.abs(pred_kw - truth) / truth
    return {"median_ape": float(np.median(ape)),
            "weighted_ape": float(np.abs(pred_kw - truth).sum() / truth.sum()),
            "national_ratio": float(pred_kw.sum() / truth.sum())}


def run_design(t, in_q, labels, level_kw, X_all, ci, n_comm, truth, feats,
               in_level=None) -> dict:
    """Fit roofclf on the boxes' buildings with `labels`, set every estimator's level from
    the boxes' `level_kw` (or from other boxes, `in_level`: train on one set, price on
    another), and score them on the communes."""
    from earthpv.roofclf import fit_logistic, predict_proba

    v = t.valid.to_numpy()
    tr = in_q & v
    in_q = in_q if in_level is None else in_level
    if labels[tr].sum() < 5:
        return {}
    model = fit_logistic(X_all[tr], labels[tr].astype(float))
    p = np.zeros(len(t))
    p[v] = predict_proba(model, X_all[v])
    area = t.roof_area_m2.to_numpy()
    band = np.where((area >= 200) & (area < 400), area, 0.0)
    out = {}
    lvl = float(level_kw[in_q].sum())
    keep = (ci >= 0) & v
    for name, x in (("roofclf_count", p), ("roof_all", np.where(v, area, 0.0)), ("band", band)):
        k = lvl / float(x[in_q & v].sum())
        per = np.bincount(ci[keep], weights=x[keep], minlength=n_comm) * k
        out[name] = evaluate(per, truth)
    return out


def main() -> int:
    from scipy.stats import spearmanr

    from earthpv.roofclf import MODEL_FEATURES, design_matrix

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    OUT.mkdir(parents=True, exist_ok=True)
    t = T.load_table()
    pts = building_points()
    assert len(pts) == len(t)
    osm_pv, osm_kw = osm_on_buildings()
    assert len(osm_pv) == len(t)
    t["osm_pv"] = osm_pv
    t["osm_kw"] = osm_kw
    t["bx"] = np.floor(pts.x.to_numpy() / BOX_M).astype(np.int64)
    t["by"] = np.floor(pts.y_lv.to_numpy() / BOX_M).astype(np.int64)
    t["box"] = t.bx.astype(str) + "_" + t.by.astype(str)

    # ---- 1. completeness per box
    yv = t.y.to_numpy().astype(bool)
    b = t.groupby("box").agg(
        bx=("bx", "first"), by=("by", "first"), n_bldg=("y", "size"),
        n_reg=("y", "sum"), n_osm=("osm_pv", "sum"), reg_kw=("reg_kw", "sum"),
        osm_kw=("osm_kw", "sum"), bfs=("bfs", lambda s: s.mode().iloc[0] if s.notna().any() else None))
    both = t[yv & t.osm_pv.to_numpy()].groupby("box").size()
    b["n_both"] = both.reindex(b.index).fillna(0).astype(int)
    b["recall"] = b.n_both / b.n_reg.where(b.n_reg > 0)
    b["heat"] = 1000.0 * b.n_osm / b.n_bldg
    b["adoption"] = b.n_reg / b.n_bldg
    elig = b[(b.n_bldg >= MIN_BLDG) & (b.n_reg >= 10)]
    rho_heat = float(spearmanr(elig.heat, elig.recall)[0])
    rho_heat_adopt = float(spearmanr(elig.heat, elig.adoption)[0])
    top = elig.sort_values("heat", ascending=False)
    comp = {
        "boxes_eligible": int(len(elig)),
        "national_building_recall": round(float(b.n_both.sum() / b.n_reg.sum()), 4),
        "national_capacity_ratio_osm_over_register": round(float(b.osm_kw.sum() / b.reg_kw.sum()), 4),
        "boxes_recall_ge_0.5": int((elig.recall >= 0.5).sum()),
        "boxes_recall_ge_0.8": int((elig.recall >= 0.8).sum()),
        "boxes_recall_ge_0.9": int((elig.recall >= 0.9).sum()),
        "spearman_heat_vs_recall": round(rho_heat, 3),
        "spearman_heat_vs_adoption": round(rho_heat_adopt, 3),
        "recall_of_top_heat": {str(k): {"median": round(float(top.recall.head(k).median()), 3),
                                        "share_ge_0.8": round(float((top.recall.head(k) >= 0.8).mean()), 3)}
                               for k in (10, 20, 40, 100)},
        "recall_all_eligible_median": round(float(elig.recall.median()), 3),
    }
    log.info("completeness %s", comp)
    b.reset_index().to_parquet(T.WORK / "boxes.parquet")
    cand = elig[elig.recall >= 0.8].sort_values("n_reg", ascending=False).reset_index()
    cand.to_csv(OUT / "complete_boxes.csv", index=False)

    # ---- 2. calibration areas, simulated
    communes = pd.read_csv(REPO / "results" / "switzerland_roofclf_register_test" / "communes.csv",
                           dtype={"bfs": str})
    clist = communes.bfs.tolist()
    truth = communes.kw_rooftop_le100.to_numpy(float)
    ci = commune_index(t.bfs, clist)
    X_all = design_matrix(t, MODEL_FEATURES)
    reg_labels = t.y.to_numpy()
    osm_labels = t.osm_pv.to_numpy().astype(int)
    rng = np.random.default_rng(SEED)
    pool = b[b.n_bldg >= MIN_BLDG]
    w = pool.n_bldg.to_numpy(float)

    def spaced(order: pd.DataFrame, k: int, km: float = 10.0) -> list[str]:
        picked, xy = [], []
        for box, r in order.iterrows():
            c = np.array([r.bx, r.by]) * BOX_M
            if all(np.hypot(*(c - q)) >= km * 1000 for q in xy):
                picked.append(box)
                xy.append(c)
            if len(picked) == k:
                break
        return picked

    rows = []
    reg_kw = t.reg_kw.to_numpy()
    osm_kw_b = t.osm_kw.to_numpy()
    box_arr = t.box.to_numpy()
    for k in (10, 20, 40):
        # (a) random, building-weighted, repeated
        for rep in range(30):
            boxes = rng.choice(pool.index.to_numpy(), size=k, replace=False, p=w / w.sum())
            in_q = np.isin(box_arr, boxes)
            r = run_design(t, in_q, reg_labels, reg_kw, X_all, ci, len(clist), truth, MODEL_FEATURES)
            for est, m in r.items():
                rows.append({"design": "random", "k": k, "rep": rep, "estimator": est, **m})
        # (b) densest-mapped, complete labels; (c) same boxes, OSM labels and OSM capacity
        dense = spaced(pool[pool.n_osm >= 10].sort_values("heat", ascending=False), k)
        in_q = np.isin(box_arr, dense)
        for design, labels, level in (("dense_register", reg_labels, reg_kw),
                                      ("dense_osm", osm_labels, osm_kw_b)):
            r = run_design(t, in_q, labels, level, X_all, ci, len(clist), truth, MODEL_FEATURES)
            for est, m in r.items():
                rows.append({"design": design, "k": k, "rep": 0, "estimator": est, **m})
        log.info("k=%d done", k)
    # (d) the split: the ranker trained on the 20 densest-mapped boxes with OSM's labels, the
    # level from K random complete boxes (register kW), repeated: dense mapping as training
    # data, a random sample as the price (open question 27's design).
    rng2 = np.random.default_rng(SEED + 1)
    dense20 = np.isin(box_arr, spaced(pool[pool.n_osm >= 10].sort_values("heat", ascending=False), 20))
    for k in (20, 40):
        for rep in range(30):
            boxes = rng2.choice(pool.index.to_numpy(), size=k, replace=False, p=w / w.sum())
            in_lv = np.isin(box_arr, boxes)
            r = run_design(t, dense20, osm_labels, reg_kw, X_all, ci, len(clist), truth,
                           MODEL_FEATURES, in_level=in_lv)
            for est, m in r.items():
                rows.append({"design": "dense_osm_train_random_level", "k": k, "rep": rep,
                             "estimator": est, **m})
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "designs.csv", index=False)
    summ = (d.groupby(["design", "k", "estimator"])
            .agg(median_ape=("median_ape", "median"), median_ape_p10=("median_ape", lambda s: s.quantile(0.1)),
                 median_ape_p90=("median_ape", lambda s: s.quantile(0.9)),
                 weighted_ape=("weighted_ape", "median"),
                 national_ratio=("national_ratio", "median"),
                 national_ratio_p10=("national_ratio", lambda s: s.quantile(0.1)),
                 national_ratio_p90=("national_ratio", lambda s: s.quantile(0.9)), n=("rep", "size"))
            .round(4).reset_index())
    summ.to_csv(OUT / "designs_summary.csv", index=False)
    (OUT / "summary.json").write_text(json.dumps({"completeness": comp,
                                                  "designs": summ.to_dict(orient="records")}, indent=2))
    print(json.dumps(comp, indent=2))
    print(summ.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

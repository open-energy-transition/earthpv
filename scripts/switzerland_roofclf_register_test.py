#!/usr/bin/env python
"""Can roofclf beat plain roof area below 400 m2 where a register labels every roof? (2026-12-02)

Germany's register-calibrated roofclf lost to roof area at municipality scale (48.4% against
37.8% median error, docs/results/germany.md), but its classifier was handicapped twice: OSM
labelled ~3.6% of registered rooftop units, and MaStR locates units only from 30 kWp, so its
register-labelled refit learned the 30-72 kWp band and missed the 42 GWp below it.
Switzerland's BFE plant register has neither handicap: 320,708 of 322,739 rooftop units of
up to 100 kW carry coordinates, every size, median 11.9 kW (~66 m2 at 0.18 kWp/m2, above
Pakistan's 47 m2 median array). If roofclf cannot beat roof area here, it will not in the
rest of near-ubiquitous Europe.

    python scripts/switzerland_roofclf_register_test.py features --workers 6   # resumable
    python scripts/switzerland_roofclf_register_test.py labels
    python scripts/switzerland_roofclf_register_test.py cv

* `features`: roofclf's own per-building features (`roofclf.epoch_feature_frame`, area-
  weighted zonal means, exactly what `score_buildings_national` computes) for every VIDA
  footprint of every imaged Swiss cell, one parquet per cell.
* `labels`: each register unit (PV, attached or integrated, <= 100 kW, in operation by
  2026-06-30: the band fit's truth) goes to the footprint holding its coordinate, else the
  nearest one within `--snap-m`; each building gets its commune (BFS number).
* `cv`: spatial folds of 0.4-degree blocks; a logistic roofclf (MODEL_FEATURES) fitted on the
  other folds scores each fold, so every building has an out-of-fold probability. Then,
  over the communes the scored cells cover, each estimator is priced at one constant
  against the register and left out commune by commune (`band_roof.fit_constant`, the
  band fit's own harness): all roof area, the 200-400 m2 band, roofclf (sum p x roof area,
  and sum p), and an oracle, the roof area of the buildings that truly carry a unit.
  Also: building AUC, and whether the mean score tracks adoption across communes, overall
  and within one cell (the measurement docs/results/germany.md left open).

Outputs in data/roofclf_register_test/switzerland/ (aidisc) and the summary in
results/switzerland_roofclf_register_test/.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import geopandas as gpd  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

log = logging.getLogger("ch_roofclf")
AOI = "switzerland"
WORK = REPO / "data" / "roofclf_register_test" / AOI
FEAT = WORK / "features"
OUT = REPO / "results" / "switzerland_roofclf_register_test"
REG = REPO / "data" / "registers" / AOI
CUTOFF = "2026-06-30"
SEED = 20261202


# ---------------------------------------------------------------------------- features
def _manifest():
    from earthpv.compose import CELL_DEG
    from earthpv.config import Settings
    from earthpv.density import _grid_origin
    from earthpv.labels import resolve_aoi
    from earthpv.local_source import composite_index
    from earthpv.roofclf import canonical_composite_manifest

    settings = Settings.load()
    _, cfg = resolve_aoi(AOI, settings)
    comp = composite_index(str(REPO / "data" / "composites" / AOI))
    origin = _grid_origin(AOI, cfg, settings)
    return canonical_composite_manifest(comp, origin, CELL_DEG), CELL_DEG


def _features_cell(args) -> tuple[str, int, str]:
    cell, lon0, lat0, cell_deg = args
    out = FEAT / f"{cell}.parquet"
    if out.exists():
        return cell, -1, "done"
    from shapely.geometry import box

    from earthpv import overture
    from earthpv.buildings import fetch_vida_buildings
    from earthpv.local_source import composite_index
    from earthpv.roofclf import epoch_feature_frame

    bbox = (lon0, lat0, lon0 + cell_deg, lat0 + cell_deg)
    con = overture.connect()
    bu = fetch_vida_buildings(bbox, "CHE", con=con)
    if not bu.empty:
        inside = bu.geometry.representative_point().within(box(*bbox))
        bu = bu[inside.to_numpy()].reset_index(drop=True)
    if bu.empty:
        pd.DataFrame().to_parquet(out)
        return cell, 0, "empty"
    res = composite_index(str(REPO / "data" / "composites" / AOI)).read_window(bbox)
    if res is None:
        return cell, len(bu), "no composite"
    arr, transform, crs = res
    f, covered = epoch_feature_frame(bu, arr, transform, crs, 0, True, False)
    f = f.drop(columns=[c for c in ("bf_confidence",) if c in f.columns])
    f["covered"] = covered
    g = gpd.GeoDataFrame(f, geometry=bu.geometry.to_numpy(), crs="EPSG:4326")
    g["cell"] = cell
    tmp = out.with_suffix(".tmp")
    g.to_parquet(tmp)
    tmp.rename(out)
    return cell, len(g), "ok"


def cmd_features(a) -> int:
    from concurrent.futures import ProcessPoolExecutor

    FEAT.mkdir(parents=True, exist_ok=True)
    man, cell_deg = _manifest()
    jobs = [(m.cell, float(m.lon0), float(m.lat0), cell_deg) for m in man.itertuples()]
    if a.limit:
        jobs = jobs[: a.limit]
    log.info("%d cells, %d workers", len(jobs), a.workers)
    n = 0
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for cell, nb, status in ex.map(_features_cell, jobs):
            n += 1
            if status != "done":
                log.info("[%d/%d] %s: %s (%d buildings)", n, len(jobs), cell, status, nb)
    return 0


# ---------------------------------------------------------------------------- labels
def register_units() -> gpd.GeoDataFrame:
    p = REG / "raw_20261125" / "ElectricityProductionPlant.csv"
    d = pd.read_csv(p, dtype={"EGID": str}, low_memory=False)
    d = d[(d.SubCategory == "subcat_2") & (d.TotalPower <= 100.0)
          & d.PlantCategory.isin(["plantcat_8", "plantcat_9"])
          & (pd.to_datetime(d.BeginningOfOperation, errors="coerce") <= CUTOFF)
          & d._x.notna() & d._y.notna()]
    g = gpd.GeoDataFrame({"kw": d.TotalPower.to_numpy(float), "egid": d.EGID.to_numpy()},
                         geometry=gpd.points_from_xy(d._x, d._y), crs="EPSG:2056")
    return g.to_crs("EPSG:4326")


def cmd_labels(a) -> int:
    import shapely

    units = register_units()
    log.info("register units: %d, %.1f MW", len(units), units.kw.sum() / 1e3)
    munis = gpd.read_parquet(REG / "municipalities.parquet").to_crs("EPSG:4326")
    munis["bfs"] = munis["bfs"].astype(str)
    mtree = shapely.STRtree(munis.geometry.to_numpy())
    rows, placed_kw, placed_n = [], 0.0, 0
    files = sorted(FEAT.glob("*.parquet"))
    taken = np.zeros(len(units), dtype=bool)
    upts = units.geometry.to_numpy()
    ux, uy = shapely.get_x(upts), shapely.get_y(upts)
    ukw = units.kw.to_numpy()
    # Pass 1 places every unit inside a footprint, pass 2 snaps the rest (so a unit inside a
    # building of the next cell is never snapped to a neighbour in this one first).
    cells = []
    for f in files:
        g = gpd.read_parquet(f)
        if not g.empty:
            cells.append((f, g, np.zeros(len(g)), np.zeros(len(g), dtype=int)))
    pad = max(a.snap_m, 1.0) / 70000.0  # degrees, generous at Swiss latitudes
    for f, g, kw, n in cells:
        minx, miny, maxx, maxy = g.total_bounds
        near = np.flatnonzero(~taken & (ux >= minx) & (ux <= maxx) & (uy >= miny) & (uy <= maxy))
        if not near.size:
            continue
        hit = shapely.STRtree(g.geometry.to_numpy()).query(upts[near], predicate="within")
        ui, first = np.unique(hit[0], return_index=True)
        bi = hit[1][first]
        np.add.at(kw, bi, ukw[near[ui]])
        np.add.at(n, bi, 1)
        taken[near[ui]] = True
    for i, (f, g, kw, n) in enumerate(cells):
        free = np.flatnonzero(~taken)
        if a.snap_m > 0 and free.size:
            minx, miny, maxx, maxy = g.total_bounds
            sel = free[(ux[free] >= minx - pad) & (ux[free] <= maxx + pad)
                       & (uy[free] >= miny - pad) & (uy[free] <= maxy + pad)]
            if sel.size:
                utm = g.estimate_utm_crs()
                gb = g.geometry.to_crs(utm).to_numpy()
                up = gpd.GeoSeries(upts[sel], crs="EPSG:4326").to_crs(utm).to_numpy()
                t2 = shapely.STRtree(gb)
                q = t2.query_nearest(up, max_distance=a.snap_m, return_distance=False)
                si, sb = q[0], q[1]
                si, first = np.unique(si, return_index=True)
                sb = sb[first]
                np.add.at(kw, sb, units.kw.to_numpy()[sel[si]])
                np.add.at(n, sb, 1)
                taken[sel[si]] = True
        rp = g.geometry.representative_point().to_numpy()
        mh = mtree.query(rp, predicate="within")
        bfs = np.full(len(g), None, dtype=object)
        bfs[mh[0]] = munis["bfs"].to_numpy()[mh[1]]
        rows.append(pd.DataFrame({"file": f.stem, "row": np.arange(len(g)), "reg_kw": kw,
                                  "reg_units": n, "bfs": bfs}))
        if (i + 1) % 50 == 0:
            log.info("%d/%d cells, %d units placed so far", i + 1, len(files), int(taken.sum()))
    lab = pd.concat(rows, ignore_index=True)
    placed_kw, placed_n = float(lab.reg_kw.sum()), int(lab.reg_units.sum())
    lab.to_parquet(WORK / "labels.parquet")
    meta = {"units": int(len(units)), "units_mw": round(float(units.kw.sum() / 1e3), 1),
            "placed_units": placed_n, "placed_mw": round(placed_kw / 1e3, 1),
            "snap_m": a.snap_m, "buildings": int(len(lab)),
            "buildings_with_unit": int((lab.reg_units > 0).sum())}
    (WORK / "labels_meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return 0


# ---------------------------------------------------------------------------- cv
def load_table() -> pd.DataFrame:
    from earthpv.roofclf import MODEL_FEATURES

    lab = pd.read_parquet(WORK / "labels.parquet")
    parts = []
    for f, grp in lab.groupby("file", sort=True):
        g = pd.read_parquet(FEAT / f"{f}.parquet", columns=None)
        g = g.drop(columns=["geometry"])
        g = g.iloc[grp.row.to_numpy()].reset_index(drop=True)
        parts.append(pd.concat([g, grp.reset_index(drop=True)[["reg_kw", "reg_units", "bfs"]]],
                               axis=1))
    t = pd.concat(parts, ignore_index=True)
    # Not a model feature since 2026-10-30, but `roofclf._with_derived` still fills it.
    t["bf_confidence"] = np.nan
    feats = [c for c in MODEL_FEATURES if c != "log_roof_area"]
    t["valid"] = t[feats].notna().all(axis=1) & (t.roof_area_m2 > 0)
    t["y"] = (t.reg_units > 0).astype(int)
    return t


def cell_folds(cells: pd.Series, k: int, block: int = 4, seed: int = SEED) -> pd.Series:
    """Fold per cell from 0.4-degree blocks (4 x 4 cells), blocks shuffled into k folds."""
    ij = cells.str.split("_", expand=True).astype(int)
    blk = (ij[0] // block).astype(str) + "_" + (ij[1] // block).astype(str)
    ub = np.array(sorted(blk.unique()))
    rng = np.random.default_rng(seed)
    rng.shuffle(ub)
    fold_of = {b: i % k for i, b in enumerate(ub)}
    return blk.map(fold_of)


def cmd_cv(a) -> int:
    from scipy.stats import spearmanr

    from earthpv import band_roof as br
    from earthpv.roofclf import MODEL_FEATURES, auc, auc_within_size, design_matrix, \
        fit_logistic, predict_proba

    OUT.mkdir(parents=True, exist_ok=True)
    t = load_table()
    log.info("%d buildings, %d valid, %d with a unit", len(t), int(t.valid.sum()), int(t.y.sum()))
    t["fold"] = cell_folds(t.cell, a.folds).to_numpy()
    t["p"] = np.nan
    t["p_size"] = np.nan  # the same logistic on roof size alone: what the spectra add
    v = t.valid.to_numpy()
    folds = []
    for k in range(a.folds):
        tr = v & (t.fold.to_numpy() != k)
        te = v & (t.fold.to_numpy() == k)
        Xtr = design_matrix(t[tr], MODEL_FEATURES)
        model = fit_logistic(Xtr, t.y.to_numpy()[tr].astype(float))
        p = predict_proba(model, design_matrix(t[te], MODEL_FEATURES))
        t.loc[te, "p"] = p
        ms = fit_logistic(design_matrix(t[tr], ["log_roof_area"]), t.y.to_numpy()[tr].astype(float))
        t.loc[te, "p_size"] = predict_proba(ms, design_matrix(t[te], ["log_roof_area"]))
        yk = t.y.to_numpy()[te]
        ws, _ = auc_within_size(yk, p, t.roof_area_m2.to_numpy()[te])
        folds.append({"fold": k, "n_train": int(tr.sum()), "n_test": int(te.sum()),
                      "base_rate": round(float(yk.mean()), 4), "auc": round(float(auc(yk, p)), 4),
                      "auc_within_size": round(float(ws), 4), "converged": model["converged"]})
        log.info("fold %s", folds[-1])
    # Roof area alone as a ranker, out of fold by construction (no fit).
    yv, av = t.y.to_numpy()[v], t.roof_area_m2.to_numpy()[v]
    pooled = {"auc_roofclf": round(float(auc(yv, t.p.to_numpy()[v])), 4),
              "auc_roof_area_only": round(float(auc(yv, av)), 4),
              "auc_within_size_roofclf": round(float(auc_within_size(yv, t.p.to_numpy()[v], av)[0]), 4),
              "auc_size_model": round(float(auc(yv, t.p_size.to_numpy()[v])), 4)}

    # Communes the scored cells cover: every building of the commune in VIDA is in a scored
    # cell with valid features, by roof area, >= --min-cover.
    allb = br.band_buildings("CHE", 0.0, 1e12, border=br.country_border("CHE"))
    munis = gpd.read_parquet(REG / "municipalities.parquet").to_crs("EPSG:4326")
    munis["bfs"] = munis["bfs"].astype(str)
    mb_all = br.municipal_band(allb, munis, "bfs").rename(columns={"band_m2": "vida_roof_m2"})
    t["bfs"] = t.bfs.astype(object)
    tb = t[t.bfs.notna()]
    agg = tb.groupby("bfs").apply(lambda x: pd.Series({
        "scored_roof_m2": float(x.roof_area_m2[x.valid].sum()),
        "roof_all": float(x.roof_area_m2[x.valid].sum()),
        "band": float(x.roof_area_m2[x.valid & (x.roof_area_m2 >= 200) & (x.roof_area_m2 < 400)].sum()),
        "roofclf_area": float((x.p * x.roof_area_m2)[x.valid].sum()),
        "roofclf_count": float(x.p[x.valid].sum()),
        "size_area": float((x.p_size * x.roof_area_m2)[x.valid].sum()),
        "size_count": float(x.p_size[x.valid].sum()),
        "count_all": float(x.valid.sum()),
        "count_band": float((x.valid & (x.roof_area_m2 >= 200) & (x.roof_area_m2 < 400)).sum()),
        "oracle_area": float((x.y * x.roof_area_m2)[x.valid].sum()),
        "oracle_count": float(x.y[x.valid].sum()),
        "mean_p": float(x.p[x.valid].mean()),
        "n": int(x.valid.sum()),
        "cell": x.cell.mode().iloc[0],
    })).reset_index()
    truth = pd.read_parquet(REG / "municipal_truth.parquet")[["bfs", "kw_rooftop_le100"]]
    truth["bfs"] = truth.bfs.astype(str)
    d = agg.merge(mb_all[["bfs", "vida_roof_m2"]], on="bfs", how="left").merge(truth, on="bfs")
    d["cover"] = d.scored_roof_m2 / d.vida_roof_m2
    d = d[(d.cover >= a.min_cover) & (d.kw_rooftop_le100 > 0) & (d.n >= a.min_buildings)].reset_index(drop=True)
    log.info("%d communes covered (>= %.2f of their roof area scored)", len(d), a.min_cover)
    res = {}
    ests = ("roof_all", "band", "count_all", "count_band", "size_area", "size_count",
            "roofclf_area", "roofclf_count", "oracle_area", "oracle_count")
    Y = d.kw_rooftop_le100.to_numpy(float)
    ape = {}
    for est in ests:
        f = br.fit_constant(d.rename(columns={est: "x", "kw_rooftop_le100": "y"}), x="x", y="y")
        res[est] = {k: f[k] for k in ("kwp_per_m2", "n_municipalities", "loo_median_ape",
                                      "loo_p25_p75_ape", "loo_weighted_ape", "spearman")}
        res[est]["kw_per_unit"] = res[est].pop("kwp_per_m2")
        X = d[est].to_numpy(float)
        ape[est] = np.abs((Y.sum() - Y) / (X.sum() - X) * X - Y) / Y
    # Paired bootstrap over communes: median and capacity-weighted error of A minus B.
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(d), (1000, len(d)))
    pairs = {}
    for a_, b_ in (("roofclf_count", "band"), ("roofclf_count", "size_count"),
                   ("roofclf_count", "count_all"), ("size_count", "band"),
                   ("roofclf_area", "roof_all"), ("roofclf_area", "size_area")):
        dm = np.median(ape[a_][idx], axis=1) - np.median(ape[b_][idx], axis=1)
        dw = ((ape[a_][idx] * Y[idx]).sum(1) - (ape[b_][idx] * Y[idx]).sum(1)) / Y[idx].sum(1)
        pairs[f"{a_} - {b_}"] = {
            "median_ape_diff": round(float(np.median(ape[a_]) - np.median(ape[b_])), 4),
            "median_ape_diff_ci90": [round(float(q), 4) for q in np.percentile(dm, [5, 95])],
            "weighted_ape_diff_ci90": [round(float(q), 4) for q in np.percentile(dw, [5, 95])],
            "share_communes_a_better": round(float((ape[a_] < ape[b_]).mean()), 3)}
    # Does the mean score track adoption? Adoption = register kW per m2 of roof.
    d["adoption"] = d.kw_rooftop_le100 / d.roof_all
    d["resid_roofclf"] = np.log(d.roofclf_area / d.roof_all)
    rho_all = float(spearmanr(d.adoption, d.mean_p)[0])
    rho_resid = float(spearmanr(d.adoption, d.resid_roofclf)[0])
    within = []
    for c, x in d.groupby("cell"):
        if len(x) >= 5:
            within.append({"cell": c, "n": len(x), "rho": float(spearmanr(x.adoption, x.mean_p)[0])})
    w = pd.DataFrame(within)
    track = {"spearman_adoption_vs_mean_p": round(rho_all, 4),
             "spearman_adoption_vs_roofclf_share_of_roof": round(rho_resid, 4),
             "adoption_p5_p95": [round(float(d.adoption.quantile(q)), 5) for q in (0.05, 0.95)],
             "mean_p_p5_p95": [round(float(d.mean_p.quantile(q)), 4) for q in (0.05, 0.95)],
             "within_cell_cells": int(len(w)),
             "within_cell_median_spearman": round(float(w.rho.median()), 4) if len(w) else None,
             "within_cell_share_positive": round(float((w.rho > 0).mean()), 3) if len(w) else None}
    rec = {"buildings": int(len(t)), "valid": int(v.sum()), "with_unit": int(t.y.sum()),
           "folds": folds, "pooled": pooled, "communes": int(len(d)), "min_cover": a.min_cover,
           "estimators": res, "paired": pairs, "adoption_tracking": track}
    (OUT / "summary.json").write_text(json.dumps(rec, indent=2))
    d.to_csv(OUT / "communes.csv", index=False)
    pd.DataFrame(folds).to_csv(OUT / "folds.csv", index=False)
    if len(w):
        w.to_csv(OUT / "within_cell.csv", index=False)
    t[["cell", "fold", "roof_area_m2", "y", "reg_kw", "p", "p_size", "bfs", "valid"]].to_parquet(WORK / "scored.parquet")
    print(json.dumps(rec, indent=2))
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("features")
    s.add_argument("--workers", type=int, default=4)
    s.add_argument("--limit", type=int, default=0)
    s = sub.add_parser("labels")
    s.add_argument("--snap-m", type=float, default=5.0,
                   help="a unit outside every footprint goes to the nearest within this distance")
    s = sub.add_parser("cv")
    s.add_argument("--folds", type=int, default=5)
    s.add_argument("--min-cover", type=float, default=0.98)
    s.add_argument("--min-buildings", type=int, default=20)
    a = ap.parse_args()
    return {"features": cmd_features, "labels": cmd_labels, "cv": cmd_cv}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

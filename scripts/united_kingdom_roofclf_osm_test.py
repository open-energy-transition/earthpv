#!/usr/bin/env python
"""roofclf for the United Kingdom: trained on OpenStreetMap's rooftop mapping, priced against
DESNZ's domestic PV per constituency, against the roof area now on the page (2026-12-02).

The UK is the one European country whose OSM rooftop mapping is dense enough to train a
classifier nationally: the 2019-20 crowd campaign left 540,733 rooftop solar features, 31% of
DESNZ's domestic installations by count nationally and 80% or more in 7 constituencies
(`heatmap_quadrat_candidates.py --validate-register`). The Swiss simulation
(`switzerland_quadrat_simulation.py`) found that densely mapped OSM trains a ranker as well as
a register does but cannot set its level; here the level comes from DESNZ, one constant per
country as for the roof-area band on the page (`sub400_band.py`, 25-400 m2, 0.003446 kW/m2,
leave-one-out median error 20.4%). The bar is that band. The handicap is size: DESNZ's
domestic mean is 4.05 kW, about 22 m2 of module, a fifth of one 10 m pixel.

    python scripts/united_kingdom_roofclf_osm_test.py features --workers 6   # resumable
    python scripts/united_kingdom_roofclf_osm_test.py labels
    python scripts/united_kingdom_roofclf_osm_test.py cv
    python scripts/united_kingdom_roofclf_osm_test.py nations

* `features`: roofclf's per-building features (`roofclf.epoch_feature_frame`, area-weighted
  zonal means, as `score_buildings_national`) for every footprint of every imaged cell, from
  `data/vida/GBR.parquet` (VIDA filled with OSM buildings, the band fit's footprints).
* `labels`: every OSM solar feature the label pull places on a roof (`placement == rooftop`)
  goes to the footprint holding its representative point, else the nearest within
  `--snap-m`; each building gets its constituency (bbox centre, as `band_roof.band_buildings`)
  and a flag for the 9 register-checked 1.5 km boxes.
* `cv`: a logistic roofclf (MODEL_FEATURES) on OSM's labels, three ways, every building scored
  out of fold over 0.4-degree blocks: `national` (every building of the other folds, PU
  labels), `dense` (buildings of constituencies OSM has mapped to at least `--dense-min` of
  DESNZ's count) and `box9` (the 9 checked boxes, one fit; their constituencies leave the
  evaluation). Also roof size alone. Every estimator is summed over the band's roofs
  (25-400 m2) per constituency and priced at one constant against DESNZ with the band fit's
  own harness (`band_roof.fit_constant`), constituencies left out one by one.
* `nations`: the same, one constant per nation (England, Wales, Scotland, Northern Ireland).

Features and labels in data/roofclf_register_test/united_kingdom/ (a symlink onto the SD
card); the summary in results/united_kingdom_roofclf_osm_test/.
"""
from __future__ import annotations

import argparse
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

log = logging.getLogger("uk_roofclf")
AOI = "united_kingdom"
ISO3 = "GBR"
WORK = REPO / "data" / "roofclf_register_test" / AOI
FEAT = WORK / "features"
OUT = REPO / "results" / "united_kingdom_roofclf_osm_test"
REG = REPO / "data" / "registers" / AOI
OSM = REPO / "data" / "labels" / f"{AOI}_overpass_solar.parquet"
BOXES = REPO / "results" / f"{AOI}_quadrat_candidates"
BAND = (25.0, 400.0)  # the page's band (configs/external/pv_registers.yaml)
SEED = 20261202
NATION = {"E": "England", "W": "Wales", "S": "Scotland", "N": "Northern Ireland"}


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
    bu = fetch_vida_buildings(bbox, ISO3, con=con)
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
    # float32 halves the files; the fit standardises in float64 anyway.
    for c in f.columns:
        if f[c].dtype == "float64" and c != "roof_area_m2":
            f[c] = f[c].astype("float32")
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
        for cell, nb, status in ex.map(_features_cell, jobs, chunksize=4):
            n += 1
            if status != "done":
                log.info("[%d/%d] %s: %s (%d buildings)", n, len(jobs), cell, status, nb)
    return 0


# ---------------------------------------------------------------------------- labels
def osm_rooftop_points() -> np.ndarray:
    """Representative point of every OSM solar feature the label pull puts on a roof."""
    import shapely

    o = gpd.read_parquet(OSM, columns=["placement", "geometry"])
    o = o[o.placement == "rooftop"]
    return shapely.point_on_surface(o.geometry.to_numpy())


def cmd_labels(a) -> int:
    import shapely

    pts = osm_rooftop_points()
    log.info("OSM rooftop features: %d", len(pts))
    ux, uy = shapely.get_x(pts), shapely.get_y(pts)
    munis = gpd.read_parquet(REG / "municipalities.parquet").to_crs("EPSG:4326")
    mtree = shapely.STRtree(munis.geometry.to_numpy())
    mkey = munis["pcon24cd"].to_numpy()
    cand = pd.read_csv(BOXES / "register_checked_candidates.csv")
    boxes = gpd.read_parquet(BOXES / "boxes.parquet").merge(cand[["i", "j"]], on=["i", "j"])
    btree = shapely.STRtree(boxes.geometry.to_numpy())
    import pyarrow.parquet as pq

    files = [f for f in sorted(FEAT.glob("*.parquet")) if pq.ParquetFile(f).metadata.num_rows]
    taken = np.zeros(len(pts), dtype=bool)
    n_of = {}
    # Pass 1 places every feature inside a footprint, pass 2 snaps the rest, so a feature
    # inside a building of the next cell is never snapped to a neighbour in this one first.
    # Geometry is read twice rather than held: 20 million footprints do not fit in memory.
    for i, f in enumerate(files):
        g = gpd.read_parquet(f, columns=["geometry"])
        n = np.zeros(len(g), dtype=np.int32)
        if len(g):
            minx, miny, maxx, maxy = g.total_bounds
            near = np.flatnonzero(~taken & (ux >= minx) & (ux <= maxx) & (uy >= miny) & (uy <= maxy))
            if near.size:
                hit = shapely.STRtree(g.geometry.to_numpy()).query(pts[near], predicate="within")
                ui, first = np.unique(hit[0], return_index=True)
                np.add.at(n, hit[1][first], 1)
                taken[near[ui]] = True
        n_of[f.stem] = n
        if (i + 1) % 250 == 0:
            log.info("pass 1: %d/%d cells, %d features inside a footprint", i + 1, len(files),
                     int(taken.sum()))
    inside = int(taken.sum())
    pad = max(a.snap_m, 1.0) / 60000.0  # degrees, about the snap distance at British latitudes
    rows = []
    for i, f in enumerate(files):
        g = gpd.read_parquet(f, columns=["geometry"])
        n = n_of[f.stem]
        if not len(g):
            continue
        free = np.flatnonzero(~taken)
        if a.snap_m > 0 and free.size:
            minx, miny, maxx, maxy = g.total_bounds
            sel = free[(ux[free] >= minx - pad) & (ux[free] <= maxx + pad)
                       & (uy[free] >= miny - pad) & (uy[free] <= maxy + pad)]
            if sel.size:
                utm = g.estimate_utm_crs()
                gb = g.geometry.to_crs(utm).to_numpy()
                up = gpd.GeoSeries(pts[sel], crs="EPSG:4326").to_crs(utm).to_numpy()
                q = shapely.STRtree(gb).query_nearest(up, max_distance=a.snap_m,
                                                       return_distance=False)
                si, first = np.unique(q[0], return_index=True)
                np.add.at(n, q[1][first], 1)
                taken[sel[si]] = True
        b = g.geometry.bounds
        lon = ((b.minx + b.maxx) / 2).to_numpy()
        lat = ((b.miny + b.maxy) / 2).to_numpy()
        cp = shapely.points(lon, lat)
        mh = mtree.query(cp, predicate="within")
        pcon = np.full(len(g), None, dtype=object)
        pcon[mh[0]] = mkey[mh[1]]
        bh = btree.query(cp, predicate="within")
        box9 = np.zeros(len(g), dtype=bool)
        box9[bh[0]] = True
        rows.append(pd.DataFrame({"file": f.stem, "row": np.arange(len(g), dtype=np.int32),
                                  "osm_n": n, "pcon": pcon, "box9": box9,
                                  "lon": lon.astype("float32"), "lat": lat.astype("float32")}))
        if (i + 1) % 250 == 0:
            log.info("pass 2: %d/%d cells, %d features placed", i + 1, len(files), int(taken.sum()))
    lab = pd.concat(rows, ignore_index=True)
    lab.to_parquet(WORK / "labels.parquet")
    meta = {"osm_rooftop_features": int(len(pts)), "inside_a_footprint": inside,
            "placed": int(taken.sum()), "snap_m": a.snap_m, "buildings": int(len(lab)),
            "buildings_with_osm": int((lab.osm_n > 0).sum()),
            "buildings_in_box9": int(lab.box9.sum()),
            "buildings_with_constituency": int(lab.pcon.notna().sum())}
    (WORK / "labels_meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return 0


# ---------------------------------------------------------------------------- cv
def load_table() -> pd.DataFrame:
    """The band's roofs (25-400 m2) with features and labels, streamed per cell."""
    from earthpv.roofclf import MODEL_FEATURES

    lab = pd.read_parquet(WORK / "labels.parquet")
    keep = [c for c in MODEL_FEATURES if c != "log_roof_area"] + ["roof_area_m2", "cell"]
    parts = []
    for f, grp in lab.groupby("file", sort=True):
        g = pd.read_parquet(FEAT / f"{f}.parquet", columns=keep)
        g = g.iloc[grp.row.to_numpy()].reset_index(drop=True)
        g = pd.concat([g, grp.reset_index(drop=True)[["osm_n", "pcon", "box9"]]], axis=1)
        parts.append(g[(g.roof_area_m2 >= BAND[0]) & (g.roof_area_m2 < BAND[1])])
    t = pd.concat(parts, ignore_index=True)
    t["cell"] = t.cell.astype("category")
    t["pcon"] = t.pcon.astype("category")
    feats = [c for c in MODEL_FEATURES if c != "log_roof_area"]
    t["valid"] = t[feats].notna().all(axis=1).to_numpy()
    t["y"] = (t.osm_n > 0).astype(np.int8)
    return t


def _matrix(t: pd.DataFrame, rows: np.ndarray, feats: list[str]) -> np.ndarray:
    from earthpv.roofclf import design_matrix

    d = t.iloc[rows] if rows is not None else t
    d = d.assign(bf_confidence=np.nan)  # not a model feature; `_with_derived` fills it
    return design_matrix(d, feats)


def _fit(t, rows, feats, neg_rate, rng):
    """Logistic on `rows`, negatives subsampled at `neg_rate` and weighted back up, so the
    fitted base rate is the full table's."""
    from earthpv.roofclf import fit_logistic

    y = t.y.to_numpy()[rows]
    if neg_rate < 1.0:
        keep = (y == 1) | (rng.random(len(rows)) < neg_rate)
        rows, y = rows[keep], y[keep]
    w = np.where(y == 1, 1.0, 1.0 / neg_rate) if neg_rate < 1.0 else None
    return fit_logistic(_matrix(t, rows, feats), y.astype(float), sample_weight=w), len(rows)


def _score(t, rows, feats, model, chunk=2_000_000) -> np.ndarray:
    from earthpv.roofclf import predict_proba

    out = np.empty(len(rows), dtype="float64")
    for s in range(0, len(rows), chunk):
        r = rows[s:s + chunk]
        out[s:s + chunk] = predict_proba(model, _matrix(t, r, feats))
    return out


def cmd_cv(a) -> int:
    from scipy.stats import spearmanr

    from earthpv import band_roof as br
    from earthpv.roofclf import MODEL_FEATURES, auc, auc_within_size
    from switzerland_roofclf_register_test import cell_folds

    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    t = load_table()
    v = t.valid.to_numpy()
    log.info("%d band roofs, %d valid, %d with OSM rooftop solar", len(t), int(v.sum()),
             int(t.y.sum()))
    truth = pd.read_parquet(REG / "municipal_truth.parquet")
    # OSM's completeness per constituency: buildings carrying mapped rooftop solar (any size,
    # band roofs here) over DESNZ's count of domestic installations.
    osm_per = t[v].groupby("pcon", observed=True).y.sum().rename("osm_buildings").reset_index()
    comp = truth.merge(osm_per, left_on="pcon24cd", right_on="pcon", how="left").fillna(
        {"osm_buildings": 0})
    comp["completeness"] = comp.osm_buildings / comp.n_units
    dense_pcon = set(comp.pcon24cd[comp.completeness >= a.dense_min])
    log.info("%d constituencies at completeness >= %.2f", len(dense_pcon), a.dense_min)

    cells = pd.Series(t.cell.cat.categories.astype(str))
    fold_of = dict(zip(cells, cell_folds(cells, a.folds).to_numpy()))
    t["fold"] = t.cell.astype(str).map(fold_of).to_numpy()
    fold = t.fold.to_numpy()
    in_dense = t.pcon.isin(dense_pcon).to_numpy()
    box9 = t.box9.to_numpy()
    for c in ("p_national", "p_dense", "p_box9", "p_size"):
        t[c] = np.nan
    folds = []
    for k in range(a.folds):
        tr, te = np.flatnonzero(v & (fold != k)), np.flatnonzero(v & (fold == k))
        rec = {"fold": k, "n_test": int(len(te))}
        for name, rows, feats in (("national", tr, MODEL_FEATURES),
                                  ("dense", np.flatnonzero(v & (fold != k) & in_dense), MODEL_FEATURES),
                                  ("size", tr, ["log_roof_area"])):
            if not len(rows) or not t.y.to_numpy()[rows].any():
                raise SystemExit(f"fold {k}: no {name} training rows with a label")
            model, n_fit = _fit(t, rows, feats, a.neg_rate if name != "dense" else 1.0, rng)
            t.loc[te, f"p_{name}"] = _score(t, te, feats, model)
            rec[f"n_fit_{name}"] = int(n_fit)
            rec[f"pos_{name}"] = int(t.y.to_numpy()[rows].sum())
            rec[f"converged_{name}"] = model["converged"]
        yk = t.y.to_numpy()[te]
        for name in ("national", "dense", "size"):
            rec[f"auc_{name}"] = round(float(auc(yk, t[f"p_{name}"].to_numpy()[te])), 4)
        folds.append(rec)
        log.info("fold %s", rec)
    rows9 = np.flatnonzero(v & box9)
    if not t.y.to_numpy()[rows9].any():
        raise SystemExit("no labelled building inside the 9 register-checked boxes")
    model9, _ = _fit(t, rows9, MODEL_FEATURES, 1.0, rng)
    allv = np.flatnonzero(v)
    t.loc[allv, "p_box9"] = _score(t, allv, MODEL_FEATURES, model9)
    box9_fit = {"buildings": int(len(rows9)), "with_osm": int(t.y.to_numpy()[rows9].sum()),
                "converged": model9["converged"]}

    # AUC against OSM's labels: everywhere, and in the constituencies the `dense` design
    # trains on, the nearest thing to complete labels (none reaches 0.8 per building).
    def aucs(mask):
        yv, av = t.y.to_numpy()[mask], t.roof_area_m2.to_numpy()[mask]
        r = {"buildings": int(mask.sum()), "with_osm": int(yv.sum()),
             "roof_area_only": round(float(auc(yv, av)), 4)}
        for name in ("national", "dense", "box9", "size"):
            p = t[f"p_{name}"].to_numpy()[mask]
            r[name] = round(float(auc(yv, p)), 4)
            r[f"{name}_within_size"] = round(float(auc_within_size(yv, p, av)[0]), 4)
        return r

    pooled = {"all": aucs(v & ~box9), "dense_constituencies": aucs(v & ~box9 & in_dense)}

    # Constituencies the scored cells cover (>= --min-cover of their band roof area scored),
    # minus those holding a box9 training box, so every estimator meets the same set.
    allb = br.band_buildings(ISO3, BAND[0], BAND[1], border=br.country_border(ISO3))
    munis = gpd.read_parquet(REG / "municipalities.parquet")
    mb = br.municipal_band(allb, munis, "pcon24cd").rename(columns={"band_m2": "vida_band_m2"})
    tb = t.loc[v & t.pcon.notna().to_numpy(),
               ["pcon", "box9", "roof_area_m2", "y", "p_national", "p_dense", "p_box9", "p_size"]]
    A = tb.roof_area_m2.to_numpy()
    est_cols = {"band": A, "count": np.ones(len(tb)), "osm_mapped": tb.y.to_numpy().astype(float)}
    for name in ("national", "dense", "box9", "size"):
        p = tb[f"p_{name}"].to_numpy()
        est_cols[f"{name}_count"] = p
        est_cols[f"{name}_area"] = p * A
    agg = pd.DataFrame({"pcon24cd": tb.pcon.astype(str).to_numpy(), **est_cols})
    agg["mean_p_national"] = tb.p_national.to_numpy()
    d = agg.groupby("pcon24cd").agg(
        {**{c: "sum" for c in est_cols}, "mean_p_national": "mean"}).reset_index()
    d = d.merge(mb[["pcon24cd", "vida_band_m2"]], on="pcon24cd", how="left").merge(
        comp[["pcon24cd", "kw_domestic", "n_units", "completeness"]], on="pcon24cd")
    d["cover"] = d.band / d.vida_band_m2
    box9_pcon = set(tb.pcon[tb.box9].astype(str))
    n_all = len(d)
    d = d[(d.cover >= a.min_cover) & (d.kw_domestic > 0)
          & ~d.pcon24cd.isin(box9_pcon)].reset_index(drop=True)
    log.info("%d of %d constituencies covered (>= %.2f of band roof scored), %d box9 ones out",
             len(d), n_all, a.min_cover, len(box9_pcon))
    ests = ["band", "count", "osm_mapped", "size_count", "size_area"] + [
        f"{n}_{f}" for n in ("national", "dense", "box9") for f in ("count", "area")]
    Y = d.kw_domestic.to_numpy(float)
    res, ape = {}, {}
    for est in ests:
        f = br.fit_constant(d.rename(columns={est: "x", "kw_domestic": "y"}), x="x", y="y")
        res[est] = {k: f[k] for k in ("kwp_per_m2", "n_municipalities", "loo_median_ape",
                                      "loo_p25_p75_ape", "loo_weighted_ape", "spearman")}
        res[est]["kw_per_unit"] = res[est].pop("kwp_per_m2")
        X = d[est].to_numpy(float)
        ape[est] = np.abs((Y.sum() - Y) / (X.sum() - X) * X - Y) / Y
    idx = rng.integers(0, len(d), (1000, len(d)))
    pairs = {}
    for x in ests:
        if x == "band":
            continue
        dm = np.median(ape[x][idx], axis=1) - np.median(ape["band"][idx], axis=1)
        dw = ((ape[x][idx] * Y[idx]).sum(1) - (ape["band"][idx] * Y[idx]).sum(1)) / Y[idx].sum(1)
        pairs[f"{x} - band"] = {
            "median_ape_diff": round(float(np.median(ape[x]) - np.median(ape["band"])), 4),
            "median_ape_diff_ci90": [round(float(q), 4) for q in np.percentile(dm, [5, 95])],
            "weighted_ape_diff_ci90": [round(float(q), 4) for q in np.percentile(dw, [5, 95])],
            "share_constituencies_better": round(float((ape[x] < ape["band"]).mean()), 3)}
    nation = d.pcon24cd.str[0].map(NATION)
    by_nation = {}
    for nm in NATION.values():
        m = (nation == nm).to_numpy()
        by_nation[nm] = {"n": int(m.sum()), **{e: round(float(np.median(ape[e][m])), 4)
                                               for e in ("band", "national_count", "dense_count",
                                                         "box9_count", "size_count")}}
    # Does the score follow uptake, or follow where people mapped? Uptake = DESNZ kW per m2
    # of band roof; mapping = OSM completeness.
    d["uptake"] = d.kw_domestic / d.band
    track = {"spearman_uptake_vs_mean_p": round(float(spearmanr(d.uptake, d.mean_p_national)[0]), 4),
             "spearman_completeness_vs_mean_p": round(float(spearmanr(d.completeness, d.mean_p_national)[0]), 4),
             "spearman_uptake_vs_completeness": round(float(spearmanr(d.uptake, d.completeness)[0]), 4)}
    rec = {"band_m2": list(BAND), "band_roofs": int(len(t)), "valid": int(v.sum()),
           "with_osm": int(t.y.sum()), "dense_min": a.dense_min,
           "dense_constituencies": len(dense_pcon), "box9_fit": box9_fit,
           "neg_rate": a.neg_rate, "folds": folds, "auc": pooled,
           "constituencies": int(len(d)), "min_cover": a.min_cover,
           "box9_constituencies_left_out": sorted(box9_pcon),
           "estimators": res, "paired_vs_band": pairs, "by_nation_median_ape": by_nation,
           "tracking": track}
    (OUT / "summary.json").write_text(json.dumps(rec, indent=2))
    d.to_csv(OUT / "constituencies.csv", index=False)
    pd.DataFrame(folds).to_csv(OUT / "folds.csv", index=False)
    t[["cell", "fold", "roof_area_m2", "y", "pcon", "box9", "valid", "p_national", "p_dense",
       "p_box9", "p_size"]].to_parquet(WORK / "scored.parquet")
    print(json.dumps(rec, indent=2))
    return 0


def cmd_nations(a) -> int:
    """The same estimators priced at one constant per nation instead of one for the country,
    each constituency left out of its own nation's constant (the band's next fix: one UK-wide
    constant prices Northern Ireland at about twice its register). Reads `cv`'s table."""
    d = pd.read_csv(OUT / "constituencies.csv")
    d["nation"] = d.pcon24cd.str[0].map(NATION)
    Y = d.kw_domestic.to_numpy(float)
    ests = ("band", "count", "size_count", "national_count", "dense_count", "box9_count",
            "national_area", "dense_area")
    res, ape = {}, {}
    for est in ests:
        X = d[est].to_numpy(float)
        pred = np.empty(len(d))
        for _, g in d.groupby("nation"):
            i = g.index.to_numpy()
            pred[i] = (Y[i].sum() - Y[i]) / (X[i].sum() - X[i]) * X[i]
        ape[est] = np.abs(pred - Y) / Y
        res[est] = {"loo_median_ape": round(float(np.median(ape[est])), 4),
                    "loo_weighted_ape": round(float(np.abs(pred - Y).sum() / Y.sum()), 4),
                    "by_nation_median_ape": {n: round(float(np.median(ape[est][(d.nation == n).to_numpy()])), 4)
                                             for n in NATION.values()}}
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(d), (1000, len(d)))
    pairs = {}
    for x in ests[1:]:
        dm = np.median(ape[x][idx], axis=1) - np.median(ape["band"][idx], axis=1)
        pairs[f"{x} - band"] = {
            "median_ape_diff": round(float(np.median(ape[x]) - np.median(ape["band"])), 4),
            "median_ape_diff_ci90": [round(float(q), 4) for q in np.percentile(dm, [5, 95])],
            "share_constituencies_better": round(float((ape[x] < ape["band"]).mean()), 3)}
    rec = {"constituencies": int(len(d)), "estimators": res, "paired_vs_band": pairs}
    (OUT / "per_nation.json").write_text(json.dumps(rec, indent=2))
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
                   help="a feature outside every footprint goes to the nearest within this distance")
    s = sub.add_parser("cv")
    s.add_argument("--folds", type=int, default=5)
    s.add_argument("--min-cover", type=float, default=0.98)
    s.add_argument("--dense-min", type=float, default=0.3,
                   help="OSM completeness (band buildings carrying mapped rooftop solar / DESNZ "
                        "count) a constituency needs to train the `dense` design; 0.5 left 2")
    s.add_argument("--neg-rate", type=float, default=0.15,
                   help="share of negatives the `national` and `size` fits keep (weighted back)")
    sub.add_parser("nations")
    a = ap.parse_args()
    return {"features": cmd_features, "labels": cmd_labels, "cv": cmd_cv,
            "nations": cmd_nations}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

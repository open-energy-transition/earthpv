#!/usr/bin/env python
"""Can SPPI order a review queue? Leads ranked against a point register, not a verdict.

Only confirmed leads reach mappers, so the time people spend judging leads limits the
flywheel. This asks whether SPPI, read on the lead's own pixels, puts real installations
ahead of false alarms, compared with the model's peak probability and with the large
review's current order (largest first). It may only ORDER a queue: arid bare ground reads
PV-like to SPPI, so it is never tested as a veto that removes leads unseen.

Truth comes from a register that places every unit, never from a verdict made on imagery
the project may not use (owner, 2026-11-20; every blob and large-review verdict on disk was
made on the pre-2026-11-20 pages, which showed Esri). On disk only Switzerland's BFE plant
register qualifies (all PV units, every size, with coordinates; MaStR's database is no
longer on this machine and the UK and Australian registers are area totals).

A lead is a model outline the run did not match to OSM (`geometry_source == "model"`).
Truth per lead: the register's PV units inside the outline grown by `--buffer-m` (an
address point can sit off the panels), as ``hit_any`` and as ``hit_strong`` (at least
`--strong-kw` inside, which a coincidental neighbour rarely reaches). The same outlines
displaced 500-1,000 m measure the chance rate of each.

    python scripts/sppi_lead_ranking.py features --aoi switzerland
    python scripts/sppi_lead_ranking.py evaluate --aoi switzerland
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.features as rfeat
import rasterio.warp
import shapely
import shapely.affinity
from rasterio.windows import Window, from_bounds
from rasterio.windows import transform as window_transform
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

EQUAL_AREA = "EPSG:6933"
BAND_ORDER = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]
RING_PX = 3
SIZE_EDGES = [400, 1000, 10000, 100000]
SIZE_LABELS = ["400-1k", "1k-10k", "10k-100k", ">100k"]
N_BOOT = 1000
OUT = Path("data/sppi_tests/leads")


def _lead_rows(args: tuple) -> list[dict]:
    from earthpv.sppi import compute_sppi

    prob_path, comp_path, threshold, items = args
    rows = []
    with rasterio.open(prob_path) as ps, rasterio.open(comp_path) as cs:
        if ps.transform != cs.transform or ps.shape != (cs.height, cs.width):
            return rows
        gg = gpd.GeoSeries([shapely.from_wkb(w) for _, w in items], crs=4326).to_crs(ps.crs)
        for (idx, _), geom in zip(items, gg):
            minx, miny, maxx, maxy = geom.bounds
            pad = RING_PX * 10 + 10
            try:
                win = from_bounds(minx - pad, miny - pad, maxx + pad, maxy + pad, transform=ps.transform)
                win = win.round_offsets().round_lengths().intersection(Window(0, 0, ps.width, ps.height))
            except rasterio.errors.WindowError:
                continue
            if win.width < 1 or win.height < 1:
                continue
            tr = window_transform(win, ps.transform)
            shp = (int(win.height), int(win.width))
            inside = rfeat.geometry_mask([geom], out_shape=shp, transform=tr, invert=True)
            if inside.sum() == 0:
                inside = rfeat.geometry_mask([geom], out_shape=shp, transform=tr, invert=True,
                                             all_touched=True)
            if inside.sum() == 0:
                continue
            prob = ps.read(1, window=win).astype("float32") / 255.0
            b = {n: cs.read(i + 1, window=win).astype("float32") for i, n in enumerate(BAND_ORDER)
                 if n in ("B02", "B03", "B04", "B08", "B8A", "B11", "B12")}
            valid = (b["B03"] > 0) & (b["B11"] > 0)
            sp = compute_sppi(b["B02"], b["B03"], b["B08"], b["B11"], b["B12"])
            ndvi = (b["B08"] - b["B04"]) / (b["B08"] + b["B04"] + 1e-6)
            bright = (b["B08"] + b["B8A"] + b["B11"] + b["B12"]) / 4.0
            ring = ndimage.binary_dilation(inside, iterations=RING_PX) & ~inside & (prob < threshold)
            iv, rv = inside & valid, ring & valid
            if iv.sum() == 0:
                continue
            mb = {k: v[iv].mean() for k, v in b.items()}
            x = sp[iv]
            ring_med = float(np.median(sp[rv])) if rv.any() else np.nan
            rows.append({
                "lead": idx, "n_px": int(inside.sum()),
                "prob_max": float(prob[inside].max()), "prob_mean": float(prob[inside].mean()),
                "sppi_zonal": float(compute_sppi(mb["B02"], mb["B03"], mb["B08"], mb["B11"], mb["B12"])),
                "sppi_mean": float(x.mean()), "sppi_p50": float(np.median(x)),
                "sppi_p90": float(np.percentile(x, 90)), "sppi_max": float(x.max()),
                "sppi_f_m002": float((x >= -0.02).mean()), "sppi_f_0": float((x >= 0.0).mean()),
                "ring_med": ring_med,
                "rel_p50": float(np.median(x) - ring_med) if rv.any() else np.nan,
                "rel_p90": float(np.percentile(x, 90) - ring_med) if rv.any() else np.nan,
                "ndvi_mean": float(ndvi[iv].mean()),
                "bright_in": float(np.median(bright[iv])),
                "bright_ring": float(np.median(bright[rv])) if rv.any() else np.nan,
            })
    return rows


def cmd_features(a) -> int:
    cands = gpd.read_parquet(a.candidates or Path("data/predictions") / a.aoi / "candidates.parquet")
    leads = cands[cands["geometry_source"].eq("model") & (cands["area_m2"] >= a.min_area)].copy()
    leads["lead"] = leads.index
    prob_dir = a.prob_dir or Path("data/predictions") / a.aoi / "prob"
    comp_dir = a.composites or Path(Path("data/composites", a.aoi).resolve(), "composites")
    cells = []
    for tif in sorted(Path(prob_dir).glob("*.tif")):
        comp = Path(comp_dir) / tif.stem / "composite_0.tif"
        if comp.exists():
            with rasterio.open(tif) as src:
                bb = rasterio.warp.transform_bounds(src.crs, "EPSG:4326", *src.bounds)
            cells.append({"cell": tif.stem, "prob": str(tif), "comp": str(comp),
                          "geometry": shapely.box(*bb)})
    cg = gpd.GeoDataFrame(cells, crs=4326)
    rp = gpd.GeoDataFrame({"lead": leads["lead"].to_numpy()},
                          geometry=leads.geometry.representative_point().to_numpy(), crs=leads.crs)
    j = gpd.sjoin(rp, cg, predicate="within")
    j = j[~j["lead"].duplicated()]
    wkb = dict(zip(leads["lead"], shapely.to_wkb(leads.geometry.to_numpy())))
    jobs = [(r.prob, r.comp, a.threshold, [(int(x), wkb[x]) for x in grp["lead"]])
            for r, grp in ((g.iloc[0], g) for _, g in j.groupby("cell"))]
    print(f"{len(leads)} leads, {len(j)} inside {len(jobs)} imaged cells", flush=True)
    rows = []
    with ProcessPoolExecutor(a.workers) as ex:
        for k, part in enumerate(ex.map(_lead_rows, jobs), start=1):
            rows.extend(part)
            if k % 20 == 0:
                print(f"  {k}/{len(jobs)} cells", flush=True)
    f = pd.DataFrame(rows).set_index("lead")
    out = leads.drop(columns="lead").join(f, how="inner")
    out["cell"] = j.set_index("lead")["cell"].reindex(out.index)
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{a.aoi}_lead_features.parquet"
    out.to_parquet(p)
    print(f"wrote {p}: {len(out)} leads")
    return 0


def _bfe_units(cutoff: str) -> gpd.GeoDataFrame:
    p = Path("data/registers/switzerland/raw_20261125/ElectricityProductionPlant.csv")
    d = pd.read_csv(p, low_memory=False)
    d = d[(d.SubCategory == "subcat_2") & d._x.notna() & d._y.notna()]
    d = d[pd.to_datetime(d.BeginningOfOperation, errors="coerce") <= pd.Timestamp(cutoff)]
    g = gpd.GeoDataFrame({"kw": d.TotalPower.to_numpy(float), "cat": d.PlantCategory.to_numpy()},
                         geometry=gpd.points_from_xy(d._x, d._y), crs="EPSG:2056")
    return g.to_crs(EQUAL_AREA)


def _truth(polys: gpd.GeoSeries, units: gpd.GeoDataFrame, buffer_m: float) -> pd.DataFrame:
    zones = gpd.GeoDataFrame(geometry=polys.buffer(buffer_m).to_numpy(), crs=EQUAL_AREA)
    zones["i"] = np.arange(len(zones))
    j = gpd.sjoin(units, zones, predicate="within")
    agg = j.groupby("i").agg(n_units=("kw", "size"), kw=("kw", "sum"))
    return agg.reindex(np.arange(len(zones))).fillna(0)


def _auc(y: np.ndarray, s: np.ndarray) -> float:
    from scipy.stats import rankdata
    ok = np.isfinite(s)
    y, s = y[ok], s[ok]
    n1, n0 = y.sum(), (~y).sum()
    if n1 == 0 or n0 == 0:
        return np.nan
    r = rankdata(s)
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def _effort(y: np.ndarray, s: np.ndarray, share: float) -> float:
    """Fraction of the queue reviewed, in score order, before `share` of the hits are found."""
    # Ties (a 0.98 threshold leaves most peak probabilities at 1.0) are broken at random,
    # never by file order, which is the run's own rank_score order.
    tie = np.random.default_rng(7).random(len(s))
    order = np.lexsort((tie, -np.nan_to_num(s, nan=-np.inf)))
    c = np.cumsum(y[order])
    need = np.ceil(share * y.sum())
    return float((np.searchsorted(c, need) + 1) / len(y)) if y.sum() else np.nan


def _boot_auc(y, s, groups, rng) -> list[float]:
    ug = np.unique(groups)
    idx = {g: np.where(groups == g)[0] for g in ug}
    vals = []
    for _ in range(N_BOOT):
        pick = np.concatenate([idx[x] for x in rng.choice(ug, len(ug))])
        vals.append(_auc(y[pick], s[pick]))
    return [round(float(x), 3) for x in np.nanpercentile(vals, [5, 95])]


def cmd_evaluate(a) -> int:
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    d = gpd.read_parquet(OUT / f"{a.aoi}_lead_features.parquet").reset_index()
    units = _bfe_units(a.cutoff)
    polys = d.geometry.to_crs(EQUAL_AREA)
    t = _truth(polys, units, a.buffer_m)
    d["n_units"], d["kw"] = t["n_units"].to_numpy(), t["kw"].to_numpy()
    # Chance: the same outlines displaced 500-1,000 m in a random direction.
    rng = np.random.default_rng(20261204)
    ang = rng.uniform(0, 2 * np.pi, len(d))
    dist = rng.uniform(500, 1000, len(d))
    moved = gpd.GeoSeries([shapely.affinity.translate(g, dx, dy) for g, dx, dy in
                           zip(polys, dist * np.cos(ang), dist * np.sin(ang))], crs=EQUAL_AREA)
    tn = _truth(moved, units, a.buffer_m)
    d["null_any"], d["null_strong"] = tn["n_units"].to_numpy() > 0, tn["kw"].to_numpy() >= a.strong_kw
    d["hit_any"], d["hit_strong"] = d["n_units"] > 0, d["kw"] >= a.strong_kw
    d["size_cls"] = np.array(SIZE_LABELS)[np.clip(np.searchsorted(SIZE_EDGES, d["area_m2"], side="right") - 1, 0, 3)]
    d["group"] = np.where(d["placement"].eq("rooftop"), "rooftop", "ground")
    d["log_area"] = np.log(d["area_m2"])
    d["neg_ndvi"] = -d["ndvi_mean"]
    d["random"] = rng.random(len(d))
    scores = ["random", "log_area", "rank_score", "prob_max", "prob_mean", "sppi_zonal", "sppi_p50", "sppi_p90",
              "sppi_f_m002", "rel_p50", "rel_p90", "neg_ndvi"]
    # In-country learned ranker (needs register labels; an upper bound, not a deployable score).
    feats = ["log_area", "prob_max", "prob_mean", "sppi_zonal", "sppi_p50", "sppi_p90",
             "sppi_f_m002", "rel_p50", "rel_p90", "ndvi_mean", "bright_in"]
    cx = d.geometry.representative_point().x.to_numpy()
    cy = d.geometry.representative_point().y.to_numpy()
    block = np.floor(cx / 0.5).astype(int) * 1000 + np.floor(cy / 0.5).astype(int)
    ub = np.unique(block)
    fold = pd.Series(rng.permutation(len(ub)) % 5, index=ub).reindex(block).to_numpy()
    summary = {"aoi": a.aoi, "cutoff": a.cutoff, "buffer_m": a.buffer_m, "strong_kw": a.strong_kw,
               "n_leads": int(len(d)), "results": {}}
    pd.set_option("display.width", 220)
    for truth in ("hit_strong", "hit_any"):
        for grp in ("rooftop", "ground", "all"):
            base = d if grp == "all" else d[d["group"] == grp]
            for scope in ["all", *SIZE_LABELS, ">=10k"]:
                s = base if scope == "all" else (base[base["area_m2"] >= 10000] if scope == ">=10k"
                                                 else base[base["size_cls"] == scope])
                y = s[truth].to_numpy(bool)
                if len(s) < 30 or y.sum() < 5 or (~y).sum() < 5:
                    continue
                key = f"{truth}:{grp}:{scope}"
                learned = np.full(len(s), np.nan)
                X = s[feats].fillna(s[feats].median())
                ff = fold[s.index.to_numpy()]
                for f in np.unique(ff):
                    tr, te = ff != f, ff == f
                    if y[tr].sum() < 5 or (~y[tr]).sum() < 5:
                        continue
                    m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
                    m.fit(X[tr], y[tr])
                    learned[te] = m.predict_proba(X[te])[:, 1]
                null_col = "null_strong" if truth == "hit_strong" else "null_any"
                res = {"n": int(len(s)), "hits": int(y.sum()), "hit_rate": round(float(y.mean()), 3),
                       "chance_rate": round(float(s[null_col].mean()), 3), "scores": {}}
                from scipy.stats import rankdata
                pct = {c: rankdata(np.nan_to_num(s[c].to_numpy(float), nan=-np.inf)) / len(s)
                       for c in ("rank_score", "sppi_p90", "neg_ndvi")}
                combos = {"rank+sppi_p90": (pct["rank_score"] + pct["sppi_p90"]) / 2,  # no training
                          "rank+ndvi": (pct["rank_score"] + pct["neg_ndvi"]) / 2}
                for name in scores + list(combos) + ["learned"]:
                    v = (learned if name == "learned" else combos[name] if name in combos
                         else s[name].to_numpy(float))
                    res["scores"][name] = {
                        "auc": round(_auc(y, v), 3),
                        "auc_ci90": _boot_auc(y, v, s["cell"].to_numpy(), rng) if name != "random" else None,
                        "effort_80": round(_effort(y, v, 0.8), 3),
                        "effort_90": round(_effort(y, v, 0.9), 3),
                        "hits_in_bottom_20pct": round(float(y[np.lexsort((rng.random(len(v)), np.nan_to_num(v, nan=-np.inf)))[:max(1, len(y) // 5)]].sum() / y.sum()), 3),
                    }
                summary["results"][key] = res
                line = "  ".join(f"{n}={res['scores'][n]['auc']:.3f}" for n in
                                 ("log_area", "rank_score", "prob_max", "sppi_zonal", "sppi_p90", "rel_p90",
                                  "neg_ndvi", "rank+sppi_p90", "rank+ndvi", "learned"))
                print(f"{key:34s} n={res['n']:5d} hits={res['hits']:4d} ({res['hit_rate']:.2f}, "
                      f"chance {res['chance_rate']:.2f})  AUC {line}")
    out = Path("results/sppi_tests") / f"{a.aoi}_lead_ranking.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1) + "\n")
    d.drop(columns="geometry").to_parquet(OUT / f"{a.aoi}_lead_truth.parquet")
    print(f"wrote {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features")
    f.add_argument("--aoi", required=True)
    f.add_argument("--candidates", type=Path, default=None)
    f.add_argument("--prob-dir", type=Path, default=None)
    f.add_argument("--composites", type=Path, default=None)
    f.add_argument("--threshold", type=float, default=0.98,
                   help="the run's shipped threshold: ring pixels above it are left out")
    f.add_argument("--min-area", type=float, default=400.0)
    f.add_argument("--workers", type=int, default=4)
    e = sub.add_parser("evaluate")
    e.add_argument("--aoi", required=True)
    e.add_argument("--cutoff", default="2026-06-30", help="register units in operation by")
    e.add_argument("--buffer-m", type=float, default=20.0)
    e.add_argument("--strong-kw", type=float, default=100.0)
    a = ap.parse_args()
    return cmd_features(a) if a.cmd == "features" else cmd_evaluate(a)


if __name__ == "__main__":
    sys.exit(main())

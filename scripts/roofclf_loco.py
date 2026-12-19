#!/usr/bin/env python
"""Leave-one-country-out test of roofclf: does a classifier pooled across countries rank a
country's roofs as well as its own fit, and does the level travel with it?

Two steps. `build` writes one country's quadrat table with today's `building_table`
(parcel label, the shipped zonal convention, no seg/frac rasters: `MODEL_FEATURES` reads
neither), so every country in a run is featurised by the same code. `run` reads the tables
and, for every target country and every held-out area with PV, fits:

- local          the target's other areas only (leave one area out; the production LOQO)
- foreign:all    every other country, each the same share of the likelihood; target unseen
- foreign:<S>    one other country alone
- pooled:eq      every other country plus the target's other areas, equal country shares
- pooled:half    the target's other areas at half the likelihood, the rest shared equally
                 (`roof-classifier --extra-table` generalised to several countries)
- pooled:eq-<S>  pooled:eq without country S, which says whether S helps the target

each under two feature sets: `production` (the model as shipped until 2026-10-30) and
`no_bf` (today's `MODEL_FEATURES`, without `bf_confidence`, which VIDA leaves empty
outside Pakistan; `_with_derived` then fills 0, about 10 Pakistani standard deviations
below Pakistan's mean). Reported per area: AUC,
within-size-band AUC and the level, sum p / n PV on roofs below 400 m2. A country's
areas are compared with `local` in pairs (sign test, Wilcoxon), as the segmentation
localisation rule does. `curve` asks the new-country question instead: train on k of the
target's areas drawn at random, alone and with donors at given shares, score the rest.

Measured 2026-10-29 (docs/experiments.md, "One roofclf for every country?"; India
`--target-only`): pooling every country never beats a country's own fit (Pakistan 0.849
against 0.858); a matched donor ties it with 28 areas and adds +0.003 to +0.02 with 1 to 16
(Yemen for Pakistan, Pakistan for Yemen's towns, France for Yemen's farm areas); a
mismatched one costs 0.03 to 0.2. The level follows the donor. `bf_confidence` is empty
outside Pakistan, and the 0 fill adds +0.55 logit to every foreign roof under Pakistan's
production model.

    python scripts/roofclf_loco.py build --country PK --aoi pakistan \\
        --labels-dir data/labels --composites data/composites/pakistan \\
        --stems-from data/roofclf/buildings.geoparquet --out data/roofclf_loco/pakistan
    python scripts/roofclf_loco.py run --table PK=data/roofclf_loco/pakistan \\
        --table YE=data/roofclf_loco/yemen --out results/roofclf_loco
"""
import argparse
import datetime as dt
import itertools
import json
import logging
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, "src")
from earthpv import roofclf as rc  # noqa: E402

log = logging.getLogger("roofclf_loco")
# "production" is the model as shipped until 2026-10-30, kept so these runs reproduce;
# `MODEL_FEATURES` has since dropped `bf_confidence`, i.e. is "no_bf"
FEATURE_SETS = {
    "production": ["log_roof_area", "bf_confidence"] + rc.SPECTRAL_FEATURES,
    "no_bf": list(rc.MODEL_FEATURES),
}
SMALL_M2 = 400.0


# --------------------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------------------
def _resampling_tag(composites: Path) -> str:
    import rasterio

    first = next(Path(composites).resolve().glob("**/composite_0.tif"), None)
    if first is None:
        return "unknown"
    with rasterio.open(first) as src:
        return src.tags().get("earthpv_resampling", "nearest")


def build(a: argparse.Namespace) -> None:
    from earthpv import overture
    from earthpv.buildings import _iso3_for
    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi

    _, cfg = resolve_aoi(a.aoi, Settings.load())
    iso3 = _iso3_for(cfg)
    labels_dir = Path(a.labels_dir)
    stems = list(a.stem or [])
    if a.stems_from:
        # The quadrats a published fit used, by label, mapped back to their stems
        by_label = {rc.quadrat_label(s): s for s in rc.discover_quadrats(labels_dir)}
        used = pd.read_parquet(a.stems_from, columns=["quadrat"]).quadrat.unique()
        missing = [q for q in used if q not in by_label]
        if missing:
            raise SystemExit(f"{a.stems_from}: no boundary in {labels_dir} for {missing}")
        stems += [by_label[q] for q in sorted(used)]
    stems = stems or rc.discover_quadrats(labels_dir)
    stems = [s for s in stems if s not in set(a.exclude or [])]
    log.info("%s: %d areas", a.country, len(stems))
    con = overture.connect()
    parts = [rc.building_table(s, iso3, Path(a.composites), None, None, labels_dir, con,
                               parcel_label=True) for s in stems]
    table = gpd.GeoDataFrame(pd.concat([p for p in parts if not p.empty], ignore_index=True),
                             geometry="geometry", crs="EPSG:4326")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    table.to_parquet(out / "buildings.geoparquet")
    meta = {
        "country": a.country, "aoi": a.aoi, "iso3": iso3, "stems": stems,
        "labels_dir": str(labels_dir), "composites": str(a.composites),
        "area_weighted_zonal": rc.AREA_WEIGHTED_ZONAL, "parcel_label": True,
        "resampling": _resampling_tag(Path(a.composites)),
        "n_buildings": len(table), "n_pv": int(table.has_pv.sum()),
        "built": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (out / "loco_meta.json").write_text(json.dumps(meta, indent=2))
    log.info("%s", json.dumps({k: v for k, v in meta.items() if k != "stems"}))


# --------------------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------------------
def _load(spec: str) -> tuple[str, pd.DataFrame, dict]:
    code, path = spec.split("=", 1)
    meta = json.loads((Path(path) / "loco_meta.json").read_text())
    t = pd.read_parquet(Path(path) / "buildings.geoparquet").drop(columns="geometry")
    t["kind"] = np.where(t.quadrat.str.endswith("_farm"), "farm", "building")
    return code, t, meta


def _fit(parts: list[tuple[np.ndarray, np.ndarray, float]]) -> dict:
    """One logistic fit on several countries' rows, each carrying its share of the
    likelihood whatever its row count."""
    X = np.vstack([p[0] for p in parts])
    y = np.concatenate([p[1] for p in parts])
    w = np.concatenate([np.full(len(p[1]), p[2] / len(p[1])) for p in parts])
    return rc.fit_logistic(X, y, sample_weight=w)


def _metrics(d: pd.DataFrame, p: np.ndarray) -> dict:
    y, roof = d.has_pv.to_numpy(), d.roof_area_m2.to_numpy()
    small = roof < SMALL_M2
    n_small_pv = int(y[small].sum())
    return {
        "auc": rc.auc(y, p),
        "auc_within_size": rc.auc_within_size(y, p, roof)[0],
        "level_sub400": p[small].sum() / n_small_pv if n_small_pv else np.nan,
        "rate_ratio": p.mean() / max(y.mean(), 1e-9),
    }


# Filled before the worker pool forks, so workers read the matrices without pickling them
_G: dict = {}


def _fixed_fit(task: tuple) -> tuple:
    """A fit that never sees the target: every other country, or one of them."""
    fs, target, key, members = task
    X, y = _G["X"][fs], _G["y"][fs]
    return (fs, target, key), _fit([(X[c], y[c], 1 / len(members)) for c in members])


def _area_rows(task: tuple) -> list[dict]:
    fs, target, q, others = task
    X, y, t = _G["X"][fs], _G["y"][fs], _G["t"][target]
    te = (t.quadrat == q).to_numpy()
    tr = ~te
    d = t[te]
    preds = {k: rc.predict_proba(m, X[target][te])
             for (f, tg, k), m in _G["fixed"].items() if f == fs and tg == target}
    if fs == "production":
        # The same foreign models with bf_confidence at their own training mean, so the
        # fill contributes nothing: the level without the artefact, no refit
        j = FEATURE_SETS[fs].index("bf_confidence")
        for (f, tg, k), m in _G["fixed"].items():
            if f == fs and tg == target:
                Xn = X[target][te].copy()
                Xn[:, j] = m["mu"][j]
                preds[f"{k}:bf_neutral"] = rc.predict_proba(m, Xn)
    own = (X[target][tr], y[target][tr])
    if 0 < own[1].sum() < len(own[1]):
        preds["local"] = rc.predict_proba(_fit([(*own, 1.0)]), X[target][te])
        if others:
            k = len(others) + 1
            preds["pooled:eq"] = rc.predict_proba(
                _fit([(*own, 1 / k)] + [(X[c], y[c], 1 / k) for c in others]), X[target][te])
            preds["pooled:half"] = rc.predict_proba(
                _fit([(*own, 0.5)] + [(X[c], y[c], 0.5 / len(others)) for c in others]),
                X[target][te])
        if len(others) >= 2:
            for s in others:
                rest = [c for c in others if c != s]
                k = len(rest) + 1
                preds[f"pooled:eq-{s}"] = rc.predict_proba(
                    _fit([(*own, 1 / k)] + [(X[c], y[c], 1 / k) for c in rest]),
                    X[target][te])
    return [{"features": fs, "target": target, "area": q, "kind": d.kind.iloc[0],
             "regime": regime, "n": int(te.sum()), "n_pv": int(d.has_pv.sum()),
             "n_pv_sub400": int(d.has_pv[d.roof_area_m2 < SMALL_M2].sum()),
             **_metrics(d, p)} for regime, p in preds.items()]


def _one_thread() -> None:
    from threadpoolctl import threadpool_limits

    threadpool_limits(1)


def _pool_map(fn, tasks: list, workers: int) -> list:
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(workers, mp_context=mp.get_context("fork"),
                             initializer=_one_thread) as ex:
        return list(ex.map(fn, tasks, chunksize=1))


def run(a: argparse.Namespace) -> None:
    metas = {}
    _G["t"] = {}
    for spec in a.table:
        code, t, meta = _load(spec)
        _G["t"][code], metas[code] = t, meta
    conv = {(m["area_weighted_zonal"], m["parcel_label"]) for m in metas.values()}
    if len(conv) != 1:
        raise SystemExit(f"tables disagree on zonal convention or label: {metas}")
    countries = _G["t"]
    sources = [c for c in countries if c not in set(a.target_only or [])]
    # Per country, as national scoring fills a missing bf_confidence per cell
    _G["X"] = {fs: {c: rc.design_matrix(t, feats) for c, t in countries.items()}
               for fs, feats in FEATURE_SETS.items()}
    _G["y"] = {fs: {c: t.has_pv.to_numpy(float) for c, t in countries.items()}
               for fs in FEATURE_SETS}

    fixed_tasks, area_tasks = [], []
    for fs in FEATURE_SETS:
        for target, t in countries.items():
            others = [c for c in sources if c != target]
            if others:
                fixed_tasks.append((fs, target, "foreign:all", others))
                fixed_tasks += [(fs, target, f"foreign:{s}", [s]) for s in others]
            areas = [q for q, g in t.groupby("quadrat") if 0 < g.has_pv.sum() < len(g)]
            area_tasks += [(fs, target, q, others) for q in areas]
            log.info("[%s] target %s: %d areas with PV, sources %s", fs, target, len(areas),
                     others)
    _G["fixed"] = dict(_pool_map(_fixed_fit, fixed_tasks, a.workers))
    log.info("%d foreign fits done; %d held-out areas to go", len(fixed_tasks), len(area_tasks))
    rows = [r for rs in _pool_map(_area_rows, area_tasks, a.workers) for r in rs]

    # What a foreign fit adds to every logit of the target from the bf_confidence fill alone
    diag = []
    j = FEATURE_SETS["production"].index("bf_confidence")
    for (fs, target, key), m in _G["fixed"].items():
        if fs == "production" and key != "foreign:all":
            z = (_G["X"]["production"][target][:, j] - m["mu"][j]) / m["sd"][j]
            diag.append({"target": target, "model": key,
                         "bf_nan_share": float(countries[target].bf_confidence.isna().mean()),
                         "logit_shift_median": float(np.median(m["w"][j] * z))})

    res = pd.DataFrame(rows)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res.to_csv(out / "by_area.csv", index=False)
    pd.DataFrame(diag).to_csv(out / "bf_confidence_shift.csv", index=False)
    summary = summarise(res)
    summary.to_csv(out / "summary.csv", index=False)
    (out / "tables.json").write_text(json.dumps(metas, indent=2))

    pd.set_option("display.width", 220)
    pd.set_option("display.max_rows", 500)
    print(pd.DataFrame(diag).round(3).to_string(index=False))
    print(summary.round(4).to_string(index=False))


def _curve_draw(task: tuple) -> list[dict]:
    """k of the target's areas train, alone and with the donors; every other area with PV
    is scored. One row per regime: medians over the scored areas."""
    k, draw, train, test = task
    X, y, t = _G["X"], _G["y"], _G["target"]
    tr = t.quadrat.isin(train).to_numpy()
    own = (X[tr], y[tr])
    preds = {"foreign": _G["foreign"]}
    if 0 < own[1].sum() < len(own[1]):
        preds["local"] = _fit([(*own, 1.0)])
        for share in _G["shares"]:
            preds[f"pooled:{share:g}"] = _fit([(*own, 1 - share)] + [
                (Xd, yd, share / len(_G["donors"])) for Xd, yd in _G["donors"]])
    out = []
    for regime, m in preds.items():
        aucs, errs = [], []
        for q in test:
            te = (t.quadrat == q).to_numpy()
            met = _metrics(t[te], rc.predict_proba(m, X[te]))
            aucs.append(met["auc"])
            errs.append(abs(np.log2(met["level_sub400"])))
        out.append({"k": k, "draw": draw, "regime": regime, "n_test": len(test),
                    "auc_median": np.nanmedian(aucs), "abs_log2_level_median": np.nanmedian(errs)})
    return out


def curve(a: argparse.Namespace) -> None:
    """A new country starts with a handful of areas, not 28: train on k of the target's
    areas, with and without donor countries, and score the target's remaining areas."""
    feats = FEATURE_SETS[a.features]
    _, t, _ = _load(a.target)
    _G["target"], _G["X"], _G["y"] = t, rc.design_matrix(t, feats), t.has_pv.to_numpy(float)
    donors = [_load(s)[1] for s in a.donor]
    _G["donors"] = [(rc.design_matrix(d, feats), d.has_pv.to_numpy(float)) for d in donors]
    _G["shares"] = a.share
    _G["foreign"] = _fit([(Xd, yd, 1 / len(donors)) for Xd, yd in _G["donors"]])
    kinds = t.groupby("quadrat").kind.first()
    pv = [q for q, g in t.groupby("quadrat") if 0 < g.has_pv.sum() < len(g)
          and kinds[q] in a.kind]
    rng = np.random.default_rng(a.seed)
    tasks = []
    for k in a.k:
        if k >= len(pv):
            continue
        for draw in range(a.draws):
            train = list(rng.choice(pv, size=k, replace=False))
            tasks.append((k, draw, train, [q for q in pv if q not in train]))
    rows = pd.DataFrame([r for rs in _pool_map(_curve_draw, tasks, a.workers) for r in rs])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows.to_csv(out / "curve_draws.csv", index=False)
    wide = rows.pivot_table(index=["k", "draw"], columns="regime", values="auc_median")
    summ = []
    for k, g in wide.groupby(level="k"):
        for regime in [c for c in g.columns if c != "local"]:
            diff = (g[regime] - g["local"]).dropna()
            summ.append({"k": k, "regime": regime, "draws": len(diff),
                         "auc_local": g["local"].median(), "auc": g[regime].median(),
                         "diff_median": diff.median(), "share_better": (diff > 0).mean()})
    summ = pd.DataFrame(summ)
    lvl = rows.groupby(["k", "regime"]).abs_log2_level_median.median().unstack()
    summ.to_csv(out / "curve_summary.csv", index=False)
    lvl.to_csv(out / "curve_level.csv")
    pd.set_option("display.width", 220)
    print(summ.round(4).to_string(index=False))
    print("\nmedian |log2 level| over scored areas, median over draws:")
    print(lvl.round(3).to_string())


def summarise(res: pd.DataFrame) -> pd.DataFrame:
    """Per feature set x target x kind x regime: medians, and the paired comparison with
    `local` over the areas both cover."""
    out = []
    for (fs, target, kind), g in itertools.chain(
            res.groupby(["features", "target", "kind"]),
            ((k + ("all",), g) for k, g in res.groupby(["features", "target"]))):
        loc = g[g.regime == "local"].set_index("area")
        for regime, r in g.groupby("regime"):
            r = r.set_index("area")
            row = {"features": fs, "target": target, "kind": kind, "regime": regime,
                   "n_areas": len(r), "auc_median": r.auc.median(),
                   "auc_within_median": r.auc_within_size.median(),
                   "level_median": r.level_sub400.median(),
                   "abs_log2_level_median": np.log2(r.level_sub400).abs().median()}
            both = r.index.intersection(loc.index)
            if regime != "local" and len(both):
                diff = (r.auc.loc[both] - loc.auc.loc[both]).dropna()
                lvl = (np.log2(r.level_sub400.loc[both]).abs()
                       - np.log2(loc.level_sub400.loc[both]).abs()).dropna()
                nz = diff[diff != 0]
                row.update({
                    "paired_n": len(diff), "auc_diff_median": diff.median(),
                    "n_better": int((diff > 0).sum()),
                    "sign_p": (stats.binomtest(int((nz > 0).sum()), len(nz)).pvalue
                               if len(nz) else np.nan),
                    "wilcoxon_p": (stats.wilcoxon(nz).pvalue if len(nz) >= 6 else np.nan),
                    "level_err_diff_median": lvl.median(),
                })
            out.append(row)
    return pd.DataFrame(out)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="one country's quadrat table")
    b.add_argument("--country", required=True, help="short code, e.g. PK")
    b.add_argument("--aoi", required=True)
    b.add_argument("--labels-dir", required=True)
    b.add_argument("--composites", required=True)
    b.add_argument("--stem", action="append", help="area stem (repeatable); default: all")
    b.add_argument("--stems-from", help="a buildings.geoparquet whose quadrats to rebuild")
    b.add_argument("--exclude", action="append", help="stem to leave out (repeatable)")
    b.add_argument("--out", required=True)
    r = sub.add_parser("run", help="leave-one-country-out comparison")
    r.add_argument("--table", action="append", required=True, help="CODE=dir (repeatable)")
    r.add_argument("--target-only", action="append",
                   help="country evaluated but never trained on (e.g. PU-labelled)")
    r.add_argument("--workers", type=int, default=10)
    r.add_argument("--out", required=True)
    c = sub.add_parser("curve", help="k local areas, with and without donor countries")
    c.add_argument("--target", required=True, help="CODE=dir")
    c.add_argument("--donor", action="append", required=True, help="CODE=dir (repeatable)")
    c.add_argument("--k", type=int, nargs="+", default=[1, 2, 4, 8, 16])
    c.add_argument("--draws", type=int, default=20)
    c.add_argument("--share", type=float, nargs="+", default=[0.5],
                   help="donors' share of the likelihood")
    c.add_argument("--kind", nargs="+", default=["building", "farm"],
                   help="which of the target's areas to draw and score")
    c.add_argument("--features", choices=list(FEATURE_SETS), default="no_bf")
    c.add_argument("--seed", type=int, default=20261029)
    c.add_argument("--workers", type=int, default=10)
    c.add_argument("--out", required=True)
    a = ap.parse_args()
    {"build": build, "run": run, "curve": curve}[a.cmd](a)


if __name__ == "__main__":
    main()

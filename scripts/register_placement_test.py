#!/usr/bin/env python
"""Does roofclf place a register's small rooftop total better than roofband? (method M2 of
docs/issues/europepv-below-400-release-plan.md, step 0.1)

The half below 400 m2 of a register country is roofband (roof area in a size band) priced
against the register per municipality (M1, `scripts/sub400_band.py`, `earthpv.band_roof`).
M2 keeps the register's
level and changes only the placement: each roof's weight is roofclf's probability times its
area, summed per municipality and priced by the same one-constant, leave-one-out fit. On
Hungary (2026-12-11 scratch test) Pakistan's production model, with no Hungarian labels,
cut the median error per settlement from 88.3% to 51.4%. This script makes that test a
repeatable one for every municipal register in `configs/external/pv_registers.yaml`.

    # 1. per cell: every footprint 25-400 m2, roofclf's production features from the
    #    country's own composite, the donor's probability, the OSM rooftop label, the
    #    municipality (resumable; one parquet per cell)
    python scripts/register_placement_test.py features --aoi switzerland --workers 3
    # 2. per municipality: roof area and roofclf sums, one constant (per region where the
    #    register entry has `constant_per`), each municipality left out; paired bootstrap
    #    against the country's roofband fit; the gates of the plan
    python scripts/register_placement_test.py price --aoi switzerland [--local-fit]
    # 3. release 1's method per register (best state, then lowest median error)
    python scripts/register_placement_test.py choose

    # A member whose composites are not on this machine (Sweden, built elsewhere): its
    # published page's imaged cells, an OSM pull named here, footprints only. Only roofband
    # (M1) is priced; the donor's estimators need the imagery.
    python scripts/register_placement_test.py features --aoi sweden \
        --page docs/assets/interactive/sweden_pv_evidence_atlas.html --osm-solar <pull>

Estimators priced (all on the same footprints, VIDA with its OSM fill):

* `band`: roofband, roof area in the country's own band (`band_m2` of its register entry, else
  200-400 m2), the published M1 placement, refitted here on the same roofs;
* `area50_400`, `band200_400`: roofband in fixed bands, for comparison across countries;
* `size_p_area`: a logistic model on roof size alone, out of fold (the size-only null);
* `donor_p_area`, `donor_p`: the donor model's (Pakistan's production `model_full.json`)
  probability times roof area, and probability alone, summed over roofs 50-400 m2: M2;
* `donor_p_area_band`: the same over the country's own band (the UK prices 25-400 m2);
* with `--local-fit`, `local_p_area`, `local_p`: a model fitted on the country's own OSM
  rooftop PV (positive and unlabelled), scored out of fold over five spatial folds of cells.

The OSM label drops "rooftop" arrays within 30 m of mapped ground PV (park rows the national
pull maps from `small` generators; the plan, "What was measured"). The size-only and local
fits train on roofs not flagged so; every roof is priced.

Gates (the plan, "Gates"): state 1 = median leave-one-out error per municipality no worse
than Germany's published 35.6% and the register over the estimate within 0.75-1.33 in every
quintile of settlement size; state 2 = beats the country's roofband fit with a paired 90%
bootstrap interval excluding zero on the median AND the capacity-weighted error, and no worse
settlement-size bias (the largest |log ratio| over the quintiles) than roofband; else
state 3. Footprint holes and register vintage are checked by hand, not here.

Outputs: `data/register_placement/<aoi>/features/<cell>.parquet` (bulk, symlinked off
aidisc), `<aoi>/municipal.parquet` and `results/register_placement/<aoi>_summary.json`.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

log = logging.getLogger("register_placement_test")

DATA = REPO / "data" / "register_placement"
RESULTS = REPO / "results" / "register_placement"
DONOR_MODEL = REPO / "data" / "roofclf" / "model_full.json"
MIN_M2, MAX_M2 = 25.0, 400.0
PLACE_MIN_M2 = 50.0          # M2 sums roofs 50-400 m2, as the Hungarian test did
GROUND_BUF_M = 30.0          # an OSM "rooftop" array this close to ground PV is a park row
GATE_MEDIAN = 0.356          # Germany's published leave-one-out median municipal error
GATE_QUINTILE = (0.75, 1.33)
SEED = 20261211
N_BOOT = 2000
KEEP = ["roof_area_m2", "b02_mean", "b03_mean", "b04_mean", "b05_mean", "b06_mean",
        "b07_mean", "b08_mean", "b8a_mean", "b11_mean", "b12_mean", "ndvi", "ndbi",
        "brightness", "swir_vis_ratio", "blue_red_ratio"]


# ---------------------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------------------
def register(name: str) -> dict:
    """A register entry by name: the AOI's own, or a regional one (`catalonia`) whose
    `aoi:` names the atlas its roofs are read from."""
    import sub400_band as sb

    reg = sb.registers().get(name)
    if not reg:
        raise SystemExit(f"{name}: no entry in configs/external/pv_registers.yaml")
    aoi = name
    if reg["resolution"] == "national":
        raise SystemExit(f"{aoi}: a national figure has no municipalities to place against")
    return reg


def work_dir(aoi: str, out_dir: str | None) -> Path:
    return Path(out_dir) if out_dir else DATA / aoi


def _national_pull(raw, src: Path, wd: Path) -> tuple:
    """An OSM pull not made national by `prepare_national_osm_solar.py` (Sweden's, read
    from its Geofabrik extract here): `small` generators become rooftop and a rooftop
    outline above the merge cap ground, as that script does; written beside the inputs so
    the half's build reads the same layer (`osm_pull_path`)."""
    from earthpv.postprocess import MAX_CANDIDATE_M2

    g = raw.copy()
    pl = g["placement"].astype(str)
    g.loc[pl == "small", "placement"] = "rooftop"
    big = (g["placement"].astype(str) == "rooftop") & (g["area_m2"].fillna(0) > MAX_CANDIDATE_M2)
    g.loc[big, "placement"] = "ground"
    out = wd / "osm_solar_national.parquet"
    g.to_parquet(out)
    log.info("%s: %d features, %d small -> rooftop, %d rooftop above %.0f m2 -> ground",
             src, len(g), int((pl == "small").sum()), int(big.sum()), MAX_CANDIDATE_M2)
    return g, out


def page_cells(page: Path) -> pd.DataFrame:
    """The 0.1 degree cells a published atlas page imaged (its `pv` data block)."""
    import re

    html = Path(page).read_text()
    d = json.loads(re.search(r'<script id="pv" type="application/json">(.*?)</script>',
                             html, re.S).group(1))
    return pd.DataFrame(d["cells"], columns=d["cell_cols"])[["lon0", "lat0"]]


def prepare_inputs(aoi: str, wd: Path, reg_name: str | None = None,
                   page: Path | None = None, osm_solar: Path | None = None) -> dict:
    """Small files the workers read once: municipalities (key, polygon), the OSM rooftop
    points (park rows dropped) and ground polygons, the cell manifest. With `page` (a
    member whose composites are not here) the cells are the page's imaged cells and no
    roof gets the donor's features; `osm_solar` names the pull to read instead of
    data/labels."""
    import geopandas as gpd
    import shapely

    import sub400_band as sb
    from earthpv.compose import CELL_DEG
    from earthpv.config import Settings
    from earthpv.density import _grid_origin
    from earthpv.labels import resolve_aoi
    from earthpv.local_source import composite_index
    from earthpv.roofclf import canonical_composite_manifest

    wd.mkdir(parents=True, exist_ok=True)
    reg = register(reg_name or aoi)
    munis, key = sb.municipalities(reg)
    munis = munis.to_crs(4326).reset_index(drop=True)
    munis["muni_id"] = np.arange(len(munis), dtype=np.int32)
    munis.to_parquet(wd / "munis.parquet")

    pull = None
    if osm_solar is not None:
        pull, pull_path = _national_pull(gpd.read_parquet(osm_solar).to_crs(4326),
                                         Path(osm_solar), wd)
        src = str(osm_solar)
    for name in (f"{aoi}_national_osm_solar.parquet", f"{aoi}_overpass_solar.parquet"):
        p = REPO / "data" / "labels" / name
        if pull is None and p.exists():
            pull = gpd.read_parquet(p).to_crs(4326)
            src, pull_path = name, p
            break
    if pull is None:
        raise SystemExit(f"{aoi}: no OSM solar pull in data/labels (or --osm-solar)")
    utm = pull.estimate_utm_crs()
    pu = pull.to_crs(utm)
    is_poly = pu.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
    grd = pu[(pu["placement"].astype(str) == "ground") & is_poly]
    near = np.zeros(len(pu), dtype=bool)
    if len(grd):
        tree = shapely.STRtree(grd.geometry.buffer(GROUND_BUF_M).to_numpy())
        hit = tree.query(pu.geometry.to_numpy(), predicate="intersects")
        near[np.unique(hit[0])] = True
    roof_mask = pu["placement"].astype(str).isin(["rooftop", "small"]).to_numpy()
    roof = pull[roof_mask & ~near]
    pts = shapely.point_on_surface(roof.geometry.to_numpy())
    pd.DataFrame({"lon": shapely.get_x(pts), "lat": shapely.get_y(pts)}).to_parquet(
        wd / "osm_rooftop_points.parquet")
    pull[(pull["placement"].astype(str) == "ground") & is_poly.to_numpy()][["geometry"]].to_parquet(
        wd / "osm_ground.parquet")

    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    origin = _grid_origin(aoi, cfg, settings)
    if page is not None:
        from earthpv.band_roof import _aoi_cell

        pc = page_cells(page)
        names = _aoi_cell(pc["lon0"].to_numpy(float) + CELL_DEG / 2,
                          pc["lat0"].to_numpy(float) + CELL_DEG / 2, origin)
        man = pd.DataFrame({"cell": names, "lon0": pc["lon0"].to_numpy(float),
                            "lat0": pc["lat0"].to_numpy(float)})
        if man["cell"].duplicated().any():
            raise SystemExit(f"{page}: page cells are not on {aoi}'s grid ({origin})")
    else:
        comp = composite_index(str(REPO / "data" / "composites" / aoi))
        man = canonical_composite_manifest(comp, origin, CELL_DEG)
    # only cells that touch a municipality of the register (a regional register, Flanders,
    # Catalonia, reads its own region, not the whole atlas)
    n_all_cells = len(man)
    mtree = shapely.STRtree(munis.geometry.to_numpy())
    x, y = man.lon0.to_numpy(float), man.lat0.to_numpy(float)
    boxes = shapely.box(x, y, x + CELL_DEG, y + CELL_DEG)
    touch = np.unique(mtree.query(boxes, predicate="intersects")[0])
    man = man.iloc[touch].reset_index(drop=True)
    man[["cell", "lon0", "lat0"]].to_parquet(wd / "cells.parquet")
    iso3 = sb.iso3_of(aoi)
    meta = {"aoi": aoi, "register": reg_name or aoi, "iso3": iso3, "muni_key": key,
            "n_munis": int(len(munis)), "cells_atlas": int(n_all_cells),
            "osm_pull": src, "osm_rooftop_arrays": int(roof_mask.sum()),
            "osm_rooftop_park_rows_dropped": int((roof_mask & near).sum()),
            "osm_pull_path": str(Path(pull_path).resolve()),
            "cells": int(len(man)), "cell_deg": CELL_DEG, "grid_origin": list(origin),
            "roof_m2": [MIN_M2, MAX_M2], "donor_model": str(DONOR_MODEL.resolve()),
            "footprints_only": page is not None,
            "cells_from": str(page) if page is not None else "composites"}
    (wd / "inputs.json").write_text(json.dumps(meta, indent=2))
    log.info("%s: %d municipalities, %d OSM rooftop arrays (%d park rows dropped), %d cells",
             aoi, len(munis), meta["osm_rooftop_arrays"] - meta["osm_rooftop_park_rows_dropped"],
             meta["osm_rooftop_park_rows_dropped"], len(man))
    return meta


_W: dict = {}


def _worker_state(aoi: str, wd: Path) -> dict:
    """Per-process caches: the inputs `prepare_inputs` wrote and the donor model."""
    if _W.get("aoi") == aoi:
        return _W
    import geopandas as gpd
    import shapely

    from earthpv.local_source import composite_index
    from earthpv.roofclf import load_model

    meta = json.loads((wd / "inputs.json").read_text())
    munis = gpd.read_parquet(wd / "munis.parquet")
    osm = pd.read_parquet(wd / "osm_rooftop_points.parquet")
    grd = gpd.read_parquet(wd / "osm_ground.parquet")
    model, feats = load_model(DONOR_MODEL)
    _W.clear()
    _W.update({
        "aoi": aoi, "meta": meta,
        "munis_tree": shapely.STRtree(munis.geometry.to_numpy()),
        "muni_id": munis["muni_id"].to_numpy(),
        "osm_lon": osm.lon.to_numpy(), "osm_lat": osm.lat.to_numpy(),
        "ground": grd.geometry.to_numpy(),
        "ground_tree": shapely.STRtree(grd.geometry.to_numpy()) if len(grd) else None,
        "comp": (None if meta.get("footprints_only")
                 else composite_index(str(REPO / "data" / "composites" / aoi))),
        "model": model, "feats": feats,
    })
    return _W


def cell_job(args) -> tuple[str, int]:
    aoi, wd, cell, x0, y0, deg = args
    wd = Path(wd)
    out = wd / "features" / f"{cell}.parquet"
    if out.exists():
        return cell, -1
    import geopandas as gpd
    import pyarrow.dataset as ds
    import shapely
    from shapely.geometry import box

    from earthpv.roofclf import design_matrix, epoch_feature_frame, predict_proba

    W = _worker_state(aoi, wd)
    iso3 = W["meta"]["iso3"]
    d = ds.dataset(REPO / "data" / "vida" / f"{iso3}.parquet", format="parquet")
    f_ = lambda k: ds.field("bbox", k)  # noqa: E731
    flt = ((f_("xmax") >= x0) & (f_("xmin") <= x0 + deg) & (f_("ymax") >= y0)
           & (f_("ymin") <= y0 + deg) & (ds.field("area_in_meters") >= MIN_M2)
           & (ds.field("area_in_meters") < MAX_M2))
    t = d.to_table(filter=flt, columns=["geometry", "area_in_meters", "bbox"]).to_pandas()
    empty = pd.DataFrame()
    if len(t):
        lon = (t["bbox"].str["xmin"] + t["bbox"].str["xmax"]).to_numpy() / 2
        lat = (t["bbox"].str["ymin"] + t["bbox"].str["ymax"]).to_numpy() / 2
        m = (lon >= x0) & (lon < x0 + deg) & (lat >= y0) & (lat < y0 + deg)
        t, lon, lat = t[m].reset_index(drop=True), lon[m], lat[m]
    if not len(t):
        empty.to_parquet(out)
        return cell, 0
    # municipality by the roof's bbox centre; roofs outside every polygon are kept (-1)
    pts = shapely.points(lon, lat)
    hit = W["munis_tree"].query(pts, predicate="within")
    muni = np.full(len(t), -1, dtype=np.int32)
    muni[hit[0]] = W["muni_id"][hit[1]]
    bu = gpd.GeoDataFrame({"area_m2": t["area_in_meters"].to_numpy(float)},
                          geometry=shapely.from_wkb(t["geometry"].to_numpy()), crs=4326)
    if W["comp"] is None:
        # footprints only (the page's imaged cells): no reflectance, no donor score
        f = pd.DataFrame({"roof_area_m2": bu["area_m2"].to_numpy(np.float32)})
        f["bf_confidence"] = np.float32("nan")
        f["p_donor"] = np.full(len(f), np.nan, dtype=np.float32)
        f["covered"] = True
    else:
        res = W["comp"].read_window((x0, y0, x0 + deg, y0 + deg))
        if res is None:
            empty.to_parquet(out)
            return cell, -2
        f, covered = epoch_feature_frame(bu, *res, 0, True, False)
        f = f[KEEP].astype("float32")
        f["roof_area_m2"] = bu["area_m2"].to_numpy(np.float32)
        f["bf_confidence"] = np.float32("nan")  # not a model input; design_matrix derives it
        valid = f[[c for c in W["feats"] if c != "log_roof_area"]].notna().all(axis=1).to_numpy()
        p = np.full(len(f), np.nan, dtype=np.float32)
        if valid.any():
            p[valid] = predict_proba(W["model"], design_matrix(f[valid], W["feats"]))
        f["p_donor"] = p
        f["covered"] = covered
    f["lon"], f["lat"] = lon, lat
    f["cell"] = cell
    f["muni_id"] = muni
    # OSM rooftop label (an array's point on a roof) and the park-row flag
    utm = bu.estimate_utm_crs()
    bu_utm = bu.to_crs(utm)
    tree = shapely.STRtree(bu_utm.geometry.to_numpy())
    pad = 0.01
    sel = ((W["osm_lon"] >= x0 - pad) & (W["osm_lon"] <= x0 + deg + pad)
           & (W["osm_lat"] >= y0 - pad) & (W["osm_lat"] <= y0 + deg + pad))
    y = np.zeros(len(bu), dtype=np.int8)
    if sel.any():
        op = gpd.GeoSeries(gpd.points_from_xy(W["osm_lon"][sel], W["osm_lat"][sel]),
                           crs=4326).to_crs(utm)
        h = tree.query(op.to_numpy(), predicate="within")
        y[np.unique(h[1])] = 1
    dg = np.zeros(len(bu), dtype=bool)
    if W["ground_tree"] is not None:
        gi = W["ground_tree"].query(box(x0 - pad, y0 - pad, x0 + deg + pad, y0 + deg + pad))
        if len(gi):
            gg = gpd.GeoSeries(W["ground"][gi], crs=4326).to_crs(utm).buffer(GROUND_BUF_M)
            h = tree.query(gg.to_numpy(), predicate="intersects")
            dg[np.unique(h[1])] = True
    f["y"] = y
    f["drop_ground"] = dg
    tmp = out.with_suffix(".tmp")
    f.to_parquet(tmp)
    tmp.rename(out)
    return cell, len(f)


def cmd_features(args) -> int:
    wd = work_dir(args.register or args.aoi, args.out_dir)
    if not (wd / "inputs.json").exists() or args.refresh_inputs:
        prepare_inputs(args.aoi, wd, args.register, page=args.page, osm_solar=args.osm_solar)
    if args.prepare_only:
        log.info("inputs written to %s; no features (--prepare-only)", wd)
        return 0
    (wd / "features").mkdir(parents=True, exist_ok=True)
    for tmp in (wd / "features").glob("*.tmp"):
        tmp.unlink()
    meta = json.loads((wd / "inputs.json").read_text())
    man = pd.read_parquet(wd / "cells.parquet")
    if args.limit:
        man = man.head(args.limit)
    jobs = [(args.aoi, str(wd), r.cell, float(r.lon0), float(r.lat0), meta["cell_deg"])
            for r in man.itertuples()]
    t0, n_done, n_roofs = time.time(), 0, 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, (c, n) in enumerate(ex.map(cell_job, jobs, chunksize=1)):
            if n >= 0:
                n_done += 1
                n_roofs += n
            if i % 50 == 0 or n == -2:
                log.info("[%d/%d] %s %d roofs (%d cells, %d roofs this run, %.0fs)",
                         i + 1, len(jobs), c, n, n_done, n_roofs, time.time() - t0)
    log.info("FEATURES DONE %s: %d cells, %d roofs this run, %.0fs", args.aoi, n_done,
             n_roofs, time.time() - t0)
    return 0


# ---------------------------------------------------------------------------------------
# pricing
# ---------------------------------------------------------------------------------------
def roof_weight(name: str, a: np.ndarray, p: np.ndarray, band) -> np.ndarray:
    """Each roof's weight under a placement estimator: what is summed per municipality and
    priced by one constant (kW per unit of it). `a` is the footprint area (m2), `p` the
    donor's probability (gaps already filled), `band` the register's own band. The same
    definitions price the test (`price`) and build EuropePV's half
    (`scripts/europepv_below400.py`)."""
    in_band = (a >= band[0]) & (a < band[1])
    ge50 = a >= PLACE_MIN_M2
    w = {"band": lambda: np.where(in_band, a, 0.0),
         "band200_400": lambda: np.where(a >= 200, a, 0.0),
         "area50_400": lambda: np.where(ge50, a, 0.0),
         "donor_p_area": lambda: np.where(ge50, p * a, 0.0),
         "donor_p": lambda: np.where(ge50, p, 0.0),
         "donor_p_area_band": lambda: np.where(in_band, p * a, 0.0)}
    if name not in w:
        raise ValueError(f"{name}: not a buildable estimator ({sorted(w)})")
    return w[name]()


def fill_donor_p(p: pd.Series, cell: pd.Series) -> pd.Series:
    """The donor's probability where a roof had no clear pixel: its cell's mean, else the
    country's (as `price` fills it)."""
    return p.fillna(p.groupby(cell).transform("mean")).fillna(float(np.nanmean(p)))


def _feature_files(wd: Path) -> list[Path]:
    """Every non-empty cell file, in the one order all readers use."""
    import pyarrow.parquet as pq

    return [p for p in sorted((wd / "features").glob("*.parquet"))
            if pq.ParquetFile(p).metadata.num_rows > 0]


def _read_cols(files: list[Path], cols: list[str]) -> pd.DataFrame:
    import pyarrow.parquet as pq

    return pd.concat([pq.read_table(p, columns=cols).to_pandas() for p in files],
                     ignore_index=True)


def _folds(cells: pd.Series, k: int = 5) -> np.ndarray:
    rng = np.random.default_rng(SEED)
    u = np.array(sorted(cells.unique()))
    rng.shuffle(u)
    fold_of = {c: i % k for i, c in enumerate(u)}
    return cells.map(fold_of).to_numpy()


def _oof_scores(files: list[Path], base: pd.DataFrame, local: bool) -> dict[str, np.ndarray]:
    """Out-of-fold probabilities aligned with `base` (rows in `files` order): the size-only
    model always, the local OSM model with `local`. Five spatial folds of cells; trained on
    roofs not flagged as park rows, every positive kept, negatives subsampled to ~200k in
    all and reweighted by the inverse rate."""
    import pyarrow.parquet as pq

    from earthpv.roofclf import MODEL_FEATURES, design_matrix, fit_logistic, predict_proba

    fold = _folds(base.cell)
    yv = base.y.to_numpy().astype(float)
    use = ~base.drop_ground.to_numpy()
    rng = np.random.default_rng(SEED + 1)
    specs = {"size": ["log_roof_area"]}
    if local:
        specs["local"] = list(MODEL_FEATURES)
    neg_rate = min(1.0, 200_000 / max(int(((yv == 0) & use).sum()), 1))
    pick = use & ((yv == 1) | (rng.random(len(base)) < neg_rate))
    need = sorted({c for fs in specs.values() for c in fs if c != "log_roof_area"}
                  | {"roof_area_m2", "bf_confidence"})
    parts, off = [], 0
    for p in files:
        tab = pq.read_table(p, columns=need).to_pandas()
        n = len(tab)
        sel = pick[off:off + n]
        if sel.any():
            parts.append(tab[sel])
        off += n
    assert off == len(base), (off, len(base))
    tr = pd.concat(parts, ignore_index=True)
    idx = np.flatnonzero(pick)
    w = np.where(yv[idx] == 1, 1.0, 1.0 / neg_rate)
    models = {}
    for name, fs in specs.items():
        X = design_matrix(tr, fs)
        ok = np.isfinite(X).all(axis=1)
        for k in range(5):
            m = ok & (fold[idx] != k)
            models[(name, k)] = fit_logistic(X[m], yv[idx][m], sample_weight=w[m])
    out = {name: np.full(len(base), np.nan) for name in specs}
    off = 0
    for p in files:
        tab = pq.read_table(p, columns=need).to_pandas()
        n = len(tab)
        k = int(fold[off])
        for name, fs in specs.items():
            X = design_matrix(tab, fs)
            ok = np.isfinite(X).all(axis=1)
            s_ = np.full(n, np.nan)
            if ok.any():
                s_[ok] = predict_proba(models[(name, k)], X[ok])
            out[name][off:off + n] = s_
        off += n
    return out


def _loo(X: np.ndarray, Y: np.ndarray, strata: np.ndarray | None) -> np.ndarray:
    """Leave-one-out prediction of each municipality from the others (in its own region)."""
    pred = np.empty_like(Y)
    if strata is None:
        return (Y.sum() - Y) / (X.sum() - X) * X
    for s in np.unique(strata):
        m = strata == s
        pred[m] = (Y[m].sum() - Y[m]) / (X[m].sum() - X[m]) * X[m]
    return pred


def _quintile_ratio(X, Y, n_roofs, strata) -> list[float]:
    pred = _loo(X, Y, strata)
    q = pd.qcut(n_roofs, 5, labels=False, duplicates="drop")
    return [round(float(Y[q == i].sum() / pred[q == i].sum()), 3) for i in range(int(q.max()) + 1)]


def muni_coverage(aoi: str, wd: Path) -> pd.DataFrame:
    """Per municipality: how many roofs of 50-400 m2 VIDA holds (bbox centre inside it) and
    how many of them lie in a cell the features pass read (a composited cell). An atlas that
    composed only the denser cells (Norway: 982 cells) leaves municipalities partly unimaged,
    and their roof sums then fall short of the roofs the register's capacity sits on. Cached
    as `<wd>/muni_coverage.parquet`."""
    out = wd / "muni_coverage.parquet"
    if out.exists():
        return pd.read_parquet(out)
    import geopandas as gpd
    import pyarrow.dataset as ds
    import shapely

    meta = json.loads((wd / "inputs.json").read_text())
    munis = gpd.read_parquet(wd / "munis.parquet")
    man = pd.read_parquet(wd / "cells.parquet")
    x0, y0 = meta["grid_origin"]
    deg = meta["cell_deg"]
    have = {(int(round((r.lon0 - x0) / deg)), int(round((r.lat0 - y0) / deg)))
            for r in man.itertuples()}
    tree = shapely.STRtree(munis.geometry.to_numpy())
    mid = munis["muni_id"].to_numpy()
    n_all = np.zeros(len(munis), dtype=np.int64)
    n_cov = np.zeros(len(munis), dtype=np.int64)
    bx = munis.total_bounds
    d = ds.dataset(REPO / "data" / "vida" / f"{meta['iso3']}.parquet", format="parquet")
    f_ = lambda k: ds.field("bbox", k)  # noqa: E731
    flt = ((ds.field("area_in_meters") >= PLACE_MIN_M2) & (ds.field("area_in_meters") < MAX_M2)
           & (f_("xmax") >= bx[0]) & (f_("xmin") <= bx[2]) & (f_("ymax") >= bx[1])
           & (f_("ymin") <= bx[3]))
    for batch in d.to_batches(columns=["bbox"], filter=flt, batch_size=2_000_000):
        bb = batch.column("bbox")
        names = [f.name for f in bb.type]
        col = {n: a.to_numpy(zero_copy_only=False) for n, a in zip(names, bb.flatten())}
        lon = (col["xmin"] + col["xmax"]) / 2
        lat = (col["ymin"] + col["ymax"]) / 2
        hit = tree.query(shapely.points(lon, lat), predicate="within")
        if not len(hit[0]):
            continue
        ix = np.floor((lon[hit[0]] - x0) / deg).astype(int)
        iy = np.floor((lat[hit[0]] - y0) / deg).astype(int)
        cov = np.fromiter(((a, b_) in have for a, b_ in zip(ix, iy)), bool, len(ix))
        np.add.at(n_all, hit[1], 1)
        np.add.at(n_cov, hit[1][cov], 1)
    res = pd.DataFrame({"muni_id": mid, "vida_roofs_50_400": n_all,
                        "vida_roofs_50_400_imaged": n_cov})
    res["imaged_share"] = np.where(n_all > 0, n_cov / np.maximum(n_all, 1), np.nan)
    res.to_parquet(out)
    log.info("%s: coverage of %d municipalities, %.4f of roofs imaged, %d below 0.95",
             aoi, len(res), n_cov.sum() / max(n_all.sum(), 1),
             int((res.imaged_share < 0.95).sum()))
    return res


def cmd_price(args) -> int:
    import geopandas as gpd
    from scipy.stats import spearmanr

    import sub400_band as sb
    from earthpv import band_roof as br
    from earthpv.roofclf import auc, auc_within_size

    name = args.register or args.aoi
    wd = work_dir(name, args.out_dir)
    meta = json.loads((wd / "inputs.json").read_text())
    reg = register(name)
    band = [float(v) for v in (reg.get("band_m2") or [br.BAND_MIN_M2, br.BAND_MAX_M2])]
    cols = ["cell", "muni_id", "roof_area_m2", "p_donor", "y", "drop_ground", "covered"]
    if args.features_from:
        # Another register's features over the same atlas (Belgium's for Wallonia): the
        # roofs and scores are the same, only the municipality differs, so it is assigned
        # again from each roof's bbox centre, as cell_job assigns it.
        import geopandas as gpd
        import shapely

        files = _feature_files(DATA / args.features_from)
        t = _read_cols(files, cols + ["lon", "lat"])
        mu = gpd.read_parquet(wd / "munis.parquet")
        hit = shapely.STRtree(mu.geometry.to_numpy()).query(
            shapely.points(t.lon.to_numpy(), t.lat.to_numpy()), predicate="within")
        mid = np.full(len(t), -1, dtype=np.int32)
        mid[hit[0]] = mu["muni_id"].to_numpy()[hit[1]]
        t["muni_id"] = mid
        t = t.drop(columns=["lon", "lat"])
    else:
        files = _feature_files(wd)
        t = _read_cols(files, cols)
    log.info("%s: %d roofs %g-%g m2, %d with OSM rooftop PV, %d near ground PV, covered %.3f",
             args.aoi, len(t), MIN_M2, MAX_M2, int(t.y.sum()), int(t.drop_ground.sum()),
             t.covered.mean())
    if args.local_fit and meta.get("footprints_only"):
        raise SystemExit(f"{name}: footprints only, no reflectance for --local-fit")
    oof = _oof_scores(files, t, args.local_fit)
    t["p_size"] = oof["size"]
    if args.local_fit:
        t["p_local"] = oof["local"]
    # a footprints-only member (no composites here) has no donor score: roofband only
    donor = bool(t["p_donor"].notna().any())
    pcols = (["p_donor"] if donor else []) + ["p_size"] + (["p_local"] if args.local_fit else [])
    for c in pcols:
        t[c] = t[c].fillna(t.groupby("cell")[c].transform("mean")).fillna(float(np.nanmean(t[c])))
    a = t.roof_area_m2.to_numpy(float)
    yv = t.y.to_numpy()
    ev = (~t.drop_ground.to_numpy()) & (a >= PLACE_MIN_M2)
    out = {"aoi": args.aoi, "register_entry": name,
           "register": reg.get("short") or reg.get("name"),
           "register_vintage": reg.get("vintage"), "band_m2": band,
           "roofs": int(len(t)), "osm_pv_roofs": int(yv.sum()),
           "roofs_near_ground_pv": int(t.drop_ground.sum()),
           "covered_share": round(float(t.covered.mean()), 4),
           "roofs_outside_municipalities": int((t.muni_id < 0).sum()),
           "donor_model": meta["donor_model"], "inputs": meta}
    rng = np.random.default_rng(SEED)
    sub = np.flatnonzero(ev)
    if len(sub) > 4_000_000:
        sub = np.sort(rng.choice(sub, 4_000_000, replace=False))
    for c in pcols:
        s = t[c].to_numpy()
        out[f"auc_{c}"] = round(float(auc(yv[sub], s[sub])), 4)
        out[f"auc_within_size_{c}"] = round(float(auc_within_size(yv[sub], s[sub], a[sub])[0]), 4)

    # per municipality
    ge50 = a >= PLACE_MIN_M2
    pd_ = t.p_donor.to_numpy(float)
    est = pd.DataFrame({
        "muni_id": t.muni_id.to_numpy(),
        **{x: roof_weight(x, a, pd_, band) for x in ("band", "band200_400", "area50_400",
                                                      "donor_p_area", "donor_p",
                                                      "donor_p_area_band")},
        "size_p_area": np.where(ge50, t.p_size * a, 0.0),
        "n50": ge50.astype(float),
        "osm_pv_roofs": yv.astype(float),
    })
    if args.local_fit:
        est["local_p_area"] = np.where(ge50, t.p_local * a, 0.0)
        est["local_p"] = np.where(ge50, t.p_local, 0.0)
    est = est[est.muni_id >= 0]
    g = est.groupby("muni_id").sum()
    munis = gpd.read_parquet(wd / "munis.parquet")
    key = meta["muni_key"]
    tt = sb.truth_table(args.aoi, reg)
    g = munis[[key, "muni_id"]].merge(g, left_on="muni_id", right_index=True, how="left") \
        .merge(tt, on=key, how="left")
    num = g.columns.difference([key])
    g[num] = g[num].fillna(0.0)
    g[key] = g[key].astype(str)  # a polygon without a name must not break the parquet write
    strata_cfg = sb.strata_cfg(reg)
    if strata_cfg:
        g["stratum"] = br.strata_of(g[key], strata_cfg["key_prefix"]).to_numpy()
    g.to_parquet(wd / "municipal.parquet")

    x_cols = (["band", "band200_400", "area50_400", "size_p_area"]
              + (["donor_p_area", "donor_p", "donor_p_area_band"] if donor else [])
              + (["local_p_area", "local_p"] if args.local_fit else []))
    cov = muni_coverage(args.aoi, wd)
    g = g.drop(columns=[c for c in cov.columns if c != "muni_id" and c in g.columns]) \
        .merge(cov, on="muni_id", how="left")
    g.to_parquet(wd / "municipal.parquet")
    # one common set: every estimator and the register > 0, the municipality imaged
    imaged = g.imaged_share.fillna(0.0) >= args.min_imaged
    m = (g.truth_kw > 0) & (g[x_cols] > 0).all(axis=1) & imaged
    c = g[m].reset_index(drop=True)
    Y = c.truth_kw.to_numpy(float)
    strata = c.stratum.to_numpy() if strata_cfg else None
    out["municipalities"] = {"in_register": int((g.truth_kw > 0).sum()),
                             "min_imaged_share": args.min_imaged,
                             "in_register_partly_imaged": int(((g.truth_kw > 0) & ~imaged).sum()),
                             "register_mw_partly_imaged": round(float(
                                 g.truth_kw[(g.truth_kw > 0) & ~imaged].sum() / 1e3), 1),
                             "common_set": int(len(c)),
                             "register_mw_common_set": round(float(Y.sum() / 1e3), 1),
                             "register_mw_all": round(float(tt.truth_kw.sum() / 1e3), 1)}
    res, ape, absd = {}, {}, {}
    for x in x_cols:
        X = c[x].to_numpy(float)
        pred = _loo(X, Y, strata)
        absd[x] = np.abs(pred - Y)
        ape[x] = absd[x] / Y
        r = {"loo_median_ape": round(float(np.median(ape[x])), 4),
             "loo_weighted_ape": round(float(absd[x].sum() / Y.sum()), 4),
             "spearman": round(float(spearmanr(X, Y)[0]), 4),
             "truth_over_pred_by_size_quintile": _quintile_ratio(X, Y, c.n50.to_numpy(), strata)}
        if strata is None:
            r["kwp_per_unit"] = round(float(Y.sum() / X.sum()), 6)
        else:
            r["kwp_per_unit_by"] = {s: round(float(Y[strata == s].sum() / X[strata == s].sum()), 6)
                                    for s in np.unique(strata)}
        q = r["truth_over_pred_by_size_quintile"]
        r["size_bias"] = round(float(max(abs(np.log(v)) for v in q)), 4)
        res[x] = r
    # paired bootstrap against the country's roofband fit (its own band)
    idx = rng.integers(0, len(c), size=(N_BOOT, len(c)))
    for x in x_cols:
        if x == "band":
            continue
        dmed = np.array([np.median(ape[x][i]) - np.median(ape["band"][i]) for i in idx])
        dw = np.array([(absd[x][i].sum() - absd["band"][i].sum()) / Y[i].sum() for i in idx])
        res[x]["d_median_vs_band"] = [round(float(np.median(dmed)), 4),
                                      [round(float(v), 4) for v in np.percentile(dmed, [5, 95])]]
        res[x]["d_weighted_vs_band"] = [round(float(np.median(dw)), 4),
                                        [round(float(v), 4) for v in np.percentile(dw, [5, 95])]]
    # gates
    for x, r in res.items():
        q = r["truth_over_pred_by_size_quintile"]
        s1 = (r["loo_median_ape"] <= GATE_MEDIAN
              and all(GATE_QUINTILE[0] <= v <= GATE_QUINTILE[1] for v in q))
        if x == "band":
            r["state"] = 1 if s1 else "reference"
            continue
        beats = (r["d_median_vs_band"][1][1] < 0 and r["d_weighted_vs_band"][1][1] < 0
                 and r["size_bias"] <= res["band"]["size_bias"])
        r["state"] = 1 if s1 else (2 if beats else 3)
    out["pricing"] = res
    # does the mean score per municipality follow adoption (kW per m2 of 50-400 m2 roof)?
    adopt = c.truth_kw / c.area50_400
    for col, tag in ((("donor_p", "donor"),) if donor else ()) + (
            (("local_p", "local"),) if args.local_fit else ()):
        mp = c[col] / c.n50
        out[f"rho_mean_p_{tag}_vs_adoption"] = round(float(spearmanr(mp, adopt)[0]), 4)
    best = min((x for x in x_cols if x != "band"), key=lambda x: res[x]["loo_median_ape"])
    out["best_placement"] = best
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{name}_summary.json"
    path.write_text(json.dumps(out, indent=2))
    show = {x: {k: res[x][k] for k in ("loo_median_ape", "loo_weighted_ape", "spearman",
                                       "truth_over_pred_by_size_quintile", "state")
                if k in res[x]} for x in x_cols}
    print(json.dumps({k: out[k] for k in out if k.startswith(("auc", "rho", "best", "munic"))},
                     indent=1))
    print(json.dumps(show, indent=1))
    log.info("wrote %s", path)
    return 0


# The estimators an atlas build can make from published inputs: roofband (M1)
# and Pakistan's roofclf as the placement (M2). The size-only null and a roofclf fitted on
# the country's own OSM are comparisons, not methods: the null carries no adoption signal
# and the local fit never beat roofband by a measured margin.
BUILDABLE = {"band": "M1", "band200_400": "M1", "area50_400": "M1",
             "donor_p_area": "M2", "donor_p_area_band": "M2", "donor_p": "M2"}
STATE_RANK = {1: 0, 2: 1, 3: 2, "reference": 2}


def cmd_choose(args) -> int:
    """Release 1's method per register (owner, 2026-12-16: "for the European atlas use for
    now the best scoring method"). Roofband in the register's own band (`band`, the published
    method) is the default; another BUILDABLE estimator is a candidate only where it beats
    `band` on the median error with the paired 90% bootstrap interval below zero, so a
    difference inside the noise changes nothing (Flanders' M2 by 0.1 points, Switzerland's
    50-400 m2 band by 1 point). Among the candidates: the best state, then the lowest
    leave-one-out median error per municipality. Reads every `<register>_summary.json`,
    writes `release1_methods.csv` beside them."""
    rows = []
    for f in sorted(RESULTS.glob("*_summary.json")):
        d = json.loads(f.read_text())
        res = d["pricing"]
        cand = ["band"] + [x for x in BUILDABLE if x != "band" and x in res
                           and res[x]["d_median_vs_band"][1][1] < 0]
        best = min(cand, key=lambda x: (STATE_RANK[res[x]["state"]], res[x]["loo_median_ape"]))
        r, b = res[best], res["band"]
        q = r["truth_over_pred_by_size_quintile"]
        dm = r.get("d_median_vs_band") or [0.0, [0.0, 0.0]]
        mu = d.get("municipalities")
        rows.append({
            "register": d.get("register_entry", f.stem.removesuffix("_summary")),
            "units": mu.get("common_set") if isinstance(mu, dict) else mu,
            "method": best, "family": BUILDABLE[best],
            "state": 3 if r["state"] == "reference" else r["state"],
            "median_ape": r["loo_median_ape"], "weighted_ape": r["loo_weighted_ape"],
            "quintile_min": min(q), "quintile_max": max(q),
            "band_m2": "-".join(f"{v:g}" for v in d["band_m2"]),
            "band_median_ape": b["loo_median_ape"],
            "d_median_vs_band": dm[0], "d_median_lo": dm[1][0], "d_median_hi": dm[1][1],
            "lowest_median": min(BUILDABLE.keys() & res.keys(),
                                 key=lambda x: res[x]["loo_median_ape"]),
        })
    t = pd.DataFrame(rows)
    out = RESULTS / "release1_methods.csv"
    t.to_csv(out, index=False)
    print(t.to_string(index=False))
    log.info("wrote %s", out)
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("features")
    s.add_argument("--aoi", required=True)
    s.add_argument("--register", default=None,
                   help="a regional register entry (catalonia) read from this AOI's roofs")
    s.add_argument("--workers", type=int, default=3)
    s.add_argument("--limit", type=int, default=0, help="first N cells only (a smoke test)")
    s.add_argument("--refresh-inputs", action="store_true")
    s.add_argument("--prepare-only", action="store_true",
                   help="write the inputs (municipalities, cells) and stop: for a register "
                        "priced on another register's features (price --features-from)")
    s.add_argument("--out-dir", default=None)
    s.add_argument("--page", type=Path, default=None,
                   help="a published atlas page: its imaged cells, footprints only (a member "
                        "whose composites are not on this machine)")
    s.add_argument("--osm-solar", type=Path, default=None,
                   help="the OSM solar pull to read instead of data/labels/<aoi>_*")
    s = sub.add_parser("price")
    s.add_argument("--aoi", required=True)
    s.add_argument("--register", default=None)
    s.add_argument("--local-fit", action="store_true",
                   help="also fit roofclf on the country's own OSM rooftop PV, out of fold")
    s.add_argument("--features-from", default=None,
                   help="price on another work dir's features over the same atlas, "
                        "re-assigning each roof's municipality (wallonia from belgium)")
    s.add_argument("--min-imaged", type=float, default=0.95,
                   help="price only municipalities with at least this share of their 50-400 "
                        "m2 roofs in composited cells (default 0.95)")
    s.add_argument("--out-dir", default=None)
    sub.add_parser("choose", help="release 1's method per register, from the summaries")
    a = ap.parse_args()
    rc = {"features": cmd_features, "price": cmd_price, "choose": cmd_choose}[a.cmd](a)
    if a.cmd == "features":
        # Every cell file is written and renamed by then. A long pass leaves the parent's
        # heap in swap, and freeing it at interpreter exit paged it back in for over ten
        # minutes (Belgium, 2026-12-16), holding up whatever waits on the unit.
        import os

        logging.shutdown()
        sys.stdout.flush()
        os._exit(rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

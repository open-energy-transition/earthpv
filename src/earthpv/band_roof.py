"""Roofband: roof area in a size band, priced by a register-fitted constant: the footprint-only half
below 400 m2 (EuropePV, docs/issues/europepv-synchronous-area-plan.md).

Germany decided the method (docs/results/germany.md, "What the German atlas now carries"):
where rooftop PV is close to ubiquitous, roof area in the 200-400 m2 band times one constant
fitted against a register per municipality beats the classifier at municipality scale
(median municipal error 35.6% against roofclf's 48.4%). The constant is a ratio of sums,
sum(registered small rooftop kW) / sum(band roof area), over the municipalities the run
covers, so it converts band roof area into ALL small rooftop capacity: the band is a proxy
for the building stock that carries small PV, not a claim that only those roofs do.

Germany's published half (`scripts/build_germany_sub400_atlas_inputs.py --method size_band`)
reads its building list from the national roofclf scoring. This module needs no scoring: it
reads the country's footprint file (`data/vida/<ISO3>.parquet`, VIDA with its OSM fill) with
one DuckDB pass, so a country's half is minutes of CPU, not days of scoring.

What it produces:

* `band_buildings`: every footprint in the band, as its bbox centre and VIDA's own area,
  clipped to the country's geoBoundaries border (the OSM fill takes buildings from an extract
  that reaches past the border, and a regional atlas must count each roof once);
* `incremental_mask`: drops roofs under a segmentation candidate or a mapped OSM plant or
  large rooftop array, whose capacity Best already holds (CLAUDE.md: a new component must
  be INCREMENTAL);
* `osm_small_rooftop`: the hand-mapped rooftop PV below 400 m2 that Verified already counts,
  as kWp at the atlas's module constant;
* `cell_rows`: one row per (AOI cell, global 0.1 degree cell), positioned on a real roof in
  both, carrying `est_kwp_sub400`: the shape `earthpv atlas --sub400-central-cells` and
  `earthpv combine-atlas` read, correct on and off the global lattice. **OSM is combined, not
  added** (as `atlas.osm_absorbed_inflation` does for segmentation): the band estimates ALL
  small rooftop capacity in a cell, the register having counted the mapped arrays too, so
  the incremental figure is the band's minus the cell's mapped small rooftop kWp, floored at
  zero, and Best's small rooftop is max(band, mapped) per cell. A roof-by-roof test (the
  roof's centre inside a PV polygon, as Germany's builder does) misses an array covering
  part of a roof, and in the UK and Switzerland, where 540 and 397 MWp of small rooftop PV
  are mapped as polygons, that would count most of it twice;
* `fit_constant`: the register fit, a pooled ratio of sums with a municipality bootstrap and
  its leave-one-out median municipal error (the uncertainty a page must state);
* `fit_constant_by` and `roof_strata`: one constant per region where one constant is badly
  off in part of the country (the UK's priced Northern Ireland at twice its register), each
  municipality left out and predicted from the others in its own region, and each roof
  priced at its region's constant.

**A national total that agrees is not evidence the geography is right** (Germany: total
within a few percent, median municipality out by a third). Where a register gives only a
national figure, the constant sets the level and the page says the geography is unmeasured.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from earthpv import global_grid

log = logging.getLogger(__name__)

BAND_MIN_M2 = 200.0
BAND_MAX_M2 = 400.0
CELL_DEG = global_grid.CELL_DEG
BOOT_SEED = 20261125

# The 200-400 m2 band was chosen on Germany, where it beat all roof area (35.4% against 37.8%
# median municipal error). Building stock differs: British houses are small, and there every
# roof below 400 m2 prices the constituencies better (2026-12-02). `sub400_band.py bands`
# scores these candidates per country and `choose_band` keeps the default unless another
# lowers BOTH the median and the capacity-weighted leave-one-out error by
# BAND_SWITCH_MIN_GAIN (relative), so a band is never picked on a difference inside the
# fit's own noise. The country's register entry then records the band (`band_m2`).
BAND_CANDIDATES = ((200.0, 400.0), (100.0, 400.0), (50.0, 400.0), (25.0, 400.0),
                   (100.0, 200.0), (50.0, 100.0))
BAND_SWITCH_MIN_GAIN = 0.10


def vida_path(iso3: str, vida_dir: Path = Path("data/vida")) -> Path:
    return Path(vida_dir) / f"{iso3}.parquet"


def band_buildings(iso3: str, min_m2: float = BAND_MIN_M2, max_m2: float = BAND_MAX_M2,
                   vida_dir: Path = Path("data/vida"), border=None) -> pd.DataFrame:
    """`lon`, `lat` (bbox centre), `area_m2` (VIDA's `area_in_meters`) and `source` of every
    footprint with min_m2 <= area < max_m2, inside `border` when given."""
    import duckdb
    import shapely

    path = vida_path(iso3, vida_dir)
    if not path.exists():
        raise FileNotFoundError(f"{path}: no footprint file for {iso3}")
    con = duckdb.connect()
    b = con.execute(f"""
        SELECT (bbox.xmin + bbox.xmax) / 2 AS lon, (bbox.ymin + bbox.ymax) / 2 AS lat,
               area_in_meters AS area_m2, bf_source AS source
        FROM read_parquet('{path}')
        WHERE area_in_meters >= {float(min_m2)} AND area_in_meters < {float(max_m2)}
    """).df()
    n0 = len(b)
    if border is not None and len(b):
        shapely.prepare(border)
        inside = shapely.contains_xy(border, b.lon.to_numpy(), b.lat.to_numpy())
        b = b[inside].reset_index(drop=True)
    log.info("%s: %d footprints in %.0f-%.0f m2 (%d inside the border), %.1f km2 of roof",
             iso3, n0, min_m2, max_m2, len(b), b.area_m2.sum() / 1e6)
    return b


def _polygons(path: Path | None, skip_rooftop_below_m2: float | None = None) -> gpd.GeoSeries | None:
    if path is None or not Path(path).exists():
        return None
    if skip_rooftop_below_m2 is None:
        g = gpd.read_parquet(path, columns=["geometry"]).to_crs("EPSG:4326")
    else:
        g = gpd.read_parquet(path, columns=["placement", "area_m2", "geometry"]).to_crs("EPSG:4326")
        g = g[~((g["placement"] == "rooftop") & (g["area_m2"] < skip_rooftop_below_m2))]
    g = g.geometry
    g = g[g.notna() & g.is_valid & g.geom_type.isin(["Polygon", "MultiPolygon"])]
    return g.reset_index(drop=True)


def incremental_mask(b: pd.DataFrame, osm_solar: Path | None = None,
                     candidates: Path | None = None,
                     osm_rooftop_combined_below_m2: float | None = None) -> np.ndarray:
    """True for the roofs whose capacity no other atlas component holds: the roof's point
    (as Germany's builder) not inside a segmentation candidate nor a hand-mapped OSM solar
    polygon. With `osm_rooftop_combined_below_m2`, OSM rooftop polygons below that size are
    left out of the test, because `cell_rows` combines them per cell; every other OSM polygon
    still removes the roofs under it (VIDA traces a park's panel rows as small buildings)."""
    import shapely

    keep = np.ones(len(b), dtype=bool)
    if not len(b):
        return keep
    pts = shapely.points(b.lon.to_numpy(), b.lat.to_numpy())
    for name, path, skip in (("OSM solar", osm_solar, osm_rooftop_combined_below_m2),
                             ("segmentation candidates", candidates, None)):
        polys = _polygons(path, skip)
        if polys is None or polys.empty:
            log.info("dedup: no %s layer", name)
            continue
        tree = shapely.STRtree(polys.to_numpy())
        hit = tree.query(pts, predicate="within")
        if hit.size:
            keep[np.unique(hit[0])] = False
        log.info("dedup: %d roofs inside %d %s polygons", int(np.unique(hit[0]).size) if hit.size else 0,
                 len(polys), name)
    return keep


def osm_small_rooftop(osm_solar: Path | None, max_m2: float = BAND_MAX_M2,
                      kwp_per_m2: float | None = None) -> pd.DataFrame:
    """`lon`, `lat` (representative point) and `kwp` of every hand-mapped rooftop PV polygon
    below `max_m2` in the atlas's `--osm-solar` file (`placement == rooftop`, its geodesic
    `area_m2`), at the module constant the evidence atlas prices them with outside Germany.
    Nodes carry no area there, so they price nothing and are left out here too."""
    cols = ["lon", "lat", "kwp"]
    if osm_solar is None or not Path(osm_solar).exists():
        return pd.DataFrame(columns=cols)
    if kwp_per_m2 is None:
        from earthpv.capacity_calibration import DEFAULT_KWP_PER_M2_MODULE as kwp_per_m2
    g = gpd.read_parquet(osm_solar, columns=["placement", "area_m2", "geometry"]).to_crs("EPSG:4326")
    g = g[(g["placement"] == "rooftop") & g.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
          & (g["area_m2"] > 0) & (g["area_m2"] < max_m2)]
    pts = g.geometry.representative_point()
    out = pd.DataFrame({"lon": pts.x.to_numpy(), "lat": pts.y.to_numpy(),
                        "kwp": g["area_m2"].to_numpy(float) * float(kwp_per_m2)})
    log.info("OSM rooftop PV below %.0f m2: %d polygons, %.1f MWp at %.3f kWp/m2",
             max_m2, len(out), out.kwp.sum() / 1e3, float(kwp_per_m2))
    return out


def _aoi_cell(lon: np.ndarray, lat: np.ndarray, origin) -> np.ndarray:
    ix = np.floor((lon - origin[0]) / CELL_DEG + 1e-9).astype(np.int64)
    iy = np.floor((lat - origin[1]) / CELL_DEG + 1e-9).astype(np.int64)
    return np.array([f"{a:04d}_{c:04d}" for a, c in zip(ix, iy)], dtype=object)


def cell_rows(b: pd.DataFrame, kwp_per_m2: float | np.ndarray, origin,
              osm_small: pd.DataFrame | None = None) -> gpd.GeoDataFrame:
    """One row per (AOI cell, global cell): `band_kwp` = band roof area x constant (one
    number, or one per roof aligned with `b` where the constant differs by region),
    `osm_small_kwp` = the mapped small rooftop PV there (`osm_small_rooftop`), and the
    incremental `est_kwp_sub400` = max(0, band_kwp - osm_small_kwp); with `band_m2`,
    `n_buildings`, positioned on the first roof of the group (a real roof inside both cells,
    so the atlas's spatial join and the combine's global cells both find it)."""
    if not len(b):
        return gpd.GeoDataFrame({"cell": [], "gcell": [], "est_kwp_sub400": [], "band_kwp": [],
                                 "osm_small_kwp": [], "band_m2": [], "n_buildings": []},
                                geometry=[], crs="EPSG:4326")
    lon, lat = b.lon.to_numpy(), b.lat.to_numpy()
    per_roof = np.ndim(kwp_per_m2) > 0
    if per_roof and len(kwp_per_m2) != len(b):
        raise ValueError(f"{len(kwp_per_m2)} constants for {len(b)} roofs")
    d = pd.DataFrame({
        "cell": _aoi_cell(lon, lat, origin),
        "gcell": global_grid.names_for_points(lon, lat),
        "area": b.area_m2.to_numpy(), "lon": lon, "lat": lat,
    })
    if per_roof:
        d["kwp"] = d.area * np.asarray(kwp_per_m2, dtype=float)
    g = d.groupby(["cell", "gcell"], sort=True)
    out = g.agg(band_m2=("area", "sum"), n_buildings=("area", "size"),
                lon=("lon", "first"), lat=("lat", "first"),
                **({"band_kwp": ("kwp", "sum")} if per_roof else {})).reset_index()
    if not per_roof:
        out["band_kwp"] = out.band_m2 * float(kwp_per_m2)
    out["osm_small_kwp"] = 0.0
    if osm_small is not None and len(osm_small):
        o = pd.DataFrame({
            "cell": _aoi_cell(osm_small.lon.to_numpy(), osm_small.lat.to_numpy(), origin),
            "gcell": global_grid.names_for_points(osm_small.lon.to_numpy(), osm_small.lat.to_numpy()),
            "kwp": osm_small.kwp.to_numpy(float)}).groupby(["cell", "gcell"])["kwp"].sum()
        idx = pd.MultiIndex.from_frame(out[["cell", "gcell"]])
        out["osm_small_kwp"] = o.reindex(idx).fillna(0.0).to_numpy()
    out["est_kwp_sub400"] = (out.band_kwp - out.osm_small_kwp).clip(lower=0.0)
    return gpd.GeoDataFrame(out.drop(columns=["lon", "lat"]),
                            geometry=gpd.points_from_xy(out.lon, out.lat), crs="EPSG:4326")


def municipal_band(b: pd.DataFrame, munis: gpd.GeoDataFrame, key: str) -> pd.DataFrame:
    """Band roof area and roof count per municipality (`key`), by roof point in polygon."""
    import shapely

    m = munis[[key, "geometry"]].to_crs("EPSG:4326").reset_index(drop=True)
    tree = shapely.STRtree(m.geometry.to_numpy())
    pts = shapely.points(b.lon.to_numpy(), b.lat.to_numpy())
    hit = tree.query(pts, predicate="within")
    d = pd.DataFrame({key: m[key].to_numpy()[hit[1]], "area": b.area_m2.to_numpy()[hit[0]]})
    d = d.drop_duplicates()  # a roof on a shared edge belongs to one municipality only
    out = d.groupby(key).agg(band_m2=("area", "sum"), n_band=("area", "size")).reset_index()
    return out


def fit_constant(df: pd.DataFrame, x: str = "band_m2", y: str = "truth_kw",
                 n_boot: int = 500, seed: int = BOOT_SEED) -> dict:
    """kW per m2 of band roof, pooled ratio of sums over municipalities, with a municipality
    bootstrap (90% interval) and leave-one-out errors: each municipality predicted by the
    ratio of all the others, as `calibrate_germany_capacity.py` reports it."""
    from scipy.stats import spearmanr

    d = df[(df[x] > 0) & (df[y] > 0)].reset_index(drop=True)
    if len(d) < 3:
        raise ValueError(f"only {len(d)} municipalities with both band roof and register capacity")
    X, Y = d[x].to_numpy(float), d[y].to_numpy(float)
    ratio = float(Y.sum() / X.sum())
    rng = np.random.default_rng(seed)
    boots = np.array([(lambda i: Y[i].sum() / X[i].sum())(rng.integers(0, len(d), len(d)))
                      for _ in range(n_boot)])
    loo = (Y.sum() - Y) / (X.sum() - X)
    pred = loo * X
    ape = np.abs(pred - Y) / Y
    # Capacity-weighted error too: a municipality's error weighted by its own capacity, the
    # number a grid model's consumer feels.
    wape = float(np.abs(pred - Y).sum() / Y.sum())
    return {
        "kwp_per_m2": round(ratio, 6),
        "kwp_per_m2_ci90": [round(float(np.percentile(boots, 5)), 6),
                            round(float(np.percentile(boots, 95)), 6)],
        "n_municipalities": int(len(d)),
        "band_km2": round(float(X.sum() / 1e6), 3),
        "truth_mw": round(float(Y.sum() / 1e3), 1),
        "loo_median_ape": round(float(np.median(ape)), 4),
        "loo_p25_p75_ape": [round(float(np.percentile(ape, 25)), 4),
                            round(float(np.percentile(ape, 75)), 4)],
        "loo_weighted_ape": round(wape, 4),
        "spearman": round(float(spearmanr(X, Y)[0]), 4),
    }


def fit_constant_by(df: pd.DataFrame, by: str, x: str = "band_m2", y: str = "truth_kw",
                    n_boot: int = 500, seed: int = BOOT_SEED) -> dict:
    """One constant per region (`by`, e.g. the UK's nations), each a `fit_constant` on that
    region's municipalities, with the country's leave-one-out errors when every municipality
    is predicted from the others IN ITS OWN REGION: the same test as `fit_constant`, so the
    two are comparable. One UK constant priced Northern Ireland at twice its register
    (2026-12-03, docs/results/united-kingdom.md)."""
    from scipy.stats import spearmanr

    d = df[(df[x] > 0) & (df[y] > 0)].reset_index(drop=True)
    per, parts = {}, []
    for s, g in d.groupby(by, sort=True):
        per[str(s)] = fit_constant(g, x=x, y=y, n_boot=n_boot, seed=seed)
        X, Y = g[x].to_numpy(float), g[y].to_numpy(float)
        parts.append(pd.DataFrame({"pred": (Y.sum() - Y) / (X.sum() - X) * X, "y": Y,
                                   "priced": X * (Y.sum() / X.sum())}))
    p = pd.concat(parts, ignore_index=True)
    ape = (p.pred - p.y).abs() / p.y
    return {
        "constant_per": by,
        "kwp_per_m2_by": {s: r["kwp_per_m2"] for s, r in per.items()},
        "kwp_per_m2_ci90_by": {s: r["kwp_per_m2_ci90"] for s, r in per.items()},
        "n_municipalities": int(len(d)),
        "band_km2": round(float(d[x].sum() / 1e6), 3),
        "truth_mw": round(float(d[y].sum() / 1e3), 1),
        "loo_median_ape": round(float(ape.median()), 4),
        "loo_p25_p75_ape": [round(float(ape.quantile(0.25)), 4),
                            round(float(ape.quantile(0.75)), 4)],
        "loo_weighted_ape": round(float((p.pred - p.y).abs().sum() / p.y.sum()), 4),
        "spearman": round(float(spearmanr(p.priced, p.y)[0]), 4),
        "strata": per,
    }


def strata_of(keys: pd.Series, key_prefix: dict) -> pd.Series:
    """Each municipality's region from the start of its code (`constant_per.key_prefix` in
    configs/external/pv_registers.yaml: the UK's E14/W07/S14/N05 constituencies)."""
    out = pd.Series(pd.NA, index=keys.index, dtype=object)
    for pre, name in key_prefix.items():
        out[keys.astype(str).str.startswith(str(pre))] = name
    if out.isna().any():
        bad = sorted(keys[out.isna()].astype(str).unique())[:5]
        raise ValueError(f"{int(out.isna().sum())} municipality codes match no prefix: {bad}")
    return out


def roof_strata(b: pd.DataFrame, munis: gpd.GeoDataFrame, region: str) -> tuple[np.ndarray, int]:
    """Each roof's region (`munis[region]`): the polygon its point falls in, else the nearest
    one (a coastal roof outside the boundary set's generalised shoreline). Returns the regions
    aligned with `b` and how many roofs took the nearest polygon."""
    import shapely

    m = munis[[region, "geometry"]].to_crs("EPSG:4326").reset_index(drop=True)
    tree = shapely.STRtree(m.geometry.to_numpy())
    pts = shapely.points(b.lon.to_numpy(), b.lat.to_numpy())
    hit = tree.query(pts, predicate="within")
    poly = np.full(len(b), -1, dtype=np.int64)
    poly[hit[0]] = hit[1]  # a roof on a shared edge keeps one polygon
    miss = np.flatnonzero(poly < 0)
    if len(miss):
        near = tree.query_nearest(pts[miss], all_matches=False)
        poly[miss[near[0]]] = near[1]
    return m[region].to_numpy()[poly], int(len(miss))


def choose_band(table: pd.DataFrame) -> tuple[float, float]:
    """The band to price a country with, from `sub400_band.py bands`' table (one row per
    candidate: `min_m2`, `max_m2`, `loo_median_ape`, `loo_weighted_ape`): the default
    (BAND_MIN_M2, BAND_MAX_M2) unless a candidate beats it on both errors by
    BAND_SWITCH_MIN_GAIN, then the qualifying candidate with the lowest median error."""
    t = table.reset_index(drop=True)
    is_default = (t.min_m2 == BAND_MIN_M2) & (t.max_m2 == BAND_MAX_M2)
    if not is_default.any():
        raise ValueError("band table lacks the default band")
    d = t[is_default].iloc[0]
    gain = 1.0 - BAND_SWITCH_MIN_GAIN
    ok = t[(t.loo_median_ape <= d.loo_median_ape * gain)
           & (t.loo_weighted_ape <= d.loo_weighted_ape * gain)]
    if ok.empty:
        return float(d.min_m2), float(d.max_m2)
    best = ok.sort_values("loo_median_ape").iloc[0]
    return float(best.min_m2), float(best.max_m2)


def country_border(iso3: str):
    """The country as compose clips it: the geoBoundaries ADM1 union."""
    from earthpv.density import fetch_geoboundaries

    g = fetch_geoboundaries(iso3, "ADM1")
    if g is None:
        g = fetch_geoboundaries(iso3, "ADM0")
    if g is None:
        raise RuntimeError(f"{iso3}: no geoBoundaries border")
    return g.to_crs("EPSG:4326").geometry.union_all()


def write_atlas_inputs(rows: gpd.GeoDataFrame, out_dir: Path, meta: dict) -> Path:
    """`sub400_central_incremental_buildings.parquet` (what `earthpv atlas
    --sub400-central-cells` reads), its all-zero floor twin (a regression has no second
    detector to agree with, as Germany's builder writes it) and a provenance record."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    central = out_dir / "sub400_central_incremental_buildings.parquet"
    rows[["cell", "gcell", "est_kwp_sub400", "band_kwp", "osm_small_kwp", "band_m2",
          "n_buildings", "geometry"]].to_parquet(central)
    low = rows[["cell", "gcell", "geometry"]].copy()
    low["est_kwp_sub400_and_gate"] = 0.0
    low.to_parquet(out_dir / "sub400_low_incremental_buildings.parquet")
    meta = {**meta, "cells": int(rows.cell.nunique()), "rows": int(len(rows)),
            "band_km2": round(float(rows.band_m2.sum() / 1e6), 3),
            "band_mwp": round(float(rows.band_kwp.sum() / 1e3), 1),
            "osm_small_rooftop_mwp_in_band_cells": round(float(rows.osm_small_kwp.sum() / 1e3), 1),
            "central_mwp": round(float(rows.est_kwp_sub400.sum() / 1e3), 1)}
    (out_dir / "sub400_band_meta.json").write_text(json.dumps(meta, indent=2))
    log.info("wrote %s: %d rows in %d cells, %.1f MWp", central, len(rows),
             meta["cells"], meta["central_mwp"])
    return central

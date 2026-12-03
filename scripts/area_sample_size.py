#!/usr/bin/env python
"""How many randomly drawn sample areas set a national level below 400 m2? (2026-12-03)

Two populations, both building-weighted (a block's chance of being drawn is its share of
buildings), and the number of blocks n for a national 90% half-width h is
(1.645 x CV / h)^2, CV being the spread between blocks of PV per building:

- **Switzerland**: the federal plant register places every small rooftop unit on a building
  (scripts/switzerland_roofclf_register_test.py), so every 1.5 km box's kW is known. The
  national level from k random boxes is simulated directly (Hansen-Hurwitz), and the CV is
  also read for boxes of 4.5 and 6 km.
- **Pakistan**: the mapped calibration areas (chosen by hand, so indicative only), every roof
  below 400 m2 with its mapped PV area, cut into square blocks of 250 m, 500 m and 1 km and
  compared with whole areas; dense (>= 1,000 bldg/km2) and sparse areas apart. Also the
  spread of the ratio of mapped PV to the production price fitted without the area.

    python scripts/area_sample_size.py

Reads data/roofclf_register_test/switzerland/boxes.parquet, data/roofclf/buildings.geoparquet,
results/calibration_quadrats.csv and results/roofclf_survey_sim/b_area_populations.csv.
Write-ups: docs/bought-imagery-calibration.md (Pakistan) and
docs/issues/europepv-below-400-plan.md (Europe).
"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
Z90 = 1.645
SEED = 20261203


def pps_cv(n: np.ndarray, y: np.ndarray) -> float:
    """CV of y/n across units when units are drawn with probability n / sum(n)."""
    p = n / n.sum()
    r = y / n
    m = (p * r).sum()
    return float(np.sqrt((p * (r - m) ** 2).sum()) / m)


def blocks_for(cv: float, h: float) -> int:
    return int(np.ceil((Z90 * cv / h) ** 2))


def switzerland() -> None:
    b = pd.read_parquet(REPO / "data/roofclf_register_test/switzerland/boxes.parquet")
    b = b[b.n_bldg >= 150]  # switzerland_quadrat_simulation.MIN_BLDG
    n, y = b.n_bldg.to_numpy(float), b.reg_kw.to_numpy(float)
    rate, p = y / n, n / n.sum()
    cv = pps_cv(n, y)
    print(f"Switzerland: {len(b):,} boxes of 1.5 km, {n.sum():,.0f} buildings, "
          f"{y.sum() / 1e3:,.0f} MW of small rooftop units; CV {cv:.2f}")
    rng = np.random.default_rng(SEED)
    print("  boxes  p05    p95    90% half-width  (1.645 CV/sqrt k)")
    for k in (5, 10, 20, 40, 80, 160, 320):
        est = np.array([rate[rng.choice(len(b), size=k, p=p)].mean() * n.sum() / y.sum()
                        for _ in range(5000)])
        lo, hi = np.quantile(est, [0.05, 0.95])
        print(f"  {k:5d}  {lo:.3f}  {hi:.3f}  {(hi - lo) / 2:.3f}           {Z90 * cv / np.sqrt(k):.3f}")
    full = pd.read_parquet(REPO / "data/roofclf_register_test/switzerland/boxes.parquet")
    for f, label in ((3, "4.5 km"), (4, "6 km")):
        g = (full.assign(X=full.bx // f, Y=full.by // f).groupby(["X", "Y"])
             .agg(n=("n_bldg", "sum"), kw=("reg_kw", "sum")))
        g = g[g.n >= 150 * f * f // 4]
        c = pps_cv(g.n.to_numpy(float), g.kw.to_numpy(float))
        print(f"  {label} boxes: CV {c:.2f}, {blocks_for(c, 0.2)} for +-20%, "
              f"{blocks_for(c, 0.1)} for +-10%")


def pakistan() -> None:
    g = gpd.read_parquet(REPO / "data/roofclf/buildings.geoparquet",
                         columns=["quadrat", "geometry", "roof_area_m2", "pv_area_true_m2"])
    q = pd.read_csv(REPO / "results/calibration_quadrats.csv")
    dens = dict(zip(q.quadrat, q.n_buildings / q.area_km2))
    dens |= dict(zip(q.label, q.n_buildings / q.area_km2))
    g = g[g.roof_area_m2 < 400].copy()
    c = (g.to_crs(4326) if g.crs is not None and not g.crs.is_geographic else g).geometry
    c = c.representative_point()
    lon, lat = c.x.to_numpy(), c.y.to_numpy()
    g["x"] = lon * 111320.0 * np.cos(np.radians(lat))
    g["y"] = lat * 110540.0
    g["d"] = g.quadrat.map(lambda s: dens.get(s, dens.get(str(s).split("_calib")[0], np.nan)))
    g = g[g.d.notna()]
    print(f"\nPakistan: {len(g):,} roofs below 400 m2 in {g.quadrat.nunique()} mapped areas "
          "with a building density")
    print(f"  {'areas':12s} {'block':>6s} {'blocks':>6s} {'CV':>5s} {'roofs/blk':>9s}"
          "   +-20%: blocks, roofs     +-10%: blocks, roofs")
    for band, df in (("dense", g[g.d >= 1000]), ("sparse", g[g.d < 1000]), ("all", g)):
        for side, label in ((250, "250 m"), (500, "500 m"), (1000, "1 km"), (None, "area")):
            key = df.quadrat if side is None else (
                df.quadrat + ":" + (df.x // side).astype(int).astype(str) + "_"
                + (df.y // side).astype(int).astype(str))
            b = df.groupby(key).agg(n=("pv_area_true_m2", "size"), pv=("pv_area_true_m2", "sum"))
            b = b[b.n >= 20]
            n = b.n.to_numpy(float)
            cv = pps_cv(n, b.pv.to_numpy(float))
            roofs = float((n / n.sum() * n).sum())  # roofs in a building-weighted draw
            n20, n10 = blocks_for(cv, 0.2), blocks_for(cv, 0.1)
            print(f"  {band:12s} {label:>6s} {len(b):6d} {cv:5.2f} {roofs:9.0f}"
                  f"   {n20:5d} {n20 * roofs:9,.0f}      {n10:5d} {n10 * roofs:10,.0f}")
    a = pd.read_csv(REPO / "results/roofclf_survey_sim/b_area_populations.csv")
    a = a.drop_duplicates("quadrat")
    a = a[a.density.notna() & (a.production_loqo_m2 > 0)]
    a["ratio"] = a.truth_m2 / a.production_loqo_m2
    for band, s in (("dense", a[a.density >= 1000]), ("sparse", a[a.density < 1000])):
        print(f"  mapped PV / production price, {band}: {len(s)} areas, "
              f"CV {s.ratio.std() / s.ratio.mean():.2f}")


if __name__ == "__main__":
    switzerland()
    pakistan()

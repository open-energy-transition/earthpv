"""How much of the >= 400 m2 population glints in a longer Sentinel-2 window? Reads no pixels.

Projects the two-year Pakistan validation study (`results/glint_validation_pakistan/`) to
longer windows, two ways, and weights the result by the size mix of the mapped >= 400 m2
population. Also reports, from the stored quadrat geometry
(`results/glint_observability_summary.json`), whether a longer window widens the band of
observable azimuths (it does not: the required azimuth never crosses due south, and the
second year repeats the first year's edge to within 0.6 degrees).

Two models, because they disagree on detection and agree on validation (2026-11-10):

* **pooled Poisson** (`glint_opportunity.py`): k ~ Poisson(q_b * E), E scaled with the
  window. Reproduces the measured validated rate (k >= 2) and OVERSHOOTS the measured
  detected rate (k >= 1) by about 60% at two years, so spikes cluster on some targets.
* **bounded two-component**: only a share f_b of a bin can glint at all, those get
  k ~ Poisson(lambda_b * scale). f_b and lambda_b are solved from the measured detected and
  validated rates, so the fit reproduces both. f exceeds 1 in the > 50k m2 bin, where a
  plant is several planes and two spike dates need not agree: capped at 1 there.

Quote the bounded line; the pooled line is the ceiling. Measured scene growth in the
quadrats' granule metadata (2026 H1 against 2024 H2) is +7% to +44%, median about +20%, so
"denser constellation" is scale 1.2, not 2: Sentinel-2C took over a slot. The archive depth
is the lever.

Usage:
  .pixi/envs/default/bin/python scripts/glint_window_projection.py [--osm-solar <parquet>]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq

RATE_CSV = Path("results/glint_opportunity/glint_rate_by_size.csv")
STATS_CSV = Path("results/glint_validation_pakistan/pakistan_stats_by_size.csv")
GEOM_JSON = Path("results/glint_observability_summary.json")
OSM_DEFAULT = Path("data/labels/pakistan_20261107_overpass_solar.parquet")
BINS = ["100-500", "500-1k", "1k-5k", "5k-50k", ">50k"]
EDGES = [0, 500, 1000, 5000, 50000, 1e12]
WINDOWS = ((1.0, "2 yr"), (1.2, "2 yr, denser constellation"), (2.0, "4 yr"),
           (2.2, "4 yr, denser"), (3.0, "6 yr"))


def p1(lam):
    return 1 - np.exp(-lam)


def p2(lam):
    return 1 - np.exp(-lam) * (1 + lam)


def size_mix(osm: Path, min_m2: float = 400.0) -> pd.DataFrame:
    o = pd.read_parquet(osm, columns=["area_m2", "placement"])
    o = o[o.area_m2 >= min_m2].copy()
    o["bucket"] = pd.cut(o.area_m2, EDGES, labels=BINS, right=False).astype(str)
    ground = o.placement.astype(str).str.contains("ground")
    o["kwp"] = np.where(ground, o.area_m2 * 0.05, o.area_m2 * 0.18)
    o["placement_kind"] = np.where(ground, "ground", "rooftop")
    out = {}
    for name, sub in (("all", o), ("rooftop", o[~ground]), ("ground", o[ground])):
        t = sub.groupby("bucket").agg(n=("area_m2", "size"), kwp=("kwp", "sum")).reindex(BINS).fillna(0)
        t["n_share"] = t.n / t.n.sum()
        t["kwp_share"] = t.kwp / t.kwp.sum()
        out[name] = t
    return out


def bounded_fit(stats: pd.DataFrame) -> dict[str, tuple[float, float]]:
    fit = {}
    for b in BINS:
        d = stats.loc[b, "pct_detected"] / 100
        v = stats.loc[b, "pct_validated"] / 100
        lam = brentq(lambda l: p2(l) / p1(l) - v / d, 0.01, 20)
        f = min(d / p1(lam), 1.0)
        if f == 1.0:  # multi-plane bin: take lambda from detection alone
            lam = -np.log(1 - d)
        fit[b] = (f, lam)
    return fit


def projections(rates: pd.DataFrame, stats: pd.DataFrame, mix: pd.DataFrame) -> pd.DataFrame:
    fit = bounded_fit(stats)
    rows = []
    for scale, label in WINDOWS:
        pooled_d = pd.Series({b: p1(rates.loc[b, "q"] * rates.loc[b, "mean_expected"] * scale) for b in BINS})
        pooled_v = pd.Series({b: p2(rates.loc[b, "q"] * rates.loc[b, "mean_expected"] * scale) for b in BINS})
        bnd_d = pd.Series({b: fit[b][0] * p1(fit[b][1] * scale) for b in BINS})
        bnd_v = pd.Series({b: fit[b][0] * p2(fit[b][1] * scale) for b in BINS})
        rows.append(dict(
            window=label,
            det_count_bounded=(mix.n_share * bnd_d).sum(), det_count_pooled=(mix.n_share * pooled_d).sum(),
            val_count_bounded=(mix.n_share * bnd_v).sum(), val_count_pooled=(mix.n_share * pooled_v).sum(),
            det_kwp_bounded=(mix.kwp_share * bnd_d).sum(), det_kwp_pooled=(mix.kwp_share * pooled_d).sum(),
            val_kwp_bounded=(mix.kwp_share * bnd_v).sum(), val_kwp_pooled=(mix.kwp_share * pooled_v).sum(),
        ))
    return pd.DataFrame(rows).set_index("window")


def azimuth_edge(geom_json: Path) -> pd.DataFrame:
    d = json.loads(geom_json.read_text())
    rows = []
    for q, s in d["per_quadrat_scenes"].items():
        ra = np.asarray(s["req_az"])
        t = np.asarray(s["time"])
        y1 = np.array([x < "2025-07" for x in t])
        n_2026h1 = sum(x >= "2026-01" for x in t)
        n_2024h2 = max(sum("2024-07" <= x < "2025-01" for x in t), 1)
        rows.append(dict(quadrat=q, n_scenes=len(ra), req_az_min=ra.min(), req_az_max=ra.max(),
                         year1_max=ra[y1].max(), year2_max=ra[~y1].max(),
                         growth_2026H1_over_2024H2=n_2026h1 / n_2024h2))
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--osm-solar", type=Path, default=OSM_DEFAULT)
    ap.add_argument("--min-m2", type=float, default=400.0)
    a = ap.parse_args()
    rates = pd.read_csv(RATE_CSV).set_index("bucket")
    stats = pd.read_csv(STATS_CSV).set_index("bucket")
    pd.set_option("display.width", 220)
    fit = bounded_fit(stats)
    print("bounded two-component fit per bin (f = share that can glint, lambda = spikes per 2 yr):")
    for b, (f, lam) in fit.items():
        print(f"  {b:8s} f={f:.2f}  lambda={lam:.2f}")
    for name, mix in size_mix(a.osm_solar, a.min_m2).items():
        print(f"\n== >= {a.min_m2:.0f} m2, {name}: n={int(mix.n.sum())}")
        print(projections(rates, stats, mix).round(2).to_string())
    az = azimuth_edge(GEOM_JSON)
    print("\nrequired azimuth per quadrat (a longer window cannot widen this):")
    print(az.round(1).to_string(index=False))
    print(f"\nmax required azimuth {az.req_az_max.max():.1f} deg; year-to-year edge differs by at most "
          f"{(az.year1_max - az.year2_max).abs().max():.1f} deg; scene growth median "
          f"{az.growth_2026H1_over_2024H2.median():.2f}x")


if __name__ == "__main__":
    main()

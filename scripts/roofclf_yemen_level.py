#!/usr/bin/env python
"""Yemen's household-rooftop level from the boxes drawn at random by density stratum, and
whether roofclf's score tracks PV between building boxes (2026-11-27).

The sampled boxes are `propose_calibration_candidates.py`'s stratified draw: eight bands of
equal building share, one building-weighted box per band in wave 1 (`<place>_s<k>`,
2026-10-20), more per band in later waves (`<place>_s<k>w<n>`, 2026-12-03). For each
stratum h, a box's PV area per building r_i times the stratum's buildings N_h is a
Hansen-Hurwitz estimate of the stratum's PV; the stratum takes the mean over its boxes and
the national figure is the sum over strata. Three estimands, on buildings below 400 m2:

  pv_roof_small     PV on the footprint (`pv_area_roof_m2`)
  pv_rooftop_small  plus rooftop PV overhanging an undersized VIDA outline (the rooftop share)
  pv_parcel_small   the parcel label (`pv_area_true_m2`: roof + yard), as the chain prices it

Interval: with every stratum holding two boxes or more, a bootstrap of boxes within each
stratum; otherwise (wave 1, one box per stratum) the collapsed-strata estimator, pairing
strata (1,2), (3,4), (5,6), (7,8) and bootstrapping one stratum of each pair at double
weight. Run on the 2026-11-27 refit (`data/roofclf_yemen_q29`, 29 areas, parcel label) it
gives the figures docs/results/yemen.md quotes: rooftop 479 MWp (90% 119 to 839), parcel
824 (285 to 1,363), with Huth s1 about 84% of the rooftop figure.

    pixi run python scripts/roofclf_yemen_level.py data/roofclf_yemen_q29/buildings.geoparquet

Writes `design_level.json` beside the table.
"""
import json
import re
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from earthpv.labels import geodesic_area_m2  # noqa: E402

KWP = 0.18
LABELS = Path("data/labels/yemen")
GRID = Path("data/predictions/yemen/density/grid.geoparquet")
# `huth_s1`, `bani_sa_d_s1w2`: a sampled box's quadrat label and its stratum.
SAMPLED = re.compile(r"^.+_s([1-8])(?:w\d+)?[b-h]?$")
COLS = ["quadrat", "roof_area_m2", "pv_area_true_m2", "pv_area_roof_m2", "pv_area_yard_ground_m2",
        "pv_area_yard_overhang_m2", "has_pv", "p_oof"]


def strata(grid: pd.DataFrame, k: int = 8) -> pd.Series:
    """Each cell's density stratum, 1..k, cut as the sampler cuts it (equal building share)."""
    c = grid.sort_values("bldg_density_km2")
    share = c.n_buildings.cumsum() / c.n_buildings.sum()
    edges = [float(c.bldg_density_km2[share >= i / k].iloc[0]) for i in range(1, k)]
    return pd.Series(np.digitize(grid.bldg_density_km2, edges) + 1, index=grid.index)


def design_total(rates: dict[int, list[float]], N_h: pd.Series, seed: int = 20261127,
                 B: int = 20000) -> tuple[float, np.ndarray, tuple[float, float], float]:
    """(total, per-stratum totals, bootstrap 90%, SE) from per-box rates per stratum."""
    hs = sorted(rates)
    T_h = np.array([np.mean(rates[h]) * N_h[h] for h in hs])
    rng = np.random.default_rng(seed)
    if all(len(rates[h]) >= 2 for h in hs):
        boots = np.zeros(B)
        v = 0.0
        for h in hs:
            r = np.asarray(rates[h])
            boots += N_h[h] * r[rng.integers(0, len(r), size=(B, len(r)))].mean(1)
            v += N_h[h] ** 2 * r.var(ddof=1) / len(r)
    else:
        # Collapsed strata (one box per stratum): pairs of equal-N_h neighbours.
        assert hs == list(range(1, 9)), f"collapsed pairs need strata 1..8, got {hs}"
        v = sum((T_h[i] - T_h[i + 1]) ** 2 for i in range(0, 8, 2))
        boots = []
        for _ in range(B):
            pick = [rng.integers(0, 2) for _ in range(4)]
            boots.append(sum(2 * T_h[2 * j + pick[j]] for j in range(4)))
        boots = np.asarray(boots)
    lo, hi = np.percentile(boots, [5, 95])
    return float(T_h.sum()), T_h, (float(lo), float(hi)), float(np.sqrt(v))


def main() -> None:
    T = Path(sys.argv[1])
    d = pd.read_parquet(T, columns=COLS)
    d["small"] = d.roof_area_m2 < 400
    d["rooftop"] = d.pv_area_roof_m2 + d.pv_area_yard_overhang_m2  # PV on the house

    grid = pd.read_parquet(GRID, columns=["cell", "n_buildings", "bldg_density_km2"])
    grid["stratum"] = strata(grid)
    N_h = grid.groupby("stratum").n_buildings.sum()

    km2 = {}
    for q in d.quadrat.unique():
        f = next(LABELS.glob(f"{q}_calib_*_boundary.geojson"))
        km2[q] = geodesic_area_m2(gpd.read_file(f).geometry.union_all()) / 1e6

    g = d.groupby("quadrat")
    box = pd.DataFrame({
        "bldg": g.size(),
        "bldg_small": g.small.sum(),
        "roof_small_m2": g.apply(lambda x: x.roof_area_m2[x.small].sum()),
        "pv_roof_small": g.apply(lambda x: x.pv_area_roof_m2[x.small].sum()),
        "pv_rooftop_small": g.apply(lambda x: x.rooftop[x.small].sum()),
        "pv_parcel_small": g.apply(lambda x: x.pv_area_true_m2[x.small].sum()),
        "pv_yard_ground_small": g.apply(lambda x: x.pv_area_yard_ground_m2[x.small].sum()),
        "pv_bldg_small": g.apply(lambda x: int(((x.rooftop > 0) & x.small).sum())),
        "score_roof_small": g.apply(lambda x: (x.p_oof * x.roof_area_m2)[x.small].sum()),
        "mean_p_small": g.apply(lambda x: x.p_oof[x.small].mean()),
    })
    box["km2"] = pd.Series(km2)
    box["dens"] = box.bldg / box.km2
    box["farm"] = box.index.str.contains("_farm")
    box["stratum_drawn"] = [int(m.group(1)) if (m := SAMPLED.match(q)) and not f else np.nan
                            for q, f in zip(box.index, box.farm)]
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    bb = box[~box.farm].sort_values("dens")
    print("== building boxes (roofs < 400 m2; m2 of PV)")
    print(bb.round(3).to_string())

    # ---- design-based level from the sampled boxes ------------------------------------------
    s = box[box.stratum_drawn.notna()]
    print(f"\nN per stratum: {N_h.round(0).astype(int).to_dict()}")
    print(f"sampled boxes per stratum: {s.groupby('stratum_drawn').size().astype(int).to_dict()}")
    out = {}
    for lab in ("pv_roof_small", "pv_rooftop_small", "pv_parcel_small"):
        rates = {int(h): list(grp[lab] / grp.bldg) for h, grp in s.groupby("stratum_drawn")}
        tot, T_h, (lo, hi), se = design_total(rates, N_h)
        out[lab] = dict(total_m2=tot, mwp=tot * KWP / 1e3, se_mwp=se * KWP / 1e3,
                        boot90=(lo * KWP / 1e3, hi * KWP / 1e3),
                        by_stratum_mwp=dict(zip(sorted(rates), (T_h * KWP / 1e3).round(1).tolist())))
        print(f"\n{lab}: {tot / 1e6:.3f} km2 -> {tot * KWP / 1e3:,.0f} MWp; SE {se * KWP / 1e3:,.0f} "
              f"MWp; bootstrap 90% {lo * KWP / 1e3:,.0f}-{hi * KWP / 1e3:,.0f}")
        print("   by stratum MWp:", out[lab]["by_stratum_mwp"])

    # ---- does the score track PV across building boxes? -------------------------------------
    from scipy.stats import spearmanr

    x = bb.score_roof_small / bb.roof_small_m2       # mean score per m2 of small roof
    y = bb.pv_rooftop_small / bb.roof_small_m2       # rooftop PV per m2 of small roof
    rho, pval = spearmanr(x, y)
    print(f"\nacross {len(bb)} building boxes: Spearman(score per roof m2, rooftop PV per roof m2) "
          f"= {rho:.2f} (p={pval:.3f})")
    print((pd.DataFrame({"score_per_roof_m2": x, "pv_per_roof_m2": y, "ratio_pv_to_score": y / x})
           .sort_values("score_per_roof_m2").round(5)).to_string())
    json.dump(out, open(T.with_name("design_level.json"), "w"), indent=1, default=float)


if __name__ == "__main__":
    main()

"""Is EarthPV firing on blue painted roofs in Nigeria?

THE HYPOTHESIS AND WHY IT IS PLAUSIBLE. `results/detection_feature_auc.csv` measured
`blue_red_ratio` at 0.674 AUC on Pakistani buildings, the strongest single band-ratio
feature the detector has after SPPI, with the direction "panels read bluer". Blue painted
corrugated metal roofing is common across Nigeria and shares exactly that property, so it
should fire. What ought to separate the two is the rest of the spectrum: a silicon panel is
blue AND DARK (low NIR, low SWIR, low albedo), while paint over metal is blue AND BRIGHT,
because the paint is effectively transparent beyond the visible and the metal substrate
shows through. The same table measured that too: B08 folds to 0.672 and brightness to
0.625, both "panels read darker".

So the test is not "are candidates blue" -- they are, by construction. It is whether
Nigeria holds a population that is BLUE BUT NOT DARK, which a panel cannot be.

WHAT IS COMPARED. Candidates are split by whether they match the FROZEN pre-mapping
OpenStreetMap reference, which is the only population here with independent evidence of
being real. The frozen snapshot is used rather than the fresh one because the fresh pull
contains features mapped from v5's own leads and would be scoring the model against itself.

An unmatched candidate is NOT a false positive -- it may be a real unmapped array, which is
the entire point of the product. The claim this script can support is narrower and still
useful: if the unmatched population is spectrally bimodal, with one mode sitting where
panels sit and another sitting blue-but-bright where panels cannot, then the second mode is
evidence of a confuser, and blue roofing is the physically obvious candidate for it.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from earthpv.config import Settings
from earthpv.export import new_lead_mask
from earthpv.labels import dissolve_overlapping, geodesic_area_m2, resolve_aoi
from earthpv.local_source import CompositeIndex
from earthpv.roofclf import BAND_NAMES, zonal_mean_max

_I_RED, _I_NIR, _I_SWIR1, _I_BLUE, _I_GREEN = 2, 6, 8, 0, 1
DEG_PER_M = 1.0 / 111_320.0
EPS = 1e-6


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", default="nigeria")
    ap.add_argument("--candidates", type=Path,
                    default=Path("data/predictions_v5_nigeria/nigeria/candidates.parquet"))
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/nigeria_overpass_solar_FROZEN_20260915_eval.parquet"))
    ap.add_argument("--match-distance-m", type=float, default=100.0)
    ap.add_argument("--sample", type=int, default=0, help="cap candidates per group (0 = all)")
    ap.add_argument("--out", type=Path, default=Path("results/nigeria_blue_roof_check.csv"))
    a = ap.parse_args()

    settings = Settings.load()
    _, cfg = resolve_aoi(a.aoi, settings)
    idx = CompositeIndex(Path("data/composites") / a.aoi)

    cands = gpd.read_parquet(a.candidates).to_crs("EPSG:4326")
    cands["area_m2"] = [geodesic_area_m2(g) for g in cands.geometry]

    ref = gpd.read_parquet(a.labels)
    ref = ref[ref.geometry.geom_type.isin(("Polygon", "MultiPolygon"))].reset_index(drop=True)
    ref = dissolve_overlapping(ref)
    # export.new_lead_mask, not a degree-space buffer: it reprojects each 1-degree chunk
    # to local UTM and takes a true nearest distance. Measured on this exact pair, the
    # buffer version matches 35 candidates and this one matches far more -- and the whole
    # comparison below rests on the matched group being the real-PV group.
    cands["matched"] = ~new_lead_mask(cands, ref, min_distance_m=a.match_distance_m)
    print(f"{len(cands)} candidates, {int(cands.matched.sum())} within "
          f"{a.match_distance_m:.0f} m of a frozen-reference installation")

    cands["group"] = np.where(
        cands.matched, "matched (independently evidenced)",
        np.where(cands.area_m2 <= 400, "unmatched <=400 m2 (4 px)", "unmatched >400 m2"))

    # One read per 0.1-degree cell, since CompositeIndex.read_window mosaics a 4326 bbox
    # and reopening a COG per candidate would dominate the runtime.
    # NOT `cx`/`cy`: GeoDataFrame.cx is the coordinate indexer, so a column of that name
    # is shadowed by a method and `cands.cx * 10` multiplies an indexer by an int. Same
    # trap as `row.mask` and a column called `cov` (CLAUDE.md, Conventions & gotchas).
    reps = cands.geometry.representative_point()
    cands["rep_lon"] = reps.x.to_numpy()
    cands["rep_lat"] = reps.y.to_numpy()
    cands["cell"] = (np.floor(cands["rep_lon"] * 10).astype(int).astype(str) + "_"
                     + np.floor(cands["rep_lat"] * 10).astype(int).astype(str))

    sel = []
    for grp, g in cands.groupby("group"):
        if a.sample and len(g) > a.sample:
            g = g.sample(a.sample, random_state=0)
        sel.append(g)
    sel = pd.concat(sel)
    print(f"extracting spectra for {len(sel)} candidates across {sel.cell.nunique()} cells")

    out = []
    for cell, g in sel.groupby("cell"):
        minx, miny, maxx, maxy = g.total_bounds
        pad = 0.002
        try:
            res = idx.read_window((minx - pad, miny - pad, maxx + pad, maxy + pad))
        except Exception:
            continue
        if res is None:
            continue
        arr, transform, crs = res
        gg = g.to_crs(crs)
        means, _ = zonal_mean_max(gg[["geometry"]], arr, transform, nodata=0.0)
        # zonal_mean_max returns (bands, n_geometries); transpose so each row is
        # one candidate's ten bands.
        means = np.asarray(means).T
        for (_, c), m in zip(g.iterrows(), means):
            if m is None or not np.isfinite(np.asarray(m, dtype="float64")).all():
                continue
            m = np.asarray(m, dtype="float64") / 10000.0
            if m.max() <= 0:
                continue
            vis = m[[_I_BLUE, _I_GREEN, _I_RED]].mean()
            out.append(dict(
                group=c.group, area_m2=float(c.area_m2), confidence=float(c.confidence),
                blue_red_ratio=m[_I_BLUE] / (m[_I_RED] + EPS),
                brightness=m.mean(),
                b08=m[_I_NIR],
                swir_vis_ratio=m[_I_SWIR1] / (vis + EPS),
                ndbi=(m[_I_SWIR1] - m[_I_NIR]) / (m[_I_SWIR1] + m[_I_NIR] + EPS),
            ))
    d = pd.DataFrame(out)
    if d.empty:
        print("no spectra extracted")
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(a.out, index=False)

    print(f"\n{len(d)} candidates with usable spectra\n")
    cols = ["blue_red_ratio", "brightness", "b08", "swir_vis_ratio", "ndbi"]
    print(d.groupby("group")[cols].median().round(4).to_string())
    print("\ncounts:")
    print(d.group.value_counts().to_string())

    # The decisive cut: blue like a panel, but not dark like one.
    ref_grp = "matched (independently evidenced)"
    if ref_grp in set(d.group):
        r = d[d.group == ref_grp]
        blue_lo = r.blue_red_ratio.quantile(0.25)
        bright_hi = r.brightness.quantile(0.75)
        print(f"\nPanel-like reference band (matched candidates): "
              f"blue_red_ratio >= {blue_lo:.3f} (its q25), brightness <= {bright_hi:.4f} (its q75)")
        for grp, g in d.groupby("group"):
            blue = g.blue_red_ratio >= blue_lo
            bright = g.brightness > bright_hi
            n = len(g)
            print(f"  {grp:36s} n={n:5d}  blue {blue.mean():6.1%}  "
                  f"BLUE BUT BRIGHT {int((blue & bright).sum()):5d} ({(blue & bright).mean():6.1%})")
        print("\nA silicon panel cannot be blue and bright at once. The 'blue but bright' "
              "share is the blue-roof suspect population.")
    print(f"\nwrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

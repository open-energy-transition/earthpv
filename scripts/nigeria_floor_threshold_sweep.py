"""Sweep the probability threshold and the minimum-area floor against a fixed reference.

WHY. 24.4% of v5's Nigerian candidates are at or below 400 m2 -- four Sentinel-2 pixels --
and `chips.py` burns every array below `MIN_PV_AREA = 400` as `IGNORE_VALUE = -1`, masked
out of the loss. The model was therefore never supervised to emit them, and the only lower
bound anywhere in the pipeline is `area_m2 >= 50` in postprocess (half a pixel). They sit
at median confidence 0.408 against 0.678 above the floor, so they are also the population
that dies first as the threshold rises. The two levers interact -- raising the threshold
shrinks every blob and can split a large one -- so this sweeps them together rather than
one at a time.

WHAT IT MEASURES. Precision cannot be measured here: Nigeria has no exhaustive ground
truth, and a candidate not matching OpenStreetMap may be a real unmapped array, which is
the entire point of the product. So the sweep reports what IS measurable:

  recall           fraction of reference installations found (the thing a floor can break)
  candidates       the mapper's workload
  leads_per_find   candidates / installations found -- how many polygons a mapper opens
                   per real installation, which is the quantity a leads product is
                   actually judged on

A floor is worth taking where leads_per_find falls materially while recall does not.

The reference is the FROZEN pre-mapping OpenStreetMap snapshot, not the fresh pull: the
fresh one contains features mapped from v5's own leads and would score v5's own output
against itself.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

from earthpv.export import new_lead_mask
from earthpv.labels import dissolve_overlapping, geodesic_area_m2
from earthpv.postprocess import polygonize_chips

DEG_PER_M = 1.0 / 111_320.0




def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prob-dir", type=Path,
                    default=Path("data/predictions_v5_nigeria/nigeria/prob"))
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/nigeria_overpass_solar_FROZEN_20260915_eval.parquet"))
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.3, 0.4, 0.5, 0.6])
    ap.add_argument("--floors", type=float, nargs="+", default=[0, 200, 400, 800, 1600])
    ap.add_argument("--ref-min-area-m2", type=float, default=400.0)
    ap.add_argument("--match-distance-m", type=float, default=100.0)
    ap.add_argument("--out", type=Path, default=Path("results/nigeria_floor_threshold_sweep.csv"))
    a = ap.parse_args()

    ref = gpd.read_parquet(a.labels)
    ref = ref[ref.geometry.geom_type.isin(("Polygon", "MultiPolygon"))].reset_index(drop=True)
    ref = dissolve_overlapping(ref)
    ref["area_m2"] = [geodesic_area_m2(g) for g in ref.geometry]
    ref = ref[ref.area_m2 >= a.ref_min_area_m2].reset_index(drop=True)
    print(f"reference: {len(ref)} dissolved OSM polygons >= {a.ref_min_area_m2:,.0f} m2 "
          f"from {a.labels.name}")

    # MATCHING USES export.new_lead_mask, NOT a buffer-and-intersect of my own.
    # That function is the project's convention -- `export --min-distance-m`,
    # compare_checkpoints_vs_mapped and capacity_calibration's mapped fraction all go
    # through it -- and it reprojects each 1-degree chunk to local UTM and takes a true
    # sindex.nearest distance. A degree-space buffer looks equivalent and is not: scored
    # against the same 191 references and the same 5,109 candidates, the buffer version
    # found 31 and this one finds 142. Recall measured the wrong way is worse than no
    # recall number at all, because it still sorts the settings.
    cache = a.out.parent / "sweep_cache"
    cache.mkdir(parents=True, exist_ok=True)

    rows = []
    for thr in a.thresholds:
        cpath = cache / f"cands_thr{thr:.2f}.parquet"
        if cpath.exists():
            cands = gpd.read_parquet(cpath)
            print(f"\n=== threshold {thr} (cached: {len(cands)} candidates) ===", flush=True)
        else:
            print(f"\n=== threshold {thr} ===", flush=True)
            cands = polygonize_chips(a.prob_dir, thr)
            if cands.empty:
                print("  no candidates")
                continue
            cands["area_m2"] = [geodesic_area_m2(g) for g in cands.geometry]
            cands.to_parquet(cpath)
        for floor in a.floors:
            keep = cands[cands.area_m2 >= floor].reset_index(drop=True)
            n = len(keep)
            if n == 0:
                continue
            found_mask = ~new_lead_mask(ref, keep, min_distance_m=a.match_distance_m)
            found = int(found_mask.sum())
            rows.append(dict(
                threshold=thr, floor_m2=floor, candidates=n,
                found=found, recall=found / len(ref),
                leads_per_find=(n / found) if found else float("nan"),
                area_km2=keep.area_m2.sum() / 1e6,
            ))
            print(f"  floor {floor:>6.0f} m2: {n:6d} cands, {found:3d}/{len(ref)} found "
                  f"(recall {rows[-1]['recall']:.3f}), "
                  f"{rows[-1]['leads_per_find']:7.1f} leads/find", flush=True)

    out = pd.DataFrame(rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(a.out, index=False)
    print(f"\nwrote {a.out}")

    base = out[(out.threshold == a.thresholds[0]) & (out.floor_m2 == 0)]
    if not base.empty:
        b = base.iloc[0]
        print(f"\nbaseline (threshold {b.threshold}, no floor): {int(b.candidates)} candidates, "
              f"recall {b.recall:.3f}, {b.leads_per_find:.1f} leads/find")
        print("\nsettings that keep recall within 0.02 of baseline, best leads/find first:")
        ok = out[out.recall >= b.recall - 0.02].sort_values("leads_per_find")
        print(ok.head(8).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""Carry a country's solar farm verdicts over to another model's outlines.

A verdict in `oversize_review` names one candidate of one candidate file, so a new model run
loses them all (`density.load_oversize_admission` refuses a verdict its candidates do not hold).
A person judged the PLACE, so this admits a new outline above the merge cap when at least
`--min-share` of it lies inside outlines judged solar. Every other outline above the cap stays out
of capacity until someone judges it, as always. The review's `pv` verdicts are read from the
published table and candidates; the new table gets a block naming the ported CSV. Nothing
published is written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.ops import unary_union

from earthpv import capacity_calibration as cc
from earthpv.export import new_lead_mask

AREA_CRS = "EPSG:6933"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--pred-dir", type=Path, required=True)
    ap.add_argument("--table", type=Path, required=True, help="the new model's table, updated")
    ap.add_argument("--published-candidates", type=Path, default=None)
    ap.add_argument("--min-share", type=float, default=0.5)
    a = ap.parse_args()

    block = cc.load_table(cc.default_table_path(a.aoi))[cc.OVERSIZE_REVIEW_KEY]
    rev = pd.read_csv(block["review_csv"])
    pv = rev[rev["verdict"].fillna("") == "pv"]
    pub_path = a.published_candidates or Path(f"data/predictions/{a.aoi}/candidates.parquet")
    pub = gpd.read_parquet(pub_path)
    area = pub.loc[pv["candidate_index"], "area_m2"].to_numpy(float)
    if not np.allclose(area, pv["area_m2"].to_numpy(float), rtol=1e-6, atol=1.0):
        raise SystemExit(f"{pub_path} is not the candidate file {block['review_csv']} describes")
    judged = pub.loc[pv["candidate_index"], ["geometry"]].to_crs(AREA_CRS)
    judged_union = unary_union(judged.geometry.buffer(0).values)

    cands = gpd.read_parquet(a.pred_dir / a.aoi / "candidates.parquet")
    cap = float(block["max_candidate_m2"])
    src = cands.get("geometry_source", pd.Series("model", index=cands.index)).fillna("model")
    pool = cands[(cands["area_m2"].to_numpy(float) > cap) & (src != "osm").to_numpy()]
    if len(pool):
        ref = gpd.read_parquet(block["mapped_reference"])[["geometry"]]
        pool = pool[new_lead_mask(pool, ref, min_distance_m=float(block["min_distance_m"]))]

    out = pd.DataFrame({"candidate_index": pool.index, "area_m2": pool["area_m2"].to_numpy(float)})
    if len(pool):
        geom = pool.to_crs(AREA_CRS).geometry.buffer(0)
        out["share_in_judged_parks"] = (geom.intersection(judged_union).area / geom.area).to_numpy()
    else:
        out["share_in_judged_parks"] = np.array([], dtype=float)
    out["verdict"] = np.where(out["share_in_judged_parks"] >= a.min_share, "pv", "")
    csv = a.pred_dir / a.aoi / "oversize_review_ported.csv"
    out.to_csv(csv, index=False)

    all_geom = cands.to_crs(AREA_CRS).geometry.buffer(0)
    any_cover = unary_union(all_geom[all_geom.intersects(judged_union)].values)
    admitted = out[out["verdict"] == "pv"]
    summary = {
        "aoi": a.aoi,
        "published_pv_outlines": int(len(pv)),
        "published_pv_area_km2": round(judged_union.area / 1e6, 2),
        "new_outlines_above_cap_unmapped": int(len(pool)),
        "admitted": int(len(admitted)),
        "admitted_area_km2": round(float(admitted["area_m2"].sum()) / 1e6, 2),
        "judged_area_covered_by_any_new_candidate": round(
            judged_union.intersection(any_cover).area / judged_union.area, 4),
    }
    (a.pred_dir / a.aoi / "oversize_review_ported.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))

    table = cc.load_table(a.table)
    table[cc.OVERSIZE_REVIEW_KEY] = {
        **block,
        "derived": dt.date.today().isoformat(),
        "reviewer": f"ported by overlap (>= {a.min_share:.0%} inside) from: {block['reviewer']}",
        "review_csv": str(csv),
        "n_outlines": int(len(pool)),
        "n_judged": int(len(admitted)),
        "n_pv": int(len(admitted)),
    }
    cc.write_table(table, a.table, allow_downgrade=True)


if __name__ == "__main__":
    main()

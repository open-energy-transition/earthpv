#!/usr/bin/env python
"""Score the national v28 test against the criteria fixed in run_v28_country_test_cpu.sh.

Reports for each country the published model against the new run: the pass/fail criteria, then
Best, Verified and the segmentation figures for reference. `--new data/predictions` compares the
published run with itself, which must give identical numbers (the script's own test).

Matching distance in Pakistan's areas: the script header says 100 m, but the self-test showed v16
at 0.9925 "matching a mapped array" there, because in densely mapped estates almost anything is
within 100 m of some array, so that test cannot fail. Changed on 2026-11-08 before any national
v28 result: criteria 1 and 2 use 30 m, the project's OSM match distance (postprocess
osm_match_distance_m); 100 m is still printed.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml

HELD_OUT = ("gujranwala_s8", "qilla_abdullah_s6", "sanghar_s2", "jhang_f2")
PAGES = {
    "pakistan": "docs/assets/interactive/pakistan_evidence_atlas.html",
    "germany": "docs/assets/interactive/germany_pv_evidence_atlas.html",
}
OSM = {
    "pakistan": "data/labels/pakistan_overpass_solar.parquet",
    "germany": "data/labels/germany_national_osm_solar.parquet",
}
MATCH_M = 30.0  # primary, see the module docstring
REPORT_M = (30.0, 100.0)
WINDOW_M = 200.0
MIN_M2 = 400.0


def page_totals(path: Path) -> dict | None:
    if not path.exists():
        return None
    s = path.read_text(encoding="utf8")
    m = re.search(r'"totals"\s*:\s*\{', s)
    t, _ = json.JSONDecoder().raw_decode(s[m.end() - 1:])
    c = t["uncertainty"]["components"]
    return {
        "best": t["mwp_best"], "best_ci": t["mwp_best_ci"],
        "verified": t["mwp_verified"], "verified_ci": t["mwp_verified_ci"],
        "seg_ground": c["seg_ground"]["mwp"], "seg_roof_outdomain": c["seg_roof_outdomain"]["mwp"],
        "seg_ground_ci": c["seg_ground"]["ci"],
    }


def box_scores(cands: gpd.GeoDataFrame, stems: list[str]) -> pd.DataFrame:
    """Per mapped array >= 400 m2 (`recall`) and per candidate >= 400 m2 (`precision`)."""
    rec, prec = [], []
    for s in stems:
        bound = gpd.read_file(f"data/labels/{s}_boundary.geojson")
        utm = bound.estimate_utm_crs()
        area = bound.to_crs(utm).union_all()
        lab = gpd.read_parquet(f"data/labels/{s}_overpass_solar.parquet").to_crs(utm)
        lab = lab[lab.representative_point().within(area)]
        win = area.buffer(WINDOW_M)
        c = cands[cands.intersects(gpd.GeoSeries([win], crs=utm).to_crs(cands.crs).iloc[0])].to_crs(utm)
        big = lab[lab["area_m2"].to_numpy(float) >= MIN_M2]
        for _, r in big.iterrows():
            d = c.distance(r.geometry).min() if len(c) else np.inf
            rec.append({"box": s, "id": r["id"], "placement": r["placement"], "dist": float(d)})
        cb = c[(c["area_m2"].to_numpy(float) >= MIN_M2) & c.representative_point().within(area).to_numpy()]
        for _, r in cb.iterrows():
            d = lab.distance(r.geometry).min() if len(lab) else np.inf
            prec.append({"box": s, "placement": r["placement"], "dist": float(d)})
    return pd.DataFrame(rec), pd.DataFrame(prec)


def pakistan(base: Path, new: Path, res: dict) -> None:
    all_stems = sorted(p.name.replace("_boundary.geojson", "")
                       for p in Path("data/labels").glob("*_calib_*_boundary.geojson"))
    stems = [s for s in all_stems if not s.startswith(HELD_OUT)]
    held = [s for s in all_stems if s.startswith(HELD_OUT)]
    a = gpd.read_parquet(base / "pakistan/candidates.parquet")
    b = gpd.read_parquet(new / "pakistan/candidates.parquet")
    print(f"Pakistan: {len(stems)} areas, {len(held)} held out; candidates {len(a):,} -> {len(b):,}")
    for name, group in (("41 areas", stems), ("held out", held)):
        ra, pa = box_scores(a, group)
        rb, pb = box_scores(b, group)
        print(f"\n[{name}] mapped arrays >= {MIN_M2:.0f} m2: {len(ra)}")
        block = {}
        for m in REPORT_M:
            out = {}
            for pl in ("rooftop", "ground"):
                x, y = ra[ra.placement == pl], rb[rb.placement == pl]
                j = x.merge(y, on=["box", "id"], suffixes=("_a", "_b"))
                ha, hb = j.dist_a <= m, j.dist_b <= m
                out[pl] = {"n": int(len(j)), "base": round(float(ha.mean()), 4) if len(j) else None,
                           "new": round(float(hb.mean()), 4) if len(j) else None,
                           "only_new": int((hb & ~ha).sum()), "only_base": int((ha & ~hb).sum())}
                print(f"  {m:3.0f} m recall {pl:8s} n={len(j):5d}  base {out[pl]['base']}  "
                      f"new {out[pl]['new']}  (+{out[pl]['only_new']}/-{out[pl]['only_base']})")
            pr = {"base": round(float((pa.dist <= m).mean()), 4) if len(pa) else None,
                  "new": round(float((pb.dist <= m).mean()), 4) if len(pb) else None,
                  "n_base": int(len(pa)), "n_new": int(len(pb))}
            print(f"  {m:3.0f} m share of candidates matching a mapped array: base {pr['base']} "
                  f"(n={pr['n_base']})  new {pr['new']} (n={pr['n_new']})")
            block[f"{m:.0f}m"] = {"recall": out, "precision": pr}
        res[f"pakistan_{name.replace(' ', '_')}"] = block
    r = res["pakistan_41_areas"][f"{MATCH_M:.0f}m"]
    res["criteria_pakistan"] = {
        "1_recall_rooftop": r["recall"]["rooftop"]["new"] >= r["recall"]["rooftop"]["base"],
        "1_recall_ground": r["recall"]["ground"]["new"] >= r["recall"]["ground"]["base"],
        "2_precision_within_0.02": r["precision"]["new"] >= r["precision"]["base"] - 0.02,
    }


def germany(new: Path, res: dict, baseline_json: Path) -> None:
    pa = pd.read_csv("results/germany_mastr_p_unmapped.csv")
    pb = pd.read_csv(new / "germany/germany_mastr_p_unmapped.csv")
    k = ["placement", "bin_label", "n", "n_confirmed", "f_chance", "p_unmapped", "n_real"]
    m = pa[k].merge(pb[k], on=["placement", "bin_label"], suffixes=("_v4", "_new"))
    print("\nGermany, register against unmapped candidates:")
    print(m.to_string(index=False))
    roof = m[m.placement == "rooftop"].set_index("bin_label")
    res["germany_register"] = {"n_real_v4": int(pa.n_real.sum()), "n_real_new": int(pb.n_real.sum()),
                               "n_candidates_v4": int(pa.n.sum()), "n_candidates_new": int(pb.n.sum())}
    print(res["germany_register"])
    va = json.load(open(baseline_json))["density_vs_mastr"]["results_above_floor"]
    vb = json.load(open(new / "germany/germany_mastr_validation.json"))["density_vs_mastr"]["results_above_floor"]
    sp = {e: {"v4": va[e]["spearman_rho"], "new": vb[e]["spearman_rho"],
              "sum_pred_v4": va[e]["sum_pred_mwp"], "sum_pred_new": vb[e]["sum_pred_mwp"]}
          for e in ("est_mwp_rc_roof", "est_mwp_det", "est_mwp_cal")}
    print("Gemeinden, above the floor:", json.dumps(sp, indent=1))
    res["germany_gemeinden"] = sp
    res["criteria_germany"] = {
        "3_register_real_unmapped": res["germany_register"]["n_real_new"] >= res["germany_register"]["n_real_v4"],
        "3_p_unmapped_1k_5k": bool(roof.loc["1k-5k", "p_unmapped_new"] >= roof.loc["1k-5k", "p_unmapped_v4"] - 0.02),
        "3_p_unmapped_5k_50k": bool(roof.loc["5k-50k", "p_unmapped_new"] >= roof.loc["5k-50k", "p_unmapped_v4"] - 0.02),
        "4_spearman_rc_roof": sp["est_mwp_rc_roof"]["new"] >= sp["est_mwp_rc_roof"]["v4"] - 0.01,
    }


def common(aoi: str, base: Path, new: Path, res: dict) -> None:
    from earthpv.export import new_lead_mask

    block = yaml.safe_load(open(f"configs/calibration/{aoi}_candidate_precision.yaml"))["oversize_review"]
    p = new / aoi / "oversize_review_ported.json"
    if p.exists():
        ported = json.load(open(p))
        res[f"criteria_{aoi}_both"] = {
            "5_blobs_not_more": ported["new_outlines_above_cap_unmapped"] <= block["n_outlines"],
            "6_judged_area_90pct": ported["judged_area_covered_by_any_new_candidate"] >= 0.90,
        }
        res[f"{aoi}_blobs"] = {"published_outlines": block["n_outlines"], **ported}
        print(f"\n{aoi} blobs:", json.dumps(res[f"{aoi}_blobs"]))
    leads = {}
    ref = gpd.read_parquet(OSM[aoi])[["geometry"]]
    for name, d in (("published", base), ("new", new)):
        c = gpd.read_parquet(d / aoi / "candidates.parquet")
        c = c[(c["area_m2"].to_numpy(float) >= MIN_M2) & (c["area_m2"].to_numpy(float) <= 100_000)]
        lead = c[new_lead_mask(c, ref, min_distance_m=100.0)]
        leads[name] = {"n_leads_ge400": int(len(lead)), **{k: int(v) for k, v in lead["placement"].value_counts().items()}}
    res[f"{aoi}_leads"] = leads
    print(f"{aoi} new leads (>= 400 m2, under the cap):", json.dumps(leads))
    pub = page_totals(Path(PAGES[aoi]))
    page = page_totals(new / aoi / f"{aoi}_evidence_atlas_v28.html")
    res[f"{aoi}_totals"] = {"published": pub, "new": page}
    print(f"{aoi} totals published:", json.dumps(pub))
    print(f"{aoi} totals new      :", json.dumps(page))
    ma, mb = [json.load(open(d / aoi / "density/meta.json")) for d in (base, new)]
    keys = ["total_est_mwp_det", "total_est_mwp_rc", "total_est_mwp_rc_roof", "total_est_mwp_rc_ground"]
    res[f"{aoi}_seg"] = {k: {"published": round(ma[k], 1), "new": round(mb[k], 1)} for k in keys if k in ma and k in mb}
    print(f"{aoi} segmentation:", json.dumps(res[f"{aoi}_seg"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aoi", nargs="+", default=["pakistan", "germany"])
    ap.add_argument("--base", type=Path, default=Path("data/predictions"))
    ap.add_argument("--new", type=Path, default=Path("data/predictions_v28"))
    ap.add_argument("--germany-baseline", type=Path,
                    default=Path("data/predictions_v28/germany_v4_baseline_mastr_validation.json"))
    ap.add_argument("--out", type=Path, default=Path("data/predictions_v28/v28_country_test_report.json"))
    a = ap.parse_args()
    res: dict = {}
    for aoi in a.aoi:
        if aoi == "pakistan":
            pakistan(a.base, a.new, res)
        if aoi == "germany":
            germany(a.new, res, a.germany_baseline)
        common(aoi, a.base, a.new, res)
    print("\nCRITERIA")
    for k, v in res.items():
        if k.startswith("criteria_"):
            for c, ok in v.items():
                print(f"  {k.replace('criteria_', ''):16s} {c:28s} {'PASS' if ok else 'FAIL'}")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=2, default=str))
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()

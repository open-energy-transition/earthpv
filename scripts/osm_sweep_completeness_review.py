#!/usr/bin/env python
"""Completeness review for densely mapped boxes: how much PV did the mapping miss?

Pakistan's OSM rooftop PV outside the calibration areas was mapped from segmentation leads,
area screening and occasional finds, not by a sampling design (owner, 2026-11-07). In some
~1 km boxes it is dense enough that the box may be close to fully mapped. A box shown to be
nearly complete can be registered as a calibration area (the owner declares Rule-1; this
script never does). Every box reviewed also gives a level reading of its own: true PV roofs
= mapped + estimated missed, set against roofclf's score sum there.

**Why not a uniform sample of unmapped roofs.** Unmapped roofs outnumber mapped PV roofs
50-100x in a city box. Finding no PV in 50 random unmapped roofs still leaves a 6% missed
share possible, which can be more PV roofs than were mapped. So unmapped roofs are drawn
**stratified by roofclf score** with Neyman allocation (the level review's design), and
missed PV is estimated with stratum weights. roofclf only decides where to look: the weights
undo that, so the estimate does not rest on roofclf's level.

**Boxes.** A regular `--block-deg` grid (default 0.01 deg, about 1 km, the quadrat
protocol's size). A box counts as dense with `--min-mapped` or more mapped non-ground PV
polygons, and it must not overlap a registered calibration area. `--n-areas` boxes are
drawn at random, split evenly between the two coverage-ratio density bands, or pass
`--areas` to pick them. Selection probabilities go into `design.json`.

**Inside a box.** Roofs = scored VIDA footprints whose representative point lies in the
box. A roof counts as mapped when its production parcel label is non-zero (the roof term,
or off-roof PV within `YARD_RING_M`, the same functions `roof-classifier` labels quadrats
with). Unmapped roofs are drawn by score stratum, at least `--min-per-stratum` in every
populated stratum, so a small `--n-per-area` can be exceeded. `--n-controls` mapped PV roofs are mixed
in blind: if the reviewer cannot see PV on them, the imagery cannot certify an absence
either. Imagery is gated like the level review's (`--window-start`,
`--max-imagery-lag-months`).

**Blind.** The layer is `roofclf_level_review.py`'s: outline, 20 m yard ring, `sample_id`,
imagery date. Review with imagery only. Loading OSM data shows which samples are the
controls. The sheet's iD links hide power features for that reason.

    pixi run python scripts/osm_sweep_completeness_review.py draw --aoi pakistan \\
        --osm-solar data/labels/pakistan_overpass_solar.parquet --window-start 2025-11-01
    pixi run python scripts/osm_sweep_completeness_review.py analyze --aoi pakistan \\
        --verdicts results/pakistan_osm_sweep_review/review_done.osm
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from roofclf_level_review import (  # noqa: E402
    DO_NOT_UPLOAD, MAPCSS, SIZE_CLASSES, SIZE_FLOOR_M2, assign_bin, neyman, read_verdicts,
    reference_levels, score_edges, strata_labels, utm_epsg, write_osm,
)
from roofclf_osm_positive_check import NEAR_PV_DEG, parcel_label  # noqa: E402

DEFAULT_SEED = 20261107
MAX_DRAW_FACTOR = 8
ESRI_WORKERS = 6
N_BOOT = 2000
# Declared 2026-11-07, before any box was drawn or reviewed.
RULE = {
    "statistic": "completeness c = mapped PV roofs / (mapped + estimated missed PV roofs), "
                 "per box; missed = sum over score strata of N_h x share of reviewed "
                 "unmapped roofs with PV (on the roof or in its 20 m yard ring)",
    "near_complete": "c >= 0.90 and the 90% lower bound >= 0.80, and >= 75% of the blind "
                     "controls seen as PV: the owner may finish the box (map the misses the "
                     "review found, sweep the rest) and declare it Rule-1",
    "incomplete": "the 90% upper bound of c < 0.80: not a calibration area as mapped",
    "undecided": "anything else: review more roofs in the box (raise --n-per-area) or sweep it",
    "imagery_unfit": "fewer than 75% of the blind controls seen as PV: the imagery cannot "
                     "certify absence; no verdict for the box",
    "level": "per density band, f = quadrat reference level / box level (score sum per real "
             "PV roof, by size class), pooled over the reviewed boxes; boxes are purposive "
             "(mapped where PV was found), so this is quadrat-type evidence, not a random "
             "sample of the band",
    "status": "proposed 2026-11-07 -- confirm before reviewing",
}
IDLINK = ("https://www.openstreetmap.org/edit?editor=id#map=20.00/{lat}/{lon}"
          "&background=EsriWorldImagery&disable_features=power")


def dense_boxes(osm, block_deg: float, min_mapped: int, exclusion, grid, dens, edge, domain):
    """Every dense box with its density band, as a GeoDataFrame in EPSG:4326."""
    import geopandas as gpd
    from shapely.geometry import box

    pv = osm[(osm["placement"].fillna("") != "ground")
             & osm.geom_type.isin(["Polygon", "MultiPolygon"])]
    rp = pv.geometry.representative_point()
    ix = np.floor(rp.x.to_numpy() / block_deg).astype(int)
    iy = np.floor(rp.y.to_numpy() / block_deg).astype(int)
    small = (pv["area_m2"] < SIZE_FLOOR_M2).to_numpy()
    cnt = (pd.DataFrame({"ix": ix, "iy": iy, "small": small})
           .groupby(["ix", "iy"]).agg(n_mapped=("small", "size"), n_mapped_small=("small", "sum"))
           .reset_index())
    cnt = cnt[cnt["n_mapped"] >= min_mapped]
    geoms = [box(i * block_deg, j * block_deg, (i + 1) * block_deg, (j + 1) * block_deg)
             for i, j in zip(cnt.ix, cnt.iy)]
    boxes = gpd.GeoDataFrame(cnt, geometry=geoms, crs=4326).reset_index(drop=True)
    boxes["area_id"] = [f"B{i:+05d}{j:+05d}" for i, j in zip(boxes.ix, boxes.iy)]
    if exclusion is not None:
        boxes = boxes[~boxes.geometry.intersects(exclusion)]
    g = grid.merge(dens, on="cell", how="left")
    j = gpd.sjoin(gpd.GeoDataFrame(boxes[["area_id"]], geometry=boxes.geometry.centroid, crs=4326),
                  g[["cell", "density", "geometry"]], predicate="within", how="left")
    boxes = boxes.merge(j[["area_id", "cell", "density"]], on="area_id", how="left")
    boxes["band"] = np.where(boxes.density < edge, "lower", "upper")
    boxes.loc[~boxes.density.between(*domain), "band"] = "out_of_domain"
    return boxes.reset_index(drop=True)


def box_roofs(args, cell: str, geom, osm, exclusion):
    """Scored roofs in one box, with their parcel label from the mapped PV."""
    import geopandas as gpd

    bu = gpd.read_parquet(args.roofclf_dir / f"{cell}.parquet",
                          columns=["geometry", "roof_area_m2", "p_roofclf"])
    bu["row"] = np.arange(len(bu))
    bu = bu[bu["p_roofclf"].notna()]
    bu = bu.iloc[bu.sindex.query(geom, predicate="intersects")]
    bu = bu[bu.geometry.representative_point().within(geom)]
    if exclusion is not None:
        bu = bu[~bu.geometry.representative_point().within(exclusion)]
    bu = bu.reset_index(drop=True)
    pv = osm.iloc[osm.sindex.query(geom.buffer(NEAR_PV_DEG), predicate="intersects")]
    pv = pv[pv.geom_type.isin(["Polygon", "MultiPolygon"])]
    label = np.zeros(len(bu))
    if len(pv) and len(bu):
        label, _, _ = parcel_label(bu, pv)
    bu["pv_label_m2"] = label
    bu["mapped"] = label > 0
    return bu


def draw(args) -> int:
    import geopandas as gpd
    from shapely.geometry import LineString, mapping
    from shapely.ops import unary_union

    from earthpv.density import calibrated_density_range
    from earthpv.roofclf import (
        YARD_RING_M, check_scoring_matches_calibration, discover_quadrats, load_boundary,
    )
    from propose_calibration_candidates import esri_capture

    check_scoring_matches_calibration(args.roofclf_dir, args.model_dir)
    win0 = date.fromisoformat(args.window_start)
    months = win0.year * 12 + win0.month - 1 - args.max_imagery_lag_months
    earliest = date(months // 12, months % 12 + 1, 1)
    thr = float(json.loads((args.model_dir / "summary.json").read_text())["deployment_threshold"])
    edges = score_edges(args.score_edges, thr)
    labels = strata_labels(edges)
    fit = json.loads(args.pricing_summary.read_text())["calibration_coverage_ratio_by_size_and_density"]
    edge = float(fit["band_edges"][1])
    band_quads = {"lower": fit["bands"][0]["quadrats"], "upper": fit["bands"][1]["quadrats"]}
    domain = calibrated_density_range(args.aoi)
    stems = discover_quadrats(args.labels_dir)
    exclusion = unary_union([load_boundary(args.labels_dir / f"{s}_boundary.geojson")
                             for s in stems]) if stems else None
    osm = gpd.read_parquet(args.osm_solar).to_crs(4326)
    grid = gpd.read_parquet(args.grid, columns=["cell", "geometry"])
    dens = pd.read_parquet(args.cell_density)[["cell", "density"]]

    boxes = dense_boxes(osm, args.block_deg, args.min_mapped, exclusion, grid, dens, edge, domain)
    print(f"{len(boxes)} dense boxes (>= {args.min_mapped} mapped PV polygons per "
          f"{args.block_deg} deg box, none touching the {len(stems)} calibration areas): "
          f"{boxes.band.value_counts().to_dict()}")
    rng = np.random.default_rng(args.seed)
    boxes["selected"], boxes["selection_prob"] = False, np.nan
    if args.areas:
        unknown = sorted(set(args.areas) - set(boxes.area_id))
        if unknown:
            raise SystemExit(f"--areas not among the dense boxes: {unknown}")
        boxes.loc[boxes.area_id.isin(args.areas), "selected"] = True
        boxes["selection_prob"] = None   # purposive: no design weight
    else:
        for band, k in (("lower", args.n_areas // 2), ("upper", args.n_areas - args.n_areas // 2)):
            pool = boxes.index[boxes.band == band].to_numpy()
            take = rng.choice(pool, size=min(k, len(pool)), replace=False) if len(pool) else []
            boxes.loc[take, "selected"] = True
            boxes.loc[pool, "selection_prob"] = min(k, len(pool)) / len(pool) if len(pool) else np.nan
    chosen = boxes[boxes.selected]
    print(f"selected {len(chosen)}: {chosen.band.value_counts().to_dict()}")

    rows, strata, screened, box_stats = [], [], [], []
    frames = {}
    with ThreadPoolExecutor(ESRI_WORKERS) as pool:
        for b in chosen.itertuples():
            bu = box_roofs(args, b.cell, b.geometry, osm, exclusion)
            frames[b.area_id] = bu
            bu["bin"] = assign_bin(bu["p_roofclf"].to_numpy(), edges)
            unm = bu[~bu["mapped"]]
            grp = unm.groupby("bin")
            n_h = grp.size().reindex(range(len(labels)), fill_value=0).to_numpy()
            mean_p = grp["p_roofclf"].mean().reindex(range(len(labels)), fill_value=0).to_numpy()
            target = neyman(n_h, mean_p, args.n_per_area, args.min_per_stratum)
            cls = np.where(bu["roof_area_m2"] >= SIZE_FLOOR_M2, ">=400", "<400")
            box_stats.append({
                "area_id": b.area_id, "band": b.band, "cell": b.cell, "density": b.density,
                "n_roofs": int(len(bu)), "n_mapped_roofs": int(bu["mapped"].sum()),
                **{f"n_mapped_roofs_{c}": int((bu["mapped"] & (cls == c)).sum()) for c in SIZE_CLASSES},
                **{f"sum_p_{c}": round(float(bu.loc[cls == c, "p_roofclf"].sum()), 3) for c in SIZE_CLASSES},
                "n_mapped_polygons": int(b.n_mapped)})

            def take(members, n, kind, label):
                got, tried, pos = [], 0, 0
                order = rng.permutation(members)
                while len(got) < n and pos < len(order) and pos < MAX_DRAW_FACTOR * max(n, 1):
                    batch = order[pos: pos + max(4, 2 * (n - len(got)))]
                    pos += len(batch)
                    pts = [bu.geometry.iloc[i].representative_point() for i in batch]
                    caps = list(pool.map(lambda pt: esri_capture(pt.x, pt.y), pts))
                    for i, pt, cap in zip(batch, pts, caps):
                        if len(got) == n:
                            break
                        tried += 1
                        if cap is None or cap["date"] < earliest:
                            screened.append({"area_id": b.area_id, "kind": kind, "stratum": label,
                                             "row": int(bu.row.iloc[i]), "lat": round(pt.y, 6),
                                             "lon": round(pt.x, 6),
                                             "imagery_date": cap["date"].isoformat() if cap else ""})
                            continue
                        r = bu.iloc[i]
                        got.append({"area_id": b.area_id, "band": b.band, "kind": kind,
                                    "stratum": label, "cell": b.cell, "row": int(r.row),
                                    "lat": round(pt.y, 7), "lon": round(pt.x, 7),
                                    "roof_area_m2": round(float(r.roof_area_m2), 1),
                                    "size": ">=400" if r.roof_area_m2 >= SIZE_FLOOR_M2 else "<400",
                                    "p_roofclf": round(float(r.p_roofclf), 6),
                                    "imagery_date": cap["date"].isoformat(), "_i": int(i)})
                return got, tried

            for k, label in enumerate(labels):
                members = unm.index[unm["bin"] == k].to_numpy()
                got, tried = take(members, int(target[k]), "unmapped", label)
                rows.extend(got)
                part = unm[unm["bin"] == k]
                strata.append({"area_id": b.area_id, "stratum": label, "N": int(len(part)),
                               "sum_p": round(float(part["p_roofclf"].sum()), 3),
                               **{f"N_{c}": int((part["roof_area_m2"] >= SIZE_FLOOR_M2).sum()
                                                if c == ">=400" else
                                                (part["roof_area_m2"] < SIZE_FLOOR_M2).sum())
                                  for c in SIZE_CLASSES},
                               "n_target": int(target[k]), "n_drawn": len(got), "n_tried": tried})
            ctrl, _ = take(bu.index[bu["mapped"]].to_numpy(), args.n_controls, "control", "control")
            rows.extend(ctrl)
            print(f"  {b.area_id} ({b.band}, {b.density:,.0f} bldg/km2): {len(bu):,} roofs, "
                  f"{int(bu['mapped'].sum())} mapped PV roofs, drew "
                  f"{sum(1 for r in rows if r['area_id'] == b.area_id)}")

    sample = pd.DataFrame(rows)
    sample = sample.iloc[rng.permutation(len(sample))].reset_index(drop=True)
    sample.insert(0, "sample_id", np.arange(1, len(sample) + 1))
    shapes = [frames[a].geometry.iloc[i] for a, i in zip(sample["area_id"], sample["_i"])]
    shapes = [max(s.geoms, key=lambda g: g.area) if s.geom_type == "MultiPolygon" else s
              for s in shapes]
    rings = []
    for s in shapes:
        crs = utm_epsg(s.centroid.x, s.centroid.y)
        rings.append(gpd.GeoSeries([s], crs=4326).to_crs(crs).buffer(YARD_RING_M)
                     .exterior.to_crs(4326).iloc[0])

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    feats = []
    for (_, r), s, ring in zip(sample.iterrows(), shapes, rings):
        props = {"sample_id": int(r.sample_id), "imagery_date": r.imagery_date,
                 "do_not_upload": DO_NOT_UPLOAD}
        feats.append({"type": "Feature", "properties": {"earthpv": "review_roof", **props},
                      "geometry": mapping(s)})
        feats.append({"type": "Feature", "properties": {"earthpv": "yard_ring", **props},
                      "geometry": mapping(LineString(ring.coords))})
    (out / "review.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}) + "\n")
    write_osm(out / "review.osm", sample, shapes, rings)
    (out / "review.osm").write_text((out / "review.osm").read_text().replace(
        "generator='earthpv roofclf_level_review'", "generator='earthpv osm_sweep_completeness_review'"))
    (out / "review.mapcss").write_text(MAPCSS)
    with (out / "review_sheet.csv").open("w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["sample_id", "lat", "lon", "imagery_date", "id_link", "pv", "notes"])
        for r in sample.itertuples():
            wr.writerow([r.sample_id, r.lat, r.lon, r.imagery_date,
                         IDLINK.format(lat=r.lat, lon=r.lon), "", ""])
    sample.drop(columns="_i").to_csv(out / "key_open_after_review.csv", index=False)
    pd.DataFrame(strata).to_csv(out / "strata.csv", index=False)
    pd.DataFrame(screened).to_csv(out / "screened_out.csv", index=False)
    pd.DataFrame(box_stats).to_csv(out / "boxes_selected.csv", index=False)
    boxes.drop(columns=["ix", "iy"]).to_file(out / "boxes.geojson", driver="GeoJSON")
    (out / "README.md").write_text(README.format(n=len(sample), boxes=len(chosen)))
    design = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aoi": args.aoi, "seed": args.seed, "osm_solar": str(args.osm_solar),
        "roofclf_dir": str(args.roofclf_dir), "model_dir": str(args.model_dir),
        "pricing_summary": str(args.pricing_summary), "block_deg": args.block_deg,
        "min_mapped": args.min_mapped, "n_dense_boxes": int(len(boxes)),
        "dense_boxes_by_band": boxes.band.value_counts().to_dict(),
        "selection": "explicit --areas (purposive)" if args.areas else
                     "simple random sample of dense boxes within each density band",
        "selected": chosen.area_id.tolist(), "calibration_areas_excluded": len(stems),
        "score_edges": edges.tolist(), "deployment_threshold": thr,
        "n_per_area": args.n_per_area, "n_controls": args.n_controls,
        "imagery_gate": {"window_start": args.window_start, "earliest": earliest.isoformat(),
                         "max_lag_months": args.max_imagery_lag_months},
        "band_edge_bldg_km2": edge,
        "reference": {band: reference_levels(args.model_dir, q) for band, q in band_quads.items()},
        "rule": RULE, "yard_ring_m": YARD_RING_M,
    }
    (out / "design.json").write_text(json.dumps(design, indent=1, default=str) + "\n")
    print(f"wrote {len(sample)} roofs ({int((sample.kind == 'control').sum())} controls) "
          f"from {len(chosen)} boxes to {out}; {len(screened)} draws screened on imagery")
    return 0


README = """# Completeness review of densely mapped boxes

{n} roofs from {boxes} boxes, in random order. **Never upload this layer to OSM.**

1. JOSM: open `review.osm` and add `review.mapcss` as a map paint style. Add Esri World
   Imagery. **Do not download OSM data** for these areas: it would show which roofs are
   the blind controls.
2. For each white outline (labelled with its `sample_id`), look at the roof and the dashed
   20 m yard ring around it. Tag the way `pv=yes` if any solar panel sits on the roof or in
   the ring, `pv=no` if none, `pv=unclear` if the imagery cannot tell.
3. Save the layer (e.g. `review_done.osm`) and run
   `pixi run python scripts/osm_sweep_completeness_review.py analyze --verdicts review_done.osm`.

Or fill the `pv` column of `review_sheet.csv` (its iD links hide power features; keep it
that way). Reviewing ids 1..k and stopping is still a random subsample.
`key_open_after_review.csv` holds scores, boxes and which roofs are controls: open it
after the review only.
"""


def box_estimate(st: pd.DataFrame, rev: pd.DataFrame, mapped: dict) -> dict:
    """Missed PV roofs (total and per size class) for one box from its reviewed unmapped
    roofs, stratified."""
    out = {"missed": 0.0, **{f"missed_{c}": 0.0 for c in SIZE_CLASSES}}
    for s in st.itertuples():
        d = rev[rev["stratum"] == s.stratum]
        if s.N == 0 or d.empty:
            continue
        y = (d["pv"] == "yes").to_numpy(float)
        out["missed"] += s.N * y.mean()
        for c in SIZE_CLASSES:
            out[f"missed_{c}"] += s.N * (y * (d["size"] == c).to_numpy()).mean()
    m = mapped["n_mapped_roofs"]
    out["completeness"] = m / (m + out["missed"]) if m + out["missed"] > 0 else np.nan
    return out


def analyze(args) -> int:
    out = args.out_dir
    design = json.loads((out / "design.json").read_text())
    key = pd.read_csv(out / "key_open_after_review.csv")
    strata = pd.read_csv(out / "strata.csv")
    stats = pd.read_csv(out / "boxes_selected.csv").set_index("area_id")
    verdicts = read_verdicts(args.verdicts)
    unknown = sorted(set(verdicts.index) - set(key["sample_id"]))
    if unknown:
        raise SystemExit(f"verdicts for sample ids not in this draw: {unknown[:10]}")
    key = key.merge(verdicts.rename_axis("sample_id").reset_index(), on="sample_id", how="left")
    rng = np.random.default_rng(design["seed"])
    rows, per_box_boot = [], {}
    for area_id, st in strata.groupby("area_id"):
        k = key[key["area_id"] == area_id]
        unm = k[(k["kind"] == "unmapped") & k["pv"].isin(["yes", "no"])]
        ctl = k[(k["kind"] == "control") & k["pv"].isin(["yes", "no", "unclear"])]
        need = st[(st["N"] > 0) & (st["n_drawn"] > 0)]
        reviewed = unm.groupby("stratum").size()
        complete_review = bool(len(need) and all(reviewed.get(s, 0) > 0 for s in need["stratum"]))
        row = {"area_id": area_id, "band": stats.loc[area_id, "band"],
               "n_roofs": int(stats.loc[area_id, "n_roofs"]),
               "n_mapped_roofs": int(stats.loc[area_id, "n_mapped_roofs"]),
               "n_unmapped_reviewed": int(len(unm)), "n_yes_unmapped": int((unm["pv"] == "yes").sum()),
               "controls_reviewed": int(len(ctl)), "controls_seen": int((ctl["pv"] == "yes").sum())}
        if not complete_review:
            row["status"] = "incomplete review: a populated score stratum has no yes/no verdict"
            rows.append(row)
            continue
        point = box_estimate(st, unm, stats.loc[area_id])
        boots = []
        for _ in range(N_BOOT):
            parts = [g.iloc[rng.integers(0, len(g), len(g))] for _, g in unm.groupby("stratum")]
            boots.append(box_estimate(st, pd.concat(parts), stats.loc[area_id]))
        b = pd.DataFrame(boots)
        per_box_boot[area_id] = b
        lo, hi = np.nanpercentile(b["completeness"], [5, 95])
        c = point["completeness"]
        ctl_ok = len(ctl) > 0 and (ctl["pv"] == "yes").mean() >= 0.75
        status = ("imagery_unfit" if not ctl_ok else "near_complete" if c >= 0.9 and lo >= 0.8
                  else "incomplete" if hi < 0.8 else "undecided")
        row.update({"missed_pv_roofs": round(point["missed"], 1),
                    "completeness": round(float(c), 4),
                    "completeness_ci90": [round(float(lo), 4), round(float(hi), 4)],
                    "status": status})
        rows.append(row)
    res = pd.DataFrame(rows)

    # Level per band, pooled over boxes with a complete review: boxes x within-box bootstrap.
    levels = {}
    for band in ("lower", "upper"):
        ids = [a for a in per_box_boot if stats.loc[a, "band"] == band]
        if not ids:
            continue
        levels[band] = {}
        for c in SIZE_CLASSES:
            sp = np.array([stats.loc[a, f"sum_p_{c}"] for a in ids])
            mp = np.array([stats.loc[a, f"n_mapped_roofs_{c}"] for a in ids])
            pts = np.array([box_estimate(strata[strata.area_id == a],
                                         key[(key.area_id == a) & (key.kind == "unmapped")
                                             & key.pv.isin(["yes", "no"])],
                                         stats.loc[a])[f"missed_{c}"] for a in ids])
            bt = np.vstack([per_box_boot[a][f"missed_{c}"].to_numpy() for a in ids])  # boxes x B
            true_pt = mp + pts
            level = sp.sum() / true_pt.sum() if true_pt.sum() else np.inf
            draws = []
            for j in range(N_BOOT):
                pick = rng.integers(0, len(ids), len(ids))
                t = (mp[pick] + bt[pick, j]).sum()
                draws.append(sp[pick].sum() / t if t else np.nan)
            ref = design["reference"][band][c]["level_count"]
            lo, hi = np.nanpercentile(draws, [5, 95])
            levels[band][c] = {"boxes": len(ids), "pv_roofs": round(float(true_pt.sum()), 1),
                               "sum_p": round(float(sp.sum()), 2), "level_count": round(level, 4),
                               "level_count_ci90": [round(float(lo), 4), round(float(hi), 4)],
                               "reference_level_count": ref,
                               "f": round(ref / level, 4) if level else None,
                               "f_ci90": [round(float(ref / hi), 4), round(float(ref / lo), 4)]
                               if lo and hi else None}
    res.to_csv(out / "boxes_result.csv", index=False)
    result = {"rule": design["rule"], "n_drawn": int(len(key)),
              "n_reviewed": int(key["pv"].notna().sum()),
              "boxes": res.to_dict(orient="records"), "level_by_band": levels}
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    with pd.option_context("display.width", 200):
        print(res.to_string(index=False))
    print(json.dumps(levels, indent=1))
    print(f"wrote {out / 'result.json'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("draw", "analyze"):
        p = sub.add_parser(name)
        p.add_argument("--aoi", default="pakistan")
        p.add_argument("--out-dir", type=Path, default=None,
                       help="default results/<aoi>_osm_sweep_review/")
    d = sub.choices["draw"]
    d.add_argument("--osm-solar", type=Path, default=None,
                   help="national OSM solar pull (default data/labels/<aoi>_overpass_solar.parquet)")
    d.add_argument("--roofclf-dir", type=Path, default=None,
                   help="national scoring (default data/roofclf_national_with_sppi/<aoi>/prob)")
    d.add_argument("--model-dir", type=Path, default=Path("data/roofclf"))
    d.add_argument("--pricing-summary", type=Path, default=None,
                   help="sub400_central_summary.json (default data/roofclf_national_with_sppi/<aoi>/density/)")
    d.add_argument("--grid", type=Path, default=None,
                   help="density grid (default data/predictions/<aoi>/density/grid.geoparquet)")
    d.add_argument("--cell-density", type=Path, default=Path("data/roofclf/national_cell_density.parquet"))
    d.add_argument("--labels-dir", type=Path, default=Path("data/labels"))
    d.add_argument("--block-deg", type=float, default=0.01, help="box size in degrees")
    d.add_argument("--min-mapped", type=int, default=40,
                   help="mapped non-ground PV polygons for a box to count as dense")
    d.add_argument("--n-areas", type=int, default=12, help="boxes to draw, split across the bands")
    d.add_argument("--areas", nargs="+", default=None, help="explicit box ids instead of a draw")
    d.add_argument("--n-per-area", type=int, default=40, help="unmapped roofs per box")
    d.add_argument("--n-controls", type=int, default=4, help="blind mapped PV roofs per box")
    d.add_argument("--min-per-stratum", type=int, default=2)
    d.add_argument("--score-edges", default="0,0.01,0.02,0.05,0.1,THR,0.5,1")
    d.add_argument("--window-start", required=True,
                   help="composite window start the imagery gate measures against")
    d.add_argument("--max-imagery-lag-months", type=int, default=12)
    d.add_argument("--seed", type=int, default=DEFAULT_SEED)
    a = sub.choices["analyze"]
    a.add_argument("--verdicts", type=Path, nargs="+", required=True,
                   help="JOSM-saved .osm, .geojson or the filled review_sheet.csv")
    args = ap.parse_args()
    args.out_dir = args.out_dir or Path("results") / f"{args.aoi}_osm_sweep_review"
    if args.cmd == "draw":
        aoi = args.aoi
        args.osm_solar = args.osm_solar or Path(f"data/labels/{aoi}_overpass_solar.parquet")
        args.roofclf_dir = args.roofclf_dir or Path(f"data/roofclf_national_with_sppi/{aoi}/prob")
        args.pricing_summary = args.pricing_summary or Path(
            f"data/roofclf_national_with_sppi/{aoi}/density/sub400_central_summary.json")
        args.grid = args.grid or Path(f"data/predictions/{aoi}/density/grid.geoparquet")
        return draw(args)
    return analyze(args)


if __name__ == "__main__":
    sys.exit(main())

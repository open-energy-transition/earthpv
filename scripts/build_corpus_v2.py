"""Pool every country's segmentation chips with their label defects treated (corpus v2, v23).

v18 pooled every country's chips as they were and lost 10 points of rooftop recall at matched
precision. The label audit (`scripts/label_audit.py`, docs/experiments.md) found why for two
of its largest sources: Vietnam's chips hold about 10 unmapped PV roofs per mapped rooftop
array and Germany's national chips put 83% of registered rooftop units of 72 kWp or more on
background pixels, so pooling taught rooftop PV as "not PV". This builds the same sources
with three treatments, on TRAINING rows only (every val split is untouched, so every
holdout still scores against the labels it always did):

    footprints  every VIDA building footprint pixel (by centre) that is background becomes
                ignore (-1), in the sources where unmapped roof PV is common relative to
                mapped rooftop arrays: 0.5 or more per mapped rooftop array in the audit, or,
                without a holdout rooftop share, 5 or more per 100 chips at a PV share of
                decided crops of 0.5 or more (FOOTPRINT_SOURCES). Sources with clean roofs
                keep them as negatives: France, South Africa, Pakistan, Poland, and Morocco,
                whose unlabelled roof blobs are mostly skylight roofs, a false-positive class.
    register    Germany: a disc around every geolocated MaStR unit of 30 kWp or more becomes
                ignore where it is background: 30 m for a rooftop unit (address geocoding),
                and for any other unit the radius of its land at 0.05 kWp/m2 plus 30 m, at
                most 400 m.
    thermal     solar-thermal elements of 400 m2 or more (`drop_solar_thermal.py`'s rule, by
                OSM id) become ignore, label and background alike, in every country not
                filtered before its chips were cut (South Africa, Morocco and Poland were).

Sampling replaces repetition: each source's training rows carry `weight` = n^-0.5 (n its own
training chips), so a source's share of the draws is proportional to sqrt(n), and the config
sets `data.samples_per_epoch`. Egypt's OSM hard negatives (pools, wastewater) are one more
source. Rows within `--guard-km` of another source's val chip become `buffer`, as in v18.

    pixi run python scripts/build_corpus_v2.py thermal          # Overpass, by id
    pixi run python scripts/build_corpus_v2.py masks --source vietnam   # one per source
    pixi run python scripts/build_corpus_v2.py merge
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

log = logging.getLogger("corpus_v2")

WORK = Path("/home/tobi/earthpv_data/corpus_v2")  # masks and caches (aidisc is the constraint)
OUT = REPO / "data/chips/combined_pooled_v23/index.parquet"
V16 = "data/chips/combined_pakistan_v16/index.parquet"
# source -> (chip index, row filter on `aoi` or None, VIDA/OSM country)
SOURCES = {
    "france": (V16, "france", "FRA"),
    "south_africa": (V16, "south_africa", "ZAF"),
    "germany": (V16, "germany", "DEU"),
    "gujarat": (V16, "gujarat", "IND"),
    "pakistan_fresh": (V16, "pakistan_fresh", "PAK"),
    "punjab": (V16, "punjab", "PAK"),
    "germany_national": ("data/chips/germany_national/germany/index.parquet", None, "DEU"),
    "poland": ("data/chips/poland/index.parquet", None, "POL"),
    "india": ("data/chips/india/index.parquet", None, "IND"),
    "vietnam": ("data/chips/vietnam/index.parquet", None, "VNM"),
    "yemen": ("data/chips/yemen/index.parquet", None, "YEM"),
    "nigeria": ("data/chips/nigeria/index.parquet", None, "NGA"),
    "egypt": ("data/chips/egypt/index.parquet", None, "EGY"),
    "egypt_hard_neg": ("data/chips/egypt_hard_neg/index.parquet", None, "EGY"),
    "morocco": ("data/chips/morocco/index.parquet", None, "MAR"),
    "zambia": ("data/chips/zambia/index.parquet", None, "ZMB"),
    "namibia": ("data/chips/namibia/index.parquet", None, "NAM"),
}
# results/label_audit/unmapped_roof_estimate.csv (2026-10-30): unmapped roof PV per mapped
# rooftop array Vietnam 10.5, Germany national 1.29, Germany 0.66, India 0.50; Gujarat 13.1
# and Nigeria 7.8 per 100 chips at PV shares 0.56 and 0.9.
FOOTPRINT_SOURCES = {"vietnam", "germany_national", "germany", "india", "gujarat", "nigeria"}
REGISTER_SOURCES = {"germany", "germany_national"}
# One OSM pull per country to find its thermal elements; their outlines apply to every chip
# set of that country. ZAF, MAR and POL were filtered before chipping.
THERMAL_PULLS = {  # the countries whose chips wait on it first, France (the largest) last
    "VNM": "data/labels/vietnam_overpass_solar.parquet",
    "DEU": "/home/tobi/earthpv_data/pooled_v18/labels_germany/germany_overpass_solar.parquet",
    "IND": "data/labels/india_overpass_solar.parquet",
    "NGA": "data/labels/nigeria_overpass_solar_FROZEN_20260915_eval.parquet",
    "PAK": "data/labels/pakistan_overpass_solar.parquet",
    "ZMB": "data/labels/zambia_overpass_solar_20260915screened.parquet",
    "EGY": "data/labels/egypt_overpass_solar.parquet",
    "YEM": "data/labels/yemen_overpass_solar.parquet",
    "NAM": "data/labels/namibia_overpass_solar.parquet",
    "FRA": "data/labels/france_overpass_solar.parquet",
}
MIN_LABEL_M2 = 400.0  # smaller labels already train as ignore (chips.MIN_PV_AREA)
MASTR_CUTOFF = "2025-09-30"  # end of the national German compose window; ignore is safe
ROOF_DISC_M = 30.0
LAND_KWP_M2 = 0.05
MAX_DISC_M = 400.0
HALF_CHIP_M = 1120.0
BLOCK_DEG = 0.5  # footprints are fetched per block of chips, never for a whole source


def _source_rows(name: str) -> pd.DataFrame:
    path, aoi, iso3 = SOURCES[name]
    d = pd.read_parquet(REPO / path)
    if aoi is not None:
        d = d[d["aoi"] == aoi]
    d = d.drop_duplicates("chip_id").copy()  # v16 repeats some sources
    d["source"], d["iso3"] = name, iso3
    return d.reset_index(drop=True)


def _box(lon: float, lat: float, m: float):
    from shapely.geometry import box

    dlat = m / 110_574.0
    dlon = m / (111_320.0 * np.cos(np.radians(lat)))
    return box(lon - dlon, lat - dlat, lon + dlon, lat + dlat)


# ------------------------------------------------------------------------------- thermal

def cmd_thermal(a) -> None:
    from drop_solar_thermal import thermal_ids_by_id

    from earthpv.labels import geodesic_area_m2

    WORK.mkdir(parents=True, exist_ok=True)
    for iso3, path in THERMAL_PULLS.items():
        out = WORK / f"thermal_{iso3}.parquet"
        if out.exists() and not a.force:
            log.info("%s: done", iso3)
            continue
        d = gpd.read_parquet(path)
        d = d[d.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
        d["area_m2"] = [geodesic_area_m2(g) for g in d.geometry]
        d = d[d.area_m2 >= MIN_LABEL_M2].copy()
        # Germany's pull carries bare numeric ids from the sibling project: its outlines are
        # ways (a relation among them is missed, not misread).
        d["id"] = [s if str(s).startswith("osm-") else f"osm-way/{s}" for s in d["id"]]
        t0 = time.time()
        try:
            th = thermal_ids_by_id(d["id"].tolist())
        except RuntimeError as e:  # every Overpass mirror failed, four times per batch
            (WORK / f"thermal_{iso3}.failed").write_text(f"{time.strftime('%F %T')} {e}\n")
            log.warning("%s: thermal lookup failed (%s); its chips keep their thermal labels",
                        iso3, e)
            continue
        keep = d[d["id"].isin(th)][["id", "area_m2", "geometry"]]
        keep.to_parquet(out)
        log.info("%s: %d of %d polygons >= %.0f m2 are solar thermal, %.0f m2 in all (%.0f s)",
                 iso3, len(keep), len(d), MIN_LABEL_M2, keep.area_m2.sum(), time.time() - t0)


# --------------------------------------------------------------------------------- masks

def _register_discs() -> gpd.GeoDataFrame:
    from label_audit import MASTR_DB

    from earthpv.chips import mastr_register_points

    return mastr_register_points(MASTR_DB, cutoff=MASTR_CUTOFF, min_kwp=30.0)


def cmd_masks(a) -> None:
    import rasterio
    import rasterio.features

    from earthpv import overture
    from earthpv.buildings import fetch_vida_near

    name = a.source
    if (WORK / f"rows_{name}.parquet").exists() and not a.force:
        log.info("%s: done", name)
        return
    d = _source_rows(name)
    iso3 = SOURCES[name][2]
    train = d[d.split == "train"].copy()
    th_path = WORK / f"thermal_{iso3}.parquet"
    thermal = gpd.read_parquet(th_path) if th_path.exists() else None
    if iso3 in THERMAL_PULLS and thermal is None:
        if not th_path.with_suffix(".failed").exists():
            raise SystemExit(f"{name}: run `thermal` first ({th_path} missing)")
        log.warning("%s: %s's thermal lookup failed; thermal labels stay", name, iso3)
    feet = name in FOOTPRINT_SOURCES
    discs = _register_discs() if name in REGISTER_SOURCES else None
    if not (feet or discs is not None or (thermal is not None and len(thermal))):
        log.info("%s: no treatment", name)
    out_dir = WORK / "masks" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    con = overture.connect() if feet else None

    train["block"] = list(zip(np.floor(train.lat / BLOCK_DEG), np.floor(train.lon / BLOCK_DEG)))
    rows = []
    t0 = time.time()
    for bi, (_, blk) in enumerate(train.groupby("block", sort=True)):
        boxes = gpd.GeoSeries([_box(lo, la, HALF_CHIP_M + 100) for lo, la in
                               zip(blk.lon, blk.lat)], crs="EPSG:4326")
        bld = (fetch_vida_near(boxes, iso3, buffer_m=0.0, con=con, progress=False)
               if feet else None)
        for r, geo in zip(blk.itertuples(index=False), boxes):
            new_path = out_dir / f"{r.chip_id}.tif"
            with rasterio.open(REPO / r.mask) as src:
                mask = src.read(1)
                profile, t, crs = src.profile, src.transform, src.crs
            m = mask.copy()
            stat = dict(chip_id=r.chip_id, roof_px=0, disc_px=0, thermal_px=0,
                        thermal_label_px=0)
            if bld is not None and len(bld):
                b = bld.iloc[bld.sindex.query(geo, predicate="intersects")]
                if len(b):
                    roof = rasterio.features.rasterize(
                        [(g, 1) for g in b.to_crs(crs).geometry], out_shape=m.shape,
                        transform=t, dtype="uint8").astype(bool) & (m == 0)
                    m[roof] = -1
                    stat["roof_px"] = int(roof.sum())
            if discs is not None:
                u = discs.iloc[discs.sindex.query(geo.buffer(MAX_DISC_M / 70_000),
                                                  predicate="intersects")]
                if len(u):
                    um = u.to_crs(crs)
                    disc = rasterio.features.rasterize(
                        [(p.buffer(rad), 1) for p, rad in zip(um.geometry, um.radius_m)],
                        out_shape=m.shape, transform=t, dtype="uint8").astype(bool) & (m == 0)
                    m[disc] = -1
                    stat["disc_px"] = int(disc.sum())
            if thermal is not None and len(thermal):
                tt = thermal.iloc[thermal.sindex.query(geo, predicate="intersects")]
                if len(tt):
                    th = rasterio.features.rasterize(
                        [(g, 1) for g in tt.to_crs(crs).geometry], out_shape=m.shape,
                        transform=t, all_touched=True, dtype="uint8").astype(bool) & (m != -1)
                    stat["thermal_label_px"] = int((th & (m == 1)).sum())
                    m[th] = -1
                    stat["thermal_px"] = int(th.sum())
            changed = bool((m != mask).any())
            if changed and not new_path.exists():
                tmp = new_path.with_suffix(".tmp.tif")
                with rasterio.open(tmp, "w", **profile) as dst:
                    dst.write(m, 1)
                tmp.rename(new_path)
            stat.update(changed=changed, mask=str(new_path) if changed else r.mask,
                        label_px=int((mask == 1).sum()), px=int(mask.size))
            rows.append(stat)
        if (bi + 1) % 10 == 0:
            log.info("%s: %d/%d chips (%.0f s)", name, len(rows), len(train), time.time() - t0)
    s = pd.DataFrame(rows)
    s.to_parquet(WORK / f"rows_{name}.parquet")
    log.info("%s: %d train chips, %d rewritten; ignore added: roofs %.2f%%, register %.2f%%, "
             "thermal %.3f%% of pixels (%d label pixels) in %.0f s", name, len(s),
             int(s.changed.sum()), 100 * s.roof_px.sum() / max(s.px.sum(), 1),
             100 * s.disc_px.sum() / max(s.px.sum(), 1),
             100 * s.thermal_px.sum() / max(s.px.sum(), 1), int(s.thermal_label_px.sum()),
             time.time() - t0)


# --------------------------------------------------------------------------------- merge

def _xy_km(df: pd.DataFrame) -> np.ndarray:
    lat = np.radians(df.lat.to_numpy())
    return np.column_stack([df.lon.to_numpy() * 111.32 * np.cos(lat), df.lat.to_numpy() * 110.57])


def cmd_merge(a) -> None:
    from scipy.spatial import cKDTree

    frames, plan = [], {}
    for name in SOURCES:
        d = _source_rows(name)
        rp = WORK / f"rows_{name}.parquet"
        if not rp.exists():
            raise SystemExit(f"{name}: run `masks --source {name}` first")
        r = pd.read_parquet(rp).set_index("chip_id")
        tr = d.split == "train"
        if set(d.loc[tr, "chip_id"]) != set(r.index):
            raise SystemExit(f"{name}: rows_{name}.parquet does not match its train chips")
        # Rewritten masks are built on /home (a spinning disk) and copied next to the index
        # on the NVMe drive (~17 KB each): the datamodule drops every chip from the page
        # cache after reading it, so each draw would otherwise be a seek.
        new = r.loc[d.loc[tr, "chip_id"], "mask"]
        local = []
        for cid, m in new.items():
            if Path(m).is_absolute():
                dst = OUT.parent / "masks" / name / Path(m).name
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(m, dst)
                m = str(dst.relative_to(REPO))
            local.append(m)
        d.loc[tr, "mask"] = local
        d["aoi"] = name
        frames.append(d)
        plan[name] = dict(path=SOURCES[name][0], chips=len(d), train=int(tr.sum()),
                          val=int((d.split == "val").sum()), rewritten=int(r.changed.sum()),
                          ignore_roof_px=int(r.roof_px.sum()), ignore_disc_px=int(r.disc_px.sum()),
                          ignore_thermal_px=int(r.thermal_px.sum()),
                          thermal_label_px=int(r.thermal_label_px.sum()),
                          label_px=int(r.label_px.sum()), px=int(r.px.sum()))
    out = pd.concat(frames, ignore_index=True)
    missing = [p for p in pd.unique(pd.concat([out["image"], out["mask"]]))
               if not (Path(p) if Path(p).is_absolute() else REPO / p).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} chip files missing, e.g. {missing[:3]}")

    # Cross-source leak guard, as v18's.
    val = out[out.split == "val"]
    guarded = {}
    for src in out.source.unique():
        other = val[val.source != src]
        mine = (out.source == src) & (out.split == "train")
        if other.empty or not mine.any():
            continue
        dist, _ = cKDTree(_xy_km(other)).query(_xy_km(out[mine]), k=1)
        hit = out.index[mine][dist < a.guard_km]
        out.loc[hit, "split"] = "buffer"
        if len(hit):
            guarded[src] = int(len(hit))

    tr = out.split == "train"
    n = out[tr].groupby("source").size()
    out["weight"] = 0.0
    out.loc[tr, "weight"] = out.loc[tr, "source"].map(n ** -0.5).to_numpy()
    share = (n ** 0.5) / (n ** 0.5).sum()
    for name in plan:
        plan[name]["train_after_guard"] = int(n.get(name, 0))
        plan[name]["draw_share"] = round(float(share.get(name, 0.0)), 4)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(OUT)
    summary = dict(plan=plan, guard_km=a.guard_km, guarded_train_rows=guarded, rows=len(out),
                   train=int(tr.sum()), val=int((out.split == "val").sum()),
                   footprint_sources=sorted(FOOTPRINT_SOURCES),
                   register_sources=sorted(REGISTER_SOURCES))
    OUT.with_name("corpus.json").write_text(json.dumps(summary, indent=1))
    print(pd.DataFrame(plan).T[["train_after_guard", "draw_share", "rewritten", "ignore_roof_px",
                                "ignore_disc_px", "ignore_thermal_px", "thermal_label_px",
                                "label_px"]].to_string())
    print(f"-> {OUT}: {len(out)} rows, {int(tr.sum())} train")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("thermal")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("masks")
    p.add_argument("--source", required=True, choices=sorted(SOURCES))
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("merge")
    p.add_argument("--guard-km", type=float, default=12.0)
    a = ap.parse_args()
    {"thermal": cmd_thermal, "masks": cmd_masks, "merge": cmd_merge}[a.cmd](a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Date PV installations from their Sentinel-2 history, and test whether many looks at one
installation detect it better than one.

Per target (a mapped installation, a PV-free control or a model candidate), every clear
scene gives the mean of each band inside the polygon against the median of its 10-40 m ring.
A darkening step in that contrast dates the installation; averaging the contrast over many
scenes is the detection test. Generalises the Yemen per-target series
(results/yemen_agripv_testground/scripts/timeseries.py) to sites anywhere in an AOI: scene
windows are cached per site so the features can be iterated without refetching.

  sample  pick sites (dense windows of mapped installations over --min-m2, the model's
          holdout, areas mapped after the July pull, Rule-1 quadrats) and their targets:
          mapped installations, PV-free large roofs, displaced ground controls and model
          candidates far from any mapped PV
  fetch   per site, one window per clear scene (up to 2 a month) from Planetary Computer,
          one MGRS tile per site, duplicates of one acquisition reduced to the newest
          processing baseline; cached per date, resumable
  series  per target per scene: inside mean and ring median per band, cloud-gated on the ring

Outputs under data/pv_onset/<aoi>/ (-> /home).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
os.environ.setdefault("GDAL_HTTP_MULTIRANGE", "YES")
os.environ.setdefault("GDAL_INGESTED_BYTES_AT_OPEN", "65536")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "3")
os.environ.setdefault("GDAL_HTTP_TIMEOUT", "120")

import geopandas as gpd  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import box, shape  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import labels  # noqa: E402

ROOT = Path("data/pv_onset")
OSM_PULL = {"pakistan": Path("data/labels/pakistan_overpass_solar.parquet")}
VIDA = {"pakistan": Path("data/predictions/pakistan/buildings/pakistan_vida.parquet")}
CANDIDATES = {"pakistan": Path("data/predictions/pakistan/candidates.parquet")}
GRID = {"pakistan": Path("data/predictions/pakistan/density/grid.geoparquet")}
HOLDOUT_CELLS = {"pakistan": ["0106_0064", "0107_0065", "0108_0065"]}   # v16's val_tiles
QUADRATS = {"pakistan": ["sundar_calib_4p34km2", "site_karachi_calib_4p14km2"]}
# The pull the pre-v16 model's chips came from; a feature first created after it is unseen.
PREV_PULL_DATE = {"pakistan": "2026-07-18"}

WIN_DEG = 0.03            # site window (~3 km: one or two 512 px COG blocks per band)
SPACING_DEG = 0.3         # between dense-window sites of one kind
N_ROOF_SITES, N_GROUND_SITES, N_NEW_SITES = 6, 5, 2
CAP_POS, CAP_ROOF_NEG, CAP_LEAD = 30, 30, 20   # per site (positives per placement)
PV_CLEAR_M = 30.0         # a control lies this far from any mapped PV
LEAD_DIST_M = 100.0       # a candidate this far from mapped PV is a new lead (export's rule)

BANDS = ["B04", "B08", "B11", "SCL"]   # panels darken red and NIR; SWIR barely moves
BANDS_20M = {"B11", "SCL"}
START, END = "2016-01-01", "2026-10-28"
MAX_CC = 40
PER_MONTH = 1
DENSE_FROM, PER_MONTH_DENSE = "2024-11-01", 2   # more looks in the last 24 months
CLOUDY_SCL = [0, 1, 3, 8, 9, 10, 11]   # nodata, defective, shadow, cloud, cirrus, snow


def _out(aoi: str) -> Path:
    return ROOT / aoi


# --------------------------------------------------------------------------- sample

def _osm(aoi: str) -> gpd.GeoDataFrame:
    osm = gpd.read_parquet(OSM_PULL[aoi])
    osm["ts"] = pd.to_datetime(osm["osm_timestamp"], utc=True)
    return osm


def _clusters(osm: gpd.GeoDataFrame, min_m2: float, prev_pull: str) -> gpd.GeoDataFrame:
    """Mapped installations over `min_m2`, nested/overlapping ways dissolved, each with the
    earliest and latest edit time of its parts (upper bounds on when panels existed)."""
    poly = osm[osm.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
               & osm.placement.isin(["rooftop", "ground"])].copy()
    d = labels.dissolve_overlapping(poly, group_col="placement")
    d = d[d.area_m2 > min_m2].reset_index(drop=True)
    d["cid"] = np.arange(len(d))
    j = gpd.sjoin(poly[["placement", "ts", "osm_version", "id", "geometry"]],
                  d[["cid", "placement", "geometry"]], predicate="intersects")
    j = j[j.placement_left == j.placement_right]
    cut = pd.Timestamp(prev_pull, tz="UTC")
    agg = j.groupby("cid").agg(ts_min=("ts", "min"), ts_max=("ts", "max"),
                               n_parts=("id", "size"),
                               all_new=("ts", lambda s: bool((s > cut).all())),
                               all_v1=("osm_version", lambda s: bool((s == 1).all())))
    d = d.join(agg, on="cid")
    d["new_since_prev"] = d.all_new & d.all_v1
    return d


def _pick_dense(counts: pd.DataFrame, col: str, n: int, taken: list) -> list:
    out = []
    for _, r in counts.sort_values(col, ascending=False).iterrows():
        if len(out) == n or r[col] == 0:
            break
        c = (r.wx * WIN_DEG + WIN_DEG / 2, r.wy * WIN_DEG + WIN_DEG / 2)
        if all(max(abs(c[0] - t[0]), abs(c[1] - t[1])) >= SPACING_DEG for t in out):
            b = (r.wx * WIN_DEG, r.wy * WIN_DEG, (r.wx + 1) * WIN_DEG, (r.wy + 1) * WIN_DEG)
            if not any(box(*b).intersects(box(*t2)) for t2 in taken):
                out.append(c)
                taken.append(b)
    return out


def cmd_sample(a) -> None:
    aoi, out = a.aoi, _out(a.aoi)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    osm = _osm(aoi)
    cl = _clusters(osm, a.min_m2, PREV_PULL_DATE[aoi])
    print(f"{len(cl)} mapped installations > {a.min_m2:.0f} m2:", cl.placement.value_counts().to_dict(),
          f"new since {PREV_PULL_DATE[aoi]}: {int(cl.new_since_prev.sum())}", flush=True)
    cen = cl.geometry.representative_point()
    cl["wx"], cl["wy"] = np.floor(cen.x / WIN_DEG).astype(int), np.floor(cen.y / WIN_DEG).astype(int)
    counts = cl.groupby(["wx", "wy"]).agg(
        roof=("placement", lambda s: int((s == "rooftop").sum())),
        ground=("placement", lambda s: int((s == "ground").sum())),
        new=("new_since_prev", "sum")).reset_index()

    sites: list[dict] = []
    taken: list[tuple] = []
    # Rule-1 quadrats first: their PV-free roofs are clean negatives.
    for stem in QUADRATS[aoi]:
        q = gpd.read_file(Path("data/labels") / f"{stem}_boundary.geojson").to_crs(4326)
        c = q.union_all().centroid
        b = (c.x - WIN_DEG / 2, c.y - WIN_DEG / 2, c.x + WIN_DEG / 2, c.y + WIN_DEG / 2)
        sites.append({"site": f"quadrat_{stem.split('_calib')[0]}", "why": "rule1_quadrat", "bbox": b})
        taken.append(b)
    # The model's holdout: the densest window inside v16's val cells.
    grid = gpd.read_parquet(GRID[aoi])
    hold = grid[grid.cell.isin(HOLDOUT_CELLS[aoi])].union_all()
    wc = counts.assign(geometry=[box(r.wx * WIN_DEG, r.wy * WIN_DEG, (r.wx + 1) * WIN_DEG,
                                     (r.wy + 1) * WIN_DEG) for r in counts.itertuples()])
    wc["tot"] = wc.roof + wc.ground
    inh = wc[[g.centroid.within(hold) for g in wc.geometry]].sort_values("tot", ascending=False)
    if len(inh):
        r = inh.iloc[0]
        b = r.geometry.bounds
        sites.append({"site": "holdout", "why": "model_holdout", "bbox": b})
        taken.append(b)
    for why, col, n in (("dense_rooftop", "roof", N_ROOF_SITES), ("dense_ground", "ground", N_GROUND_SITES),
                        ("mapped_after_prev_pull", "new", N_NEW_SITES)):
        for k, c in enumerate(_pick_dense(counts, col, n, taken)):
            b = (c[0] - WIN_DEG / 2, c[1] - WIN_DEG / 2, c[0] + WIN_DEG / 2, c[1] + WIN_DEG / 2)
            sites.append({"site": f"{col}{k + 1}", "why": why, "bbox": b})

    vida_all = _vida_large(aoi, a.min_m2, [s["bbox"] for s in sites])
    cand = gpd.read_parquet(CANDIDATES[aoi])
    cand = cand[(cand.geometry_source == "model") & (cand.area_m2 > a.min_m2)]
    rule1 = _rule1_union(aoi)

    targets = []
    used_cid: set = set()
    for s in sites:
        sb = box(*s["bbox"])
        utm = gpd.GeoSeries([sb], crs=4326).estimate_utm_crs()
        sbu = gpd.GeoSeries([sb], crs=4326).to_crs(utm).iloc[0]
        pv_u = osm[osm.intersects(sb.buffer(0.01))].to_crs(utm)
        pv_block = pv_u.geometry.buffer(PV_CLEAR_M).union_all() if len(pv_u) else shapely.Polygon()
        pv_lead = pv_u.geometry.buffer(LEAD_DIST_M).union_all() if len(pv_u) else shapely.Polygon()
        inside = cl[cl.geometry.representative_point().within(sb) & ~cl.cid.isin(used_cid)]
        pos = []
        for pl in ("rooftop", "ground"):
            p = inside[inside.placement == pl]
            if len(p) > CAP_POS:
                p = p.sample(CAP_POS, random_state=int(rng.integers(1 << 31)))
            pos.append(p)
        pos = pd.concat(pos)
        used_cid.update(pos.cid)
        pos_u = pos.to_crs(utm)
        for r, gu in zip(pos.itertuples(), pos_u.geometry):
            targets.append({"site": s["site"], "kind": "mapped", "placement": r.placement,
                            "key": f"osm{r.cid}", "osm_id": r.id, "area_m2": r.area_m2,
                            "ts_min": r.ts_min, "ts_max": r.ts_max, "n_parts": r.n_parts,
                            "new_since_prev": bool(r.new_since_prev), "geometry_utm": gu, "utm": utm})
        # PV-free large roofs.
        v = vida_all[vida_all.geometry.representative_point().within(sb)]
        if len(v):
            vu = v.to_crs(utm)
            ok = ~vu.geometry.intersects(pv_block)
            vu = vu[ok.to_numpy()]
            if len(vu) > CAP_ROOF_NEG:
                vu = vu.sample(CAP_ROOF_NEG, random_state=int(rng.integers(1 << 31)))
            for r in vu.itertuples():
                targets.append({"site": s["site"], "kind": "control", "placement": "rooftop",
                                "key": f"vida_{r.id}", "area_m2": r.area_m2, "geometry_utm": r.geometry,
                                "utm": utm})
        # Displaced copies of each ground installation, on land with no mapped PV near.
        occupied = shapely.union_all([t["geometry_utm"].buffer(10) for t in targets
                                      if t["site"] == s["site"]] or [shapely.Polygon()])
        for r, gu in zip(pos.itertuples(), pos_u.geometry):
            if r.placement != "ground":
                continue
            for _ in range(30):
                dist, ang = rng.uniform(150, 600), rng.uniform(0, 2 * np.pi)
                g2 = shapely.affinity.translate(gu, dist * np.cos(ang), dist * np.sin(ang))
                if sbu.contains(g2) and not g2.intersects(pv_block) and not g2.intersects(occupied):
                    targets.append({"site": s["site"], "kind": "control", "placement": "ground",
                                    "key": f"shift_osm{r.cid}", "area_m2": r.area_m2,
                                    "geometry_utm": g2, "utm": utm})
                    occupied = occupied.union(g2.buffer(10))
                    break
        # Model candidates far from any mapped PV: leads, unknown truth.
        c = cand[cand.geometry.representative_point().within(sb)]
        if len(c):
            cu = c.to_crs(utm)
            cu = cu[~cu.geometry.intersects(pv_lead).to_numpy()]
            if len(cu) > CAP_LEAD:
                cu = cu.sample(CAP_LEAD, random_state=int(rng.integers(1 << 31)))
            for i, r in zip(cu.index, cu.itertuples()):
                targets.append({"site": s["site"], "kind": "lead", "placement": r.placement,
                                "key": f"cand{i}", "area_m2": r.area_m2, "geometry_utm": r.geometry,
                                "utm": utm})

    rows = []
    for t in targets:
        g = gpd.GeoSeries([t.pop("geometry_utm")], crs=t.pop("utm")).to_crs(4326).iloc[0]
        rows.append({**t, "geometry": g})
    tg = gpd.GeoDataFrame(rows, crs=4326)
    tg["in_rule1"] = tg.geometry.representative_point().within(rule1)
    tg["tid"] = np.arange(len(tg))
    tg.to_parquet(out / "targets.parquet")
    st = pd.DataFrame(sites)
    st[["lon0", "lat0", "lon1", "lat1"]] = pd.DataFrame(st.bbox.tolist())
    st.drop(columns="bbox").to_csv(out / "sites.csv", index=False)
    print(st.drop(columns="bbox").to_string(index=False))
    print(pd.crosstab([tg.site], [tg.kind, tg.placement]).to_string())


def _vida_large(aoi: str, min_m2: float, bboxes: list) -> gpd.GeoDataFrame:
    import pyarrow.dataset as ds
    t = ds.dataset(VIDA[aoi]).to_table(columns=["id", "area_m2", "geometry"],
                                       filter=ds.field("area_m2") > min_m2).to_pandas()
    g = gpd.GeoDataFrame(t[["id", "area_m2"]], geometry=shapely.from_wkb(t.geometry), crs=4326)
    keep = np.zeros(len(g), bool)
    pts = g.geometry.representative_point()
    for b in bboxes:
        keep |= pts.within(box(*b)).to_numpy()
    return g[keep].reset_index(drop=True)


def _rule1_union(aoi: str):
    import yaml
    cfg = yaml.safe_load(Path(f"configs/atlas/{aoi}.yaml").read_text())
    stems = [b["stem"] for b in cfg.get("calibration_boxes", []) if b.get("status") == "rule1"]
    geoms = []
    for st in stems:
        p = Path("data/labels") / f"{st}_boundary.geojson"
        if p.exists():
            geoms.append(gpd.read_file(p).to_crs(4326).union_all())
    return shapely.union_all(geoms) if geoms else shapely.Polygon()


# --------------------------------------------------------------------------- fetch

def _catalog():
    import planetary_computer
    import pystac_client
    return pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1",
                                     modifier=planetary_computer.sign_inplace)


def _epsg(item) -> int:
    p = item.properties
    return int(p.get("proj:epsg") or str(p["proj:code"]).split(":")[1])


def _scenes(cat, bbox: tuple) -> tuple[list, str]:
    """Items of the one MGRS tile that covers the whole window most often, one per
    acquisition (newest processing baseline), up to PER_MONTH clearest per month."""
    wb = box(*bbox)
    # A short probe picks the tile; the full archive is then searched for that tile alone
    # (a bbox search over ten years returns every overlapping tile, page by page).
    probe = list(cat.search(collections=["sentinel-2-l2a"], bbox=list(bbox), datetime="2025-10-01/2026-01-31",
                            limit=1000).items())
    probe = [i for i in probe if shape(i.geometry).contains(wb)]
    if not probe:
        return [], ""
    tile = Counter(i.properties["s2:mgrs_tile"] for i in probe).most_common(1)[0][0]
    items = list(cat.search(collections=["sentinel-2-l2a"], bbox=list(bbox), datetime=f"{START}/{END}",
                            query={"eo:cloud_cover": {"lt": MAX_CC}, "s2:mgrs_tile": {"eq": tile}},
                            limit=1000).items())
    full = [i for i in items if shape(i.geometry).contains(wb)]
    best: dict = {}
    for i in full:
        k = i.datetime.strftime("%Y%m%dT%H%M")
        bl = float(i.properties.get("s2:processing_baseline", "0"))
        if k not in best or bl > best[k][0]:
            best[k] = (bl, i)
    df = pd.DataFrame([{"item": v[1], "date": v[1].datetime.date(), "baseline": v[0],
                        "cc": v[1].properties["eo:cloud_cover"]} for v in best.values()])
    df["month"] = pd.to_datetime(df.date).dt.to_period("M")
    df["cap"] = np.where(pd.to_datetime(df.date) >= pd.Timestamp(DENSE_FROM), PER_MONTH_DENSE, PER_MONTH)
    df["rank"] = df.sort_values("cc").groupby("month").cumcount()
    df = df[df["rank"] < df["cap"]].sort_values("date")
    return list(df["item"]), tile


def _read_item(item, bounds: tuple, out_path: Path, bands: list | None = None) -> str:
    import planetary_computer
    import rasterio
    from rasterio.windows import from_bounds
    arrs = {}
    for attempt in range(4):
        try:
            signed = planetary_computer.sign(item)
            for b in bands or BANDS:
                with rasterio.open(signed.assets[b].href) as src:
                    w = from_bounds(*bounds, src.transform).round_offsets().round_lengths()
                    arrs[b] = src.read(1, window=w)
            break
        except Exception as e:  # noqa: BLE001 -- network / expired token; retried
            if attempt == 3:
                return f"FAIL {item.id}: {e}"
            planetary_computer.sas.TOKEN_CACHE.clear() if hasattr(planetary_computer.sas, "TOKEN_CACHE") else None
            time.sleep(5 * (attempt + 1))
    tmp = out_path.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, **arrs)
    tmp.rename(out_path)
    return "ok"


def _fetch_site(cat, name: str, bbox: tuple, sd: Path, workers: int, bands: list | None = None) -> None:
    """One window's scenes, cached per date under `sd`; resumable."""
    (sd / "dates").mkdir(parents=True, exist_ok=True)
    meta_p = sd / "scenes.parquet"
    if meta_p.exists():
        sc = pd.read_parquet(meta_p)
    else:
        items, tile = _scenes(cat, bbox)
        if not items:
            print(name, "no tile covers the window", flush=True)
            return
        sc = pd.DataFrame([{"id": i.id, "date": str(i.datetime.date()), "tile": tile,
                            "baseline": float(i.properties.get("s2:processing_baseline", "0")),
                            "cc": i.properties["eo:cloud_cover"],
                            "orbit": i.properties.get("sat:relative_orbit"),
                            "epsg": _epsg(i), "item": json.dumps(i.to_dict())} for i in items])
        sc.to_parquet(meta_p)
    import pystac
    from pyproj import Transformer
    items = [pystac.Item.from_dict(json.loads(x)) for x in sc["item"]]
    epsg = int(sc.epsg.iloc[0])
    # Window in the tile's CRS, snapped to 60 m so the 10 m and 20 m grids nest exactly.
    tr = Transformer.from_crs(4326, epsg, always_xy=True)
    lon0, lat0, lon1, lat1 = bbox
    xs, ys = tr.transform([lon0, lon1, lon0, lon1], [lat0, lat0, lat1, lat1])
    x0, x1 = np.floor(min(xs) / 60) * 60, np.ceil(max(xs) / 60) * 60
    y0, y1 = np.floor(min(ys) / 60) * 60, np.ceil(max(ys) / 60) * 60
    bounds = (x0, y0, x1, y1)
    (sd / "window.json").write_text(json.dumps({"epsg": epsg, "bounds": bounds, "bands": bands or BANDS}))
    todo = [(i, sd / "dates" / f"{i.id}.npz") for i in items if not (sd / "dates" / f"{i.id}.npz").exists()]
    print(f"{name}: tile {sc.tile.iloc[0]}, {len(items)} scenes, {len(todo)} to fetch", flush=True)
    t0, done = time.time(), 0
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(_read_item, i, bounds, p, bands) for i, p in todo]
        for f in as_completed(futs):
            r = f.result()
            done += 1
            if r != "ok":
                print(r, flush=True)
            if done % 20 == 0 or done == len(todo):
                print(f"  {name} {done}/{len(todo)} {time.time() - t0:.0f}s", flush=True)


def cmd_fetch(a) -> None:
    out = _out(a.aoi)
    sites = pd.read_csv(out / "sites.csv")
    if a.site:
        sites = sites[sites.site.isin(a.site)]
    cat = _catalog()
    for s in sites.itertuples():
        _fetch_site(cat, s.site, (s.lon0, s.lat0, s.lon1, s.lat1), out / "cubes" / s.site, a.workers)


# --------------------------------------------------------------------------- series

def cmd_series(a) -> None:
    import rasterio.features as rfeat
    from rasterio.transform import from_origin
    out = _out(a.aoi)
    tg = gpd.read_parquet(out / "targets.parquet")
    osm = _osm(a.aoi)
    rows = []
    for site, tsite in tg.groupby("site"):
        sd = out / "cubes" / site
        if not (sd / "window.json").exists():
            continue
        w = json.loads((sd / "window.json").read_text())
        x0, y0, x1, y1 = w["bounds"]
        H, W = int(round((y1 - y0) / 10)), int(round((x1 - x0) / 10))
        tr = from_origin(x0, y1, 10, 10)
        tu = tsite.to_crs(w["epsg"])
        pv = osm[osm.intersects(box(*tsite.total_bounds).buffer(0.01))].to_crs(w["epsg"])
        occ_geoms = list(tu.geometry.buffer(10)) + list(pv.geometry.buffer(10))
        occupied = rfeat.rasterize(((g, 1) for g in occ_geoms), (H, W), transform=tr,
                                   all_touched=True).astype(bool)
        idx = []
        for g in tu.geometry:
            ins = rfeat.geometry_mask([g], (H, W), tr, invert=True)
            if not ins.any():
                ins = rfeat.geometry_mask([g], (H, W), tr, invert=True, all_touched=True)
            ring = rfeat.geometry_mask([g.buffer(40)], (H, W), tr, invert=True) & ~occupied
            idx.append((np.flatnonzero(ins), np.flatnonzero(ring)))
        sc = pd.read_parquet(sd / "scenes.parquet")
        for s in sc.itertuples():
            p = sd / "dates" / f"{s.id}.npz"
            if not p.exists():
                continue
            z = np.load(p)
            arr = {}
            for b in BANDS:
                v = z[b]
                if b in BANDS_20M:
                    v = np.repeat(np.repeat(v, 2, 0), 2, 1)
                arr[b] = v[:H, :W]
            if any(v.shape != (H, W) for v in arr.values()):
                continue
            scl = arr["SCL"].ravel()
            bad = np.isin(scl, CLOUDY_SCL)
            off = 1000.0 if s.baseline >= 4 else 0.0
            refl = {b: (arr[b].ravel().astype("float32") - off) / 10000 for b in BANDS if b != "SCL"}
            site_clear = 1 - bad.mean()
            for t, (ii, rr) in zip(tu.tid, idx):
                if len(ii) == 0 or len(rr) < 5:
                    continue
                ring_ok = rr[~bad[rr]]
                in_ok = ii[~np.isin(scl[ii], [0, 8, 9, 10])]
                if len(ring_ok) < 0.8 * len(rr) or len(in_ok) < max(1, 0.8 * len(ii)):
                    continue
                r = {"tid": int(t), "date": s.date, "orbit": s.orbit, "baseline": s.baseline,
                     "n_in": len(in_ok), "n_ring": len(ring_ok), "site_clear": round(float(site_clear), 3)}
                for b in refl:
                    r[f"in_{b}"] = float(refl[b][in_ok].mean())
                    r[f"ring_{b}"] = float(np.median(refl[b][ring_ok]))
                rows.append(r)
        print(site, len(rows), flush=True)
    pd.DataFrame(rows).to_parquet(out / "series.parquet")
    print("rows", len(rows))


# --------------------------------------------------------------------------- extras

PROB_DIRS = {"pakistan": {"p_v16": Path("data/predictions/pakistan/prob"),
                          "p_prev": Path("data/predictions/pakistan/prob_PRE_v16_20261026")}}
ESRI_METADATA = ("https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/"
                 "MapServer/4/query")


def _esri_capture(lon: float, lat: float, zoom: int = 18) -> str | None:
    """Esri World Imagery capture date at a point (propose_calibration_candidates.esri_capture)."""
    import urllib.parse
    import urllib.request
    from datetime import datetime, timezone
    q = urllib.parse.urlencode({
        "returnGeometry": "false", "geometry": f"{lon},{lat}", "inSR": 4326,
        "geometryType": "esriGeometryPoint", "f": "json",
        "outFields": "SRC_DATE2,MinMapLevel,MaxMapLevel"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{ESRI_METADATA}?{q}", timeout=30) as r:
                feats = json.load(r).get("features", [])
            for f in feats:
                at = f["attributes"]
                if at.get("MinMapLevel", 99) <= zoom <= at.get("MaxMapLevel", -1) and at.get("SRC_DATE2"):
                    return datetime.fromtimestamp(at["SRC_DATE2"] / 1000, timezone.utc).date().isoformat()
            return None
        except Exception:  # noqa: BLE001 -- network hiccup; retried, then unknown
            time.sleep(2 * (attempt + 1))
    return None


def cmd_extras(a) -> None:
    """Model probability inside each target (v16 and the model before it) and, for mapped
    installations and leads, the Esri capture date at the target."""
    import rasterio
    import rasterio.features as rfeat
    from rasterio.windows import from_bounds
    out = _out(a.aoi)
    tg = gpd.read_parquet(out / "targets.parquet")
    grid = gpd.read_parquet(GRID[a.aoi])[["cell", "geometry"]]
    pt = gpd.GeoDataFrame(tg[["tid"]], geometry=tg.geometry.representative_point(), crs=4326)
    cell = gpd.sjoin(pt, grid, predicate="within").drop_duplicates("tid").set_index("tid")["cell"]
    tg["cell"] = tg.tid.map(cell)
    for col, d in PROB_DIRS[a.aoi].items():
        mean, mx = np.full(len(tg), np.nan), np.full(len(tg), np.nan)
        for c, grp in tg.groupby("cell"):
            p = d / f"{c}.tif"
            if not p.exists():
                continue
            with rasterio.open(p) as src:
                gu = grp.to_crs(src.crs)
                for i, g in zip(grp.index, gu.geometry):
                    w = from_bounds(*g.buffer(20).bounds, src.transform).round_offsets().round_lengths()
                    arr = src.read(1, window=w, boundless=True, fill_value=0).astype("float32") / 255
                    trw = src.window_transform(w)
                    m = rfeat.geometry_mask([g], arr.shape, trw, invert=True)
                    if not m.any():
                        m = rfeat.geometry_mask([g], arr.shape, trw, invert=True, all_touched=True)
                    if m.any():
                        mean[i], mx[i] = arr[m].mean(), arr[m].max()
        tg[f"{col}_mean"], tg[f"{col}_max"] = mean, mx
        print(col, "covered", int(np.isfinite(mean).sum()), "of", len(tg), flush=True)
    need = tg.kind.isin(["mapped", "lead"])
    rp = tg.geometry.representative_point()
    with ThreadPoolExecutor(8) as ex:
        dates = list(ex.map(lambda xy: _esri_capture(*xy), [(p.x, p.y) for p in rp[need]]))
    tg["esri_date"] = None
    tg.loc[need, "esri_date"] = dates
    print("esri dates", sum(d is not None for d in dates), "of", int(need.sum()))
    tg.to_parquet(out / "targets.parquet")


# --------------------------------------------------------------------------- analyze

MODEL_END = {"pakistan": "2026-03-15"}       # end of the composite window the model saw
RECENT_FROM = "2024-04-01"                   # the averaging test's pool of looks


def _contrast(s: pd.DataFrame) -> pd.DataFrame:
    s = s.copy()
    for b in ("B04", "B08", "B11"):
        s[f"in_{b}"] = s[f"in_{b}"].clip(lower=1e-4)
        s[f"ring_{b}"] = s[f"ring_{b}"].clip(lower=1e-4)
    s["dR"] = s.in_B04 / s.ring_B04 - 1
    s["dN"] = s.in_B08 / s.ring_B08 - 1
    s["dS"] = s.in_B11 / s.ring_B11 - 1
    s["d"] = (s.dR + s.dN) / 2                      # panels darken red and NIR: negative
    s["p"] = np.log(s.in_B11 / s.in_B08) - np.log(s.ring_B11 / s.ring_B08)   # NIR down, SWIR flat
    s["dp"] = s.d - s.p                             # both read panels as negative
    s["date"] = pd.to_datetime(s.date)
    s["month"] = s.date.dt.to_period("M")
    return s


def changepoint(v: np.ndarray, min_seg: int = 4) -> dict:
    """Least-squares single change point restricted to a darkening (pre mean > post mean):
    the MLE of a one-step model. t = step / its standard error; `persist` = share of post
    values below the midpoint; [k_lo, k_hi] = break positions whose SSE is within a
    chi2(1) 95% bound of the best (an indicative interval)."""
    n = len(v)
    res = {"k": None, "step": np.nan, "t": 0.0, "persist": np.nan, "k_lo": None, "k_hi": None,
           "pre": np.nan, "post": np.nan}
    if n < 2 * min_seg:
        return res
    cs, cs2 = np.cumsum(v), np.cumsum(v * v)
    ks = np.arange(min_seg, n - min_seg + 1)
    a_mean = cs[ks - 1] / ks
    b_mean = (cs[-1] - cs[ks - 1]) / (n - ks)
    sse = (cs2[ks - 1] - ks * a_mean ** 2) + (cs2[-1] - cs2[ks - 1] - (n - ks) * b_mean ** 2)
    dark = a_mean > b_mean
    if not dark.any():
        return res
    sse_d = np.where(dark, sse, np.inf)
    j = int(np.argmin(sse_d))
    k = int(ks[j])
    var = sse[j] / max(n - 2, 1)
    step = a_mean[j] - b_mean[j]
    se = np.sqrt(var * (1 / k + 1 / (n - k))) + 1e-12
    ok = np.flatnonzero(dark & ((sse - sse[j]) / (var + 1e-12) < 3.84))
    mid = (a_mean[j] + b_mean[j]) / 2
    res.update(k=k, step=float(step), t=float(step / se), persist=float((v[k:] < mid).mean()),
               k_lo=int(ks[ok.min()]), k_hi=int(ks[ok.max()]), pre=float(a_mean[j]), post=float(b_mean[j]))
    return res


def _auc(pos: np.ndarray, neg: np.ndarray) -> float:
    from sklearn.metrics import roc_auc_score
    pos, neg = pos[np.isfinite(pos)], neg[np.isfinite(neg)]
    if len(pos) < 3 or len(neg) < 3:
        return np.nan
    return float(roc_auc_score(np.r_[np.ones(len(pos)), np.zeros(len(neg))], np.r_[pos, neg]))


def _recall_at(pos: np.ndarray, neg: np.ndarray, fpr: float = 0.05) -> float:
    pos, neg = pos[np.isfinite(pos)], neg[np.isfinite(neg)]
    if len(pos) < 3 or len(neg) < 3:
        return np.nan
    return float((pos > np.quantile(neg, 1 - fpr)).mean())


# Indices a step is dated on, each signed so that panels move it DOWN.
DATING_INDEX = {"d": ("d", 1.0), "p": ("p", -1.0), "dp": ("dp", 1.0)}


def _dating(tg: pd.DataFrame, s: pd.DataFrame, index: str = "d") -> pd.DataFrame:
    col, sign = DATING_INDEX[index]
    m = s.groupby(["tid", "month"])[[col]].median().reset_index()
    rows = []
    for tid, grp in m.groupby("tid"):
        grp = grp.sort_values("month")
        v = sign * grp[col].to_numpy()
        cp = changepoint(v)
        months = grp.month.to_numpy()
        r = {"tid": tid, "n_months": len(v), "first_month": str(months[0]), "last_month": str(months[-1]),
             "d_first12": float(np.median(v[:12])), "d_last12": float(np.median(v[-12:])),
             **{k: cp[k] for k in ("step", "t", "persist", "pre", "post")}}
        if cp["k"] is not None:
            r["onset"] = str(months[cp["k"]])
            r["onset_lo"], r["onset_hi"] = str(months[cp["k_lo"]]), str(months[cp["k_hi"]])
        rows.append(r)
    f = tg.merge(pd.DataFrame(rows), on="tid", how="left")
    # Thresholds from the PV-free controls of the same placement: a step must beat 95% of them.
    f["status"] = "no series"
    # Leads placed beside or away from buildings are judged against the ground controls.
    f["group"] = np.where(f.placement == "rooftop", "rooftop", "ground")
    for pl in ("rooftop", "ground"):
        c = f[(f.kind == "control") & (f.group == pl) & f.n_months.notna()]
        t_step, t_t = np.nanquantile(c.step, 0.95), np.nanquantile(c.t, 0.95)
        dark = np.nanquantile(c.d_first12, 0.05)
        sel = (f.group == pl) & f.n_months.notna()
        stepped = (f.step >= t_step) & (f.t >= t_t) & (f.persist >= 0.75)
        f.loc[sel, "status"] = np.where(stepped[sel], "appeared",
                                        np.where(f.loc[sel, "d_first12"] <= dark, "dark, step below threshold",
                                                 "no clear darkening"))
        f.loc[sel, "thr_step"], f.loc[sel, "thr_t"] = t_step, t_t
        print(f"{pl}: control-derived step >= {t_step:.3f}, t >= {t_t:.1f}, dark-from-start <= {dark:.3f}"
              f" ({len(c)} controls)")
    return f


def _looks(s: pd.DataFrame, tids, lo: str, hi: str, col: str) -> dict:
    w = s[(s.date >= lo) & (s.date <= hi)]
    return {t: g[col].to_numpy() for t, g in w.groupby("tid") if t in tids}


def _dating_summary(f: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Dated mapped installations checked against what bounds their date from above: the
    first OSM edit of any part (panels existed when mapped) and the Esri capture at the
    target where it predates that edit (the imagery it was most likely traced from)."""
    ma = f[(f.kind == "mapped") & (f.status == "appeared")].copy()
    ma["onset_p"] = pd.PeriodIndex(ma.onset, freq="M")
    ts_min = pd.to_datetime(ma.ts_min, utc=True).dt.tz_localize(None).dt.to_period("M")
    ts_max = pd.to_datetime(ma.ts_max, utc=True).dt.tz_localize(None).dt.to_period("M")
    ma["late_vs_first_edit"] = ma.onset_p > ts_min
    ma["late_vs_last_edit"] = ma.onset_p > ts_max
    ma["lag_months"] = [(t - o).n if pd.notna(t) else np.nan for t, o in zip(ts_min, ma.onset_p)]
    esri = pd.to_datetime(ma.esri_date).dt.to_period("M")
    before = esri.notna() & (esri <= ts_min)
    ma["late_vs_esri"] = np.where(before, (ma.onset_p > esri).astype(float), np.nan)
    width = [(pd.Period(h, "M") - pd.Period(lo_, "M")).n for lo_, h in zip(ma.onset_lo, ma.onset_hi)]
    ma["ci_months"] = width
    mp = f[f.kind == "mapped"]
    ct = f[(f.kind == "control") & (f.status != "no series")]
    e = ma.late_vs_esri.dropna()
    dsum = {"n_mapped_with_series": int((mp.status != "no series").sum()),
            "status_mapped": mp.status.value_counts().to_dict(),
            "status_controls": ct.status.value_counts().to_dict(),
            "control_false_onset_rate": round(float((ct.status == "appeared").mean()), 3),
            "n_appeared": len(ma),
            "appeared_by_placement": ma.placement.value_counts().to_dict(),
            "appeared_after_first_edit": int(ma.late_vs_first_edit.sum()),
            "appeared_after_last_edit": int(ma.late_vs_last_edit.sum()),
            "appeared_after_esri_capture": f"{int(e.sum())} of {len(e)}",
            "median_lag_months_onset_to_first_edit": float(np.nanmedian(ma.lag_months)) if len(ma) else None,
            "median_interval_months": float(np.median(width)) if width else None,
            "onset_year_by_placement": {pl: g.onset.str[:4].value_counts().sort_index().to_dict()
                                        for pl, g in ma.groupby("placement")}}
    return ma, dsum


def cmd_analyze(a) -> None:
    out = _out(a.aoi)
    an = out / "analysis"
    an.mkdir(exist_ok=True)
    tg = pd.read_parquet(out / "targets.parquet").drop(columns="geometry")
    s = _contrast(pd.read_parquet(out / "series.parquet"))
    end = MODEL_END[a.aoi]
    rng = np.random.default_rng(a.seed)
    summary: dict = {}

    # ---- dating, on the whole series, per index; the control false-onset rate is fixed at
    # ~5% by construction, so the index that dates the most mapped installations wins.
    dsums = {}
    for index in DATING_INDEX:
        print(f"\n== dating index {index}")
        f = _dating(tg, s, index)
        f.to_csv(an / f"dating_{index}.csv", index=False)
        print(pd.crosstab([f.kind, f.group], f.status, margins=True).to_string())
        ma, dsum = _dating_summary(f)
        ma.to_csv(an / f"dated_mapped_{index}.csv", index=False)
        dsums[index] = dsum
    best = max(dsums, key=lambda k: dsums[k]["n_appeared"] / max(dsums[k]["n_mapped_with_series"], 1))
    summary["dating"] = {"best_index": best, **dsums}
    print(json.dumps(summary["dating"], indent=1, default=str))

    # ---- detection: does combining looks raise the probability of finding PV?
    det: dict = {}
    for pl in ("rooftop", "ground"):
        P = tg[(tg.kind == "mapped") & (tg.placement == pl)]
        N = tg[(tg.kind == "control") & (tg.placement == pl)]
        res: dict = {"n_pos": len(P), "n_neg": len(N)}
        for col, sign in (("d", -1), ("p", 1), ("dp", -1)):
            looks_p = _looks(s, set(P.tid), RECENT_FROM, end, col)
            looks_n = _looks(s, set(N.tid), RECENT_FROM, end, col)
            n_avail = np.array([len(v) for v in list(looks_p.values()) + list(looks_n.values())])
            kmax = int(np.quantile(n_avail, 0.2)) if len(n_avail) else 0
            curve = {}
            for k in (1, 2, 4, 8, 16, 32):
                if k > kmax:
                    break
                lp = [v for v in looks_p.values() if len(v) >= kmax]
                ln = [v for v in looks_n.values() if len(v) >= kmax]
                aucs, recs = [], []
                for _ in range(50):
                    sp = np.array([sign * rng.choice(v, k, replace=False).mean() for v in lp])
                    sn = np.array([sign * rng.choice(v, k, replace=False).mean() for v in ln])
                    aucs.append(_auc(sp, sn))
                    recs.append(_recall_at(sp, sn))
                curve[k] = {"auc": round(float(np.nanmean(aucs)), 3),
                            "recall_at_5pct_fpr": round(float(np.nanmean(recs)), 3)}
            res[f"looks_curve_{col}"] = {"pool": f"{RECENT_FROM}..{end}", "targets_with_kmax_looks":
                                         [sum(len(v) >= kmax for v in looks_p.values()),
                                          sum(len(v) >= kmax for v in looks_n.values())],
                                         "kmax": kmax, "curve": curve}
        det[pl] = res
    summary["looks"] = det
    print(json.dumps(det, indent=1))

    # ---- per-target features up to the model's imagery end, and the combination test
    sm = s[s.date <= end]
    feats = []
    for tid, g in sm.groupby("tid"):
        g = g.sort_values("date")
        mm = g.groupby("month")[["d", "p"]].median()
        cp = changepoint(mm.d.to_numpy())
        rec = g[g.date >= RECENT_FROM]
        comp = g[(g.date >= "2025-11-01") & (g.date <= end)]
        one = comp.sample(1, random_state=int(rng.integers(1 << 31))) if len(comp) else comp
        feats.append({"tid": tid, "d_one": -one.d.mean() if len(one) else np.nan,
                      "d_comp": -comp.d.median() if len(comp) else np.nan,
                      "d_recent": -rec.d.median() if len(rec) else np.nan,
                      "p_recent": rec.p.median() if len(rec) else np.nan,
                      "dS_recent": rec.dS.median() if len(rec) else np.nan,
                      "d_sd_recent": rec.d.std() if len(rec) > 2 else np.nan,
                      "step": cp["step"], "step_t": cp["t"], "n_recent": len(rec)})
    F = tg.merge(pd.DataFrame(feats), on="tid", how="left")
    F.to_csv(an / "features.csv", index=False)
    comb = _combination(F)
    summary["combination"] = comb
    print(json.dumps(comb, indent=1))
    (an / "summary.json").write_text(json.dumps(summary, indent=1, default=str))


TS_FEATS = ["d_recent", "p_recent", "dS_recent", "step", "step_t"]


def _combination(F: pd.DataFrame) -> dict:
    """Leave-one-site-out logistic regression: model probability alone, the series alone,
    and both; AUC and recall at the controls' 5% false-positive rate on out-of-fold scores.
    Also: of the installations the model misses (no pixel >= 0.3), how many the series flags."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    def logit(x):
        x = np.clip(x, 1e-3, 1 - 1e-3)
        return np.log(x / (1 - x))

    out: dict = {}
    for model in ("p_v16", "p_prev"):
        if f"{model}_mean" not in F:
            continue
        for pl in ("rooftop", "ground"):
            D = F[F.kind.isin(["mapped", "control"]) & (F.placement == pl)].copy()
            D = D.dropna(subset=TS_FEATS + [f"{model}_mean", f"{model}_max"])
            D["y"] = (D.kind == "mapped").astype(int)
            D["m_mean"], D["m_max"] = logit(D[f"{model}_mean"]), logit(D[f"{model}_max"])
            sets = {"model": ["m_mean", "m_max"], "series": TS_FEATS, "model+series": ["m_mean", "m_max"] + TS_FEATS,
                    "composite_contrast": ["d_comp"], "one_look": ["d_one"]}
            # Out-of-fold scores come from leave-one-site-out fits on every site; the
            # subsets are only where they are scored.
            D = D.reset_index(drop=True)
            oofs = {}
            for sname, cols in sets.items():
                oof = np.full(len(D), np.nan)
                for site in D.site.unique():
                    tr_, te = D.site != site, (D.site == site).to_numpy()
                    if D[tr_].y.nunique() < 2:
                        continue
                    clf = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=1000))
                    clf.fit(D.loc[tr_, cols], D.loc[tr_, "y"])
                    oof[te] = clf.decision_function(D.loc[te, cols])
                oofs[sname] = oof
            sub = {"all": np.ones(len(D), bool)}
            if model == "p_prev":
                sub["pos_unseen_by_model"] = ((D.y == 0) | D.new_since_prev.fillna(False).astype(bool)).to_numpy()
            else:
                sub["holdout_site"] = (D.site == "holdout").to_numpy()
            for name, msk in sub.items():
                DD = D[msk]
                if DD.y.sum() < 5 or (1 - DD.y).sum() < 5:
                    continue
                r = {"n_pos": int(DD.y.sum()), "n_neg": int((1 - DD.y).sum())}
                y = DD.y.to_numpy()
                for sname, oof in oofs.items():
                    o = oof[msk]
                    r[sname] = {"auc": round(_auc(o[y == 1], o[y == 0]), 3),
                                "recall_at_5pct_fpr": round(_recall_at(o[y == 1], o[y == 0]), 3)}
                missed = DD[(DD.y == 1) & (DD[f"{model}_max"] < 0.3)]
                if len(missed):
                    thr = np.quantile(DD.loc[DD.y == 0, "d_recent"], 0.95)
                    t_thr = np.quantile(DD.loc[DD.y == 0, "step_t"], 0.95)
                    r["model_missed"] = {"n": len(missed),
                                         "series_dark_flag": int((missed.d_recent > thr).sum()),
                                         "series_step_flag": int((missed.step_t > t_thr).sum())}
                out[f"{model}/{pl}/{name}"] = r
    return out


# --------------------------------------------------------------------------- small PV
#
# Does measuring a roof many times, and over time, find PV below 100 m2 better than one
# composite does? Per building in Rule-1 calibration quadrats (roofclf's production table:
# parcel label, out-of-fold probability `p_oof`), every clear scene gives an area-weighted
# footprint mean per band, taken relative to the scene's median building (label-free common
# mode). The labels hold PV as of the mapping imagery (`label_end`), so every look used for
# detection is taken before it.

SMALL_REGIONS = {
    "islamabad": {"quadrats": ["islamabad_east", "islamabad_north", "islamabad_northeast",
                               "islamabad_south", "islamabad_west"], "label_end": "2025-08-28"},
    "lahore": {"quadrats": ["lahore"], "label_end": "2025-10-08"},
}
SMALL_BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12", "SCL"]
SMALL_10M = {"B02", "B03", "B04", "B08"}
ROOFCLF_TABLE = Path("data/roofclf/buildings.geoparquet")
EARLY = ("2016-01-01", "2019-12-31")       # before Pakistan's rooftop boom: no panels yet
RECENT_DAYS = 365                          # the multi-look window, ending at label_end
SUBPIX = 4


def _small_dir(aoi: str, region: str) -> Path:
    return _out(aoi) / "small" / region


def _small_buildings(region: str) -> gpd.GeoDataFrame:
    b = gpd.read_parquet(ROOFCLF_TABLE)
    b = b[b.quadrat.isin(SMALL_REGIONS[region]["quadrats"])].reset_index(drop=True)
    return b[["quadrat", "geometry", "roof_area_m2", "pv_area_true_m2", "has_pv", "p_oof"]]


def cmd_small_fetch(a) -> None:
    b = _small_buildings(a.region)
    w, s_, e, n = b.total_bounds
    m = 0.003
    _fetch_site(_catalog(), a.region, (w - m, s_ - m, e + m, n + m), _small_dir(a.aoi, a.region),
                a.workers, SMALL_BANDS)


def cmd_small_extract(a) -> None:
    """X[scene, building, band]: area-weighted footprint mean over clear pixels (subpixel
    coverage, so a footprint smaller than a pixel still reads its pixels by share)."""
    import rasterio.features as rfeat
    from rasterio.transform import from_origin
    from scipy import sparse
    d = _small_dir(a.aoi, a.region)
    w = json.loads((d / "window.json").read_text())
    x0, y0, x1, y1 = w["bounds"]
    H, W = int(round((y1 - y0) / 10)), int(round((x1 - x0) / 10))
    b = _small_buildings(a.region).to_crs(w["epsg"])
    n = len(b)
    lab = rfeat.rasterize(((g, i + 1) for i, g in enumerate(b.geometry)), (H * SUBPIX, W * SUBPIX),
                          transform=from_origin(x0, y1, 10 / SUBPIX, 10 / SUBPIX), fill=0, dtype="int32")
    rr, cc = np.nonzero(lab)
    bid = lab[rr, cc] - 1
    pix = (rr // SUBPIX) * W + (cc // SUBPIX)
    # A footprint too small to own a subpixel reads the pixel under its centroid.
    missing = np.setdiff1d(np.arange(n), np.unique(bid))
    if len(missing):
        c = b.geometry.iloc[missing].centroid
        col = np.clip(((c.x - x0) // 10).astype(int), 0, W - 1)
        row = np.clip(((y1 - c.y) // 10).astype(int), 0, H - 1)
        bid = np.r_[bid, missing]
        pix = np.r_[pix, row * W + col]
    Wm = sparse.coo_matrix((np.ones(len(bid), "float32"), (bid, pix)), shape=(n, H * W)).tocsr()
    sc = pd.read_parquet(d / "scenes.parquet")
    bands = [x for x in SMALL_BANDS if x != "SCL"]
    X, C, dates, kept = [], [], [], []
    for s in sc.itertuples():
        p = d / "dates" / f"{s.id}.npz"
        if not p.exists():
            continue
        z = np.load(p)
        arr = {}
        for bd in SMALL_BANDS:
            v = z[bd]
            if bd not in SMALL_10M:
                v = np.repeat(np.repeat(v, 2, 0), 2, 1)
            arr[bd] = v[:H, :W]
        if any(v.shape != (H, W) for v in arr.values()):
            continue
        clear = (~np.isin(arr["SCL"], CLOUDY_SCL)).ravel().astype("float32")
        if clear.mean() < 0.7:
            continue
        off = 1000.0 if s.baseline >= 4 else 0.0
        wc = Wm @ clear
        cov = wc / np.asarray(Wm.sum(1)).ravel()
        xs = np.full((n, len(bands)), np.nan, "float32")
        ok = wc > 0
        for k, bd in enumerate(bands):
            refl = (arr[bd].ravel().astype("float32") - off) / 10000
            xs[ok, k] = (Wm @ (refl * clear))[ok] / wc[ok]
        X.append(xs)
        C.append(cov.astype("float32"))
        dates.append(s.date)
        kept.append(s.id)
    np.savez_compressed(d / "per_building.npz", X=np.stack(X), cov=np.stack(C), dates=np.array(dates),
                        ids=np.array(kept), bands=np.array(bands))
    print(f"{a.region}: {n} buildings, {len(dates)} clear scenes, "
          f"{len(missing)} footprints read by centroid", flush=True)


def _region_features(aoi: str, region: str, rng) -> pd.DataFrame:
    d = _small_dir(aoi, region)
    z = np.load(d / "per_building.npz", allow_pickle=True)
    X, cov, dates, bands = z["X"], z["cov"], pd.to_datetime(z["dates"]), list(z["bands"])
    X = np.where(cov[..., None] >= 0.8, X, np.nan)
    L = np.log(np.clip(X, 1e-3, None))
    Cn = L - np.nanmedian(L, axis=1, keepdims=True)          # relative to the scene's median roof
    end = pd.Timestamp(SMALL_REGIONS[region]["label_end"])
    rec = np.asarray((dates > end - pd.Timedelta(days=RECENT_DAYS)) & (dates <= end))
    early = np.asarray((dates >= EARLY[0]) & (dates <= EARLY[1]))
    b = _small_buildings(region).drop(columns="geometry")
    with np.errstate(all="ignore"):
        rec_med = np.nanmedian(Cn[rec], axis=0)
        early_med = np.nanmedian(Cn[early], axis=0)
    out = {"region": region, "n_rec_looks": np.isfinite(Cn[rec][..., 0]).sum(0),
           "n_early_looks": np.isfinite(Cn[early][..., 0]).sum(0)}
    for k, bd in enumerate(bands):
        out[f"rec_{bd}"] = rec_med[:, k]
        out[f"early_{bd}"] = early_med[:, k]
        out[f"chg_{bd}"] = rec_med[:, k] - early_med[:, k]
    # One look and k-look means, drawn from each building's own clear looks in the window.
    Cr = Cn[rec]
    valid = np.isfinite(Cr[..., 0])
    for kk in (1, 2, 4, 8, 16):
        m = np.full((Cr.shape[1], len(bands)), np.nan, "float32")
        for i in range(Cr.shape[1]):
            v = np.flatnonzero(valid[:, i])
            if len(v) >= kk:
                m[i] = Cr[rng.choice(v, kk, replace=False), i].mean(0)
        for k, bd in enumerate(bands):
            out[f"look{kk}_{bd}"] = m[:, k]
    # A step in the panel indices on the monthly series, dated before label_end.
    month = dates.to_period("M")
    ib = {bd: k for k, bd in enumerate(bands)}
    idx_p = Cn[..., ib["B11"]] - Cn[..., ib["B08"]]
    idx_d = (Cn[..., ib["B04"]] + Cn[..., ib["B08"]]) / 2
    sel = np.asarray(dates <= end)
    for name, v, sign in (("p", idx_p, -1.0), ("d", idx_d, 1.0)):
        dfm = pd.DataFrame(v[sel], index=month[sel]).groupby(level=0).median()
        steps, ts = np.full(v.shape[1], np.nan), np.full(v.shape[1], np.nan)
        arr = dfm.to_numpy()
        for i in range(arr.shape[1]):
            s_ = arr[:, i]
            s_ = s_[np.isfinite(s_)]
            cp = changepoint(sign * s_, min_seg=6)
            steps[i], ts[i] = cp["step"], cp["t"]
        out[f"step_{name}"], out[f"t_{name}"] = steps, ts
    return pd.concat([b.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def _within_size_auc(y: np.ndarray, s: np.ndarray, area: np.ndarray, nb: int = 5) -> float:
    """roofclf's `auc_within_size`: AUC inside roof-area quantile bands, n-weighted."""
    edges = np.quantile(area, np.linspace(0, 1, nb + 1))
    tot, wsum = 0.0, 0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (area >= lo) & (area <= hi)
        if y[m].sum() >= 5 and (1 - y[m]).sum() >= 5:
            tot += _auc(s[m & (y == 1)], s[m & (y == 0)]) * m.sum()
            wsum += m.sum()
    return tot / wsum if wsum else np.nan


def cmd_small_eval(a) -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    rng = np.random.default_rng(a.seed)
    D = pd.concat([_region_features(a.aoi, r, rng) for r in a.regions], ignore_index=True)
    out_dir = _out(a.aoi) / "small"
    D.to_parquet(out_dir / "features.parquet")
    bands = [x for x in SMALL_BANDS if x != "SCL"]
    D["log_area"] = np.log(D.roof_area_m2)
    D["roofclf"] = np.log(np.clip(D.p_oof, 1e-4, 1 - 1e-4) / (1 - np.clip(D.p_oof, 1e-4, 1 - 1e-4)))
    D["y"] = D.has_pv.astype(int)
    D["cls"] = pd.cut(D.pv_area_true_m2, [-1, 0, 50, 100, 400, 1e12],
                      labels=["none", "<50", "50-100", "100-400", ">=400"]).astype(str)
    sets = {
        "area_only": ["log_area"],
        "placebo_2016_19": [f"early_{b}" for b in bands] + ["log_area"],
        "one_look": [f"look1_{b}" for b in bands] + ["log_area"],
        "multi_look_median": [f"rec_{b}" for b in bands] + ["log_area"],
        "change_since_2016_19": [f"chg_{b}" for b in bands] + ["step_p", "t_p", "step_d", "t_d", "log_area"],
        "multi_look+change": [f"rec_{b}" for b in bands] + [f"chg_{b}" for b in bands]
        + ["step_p", "t_p", "step_d", "t_d", "log_area"],
        "roofclf_oof": ["roofclf"],
        "roofclf+change": ["roofclf"] + [f"chg_{b}" for b in bands] + ["step_p", "t_p", "step_d", "t_d"],
        "roofclf+multi_look+change": ["roofclf"] + [f"rec_{b}" for b in bands] + [f"chg_{b}" for b in bands]
        + ["step_p", "t_p", "step_d", "t_d"],
    }
    for kk in (1, 2, 4, 8, 16):
        sets[f"looks_{kk}"] = [f"look{kk}_{b}" for b in bands] + ["log_area"]
    # Leave one quadrat out; Lahore (one quadrat) is scored by a fit on Islamabad alone.
    D = D.dropna(subset=[c for c in set(sum(sets.values(), [])) if not c.startswith("look")]).reset_index(drop=True)
    rows = []
    for sname, cols in sets.items():
        DD = D.dropna(subset=cols)
        oof = np.full(len(DD), np.nan)
        if sname == "roofclf_oof":
            oof = DD.roofclf.to_numpy()          # already out of fold (30-quadrat LOQO)
        else:
            for q in DD.quadrat.unique():
                tr_ = (DD.quadrat != q) & (DD.region == "islamabad")
                te = (DD.quadrat == q).to_numpy()
                clf = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
                clf.fit(DD.loc[tr_, cols], DD.loc[tr_, "y"])
                oof[te] = clf.decision_function(DD.loc[te, cols])
        for region in DD.region.unique():
            R = DD.region.to_numpy() == region
            for cls in ("<50", "50-100", "<100", "100-400", "<400", "any"):
                if cls in ("<100", "<400"):
                    keep = ["<50", "50-100"] + (["100-400"] if cls == "<400" else [])
                    pos = R & DD.cls.isin(keep).to_numpy()
                elif cls == "any":
                    pos = R & (DD.y == 1).to_numpy()
                else:
                    pos = R & (DD.cls == cls).to_numpy()
                neg = R & (DD.y == 0).to_numpy()
                if pos.sum() < 10:
                    continue
                m = pos | neg
                q_aucs = [_auc(oof[pos & (DD.quadrat == q).to_numpy()], oof[neg & (DD.quadrat == q).to_numpy()])
                          for q in DD.loc[R, "quadrat"].unique()]
                rows.append({"set": sname, "region": region, "pv_class": cls, "n_pos": int(pos.sum()),
                             "n_neg": int(neg.sum()), "auc": round(_auc(oof[pos], oof[neg]), 3),
                             "median_quadrat_auc": round(float(np.nanmedian(q_aucs)), 3),
                             "auc_within_size": round(_within_size_auc(pos[m].astype(int), oof[m],
                                                                       DD.roof_area_m2.to_numpy()[m]), 3),
                             "recall_at_5pct_fpr": round(_recall_at(oof[pos], oof[neg]), 3)})
    res = pd.DataFrame(rows)
    res.to_csv(out_dir / "small_pv_detection.csv", index=False)
    for region in res.region.unique():
        print(f"\n== {region}: AUC (within-size AUC) [recall at 5% FPR]")
        r = res[res.region == region]
        t = r.assign(v=[f"{x:.3f} ({y:.3f}) [{z:.2f}]" for x, y, z in zip(r.auc, r.auc_within_size,
                                                                          r.recall_at_5pct_fpr)])
        print(t.pivot(index="set", columns="pv_class", values="v")
              .reindex(list(sets))[["<50", "50-100", "<100", "100-400", "<400", "any"]].to_string())
        print("positives:", r.drop_duplicates("pv_class").set_index("pv_class").n_pos.to_dict(),
              "negatives:", int(r.n_neg.iloc[0]))


# --------------------------------------------------------------------------- wayback

WAYBACK_CONFIG = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json"
WAYBACK_TILE = ("https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/WMTS/1.0.0/"
                "default028mm/MapServer/{kind}/{rel}/{z}/{y}/{x}")
# Wayback metadata layers by resolution; zoom z serves the layer at 2^(18-z) x 60 cm.
WAYBACK_META_LAYER = {19: 4, 18: 5, 17: 6, 16: 7, 15: 8}


def _http_json(url: str, tries: int = 4):
    import urllib.request
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001 -- 403/timeouts are transient on this service
            time.sleep(2 * (k + 1))
    return None


def _http_bytes(url: str, tries: int = 4) -> bytes | None:
    import urllib.request
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            time.sleep(2 * (k + 1))
    return None


def _tile_xy(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n


def _wayback_versions(cfg: dict, x: int, y: int, z: int) -> list[str]:
    """Releases at which the imagery at tile (x, y, z) changed, newest first, walked with
    the tilemap service: each newer release names the release its tile comes from."""
    rels = sorted(cfg, key=lambda k: cfg[k]["itemTitle"], reverse=True)
    title = {k: cfg[k]["itemTitle"] for k in rels}
    out, i = [], 0
    while i < len(rels):
        j = _http_json(WAYBACK_TILE.format(kind="tilemap", rel=rels[i], z=z, y=y, x=x))
        if not j:
            i += 1
            continue
        if not j.get("data", [0])[0]:
            break
        sel = str(j.get("select", [rels[i]])[0])
        if sel not in title:
            sel = rels[i]
        if sel not in out:
            out.append(sel)
        older = [k for k in rels if title[k] < title[sel]]
        if not older:
            break
        i = rels.index(older[0])
    return out


def cmd_wayback(a) -> None:
    """Image strips of every distinct Esri capture over a sample of dated installations,
    each labelled with its capture date, the fitted onset marked, for a by-eye check."""
    from PIL import Image, ImageDraw
    out = _out(a.aoi)
    wd = out / "analysis" / "wayback"
    wd.mkdir(parents=True, exist_ok=True)
    f = pd.read_csv(out / "analysis" / f"dating_{a.index}.csv")
    tg = gpd.read_parquet(out / "targets.parquet")[["tid", "geometry"]]
    f = f.merge(tg, on="tid")
    rng = np.random.default_rng(a.seed)
    picks = []
    for (status, kind), n in (((("appeared", "mapped")), a.n), (("dark, step below threshold", "mapped"), a.n // 4),
                              (("appeared", "control"), a.n // 4)):
        c = f[(f.status == status) & (f.kind == kind)]
        picks.append(c.sample(min(n, len(c)), random_state=int(rng.integers(1 << 31))))
    P = gpd.GeoDataFrame(pd.concat(picks), geometry="geometry", crs=4326)
    cfg = json.loads(_http_bytes(WAYBACK_CONFIG))
    rows = []
    for r in P.itertuples():
        g = r.geometry
        utm = gpd.GeoSeries([g], crs=4326).estimate_utm_crs()
        gu = gpd.GeoSeries([g], crs=4326).to_crs(utm).iloc[0]
        span = max(gu.bounds[2] - gu.bounds[0], gu.bounds[3] - gu.bounds[1]) + 60
        c = g.representative_point()
        z = 18
        while z > 15 and span > 2 * 256 * 156543.03 / 2 ** z * np.cos(np.radians(c.y)):
            z -= 1
        fx, fy = _tile_xy(c.x, c.y, z)
        x0, y0 = int(np.floor(fx - 0.5)), int(np.floor(fy - 0.5))   # 2 x 2 tiles around the point
        vers = _wayback_versions(cfg, int(fx), int(fy), z)
        panels, seen = [], set()
        for rel in vers[::-1]:
            meta = _http_json(f"{cfg[rel]['metadataLayerUrl']}/{WAYBACK_META_LAYER[z]}/query?"
                              f"geometry={c.x},{c.y}&geometryType=esriGeometryPoint&inSR=4326"
                              "&outFields=SRC_DATE2&returnGeometry=false&f=json")
            cap = None
            if meta and meta.get("features"):
                v = meta["features"][0]["attributes"].get("SRC_DATE2")
                cap = pd.Timestamp(v, unit="ms").date().isoformat() if v else None
            if cap in seen:           # a re-release of the same capture
                continue
            seen.add(cap)
            tiles = [_http_bytes(WAYBACK_TILE.format(kind="tile", rel=rel, z=z, y=y0 + dy, x=x0 + dx))
                     for dy in (0, 1) for dx in (0, 1)]
            if any(t is None for t in tiles):
                continue
            im = Image.new("RGB", (512, 512))
            import io
            for k, t in enumerate(tiles):
                im.paste(Image.open(io.BytesIO(t)).convert("RGB"), ((k % 2) * 256, (k // 2) * 256))
            d = ImageDraw.Draw(im)
            ring = g.exterior.coords if g.geom_type == "Polygon" else max(g.geoms, key=lambda q: q.area).exterior.coords
            pts = [((_tile_xy(lon, lat, z)[0] - x0) * 256, (_tile_xy(lon, lat, z)[1] - y0) * 256) for lon, lat in ring]
            d.line(pts, fill=(255, 0, 255), width=2)
            onset = r.onset if isinstance(r.onset, str) else None
            after = cap is not None and onset is not None and cap[:7] >= onset
            d.rectangle([0, 0, 512, 22], fill=(0, 0, 0))
            d.text((6, 5), f"capture {cap}  {'AFTER' if after else 'before'} onset {onset}", fill=(255, 255, 0))
            panels.append((cap, im))
        if not panels:
            continue
        strip = Image.new("RGB", (512 * min(len(panels), 6), 512 * ((len(panels) + 5) // 6)), "white")
        for k, (_, im) in enumerate(panels):
            strip.paste(im, ((k % 6) * 512, (k // 6) * 512))
        name = f"{r.kind}_{r.status.replace(' ', '_')}_t{r.tid}.jpg"
        strip.save(wd / name, quality=80)
        rows.append({"tid": r.tid, "kind": r.kind, "status": r.status, "placement": r.placement,
                     "site": r.site, "onset": r.onset, "onset_lo": r.onset_lo, "onset_hi": r.onset_hi,
                     "ts_min": r.ts_min, "zoom": z, "captures": ";".join(str(p[0]) for p in panels), "file": name})
        print(name, z, [p[0] for p in panels], flush=True)
    pd.DataFrame(rows).to_csv(wd / "index.csv", index=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--aoi", default="pakistan")
    s.add_argument("--min-m2", type=float, default=500.0)
    s.add_argument("--seed", type=int, default=20261029)
    f = sub.add_parser("fetch")
    f.add_argument("--aoi", default="pakistan")
    f.add_argument("--site", action="append")
    f.add_argument("--workers", type=int, default=16)
    r = sub.add_parser("series")
    r.add_argument("--aoi", default="pakistan")
    e = sub.add_parser("extras")
    e.add_argument("--aoi", default="pakistan")
    z = sub.add_parser("analyze")
    z.add_argument("--aoi", default="pakistan")
    z.add_argument("--seed", type=int, default=20261029)
    w = sub.add_parser("wayback")
    w.add_argument("--aoi", default="pakistan")
    w.add_argument("--index", default="dp")
    w.add_argument("--n", type=int, default=16)
    w.add_argument("--seed", type=int, default=20261029)
    sf = sub.add_parser("small-fetch")
    sf.add_argument("--aoi", default="pakistan")
    sf.add_argument("--region", default="islamabad", choices=list(SMALL_REGIONS))
    sf.add_argument("--workers", type=int, default=16)
    sx = sub.add_parser("small-extract")
    sx.add_argument("--aoi", default="pakistan")
    sx.add_argument("--region", default="islamabad", choices=list(SMALL_REGIONS))
    se = sub.add_parser("small-eval")
    se.add_argument("--aoi", default="pakistan")
    se.add_argument("--regions", nargs="+", default=["islamabad", "lahore"])
    se.add_argument("--seed", type=int, default=20261029)
    a = ap.parse_args()
    {"sample": cmd_sample, "fetch": cmd_fetch, "series": cmd_series, "extras": cmd_extras,
     "analyze": cmd_analyze, "wayback": cmd_wayback, "small-fetch": cmd_small_fetch,
     "small-extract": cmd_small_extract, "small-eval": cmd_small_eval}[a.cmd](a)


if __name__ == "__main__":
    main()

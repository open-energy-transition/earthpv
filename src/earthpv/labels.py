"""Build PV label datasets from Overture (OSM-derived) solar features.

Placement logic:
- OSM `location=roof` / `generator:place=roof` -> rooftop
- power=plant perimeters -> ground-mount
- remaining polygons -> classified by overlap with Overture building footprints
- point features are kept for evaluation only (no polygon to burn into masks)
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Geod
from shapely.geometry import box

from earthpv import overture
from earthpv.config import Settings

log = logging.getLogger(__name__)
_GEOD = Geod(ellps="WGS84")


def geodesic_area_m2(geom) -> float:
    """Unsigned geodesic area - CRS-free, works globally."""
    if geom is None or geom.is_empty or geom.geom_type not in ("Polygon", "MultiPolygon"):
        return 0.0
    area, _ = _GEOD.geometry_area_perimeter(geom)
    return abs(area)


def dissolve_overlapping(
    gdf: gpd.GeoDataFrame, group_col: str | None = "placement"
) -> gpd.GeoDataFrame:
    """Merge polygons that geometrically intersect into one feature per connected
    cluster, recomputing area geodesically on the union.

    Two OSM tags can describe the same real installation - a `power=plant` perimeter
    and a nested `power=generator` way, or two overlapping ways from independent
    mapping passes - as separate FEATURES. Summing their individual `area_m2`s
    double-counts the physical PV they share. Measured 2026-08-10 at Quaid-e-Azam
    Solar Park: 77% of the dissolved `generator` footprint sits inside the `plant`
    perimeter already covering it; nationally, ground-mount OSM area shrinks 24.4%
    once dissolved (55.95 -> 42.32 km²). It also fixes a second, unrelated failure
    mode: `postprocess.replace_with_osm_geometry`'s nearest-match picks whichever
    fragment happens to be closest, which can be a small nested member way instead of
    the real installation's outer footprint (Sukkur solar farm matched a 44,948 m²
    fragment - 1.7% of its true 2.6 km² footprint - because the national OSM pull had
    21 overlapping, un-dissolved elements at that site). Dissolving first removes the
    fragments before matching ever runs.

    `group_col`, if given and present, keeps clusters within the same value only -
    rooftop and ground-mount should never merge into each other even if their
    footprints happen to touch (a rooftop array directly above a ground-mount plant's
    substation, say). Non-polygon rows (points - an OSM `generator:source=solar` node
    with no mapped footprint) pass through unchanged; there is nothing to dissolve and
    their area stays whatever it already was (typically 0).

    Every other column keeps the value of the LARGEST (by pre-dissolve `area_m2`, or
    planar `.area` if that column is absent) contributing row per cluster - an
    `osm_matched_id`-style identifier from a dissolved pair should point at something
    real, not an arbitrary concatenation. A new `n_dissolved` column records cluster
    size (1 for anything that didn't merge) so the effect is auditable rather than
    silent.
    """
    import shapely
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    gdf = gdf.reset_index(drop=True)
    n_total = len(gdf)
    if n_total == 0:
        return gdf.assign(n_dissolved=pd.array([], dtype="int64"))

    is_poly = gdf.geometry.geom_type.isin(("Polygon", "MultiPolygon")).to_numpy()
    poly_idx = np.flatnonzero(is_poly)
    n_dissolved = np.ones(n_total, dtype=int)
    keep_mask = np.ones(n_total, dtype=bool)
    if poly_idx.size == 0:
        return gdf.assign(n_dissolved=n_dissolved)

    geoms = shapely.make_valid(gdf.geometry.to_numpy()[poly_idx])
    if group_col and group_col in gdf.columns:
        groups = gdf[group_col].to_numpy()[poly_idx]
        groups = np.where(pd.isna(groups), "__none__", groups.astype(str))
    else:
        groups = np.zeros(poly_idx.size, dtype=object)

    area_basis = (
        gdf["area_m2"].to_numpy(float)[poly_idx] if "area_m2" in gdf.columns
        else shapely.area(geoms)
    )
    out_geom = list(gdf.geometry.to_numpy())
    out_area = gdf["area_m2"].to_numpy(float).copy() if "area_m2" in gdf.columns else None

    for g in np.unique(groups):
        members = np.flatnonzero(groups == g)
        sub_geoms = geoms[members]
        n = members.size
        if n == 1:
            continue
        tree = shapely.STRtree(sub_geoms)
        li, ri = tree.query(sub_geoms, predicate="intersects")
        pair_mask = li != ri
        li, ri = li[pair_mask], ri[pair_mask]
        rows = np.concatenate([li, np.arange(n)])
        cols = np.concatenate([ri, np.arange(n)])
        graph = csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
        _, labels = connected_components(graph, directed=False)
        for cl in np.unique(labels):
            cl_members = members[labels == cl]
            if cl_members.size == 1:
                continue
            global_members = poly_idx[cl_members]
            rep = global_members[np.argmax(area_basis[cl_members])]
            union = shapely.union_all(geoms[cl_members])
            out_geom[rep] = union
            if out_area is not None:
                out_area[rep] = geodesic_area_m2(union)
            n_dissolved[rep] = cl_members.size
            keep_mask[global_members[global_members != rep]] = False

    result = gdf.copy()
    result["geometry"] = out_geom
    if out_area is not None:
        result["area_m2"] = out_area
    result["n_dissolved"] = n_dissolved
    return result[keep_mask].reset_index(drop=True)


# ---- Panel rows mapped as separate features -------------------------------------------------
# Many mappers trace every panel row or table of an installation as its own `power=generator`
# way, with no multipolygon relation or `power=plant` perimeter around them. The rows do not
# touch, so `dissolve_overlapping` leaves them apart, and feature by feature such an installation
# is (1) burned as ignore in training, every row being under chips.MIN_PV_AREA, and never seeds
# a positive chip; (2) counted once per row in the holdout's installation recall; (3) priced as
# a site (the land constant) when on the ground, though a row is panel area. Measured on
# Australia's 2026-11-16 pull (2026-11-26): 355 installations of 10,052 rows, all under 400 m2,
# outside any plant; 12,763 rows of >= 400 m2 inside 388 plants; and two plants were most of
# the 3,791 "installations >= 500 m2" in the v46r decision (results/australia_checkpoint_decision.json),
# 3,646 of which sat in the 500-1,000 m2 bucket. Grouping features within ROW_CLUSTER_M into
# one installation fixes all three. A multipolygon relation of rows (Australia's relation
# 12749594, 131 rows) is already one feature and needs none of this.
#
# Opt-in per AOI (`osm_row_cluster_m` in configs/aoi.yaml): 5 m joins ground rows (2-4 m
# gaps) and blocks on one roof. Twelve compact rooftop clusters in Australia sat on one VIDA
# footprint each; where terraced roofs carry mapped arrays a few metres apart (the United
# Kingdom), neighbours' arrays could join, so check that before turning it on there.
ROW_CLUSTER_M = 5.0
# Pricing (`row_traced`): a member counts as panel area only if its oriented envelope is at
# most this wide, so a site outline that happens to lie near rows keeps the land constant.
# Australia: 98.5% of ground row members are <= 12 m wide (median 3.0 m); the rest are 28-31 m
# blocks that include their inter-row gaps.
ROW_MAX_WIDTH_M = 12.0
ROW_MIN_MEMBERS = 3


def row_cluster_m(aoi: str | None) -> float | None:
    """The AOI's `osm_row_cluster_m` from configs/aoi.yaml; None (feature = installation) when
    unset, which keeps every other AOI's chips, evaluation and pricing as they were."""
    if not aoi:
        return None
    v = (Settings.load().aois.get(aoi) or {}).get("osm_row_cluster_m")
    return float(v) if v else None


def installation_grouping(distance_m: float | None) -> str:
    """The name evaluation records for how features became installations."""
    return f"rows_{distance_m:g}m" if distance_m else "feature"


def _pairs_within(geoms: np.ndarray, distance_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Index pairs of WGS84 polygons within `distance_m` of each other, measured in metres in
    each feature's UTM zone (a zone's features plus a 0.02 degree margin, so a pair straddling
    a zone edge is still found)."""
    import shapely

    b = shapely.bounds(geoms)
    lon = (b[:, 0] + b[:, 2]) / 2
    zone = np.clip(((lon + 180) // 6).astype(int), 0, 59)
    li_all, ri_all = [], []
    for z in np.unique(zone):
        lo, hi = -180 + 6 * z - 0.02, -180 + 6 * (z + 1) + 0.02
        sel = np.flatnonzero((b[:, 2] >= lo) & (b[:, 0] <= hi))
        south = np.median((b[sel, 1] + b[sel, 3]) / 2) < 0
        epsg = (32700 if south else 32600) + z + 1
        proj = gpd.GeoSeries(geoms[sel], crs="EPSG:4326").to_crs(epsg).to_numpy()
        li, ri = shapely.STRtree(proj).query(proj, predicate="dwithin", distance=distance_m)
        keep = li < ri
        li_all.append(sel[li[keep]])
        ri_all.append(sel[ri[keep]])
    if not li_all:
        return np.array([], int), np.array([], int)
    return np.concatenate(li_all), np.concatenate(ri_all)


def group_installations(gdf: gpd.GeoDataFrame, distance_m: float = ROW_CLUSTER_M) -> pd.DataFrame:
    """One installation per connected cluster of polygon features within `distance_m` (WGS84
    input; plant perimeters included, so rows inside a plant join it). Returns, aligned to
    `gdf.index`: `installation` (int, ids follow the order of first appearance),
    `inst_area_m2` (geodesic area of the cluster's union: the rows' summed area, or a plant's
    own area with its rows inside it) and `inst_n` (polygon features in the cluster). Points
    and other non-polygons are installations of their own at their own `area_m2`."""
    import shapely
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(gdf)
    own = (gdf["area_m2"].to_numpy(float) if "area_m2" in gdf.columns
           else np.array([geodesic_area_m2(g) for g in gdf.geometry]))
    is_poly = gdf.geometry.geom_type.isin(("Polygon", "MultiPolygon")).to_numpy()
    poly_idx = np.flatnonzero(is_poly)
    label = np.arange(n)
    if poly_idx.size > 1 and distance_m and distance_m > 0:
        geoms = shapely.make_valid(gdf.geometry.to_numpy()[poly_idx])
        li, ri = _pairs_within(geoms, distance_m)
        m = poly_idx.size
        graph = csr_matrix((np.ones(li.size + m), (np.r_[li, np.arange(m)], np.r_[ri, np.arange(m)])),
                           shape=(m, m))
        _, comp = connected_components(graph, directed=False)
        label[poly_idx] = n + comp  # offset: never collides with a point's own id
    # Dense ids in order of first appearance, so the same input always gives the same ids.
    inst = pd.factorize(label)[0].astype("int64")
    inst_n = np.bincount(inst, weights=is_poly.astype(float)).astype(int)[inst]
    inst_area = own.copy()
    multi = np.flatnonzero(np.bincount(inst)[inst] > 1)
    if multi.size:
        geoms_all = gdf.geometry.to_numpy()
        for k, members in pd.Series(multi).groupby(inst[multi]):
            idx = members.to_numpy()
            inst_area[idx] = geodesic_area_m2(shapely.union_all(shapely.make_valid(geoms_all[idx])))
    return pd.DataFrame({"installation": inst, "inst_area_m2": inst_area,
                         "inst_n": np.maximum(inst_n, 1)}, index=gdf.index)


def row_traced(gdf: gpd.GeoDataFrame, distance_m: float = ROW_CLUSTER_M,
               min_members: int = ROW_MIN_MEMBERS, max_width_m: float = ROW_MAX_WIDTH_M) -> np.ndarray:
    """Polygons that are rows or tables of an installation mapped row by row: in a cluster of
    at least `min_members` polygons within `distance_m` (`group_installations`), and themselves
    at most `max_width_m` wide. Their area is panel area, like `panel_traced`'s, so the atlas
    prices them at the module constant whatever their placement; a wide member of the same
    cluster (a site outline near the rows) is left out and keeps the land constant."""
    if gdf.empty:
        return np.zeros(0, bool)
    if gdf.crs is not None and not gdf.crs.is_geographic:
        gdf = gdf.to_crs("EPSG:4326")
    grp = group_installations(gdf, distance_m)
    is_poly = gdf.geometry.geom_type.isin(("Polygon", "MultiPolygon")).to_numpy()
    width = np.full(len(gdf), np.inf)
    idx = np.flatnonzero(is_poly)
    if idx.size:
        width[idx] = _widths_m(gdf.geometry.to_numpy()[idx])
    return is_poly & (grp["inst_n"].to_numpy() >= min_members) & (width <= max_width_m)


def _widths_m(geoms: np.ndarray) -> np.ndarray:
    """Short side, in metres, of each WGS84 polygon's minimum rotated rectangle, measured in the
    polygon's UTM zone (as `_pairs_within` measures distance). 0 for a degenerate one."""
    import shapely

    b = shapely.bounds(geoms)
    lon, lat = (b[:, 0] + b[:, 2]) / 2, (b[:, 1] + b[:, 3]) / 2
    zone = np.clip(((lon + 180) // 6).astype(int), 0, 59)
    out = np.zeros(len(geoms))
    for z in np.unique(zone):
        sel = np.flatnonzero(zone == z)
        epsg = (32700 if np.median(lat[sel]) < 0 else 32600) + z + 1
        env = shapely.oriented_envelope(gpd.GeoSeries(geoms[sel], crs="EPSG:4326").to_crs(epsg).to_numpy())
        for j, e in zip(sel, env):
            if e.geom_type == "Polygon":
                c = np.asarray(e.exterior.coords)
                out[j] = min(np.hypot(*(c[1] - c[0])), np.hypot(*(c[2] - c[1])))
    return out


def resolve_aoi(aoi: str, settings: Settings) -> tuple[tuple[float, float, float, float], dict]:
    cfg = settings.aois.get(aoi)
    if cfg is None:
        raise KeyError(f"AOI '{aoi}' not in configs/aoi.yaml (have: {list(settings.aois)})")
    return tuple(cfg["bbox"]), cfg


def panel_traced(gdf: gpd.GeoDataFrame, aoi: str | None) -> np.ndarray:
    """Polygons last edited by an account the AOI names in `osm_panel_tracers`: traced
    around the panels, so their area is module area, where an ordinary mapped ground
    polygon is a site and converts at the land constant. Yemen names its owner-mapper
    (2026-10-24); a measured 3.6x apart there (333,104 m2 of ground polygons, 60.0 MWp as
    panels against 16.7 as sites). Last editor rather than creator: 868 of that account's
    869 Yemeni polygons are version 1. False everywhere when the AOI names nobody or the
    file predates the `osm_user` column, so no other country moves."""
    tracers = set(((Settings.load().aois.get(aoi) or {}).get("osm_panel_tracers") or []) if aoi else [])
    if not tracers or "osm_user" not in gdf.columns:
        return np.zeros(len(gdf), dtype=bool)
    return (gdf["osm_user"].isin(tracers) & gdf.geom_type.isin(["Polygon", "MultiPolygon"])).to_numpy()


def classify_placement(
    solar: gpd.GeoDataFrame, con, settings: Settings, overlap_frac: float,
    iso3: str | None = None,
) -> gpd.GeoDataFrame:
    """`iso3` switches the building source to a local VIDA country parquet
    (data/vida/<iso3>.parquet) - required where Overture's remote S3 is unusable
    (direct queries time out from this machine, see CLAUDE.md) and no rooftopsenti
    building cache exists, e.g. India."""
    solar = solar.copy()
    solar["placement"] = "unknown"

    roofish = solar["osm_location"].isin(["roof", "rooftop"]) | solar["generator_place"].isin(
        ["roof", "rooftop"]
    )
    solar.loc[roofish, "placement"] = "rooftop"
    solar.loc[(solar["kind"] == "plant") & ~roofish, "placement"] = "ground"

    # Remaining polygons: check overlap with buildings, cluster by 0.25 deg cells
    # so each Overture query stays small.
    todo = solar[(solar["placement"] == "unknown") & (solar.geom_type != "Point")]
    if todo.empty:
        return solar
    cells = set()
    for geom in todo.geometry:
        b = geom.bounds
        cells.add((np.floor(b[0] / 0.25), np.floor(b[1] / 0.25)))
    log.info("Classifying %d unknown polygons via buildings in %d cells", len(todo), len(cells))
    for cx, cy in sorted(cells):
        cell_bbox = (cx * 0.25, cy * 0.25, (cx + 1) * 0.25, (cy + 1) * 0.25)
        in_cell = todo[todo.geometry.intersects(box(*cell_bbox))]
        if in_cell.empty:
            continue
        if iso3:
            from earthpv.buildings import fetch_vida_buildings

            buildings = fetch_vida_buildings(cell_bbox, iso3, con=con)
        else:
            buildings = overture.fetch_buildings(cell_bbox, settings, con)
        if buildings.empty:
            solar.loc[in_cell.index, "placement"] = "ground"
            continue
        sindex = buildings.sindex
        for idx, geom in in_cell.geometry.items():
            cand = buildings.geometry.iloc[sindex.query(geom, predicate="intersects")]
            if len(cand) == 0:
                solar.loc[idx, "placement"] = "ground"
                continue
            inter = cand.intersection(geom)
            frac = sum(geodesic_area_m2(g) for g in inter) / max(geodesic_area_m2(geom), 1e-6)
            solar.loc[idx, "placement"] = "rooftop" if frac >= overlap_frac else "ground"
        todo = todo.drop(index=in_cell.index)
    return solar


def build_labels(aoi: str, out_dir: Path) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.load()
    bbox, cfg = resolve_aoi(aoi, settings)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    con = overture.connect()

    log.info("Fetching solar features for %s bbox=%s (release %s)", aoi, bbox, settings.overture_release)
    solar = overture.fetch_solar(bbox, settings, con)
    log.info("Fetched %d solar features (%d polygons)", len(solar), (solar.geom_type != "Point").sum())
    if solar.empty:
        raise RuntimeError(
            "No solar features returned - check that Overture source_tags carry "
            "generator:source (fallback: Overpass API)."
        )

    solar = classify_placement(solar, con, settings, settings.rooftop_overlap_frac)
    solar["area_m2"] = [geodesic_area_m2(g) for g in solar.geometry]
    solar["geom_type"] = solar.geom_type

    # Optional: clip to the actual division polygon, attach region for train/val split
    if "division" in cfg:
        d = cfg["division"]
        regions = overture.fetch_regions(d["country"], settings, con)
        if not regions.empty:
            regions.to_parquet(out_dir / f"{aoi}_regions.parquet")
            solar = gpd.sjoin(
                solar, regions[["name", "geometry"]], how="left", predicate="intersects"
            ).drop(columns=["index_right"]).rename(columns={"name": "region"})
            solar = solar[~solar.index.duplicated(keep="first")]

    out = out_dir / f"{aoi}_solar.parquet"
    solar.to_parquet(out)
    n_poly = ((solar.geom_type != "Point") & (solar.area_m2 >= 100)).sum()
    log.info(
        "Wrote %s: %d features | polygons>=100m2: %d | rooftop: %d | ground: %d",
        out, len(solar), n_poly,
        (solar.placement == "rooftop").sum(), (solar.placement == "ground").sum(),
    )
    return out

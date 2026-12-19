"""Sample training chips: Sentinel-2 composites + rasterized PV masks.

Primary backend reads the Sentinel-2 composite COGs already produced by the
sibling `rooftopsenti` project (config `local_root` + AOI `source_region`); the
Planetary-Computer STAC compositor is the fallback for regions without local
artifacts.

Chip mix: PV-centered positives, near-positive negatives (same urban context,
no PV), and random background. Masks: 1 = PV (rooftop or ground, >= min area),
0 = background, -1 = ignore (small sub-threshold arrays, so the loss neither
rewards nor penalises them).
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio import features as rio_features
from tqdm import tqdm

from earthpv.config import CHIP_SIZE, MODEL_BANDS, Settings
from earthpv.labels import geodesic_area_m2, resolve_aoi
from earthpv.local_source import CompositeIndex, load_solar_labels

log = logging.getLogger(__name__)

CHIP_M = CHIP_SIZE * 10.0  # chip edge in metres
# Arrays >= this are trained as positives; smaller ones are burned as ignore (no
# positive or negative gradient). 400 m2 is ~4 Sentinel-2 pixels - the practical
# floor for per-pixel supervision at 10 m GSD; it also matches the rooftop/ground
# vs "small" split in local_source.load_solar_labels.
MIN_PV_AREA = 400.0
# Target value the tasks treat as "no supervision here" -- must match `ignore_index` in
# the configs and `losses.TargetWeightedMSE`'s default, which masks it out of the loss.
IGNORE_VALUE = -1.0

MASTR_ROOFTOP_ART = "Gebäudesolaranlage"
MASTR_CUTOFF = "2025-09-30"
REGISTER_ROOF_DISC_M = 30.0
REGISTER_LAND_KWP_M2 = 0.05
REGISTER_MAX_DISC_M = 400.0


def mastr_register_points(
    db: Path, cutoff: str | None = MASTR_CUTOFF, min_kwp: float = 30.0
) -> gpd.GeoDataFrame:
    """Geolocated MaStR units with an ignore radius for each unit."""
    import sqlite3

    db = Path(db).expanduser()
    if not db.exists():
        raise FileNotFoundError(f"MaStR database not found: {db}")
    con = sqlite3.connect(db)
    try:
        df = pd.read_sql(
            """SELECT Laengengrad AS lon, Breitengrad AS lat, Bruttoleistung AS kwp,
                      ArtDerSolaranlage AS art
               FROM solar_extended
               WHERE Laengengrad IS NOT NULL AND Breitengrad IS NOT NULL
                 AND Inbetriebnahmedatum <= ? AND Bruttoleistung >= ?""",
            con, params=[cutoff or MASTR_CUTOFF, min_kwp],
        )
    finally:
        con.close()
    roof = df.art.eq(MASTR_ROOFTOP_ART)
    land = np.sqrt(df.kwp / REGISTER_LAND_KWP_M2 / np.pi) + REGISTER_ROOF_DISC_M
    df["radius_m"] = np.where(
        roof, REGISTER_ROOF_DISC_M, np.minimum(land, REGISTER_MAX_DISC_M)
    )
    return gpd.GeoDataFrame(
        df, geometry=gpd.points_from_xy(df.lon, df.lat), crs="EPSG:4326"
    )


def normalize_register_points(points: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Return WGS84 points with a metric ignore radius."""
    points = points.copy()
    if points.crs is None:
        points = points.set_crs("EPSG:4326")
    points = points.to_crs("EPSG:4326")
    if points.empty:
        if "radius_m" not in points:
            points["radius_m"] = pd.Series(dtype="float64")
        return points
    kwp_col = next(
        (c for c in ("kwp", "capacity_kwp", "power_kwp", "Bruttoleistung") if c in points),
        None,
    )
    art_col = next(
        (c for c in ("art", "ArtDerSolaranlage", "placement", "type") if c in points), None
    )
    if kwp_col is not None:
        points[kwp_col] = pd.to_numeric(points[kwp_col], errors="coerce")
    if "radius_m" not in points:
        if kwp_col is None:
            raise ValueError("register units need kwp or radius_m")
        roof = (
            points[art_col].isin([MASTR_ROOFTOP_ART, "rooftop", "roof"])
            if art_col is not None else pd.Series(False, index=points.index)
        )
        land = np.sqrt(points[kwp_col] / REGISTER_LAND_KWP_M2 / np.pi) + REGISTER_ROOF_DISC_M
        points["radius_m"] = np.where(
            roof, REGISTER_ROOF_DISC_M, np.minimum(land, REGISTER_MAX_DISC_M)
        )
    points["radius_m"] = pd.to_numeric(points["radius_m"], errors="coerce")
    points = points[points.radius_m.notna() & (points.radius_m > 0)]
    return points.reset_index(drop=True)


def load_register_points(
    path: Path, cutoff: str | None = None, min_kwp: float = 30.0
) -> gpd.GeoDataFrame:
    """Read a MaStR database or a geolocated register table."""
    path = Path(path).expanduser()
    if path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        return mastr_register_points(path, cutoff=cutoff, min_kwp=min_kwp)
    if path.suffix.lower() == ".parquet":
        points = gpd.read_parquet(path)
    else:
        points = gpd.read_file(path)
    kwp_col = next(
        (c for c in ("kwp", "capacity_kwp", "power_kwp", "Bruttoleistung") if c in points),
        None,
    )
    date_col = next(
        (c for c in ("commissioning_date", "Inbetriebnahmedatum", "date") if c in points),
        None,
    )
    if cutoff and date_col is None:
        raise ValueError(f"{path}: a commissioning date column is required with --cutoff")
    if cutoff and date_col is not None:
        dates = pd.to_datetime(points[date_col], errors="coerce")
        points = points[dates <= pd.Timestamp(cutoff)]
    if kwp_col is not None:
        points[kwp_col] = pd.to_numeric(points[kwp_col], errors="coerce")
        points = points[points[kwp_col] >= min_kwp]
    return normalize_register_points(points)


def burn_register_ignore(
    mask: np.ndarray, points: gpd.GeoDataFrame, transform, crs, normalized: bool = False
) -> tuple[np.ndarray, int]:
    """Set background pixels around known PV units to ignore, preserving labels."""
    from pyproj import CRS
    from rasterio.warp import transform_bounds, transform_geom
    from shapely.geometry import mapping, shape

    out = mask.copy()
    if points.empty:
        return out, 0
    if not normalized:
        points = normalize_register_points(points)
    bounds = transform_bounds(
        crs, "EPSG:4326",
        *rasterio.transform.array_bounds(mask.shape[0], mask.shape[1], transform),
    )
    margin = float(points.radius_m.max()) / 70_000.0
    nearby = points.cx[
        bounds[0] - margin:bounds[2] + margin,
        bounds[1] - margin:bounds[3] + margin,
    ]
    if nearby.empty:
        return out, 0
    raster_crs = CRS.from_user_input(crs)
    if raster_crs.is_projected:
        metric_crs = raster_crs
    else:
        lon = float(nearby.geometry.x.mean())
        lat = float(nearby.geometry.y.mean())
        zone = int((lon + 180.0) // 6.0) + 1
        metric_crs = CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)
    nearby = nearby.to_crs(metric_crs)
    geoms = []
    for point, radius in zip(nearby.geometry, nearby.radius_m):
        geom = point.buffer(float(radius))
        if metric_crs != raster_crs:
            geom = shape(transform_geom(metric_crs, raster_crs, mapping(geom)))
        geoms.append((geom, 1))
    disc = rio_features.rasterize(
        geoms, out_shape=mask.shape, transform=transform, fill=0,
        all_touched=True, dtype="uint8",
    ).astype(bool) & (out == 0)
    out[disc] = int(IGNORE_VALUE)
    return out, int(disc.sum())


def _newest_overpass_path(aoi: str, labels_dir: Path) -> Path:
    """Newest `<aoi>_overpass_solar*.parquet` pull, dated variant wins.

    Mapping is iterative -- a quadrat gets re-pulled after a completeness pass, and
    the undated `<aoi>_overpass_solar.parquet` is often the STALE one (e.g.
    faisalabad_calib_1km: 53 features undated vs 84 in the dated re-pull; sundar: 22
    vs 49; karachi_coast: 136 vs 165, missing exactly the completeness-pass
    additions). Picking the undated file unconditionally silently trains on
    incomplete labels -- the same failure `roofclf._newest_solar` already guards
    against for evaluation; this mirrors that convention for chip-building. '.'
    sorts before '_' lexicographically, so the bare name always sorts first and a
    dated suffix always wins.
    """
    # A dotted stem is a side file, never a pull: `<aoi>_overpass_solar.with_thermal.parquet`
    # (drop_solar_thermal.py's backup until 2026-10-11) sorts after the filtered file, and
    # Morocco's chips were built from the unfiltered labels through it.
    cands = sorted(p for p in Path(labels_dir).glob(f"{aoi}_overpass_solar*.parquet")
                   if "." not in p.stem)
    return cands[-1] if cands else Path(labels_dir) / f"{aoi}_overpass_solar.parquet"


def _chip_id(lon: float, lat: float) -> str:
    return hashlib.sha1(f"{lon:.5f}_{lat:.5f}".encode()).hexdigest()[:12]


def _chip_bbox(
    lon: float, lat: float, chip_m: float = CHIP_M
) -> tuple[float, float, float, float]:
    """`chip_m` defaults to the segmentation task's own 2.24 km chip edge; a caller
    building a smaller, differently-scoped chip (e.g. `roofclf_cnn`'s per-building
    crop) passes its own edge length in metres. Every existing call site omits it and
    is unaffected."""
    dy = chip_m / 2 / 111320.0
    dx = chip_m / 2 / (111320.0 * np.cos(np.radians(lat)))
    return (lon - dx, lat - dy, lon + dx, lat + dy)


def sample_chip_centers(
    labels: gpd.GeoDataFrame, coverage, rng: np.random.Generator, limit: int,
    min_seed_area: float = MIN_PV_AREA, max_positives: int = 0,
    region_filter: gpd.GeoDataFrame | None = None,
) -> pd.DataFrame:
    """Positives from PV polygons + matched near-negatives + random background,
    all constrained to the composite coverage polygon. Only arrays >= min_seed_area
    seed positive chips; the binary task keeps this at MIN_PV_AREA so training centres
    on the target large installations, while the fraction-regression task passes 0 to
    also seed from small (sub-pixel) arrays.

    `region_filter`, if given, restricts ALL centres (positive, near-negative,
    background) to its union polygon. This matters most for fraction regression: a
    background/near-negative chip centred where OSM PV mapping is incomplete would
    carry a false 0 target on any unmapped roof, which corrupts the aggregate signal
    the regression task depends on."""
    if region_filter is not None and not region_filter.empty:
        union = region_filter.union_all()
        labels = labels[labels.geometry.centroid.within(union)]
        coverage = coverage.intersection(union)

    # min_seed_area <= 0 means the fraction-regression task (called with 0.0 from
    # build_chips), which also wants "small" (sub-MIN_PV_AREA) arrays as positive seeds -
    # they're exactly the sub-pixel signal the regression task is meant to pick up.
    seed_placements = ["rooftop", "ground", "small"] if min_seed_area <= 0 else \
        ["rooftop", "ground"]
    seed = labels.placement.isin(seed_placements) & (labels.area_m2 >= min_seed_area)
    if "inst_area_m2" in labels.columns and min_seed_area > 0:
        # An installation mapped row by row whose every row is under the floor seeds once,
        # from its first member; one with a member over the floor seeds from those as before.
        # Without row grouping inst_area_m2 == area_m2, so the set (and the RNG draws) are as
        # they were.
        own = labels.area_m2 >= min_seed_area
        has_big = own.groupby(labels["installation"]).transform("any")
        first = ~labels["installation"].duplicated()
        seed = seed | (labels.placement.isin(seed_placements) & first & ~has_big
                       & (labels.inst_area_m2 >= min_seed_area))
    pos_polys = labels[seed]
    # Jitter each positive chip so the installation lands at a RANDOM position in the
    # frame, not the centre. Without this the model learns a centre bias and, at
    # sliding-window inference, fires once per window -> a regular grid of false
    # positives at the stride spacing. Jitter up to ~±half a chip (chip = 2.24 km).
    jit_deg = 900.0 / 111320.0  # ~±900 m
    centroids = pos_polys.geometry.centroid
    cx, cy = centroids.x.to_numpy(), centroids.y.to_numpy()
    jx = rng.uniform(-jit_deg, jit_deg, len(cx)) / np.cos(np.radians(cy))
    jy = rng.uniform(-jit_deg, jit_deg, len(cy))
    pos = pd.DataFrame(
        {"lon": cx + jx, "lat": cy + jy, "kind": "positive",
         "placement": pos_polys.placement.to_numpy()}
    )
    # Shuffle before the dedupe below so which chip survives a shared cell is
    # unbiased, then dedupe positives sharing a ~2 km cell to avoid near-identical chips.
    pos = pos.iloc[rng.permutation(len(pos))].reset_index(drop=True)
    cell = (pos.lon / 0.02).round().astype(int).astype(str) + "_" + (
        pos.lat / 0.02
    ).round().astype(int).astype(str)
    pos = pos.loc[~cell.duplicated()].reset_index(drop=True)
    if max_positives and len(pos) > max_positives:
        pos = pos.sample(n=max_positives, random_state=42).reset_index(drop=True)
    n_pos = len(pos)

    near = pos.sample(n=max(n_pos // 2, 1), random_state=1, replace=n_pos < 2).copy()
    near["lon"] = near.lon + rng.uniform(0.03, 0.06, len(near)) * rng.choice([-1, 1], len(near))
    near["lat"] = near.lat + rng.uniform(0.02, 0.04, len(near)) * rng.choice([-1, 1], len(near))
    near["kind"] = "near_negative"

    minx, miny, maxx, maxy = coverage.bounds
    m = max(n_pos, 1)
    rand = pd.DataFrame(
        {
            "lon": rng.uniform(minx, maxx, m),
            "lat": rng.uniform(miny, maxy, m),
            "kind": "background",
            "placement": None,
        }
    )
    out = pd.concat([pos, near, rand], ignore_index=True)
    # `coverage` is already intersected with region_filter's union above, so this single
    # check enforces both the composite-coverage and (if given) region-filter constraints.
    inside = gpd.GeoSeries(gpd.points_from_xy(out.lon, out.lat), crs="EPSG:4326").within(coverage)
    out = out[inside.values].reset_index(drop=True)
    if limit and len(out) > limit:
        # Preserve the mix: half positives, quarter each of near/background
        keep = pd.concat(
            [
                out[out.kind == "positive"].head(max(limit // 2, 1)),
                out[out.kind == "near_negative"].head(max(limit // 4, 1)),
                out[out.kind == "background"].head(max(limit // 4, 1)),
            ]
        )
        out = keep.head(limit).reset_index(drop=True)
    return out


def _burn_mask(labels: gpd.GeoDataFrame, transform, crs, shape) -> np.ndarray:
    """Rasterize PV polygons onto a window grid. Big arrays -> 1, small -> -1 (ignore).

    Placement "ignore" is -1 at any size: a polygon known to be PV but not a trustworthy
    outline of it (German OSM rooftop polygons over 2,000 m2 trace whole roofs, CLAUDE.md),
    so the loss neither learns it as PV nor as background. It never seeds a positive."""
    mask = np.zeros(shape, dtype="int16")
    lab_utm = labels.to_crs(crs)
    # The size test reads the installation's area where the labels carry one
    # (`_overpass_labels(row_cluster_m=...)`: a row of a large array is PV); each member is
    # still burned at its own shape, and `all_touched` covers the gaps between rows under 10 m.
    size = labels["inst_area_m2"] if "inst_area_m2" in labels.columns else labels["area_m2"]
    big = [
        (g, 1) for g, a, p in zip(lab_utm.geometry, size, labels.placement)
        if not g.is_empty and a >= MIN_PV_AREA and p != "ignore"
        and g.geom_type in ("Polygon", "MultiPolygon")
    ]
    small = [
        (g, 1) for g, a, p in zip(lab_utm.geometry, size, labels.placement)
        if not g.is_empty and (
            (a < MIN_PV_AREA and p in ("rooftop", "ground", "small")) or p == "ignore"
        )
        and g.geom_type in ("Polygon", "MultiPolygon")
    ]
    if small:
        ign = rio_features.rasterize(
            small, out_shape=shape, transform=transform, fill=0, all_touched=True, dtype="uint8"
        )
        mask[ign == 1] = -1
    if big:
        pv = rio_features.rasterize(
            big, out_shape=shape, transform=transform, fill=0, all_touched=True, dtype="uint8"
        )
        mask[pv == 1] = 1
    return mask


def _burn_fraction(labels: gpd.GeoDataFrame, transform, crs, shape, factor: int = 10) -> np.ndarray:
    """Sub-pixel PV coverage fraction per 10 m pixel: rasterize ALL placements (including
    sub-MIN_PV_AREA "small" arrays - the whole point of the regression task) at `factor`x
    resolution (~1 m with the default), then block-mean back down to the native grid.
    `all_touched=False` at the hi-res grid keeps the area estimate honest - `all_touched=True`
    would inflate every polygon by a partial-pixel halo at 1 m too."""
    lab_utm = labels.to_crs(crs)
    polys = [
        (g, 1) for g, p in zip(lab_utm.geometry, labels.placement)
        if not g.is_empty and p in ("rooftop", "ground", "small")
        and g.geom_type in ("Polygon", "MultiPolygon")
    ]
    hi_shape = (shape[0] * factor, shape[1] * factor)
    hi_transform = transform * rasterio.Affine.scale(1.0 / factor)
    if not polys:
        return np.zeros(shape, dtype="float32")
    hi = rio_features.rasterize(
        polys, out_shape=hi_shape, transform=hi_transform, fill=0, all_touched=False,
        dtype="uint8",
    )
    frac = hi.reshape(shape[0], factor, shape[1], factor).mean(axis=(1, 3))
    return frac.astype("float32")


def _write_tif(path: Path, arr: np.ndarray, transform, crs, dtype: str) -> None:
    arr = arr if arr.ndim == 3 else arr[None]
    predictor = 3 if dtype.startswith("float") else 2
    with rasterio.open(
        path, "w", driver="GTiff", width=arr.shape[2], height=arr.shape[1], count=arr.shape[0],
        dtype=dtype, crs=crs, transform=transform, compress="deflate", predictor=predictor,
    ) as dst:
        dst.write(arr)


def _crop(arr: np.ndarray, size: int) -> tuple[np.ndarray, int, int]:
    """Center crop/pad trailing (y, x) dims to exactly (size, size).

    Returns (cropped, ox, oy): the column/row offset removed from the top-left,
    needed to keep the geotransform aligned with the cropped grid.
    """
    y, x = arr.shape[-2], arr.shape[-1]
    oy, ox = max((y - size) // 2, 0), max((x - size) // 2, 0)
    arr = arr[..., oy : oy + size, ox : ox + size]
    if arr.shape[-2] < size or arr.shape[-1] < size:
        pad = [(0, 0)] * (arr.ndim - 2) + [
            (0, size - arr.shape[-2]), (0, size - arr.shape[-1])
        ]
        arr = np.pad(arr, pad)
    return arr, ox, oy


def _tile_of(lon: float, lat: float, comp_idx: CompositeIndex) -> str | None:
    from shapely.geometry import Point

    hit = comp_idx.index[comp_idx.index.contains(Point(lon, lat))]
    if hit.empty:
        return None
    return Path(hit.iloc[0].path).parent.name


def _overpass_labels(path: Path, min_area_m2: float = 400.0,
                     row_cluster_m: float | None = None) -> gpd.GeoDataFrame:
    """Normalize an Overpass-fetched solar parquet (overpass.build_overpass_labels)
    to the schema load_solar_labels returns, so AOIs without a rooftopsenti dataset
    (e.g. India) can train from live OSM: polygons >= min_area keep their classified
    rooftop/ground placement (unknown -> ground, mirroring rooftopsenti's "large
    off-building = ground-mount" rule); smaller ones become the "small" ignore class.

    `row_cluster_m` (the AOI's `osm_row_cluster_m`, `labels.row_cluster_m`) groups features
    within that distance into one installation (`labels.group_installations`): panel rows
    mapped one way each. The size test then reads the installation's area (`inst_area_m2`),
    so rows of a 5,000 m2 array train as PV instead of as ignore, and every member takes the
    placement of the installation's largest member. Without it every feature is its own
    installation (`installation` = position, `inst_area_m2` = `area_m2`), as before."""
    labels = gpd.read_parquet(path)
    labels = labels[labels.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    labels = labels.rename(columns={"id": "osm_id"})
    if "placement" not in labels.columns:
        # A raw re-pull (e.g. a freshness check via `overpass-labels --bbox`) may
        # predate `classify_placement` -- treat as unclassified rather than crash on
        # the `.placement` access below; the big/small split still applies.
        labels["placement"] = "unknown"
    labels = labels.reset_index(drop=True)
    if row_cluster_m:
        from earthpv.labels import group_installations

        labels = labels.join(group_installations(labels, row_cluster_m))
    else:
        labels["installation"] = np.arange(len(labels), dtype="int64")
        labels["inst_area_m2"] = labels["area_m2"].to_numpy(float)
    big = labels.inst_area_m2 >= min_area_m2
    labels.loc[big & (labels.placement == "unknown"), "placement"] = "ground"
    if row_cluster_m:
        # One placement per installation: its largest member's (a plant's, when rows sit in one).
        lead = labels.sort_values("area_m2", ascending=False).drop_duplicates("installation")
        labels["placement"] = labels["installation"].map(lead.set_index("installation")["placement"])
    labels.loc[~big, "placement"] = "small"
    return labels[["osm_id", "placement", "area_m2", "installation", "inst_area_m2",
                   "geometry"]].reset_index(drop=True)


def build_chips(
    aoi: str, labels_dir: Path, out_dir: Path, limit: int = 0, seasonal: bool = False,
    fraction: bool = False, max_positives: int = 0, region_filter: Path | None = None,
    register: Path | None = None, register_cutoff: str | None = None,
    register_min_kwp: float = 30.0,
) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    # Fraction chips live in a parallel tree so the binary-segmentation chips are untouched.
    out_dir = Path(out_dir) / (f"{aoi}_fraction" if fraction else aoi)
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "masks").mkdir(parents=True, exist_ok=True)
    region_gdf = gpd.read_parquet(region_filter) if region_filter else None

    source_region = cfg.get("source_region")
    composed = Path("data/composites") / aoi
    overpass_path = _newest_overpass_path(aoi, labels_dir)
    if not source_region and not (
        composed.exists() and any(composed.glob("composites/*/composite_0.tif"))
        and overpass_path.exists()
    ):
        raise NotImplementedError(
            f"AOI '{aoi}' has no source_region; training needs composed imagery under "
            f"{composed} (run `compose`) plus Overpass labels at {overpass_path} "
            "(run `overpass-labels`)."
        )
    # Two-season stack: chips get [base 10 bands, contrast-window 10 bands]. When the
    # AOI's composed cells already carry composite_1 the stack is read locally;
    # otherwise (germany: single-layer rooftopsenti COGs) the contrast season is
    # fetched per chip from STAC on the base window's exact grid.
    stack_window = tuple(cfg["stack_window"]) if cfg.get("stack_window") else None
    # Imagery: prefer composites built by the `compose` stage for this AOI (mirrors
    # infer.py) - e.g. punjab trains on its composed cells with pakistan_500 labels.
    fetch_contrast = False
    if composed.exists() and any(composed.glob("composites/*/composite_0.tif")):
        comp_idx = CompositeIndex(composed, layers=2 if stack_window else 1)
    else:
        comp_idx = CompositeIndex(Path(settings.raw["local_root"]) / source_region)
        fetch_contrast = stack_window is not None
    coverage = comp_idx.coverage
    # Labels: rooftopsenti's curated set when the AOI has one; fresh Overpass OSM
    # otherwise (also used when a source_region exists but the AOI-named Overpass
    # file was fetched deliberately - the fresher source wins).
    if overpass_path.exists():
        from earthpv.labels import row_cluster_m

        rows_m = row_cluster_m(aoi)
        labels = _overpass_labels(overpass_path, row_cluster_m=rows_m)
        # Parks OSM tags as planned, under construction or disused: ignore, not PV
        # (earthpv.osm_lifecycle, owner 2026-12-17; a no-op for an AOI never pulled).
        from earthpv.osm_lifecycle import ignore_not_built

        labels = ignore_not_built(labels, aoi, Path(labels_dir))
        log.info("Using Overpass labels from %s%s", overpass_path,
                 f" (rows within {rows_m:g} m grouped: {labels.installation.nunique():,} "
                 f"installations of {len(labels):,} features)" if rows_m else "")
    else:
        labels = load_solar_labels(Path(settings.raw["local_root"]) / source_region)
    labels = labels[labels.geometry.centroid.within(coverage)].reset_index(drop=True)
    register_points = (
        load_register_points(register, cutoff=register_cutoff, min_kwp=register_min_kwp)
        if register is not None else None
    )
    if register_points is not None:
        log.info("Register ignore: %d geolocated units from %s", len(register_points), register)
    log.info(
        "AOI %s: %d composite tiles, %d labels in coverage (%s)",
        aoi, len(comp_idx.index), len(labels),
        labels.placement.value_counts().to_dict(),
    )

    rng = np.random.default_rng(42)
    centers = sample_chip_centers(
        labels, coverage, rng, limit,
        min_seed_area=0.0 if fraction else MIN_PV_AREA,
        max_positives=max_positives, region_filter=region_gdf,
    )
    val_tiles = set(cfg.get("val_tiles", []))
    log.info(
        "Sampling %d chips (%s)%s", len(centers), centers.kind.value_counts().to_dict(),
        f", contrast window {stack_window} via {'STAC' if fetch_contrast else 'local layers'}"
        if stack_window else "",
    )

    n_bands = len(MODEL_BANDS) * (2 if stack_window else 1)

    def _build_one(row) -> dict | None:
        cid = _chip_id(row.lon, row.lat)
        img_path = out_dir / "images" / f"{cid}.tif"
        mask_path = out_dir / "masks" / f"{cid}.tif"
        tile = _tile_of(row.lon, row.lat, comp_idx)
        try:
            if not (img_path.exists() and mask_path.exists()):
                res = comp_idx.read_window(_chip_bbox(row.lon, row.lat))
                if res is None:
                    return None
                arr, transform, crs = res
                arr = arr[:n_bands if not fetch_contrast else len(MODEL_BANDS)]
                arr, ox, oy = _crop(arr, CHIP_SIZE)
                # Shift the geotransform to the cropped top-left so the mask aligns
                transform = transform * rasterio.Affine.translation(ox, oy)
                if fetch_contrast:
                    from odc.geo.geobox import GeoBox

                    from earthpv.imagery import annual_composite

                    gbox = GeoBox((CHIP_SIZE, CHIP_SIZE), transform, crs)
                    cres = annual_composite(
                        _chip_bbox(row.lon, row.lat), date_range=stack_window,
                        geobox=gbox, max_cloud=60,
                    )
                    contrast = (
                        cres[0] if cres is not None
                        else np.zeros_like(arr[: len(MODEL_BANDS)])
                    )
                    if cres is None:
                        log.warning("chip %s: no contrast-season scenes, zero-filled", cid)
                    arr = np.concatenate([arr, contrast.astype(arr.dtype)], axis=0)
                win_labels = labels[labels.geometry.intersects(_bbox_poly(row.lon, row.lat))]
                _write_tif(img_path, arr, transform, crs, "uint16")
                if fraction:
                    mask = _burn_fraction(win_labels, transform, crs, arr.shape[-2:])
                    _write_tif(mask_path, mask, transform, crs, "float32")
                else:
                    mask = _burn_mask(win_labels, transform, crs, arr.shape[-2:])
                    if register_points is not None:
                        mask, _ = burn_register_ignore(
                            mask, register_points, transform, crs, normalized=True
                        )
                    _write_tif(mask_path, mask.astype("int16"), transform, crs, "int16")
        except Exception as e:  # noqa: BLE001 - one bad chip must not kill the run
            log.warning("chip %s failed: %s", cid, e)
            return None
        with rasterio.open(mask_path) as m:
            band = m.read(1)
        split = "val" if tile in val_tiles else "train"
        pv_pixels = int((band > 0).sum()) if fraction else int((band == 1).sum())
        record = dict(chip_id=cid, lon=row.lon, lat=row.lat, kind=row.kind, tile=tile,
                      split=split, pv_pixels=pv_pixels, image=str(img_path), mask=str(mask_path))
        if fraction:
            record["pv_frac_sum"] = float(band.sum())
        return record

    rows = [row for _, row in centers.iterrows()]
    records = []
    if fetch_contrast:
        # STAC-bound: overlap the network waits. Searches are serialized inside
        # annual_composite; the COG reads parallelize.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as ex:
            for rec in tqdm(ex.map(_build_one, rows), total=len(rows), desc="chips"):
                if rec:
                    records.append(rec)
    else:
        for row in tqdm(rows, desc="chips"):
            rec = _build_one(row)
            if rec:
                records.append(rec)

    index = pd.DataFrame(records)
    index_path = out_dir / "index.parquet"
    index.to_parquet(index_path)
    log.info(
        "Wrote %d chips (%d with PV, %d val) -> %s",
        len(index), int((index.pv_pixels > 0).sum()) if len(index) else 0,
        int((index.split == "val").sum()) if len(index) else 0, index_path,
    )
    return index_path


def _bbox_poly(lon: float, lat: float):
    from shapely.geometry import box

    return box(*_chip_bbox(lon, lat))


def quadrat_chip_centers(
    boundary, per_quadrat: int, rng: np.random.Generator, margin_m: float = 120.0,
) -> tuple[list[tuple[float, float]], float]:
    """Chip centres covering a quadrat boundary, and the share of it they actually cover.

    A quadrat only supervises the pixels inside its boundary, so any mapped ground falling
    outside every chip window is supervision paid for by a mapper and then thrown away.
    A geodesic square of 1-1.5 km fits inside one 2.24 km chip with room to jitter, which
    is why this used to be one centred window; a **hand-drawn** boundary need not, and a
    long thin one following a canal or a ring road can exceed the window in one dimension
    while still being ~1 km2 in area. So:

    - Boundary fits: one centred window per chip, jittered as far as keeps the whole
      boundary in frame. Identical to the previous behaviour for an axis-aligned square
      (whose polygon centroid is its bbox centre), so existing quadrats are unaffected.
    - Boundary does not fit: tile the bbox into as few windows as cover it, keep the ones
      that actually touch the boundary, and spread `per_quadrat` over them round-robin.

    The returned coverage fraction is logged by the caller and recorded per chip, so
    truncation is loud rather than silent either way.
    """
    from shapely.geometry import box as shapely_box
    from shapely.ops import unary_union

    bminx, bminy, bmaxx, bmaxy = boundary.bounds
    cx, cy = (bminx + bmaxx) / 2.0, (bminy + bmaxy) / 2.0
    m_per_deg_x = 111_320.0 * np.cos(np.radians(cy))
    span_x_m, span_y_m = (bmaxx - bminx) * m_per_deg_x, (bmaxy - bminy) * 110_540.0
    usable = CHIP_M - 2.0 * margin_m

    # Tile only when the boundary genuinely does NOT fit a chip. A boundary that fits with
    # less than `margin_m` to spare still gets one centred window, with the jitter shrinking
    # to zero -- gating this on `usable` instead would tile a 2,138 m box inside a 2,240 m
    # chip into four windows and quadruple its chip count for no coverage gain.
    if span_x_m <= CHIP_M and span_y_m <= CHIP_M:
        off = max(min(CHIP_M - span_x_m, CHIP_M - span_y_m) / 2.0 - margin_m, 0.0)
        centers = []
        for _ in range(per_quadrat):
            centers.append((cx + rng.uniform(-off, off) / m_per_deg_x,
                            cy + rng.uniform(-off, off) / 110_540.0))
        return centers, 1.0

    n_x, n_y = int(np.ceil(span_x_m / usable)), int(np.ceil(span_y_m / usable))
    step_x, step_y = usable / m_per_deg_x, usable / 110_540.0
    tiles = []
    for i in range(n_x):
        for j in range(n_y):
            tx = cx + (i - (n_x - 1) / 2.0) * step_x
            ty = cy + (j - (n_y - 1) / 2.0) * step_y
            if shapely_box(*_chip_bbox(tx, ty)).intersects(boundary):
                tiles.append((tx, ty))
    if not tiles:  # cannot happen for a non-empty boundary, but never return an empty plan
        tiles = [(cx, cy)]

    covered = unary_union([shapely_box(*_chip_bbox(tx, ty)) for tx, ty in tiles])
    frac = float(boundary.intersection(covered).area / boundary.area) if boundary.area else 0.0
    # Jitter is per tile and small here: the tiling is already the minimum that covers the
    # boundary, so a large offset would push mapped ground back out of frame.
    off = min(margin_m, 60.0)
    centers = []
    for k in range(per_quadrat):
        tx, ty = tiles[k % len(tiles)]
        centers.append((tx + rng.uniform(-off, off) / m_per_deg_x,
                        ty + rng.uniform(-off, off) / 110_540.0))
    return centers, frac


def build_quadrat_fraction_chips(
    aoi: str,
    labels_dir: Path,
    out_dir: Path,
    per_quadrat: int = 12,
    quadrats: list[str] | None = None,
    seed: int = 42,
) -> Path:
    """Fraction chips from the calibration quadrats, with everything OUTSIDE a quadrat's
    boundary burned as `ignore`.

    Why this is not just `build_chips --region-filter <boundaries>`: a chip is
    `CHIP_M` = 2,240 m on a side (5.02 km2) and a quadrat is 0.49-2.25 km2, so
    **measured 18.8% of an ordinary "quadrat chip" is the completeness-mapped ground and
    81.2% is the surrounding national OSM snapshot**. Oversampling such chips (what the
    v2 retrain did, 20x) therefore oversamples mostly *unverified* labels, where
    unmapped small PV is burned as 0 and actively teaches the model to suppress exactly
    the signal the quadrats were mapped to supply. That is a plausible mechanism for v2
    scoring worse than v1 on Lahore's own ground truth, and it means the "train on the
    calibration grounds" idea has not actually been tested yet.

    Here the fraction target is kept only inside the boundary; every pixel outside it
    becomes `IGNORE_VALUE`, which `losses.TargetWeightedMSE` masks out of both loss and
    gradient. The image still carries the full 5 km2 of context -- only the supervision
    is confined to the ground that was actually swept.

    Masks are written **float32**, like `_burn_fraction`'s other output and unlike
    `build_hard_negative_chips`' int16 binary masks, so a fraction corpus stays one dtype
    and one target semantics throughout.

    Caveat this cannot fix: quadrats were mapped against high-res imagery that is
    generally *older* than the Sentinel-2 composite, so installations built in between
    exist in the image and not in the labels, and are burned as 0 inside the boundary --
    real false negatives in the training target. Nothing here detects those; the
    evaluation side has to treat apparent false positives as candidate new installations
    rather than errors.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Reuse roofclf's discovery + newest-pull rules rather than reimplementing them, so a
    # re-pulled quadrat feeds training and evaluation from the same file.
    from earthpv.roofclf import _newest_solar, discover_quadrats, load_boundary

    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    out_dir = Path(out_dir) / f"{aoi}_quadrat_fraction"
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "masks").mkdir(parents=True, exist_ok=True)

    composed = Path("data/composites") / aoi
    if composed.exists() and any(composed.glob("composites/*/composite_0.tif")):
        comp_idx = CompositeIndex(composed)
    else:
        comp_idx = CompositeIndex(Path(settings.raw["local_root"]) / cfg.get("source_region"))

    stems = quadrats or discover_quadrats(Path(labels_dir), farm=False)
    rng = np.random.default_rng(seed)
    val_tiles = set(cfg.get("val_tiles", []))
    records: list[dict] = []

    for stem in stems:
        bpath = Path(labels_dir) / f"{stem}_boundary.geojson"
        spath = _newest_solar(stem, Path(labels_dir))
        if not bpath.exists() or spath is None:
            log.warning("quadrat %s: missing boundary or solar pull, skipped", stem)
            continue
        boundary = load_boundary(bpath)
        labels = _overpass_labels(spath, min_area_m2=MIN_PV_AREA)
        # Jitter, but only as far as keeps the whole quadrat inside the chip window --
        # otherwise part of the mapped ground falls outside the frame and is lost. The
        # project's anti-tiling invariant wants positives off-centre; here the quadrat's
        # own installations are spread across it, so the residual centre bias is on the
        # box, not on any array. A boundary too large for one window is tiled instead.
        centers, covered_frac = quadrat_chip_centers(boundary, per_quadrat, rng)
        n_windows = len({(round(x, 5), round(y, 5)) for x, y in centers})
        log.info("quadrat %s: %d labels, %d chip centre(s), boundary coverage %.3f",
                 stem, len(labels), n_windows, covered_frac)
        if covered_frac < 0.999:
            # Never silent: this is mapped ground that a human paid for and the corpus
            # cannot see. Splitting the boundary into pieces that each fit a 2.24 km
            # window is the fix on the mapping side.
            log.warning("quadrat %s: chip windows cover only %.1f%% of the boundary -- "
                        "%.1f%% of the mapped ground is outside every chip and will not be "
                        "supervised", stem, covered_frac * 100, (1 - covered_frac) * 100)

        for lon, lat in centers:
            cid = _chip_id(lon, lat)
            img_path = out_dir / "images" / f"{cid}.tif"
            mask_path = out_dir / "masks" / f"{cid}.tif"
            tile = _tile_of(lon, lat, comp_idx)
            try:
                if not (img_path.exists() and mask_path.exists()):
                    res = comp_idx.read_window(_chip_bbox(lon, lat))
                    if res is None:
                        continue
                    arr, transform, crs = res
                    arr = arr[: len(MODEL_BANDS)]
                    arr, ox, oy = _crop(arr, CHIP_SIZE)
                    transform = transform * rasterio.Affine.translation(ox, oy)
                    shape = arr.shape[-2:]
                    win_labels = labels[labels.geometry.intersects(_bbox_poly(lon, lat))]
                    frac = _burn_fraction(win_labels, transform, crs, shape)
                    inside = rio_features.rasterize(
                        [(gpd.GeoSeries([boundary], crs="EPSG:4326").to_crs(crs).iloc[0], 1)],
                        out_shape=shape, transform=transform, fill=0, all_touched=False,
                        dtype="uint8",
                    ).astype(bool)
                    frac[~inside] = IGNORE_VALUE
                    _write_tif(img_path, arr, transform, crs, "uint16")
                    _write_tif(mask_path, frac.astype("float32"), transform, crs, "float32")
            except Exception as e:  # noqa: BLE001 - one bad chip must not kill the run
                log.warning("quadrat chip %s failed: %s", cid, e)
                continue
            with rasterio.open(mask_path) as m:
                band = m.read(1)
            sup = band != IGNORE_VALUE
            records.append(dict(
                chip_id=cid, lon=lon, lat=lat, kind="quadrat", tile=tile,
                split="val" if tile in val_tiles else "train",
                pv_pixels=int((band > 0).sum()), image=str(img_path), mask=str(mask_path),
                pv_frac_sum=float(band[sup].sum()), quadrat=stem,
                supervised_frac=float(sup.mean()),
                # Per-quadrat, not per-chip: the share of the boundary any chip window
                # reaches. 1.0 for every boundary that fits one window. Recorded so a
                # corpus built from a truncated boundary can be identified after the fact
                # rather than only from a log line that has since scrolled away.
                boundary_covered_frac=round(covered_frac, 4),
            ))

    index = pd.DataFrame(records)
    if index.empty:
        raise RuntimeError("no quadrat chips built - check boundaries/composite coverage")
    index_path = out_dir / "index.parquet"
    index.to_parquet(index_path)
    log.info(
        "Wrote %d quadrat fraction chips across %d quadrats (mean supervised area %.1f%% "
        "of a chip, mean PV coverage sum %.1f px) -> %s",
        len(index), index.quadrat.nunique(), index.supervised_frac.mean() * 100,
        index.pv_frac_sum.mean(), index_path,
    )
    return index_path


def build_hard_negative_chips(
    aoi: str, centers_path: Path, labels_dir: Path, out_dir: Path,
    register: Path | None = None, register_cutoff: str | None = None,
    register_min_kwp: float = 30.0,
) -> Path:
    """Cut real chips at hard_negatives.py's confirmed centers, into a chip set
    parallel to the AOI's normal one (e.g. `<aoi>_hard_neg/`) so it can be added to
    `scripts/merge_chip_index.py`'s AOI list independently.

    Images always come from the AOI's current composites (matching every other chip);
    the older-year comparison used to confirm these as negatives is a filtering-only
    artifact and never enters the training image itself. The mask is still burned from
    the real label set as a safety net against staleness between when hard_negatives.py
    ran its OSM-exclusion query and when this cuts chips (should be all-zero throughout)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    out_dir = Path(out_dir) / f"{aoi}_hard_neg"
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "masks").mkdir(parents=True, exist_ok=True)

    source_region = cfg.get("source_region")
    composed = Path("data/composites") / aoi
    overpass_path = _newest_overpass_path(aoi, labels_dir)
    if composed.exists() and any(composed.glob("composites/*/composite_0.tif")):
        comp_idx = CompositeIndex(composed)
    else:
        comp_idx = CompositeIndex(Path(settings.raw["local_root"]) / source_region)
    if overpass_path.exists():
        from earthpv.osm_lifecycle import ignore_not_built

        labels = ignore_not_built(_overpass_labels(overpass_path), aoi, Path(labels_dir))
    else:
        labels = load_solar_labels(Path(settings.raw["local_root"]) / source_region)

    centers = pd.read_parquet(centers_path)
    register_points = (
        load_register_points(register, cutoff=register_cutoff, min_kwp=register_min_kwp)
        if register is not None else None
    )
    if register_points is not None:
        log.info("Register ignore: %d geolocated units from %s", len(register_points), register)
    val_tiles = set(cfg.get("val_tiles", []))
    log.info("Cutting %d hard-negative chips for %s", len(centers), aoi)

    def _build_one(row) -> dict | None:
        cid = _chip_id(row.lon, row.lat)
        img_path = out_dir / "images" / f"{cid}.tif"
        mask_path = out_dir / "masks" / f"{cid}.tif"
        tile = _tile_of(row.lon, row.lat, comp_idx)
        try:
            if not (img_path.exists() and mask_path.exists()):
                res = comp_idx.read_window(_chip_bbox(row.lon, row.lat))
                if res is None:
                    return None
                arr, transform, crs = res
                arr = arr[: len(MODEL_BANDS)]
                arr, ox, oy = _crop(arr, CHIP_SIZE)
                transform = transform * rasterio.Affine.translation(ox, oy)
                win_labels = labels[labels.geometry.intersects(_bbox_poly(row.lon, row.lat))]
                _write_tif(img_path, arr, transform, crs, "uint16")
                mask = _burn_mask(win_labels, transform, crs, arr.shape[-2:])
                if register_points is not None:
                    mask, _ = burn_register_ignore(
                        mask, register_points, transform, crs, normalized=True
                    )
                _write_tif(mask_path, mask.astype("int16"), transform, crs, "int16")
        except Exception as e:  # noqa: BLE001 - one bad chip must not kill the run
            log.warning("chip %s failed: %s", cid, e)
            return None
        with rasterio.open(mask_path) as m:
            band = m.read(1)
        split = "val" if tile in val_tiles else "train"
        return dict(
            chip_id=cid, lon=row.lon, lat=row.lat, kind="hard_negative", tile=tile,
            split=split, pv_pixels=int((band == 1).sum()), image=str(img_path), mask=str(mask_path),
            # osm_negatives' centers name their class, so a retrain can be scored per class
            **({"osm_class": row["osm_class"]} if "osm_class" in row.index else {}),
        )

    records = []
    for _, row in tqdm(list(centers.iterrows()), desc="hard_neg_chips"):
        rec = _build_one(row)
        if rec:
            records.append(rec)

    index = pd.DataFrame(records)
    index_path = out_dir / "index.parquet"
    # Merge with any existing index: hard negatives arrive from several confirmers
    # (bi-temporal building check, vegetation veto) in separate runs, and a plain
    # overwrite would silently de-index every earlier run's chips.
    if index_path.exists() and len(index):
        prev = pd.read_parquet(index_path)
        kept = prev[~prev.chip_id.isin(index.chip_id)]
        if len(kept):
            log.info("Merging with existing index: %d prior chips kept", len(kept))
            index = pd.concat([kept, index], ignore_index=True)
    index.to_parquet(index_path)
    n_leaked = int((index.pv_pixels > 0).sum()) if len(index) else 0
    if n_leaked:
        log.warning(
            "%d/%d hard-negative chips actually rasterized PV pixels from the label set "
            "(stale exclusion vs. current labels) -- inspect before training on this set",
            n_leaked, len(index),
        )
    log.info("Wrote %d hard-negative chips (%d val) -> %s",
              len(index), int((index.split == "val").sum()) if len(index) else 0, index_path)
    return index_path

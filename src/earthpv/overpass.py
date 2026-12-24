"""Direct OpenStreetMap solar-PV fetch via the Overpass API.

Overture Maps' periodic snapshot (`overture_release` in aoi.yaml) lags live OSM edits
by weeks to months - a mapper who just finished surveying a city's rooftop PV won't
show up there yet. Overpass queries live OSM state directly, at the cost of being a
single public API (rate-limited, no bbox row-group pruning). Output matches
`overture.fetch_solar`'s schema (id, class, generator_source, plant_source,
generator_place, osm_location, kind, geometry) so it's a drop-in alternative source
for `labels.classify_placement` / `labels.build_labels`.

Supports a region either as an explicit bbox or as a place name resolved by Overpass
itself (`area["name"=...]`), so no separate geocoder dependency is needed.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
from shapely.geometry import Point, Polygon
from shapely.ops import polygonize, unary_union

log = logging.getLogger(__name__)

Bbox = tuple[float, float, float, float]

# Public mirrors, tried in order; the main instance is rate-limited and occasionally
# down, so fall back rather than fail outright on a single-mapper-region request.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    # Added 2026-09-23: overpass.openstreetmap.ru was refusing connections outright and
    # overpass-api.de 504ing most tiles during the Vietnam/India pulls, leaving one live
    # mirror. The truncation check in `_run_query` applies to every mirror equally.
    "https://overpass.private.coffee/api/interpreter",
    # Added 2026-10-11: with overpass-api.de 429/504ing, kumi and private.coffee 500ing
    # and overpass.openstreetmap.ru not accepting connections, VK's public instance was the
    # one answering (data minutes old). Ahead of .ru, which only fails slowly.
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.openstreetmap.ru/api/interpreter",
]

# Only try overpass.ch ahead of the public mirrors when a key file is configured.
# See the Labels section in docs/reproduce.md.
OVERPASS_CH_ENDPOINT = "https://api.overpass.ch/v1/interpreter"
_KEY_FILE_VAR = "EARTHPV_OVERPASS_CH_KEY_FILE"
OVERPASS_CH_KEY_FILE = Path(os.environ.get(_KEY_FILE_VAR, "~/.config/earthpv/overpass_ch_key"))

# `generator:source=solar` covers single installations (rooftop or ground-mount);
# `plant:source=solar` covers solar-farm perimeters. Mirrors overture.fetch_solar's
# two source tags exactly so downstream classification is identical either way.
_SELECTORS = ['["generator:source"="solar"]', '["plant:source"="solar"]']


def _build_query(region_filter: str, timeout: int) -> str:
    clauses = "\n".join(f'  nwr{sel}{region_filter};' for sel in _SELECTORS)
    # `meta` (not `body`) so each element carries its last-edit `timestamp` -- OSM mapping
    # passes lag real-world installation growth (docs/calibration-mapping-protocol.md:
    # "PV in Pakistan grows fast... a quadrat mapped against year-old imagery reads as
    # 'model overcounts' when the model simply sees newer panels"), and a candidate whose
    # polygon gets REPLACED by a mapped feature (postprocess.replace_with_osm_geometry)
    # inherits that feature's age with no signal of its own that it might be stale.
    return f"[out:json][timeout:{timeout}];\n(\n{clauses}\n);\nout meta geom;"


def _query_bbox(bbox: Bbox, timeout: int) -> str:
    xmin, ymin, xmax, ymax = bbox
    # Overpass bbox order is south,west,north,east (lat/lon, not lon/lat).
    return _build_query(f"({ymin},{xmin},{ymax},{xmax})", timeout)


def _query_place(place: str, timeout: int) -> str:
    escaped = place.replace('"', '\\"')
    prelude = f'area["name"="{escaped}"]->.searchArea;\n'
    clauses = "\n".join(f'  nwr{sel}(area.searchArea);' for sel in _SELECTORS)
    return f"[out:json][timeout:{timeout}];\n{prelude}(\n{clauses}\n);\nout meta geom;"


# overpass-api.de's reverse proxy 406s the default python-requests User-Agent
# (treated as a generic bot); a descriptive UA is enough to pass.
_HEADERS = {"User-Agent": "earthpv-solar-labels/1.0 (research tool; contact via repo issues)"}


class OverpassTruncated(RuntimeError):
    """An Overpass response that is a partial answer rather than an answer.

    Overpass signals a query it could not finish with a top-level `remark` ("Query timed
    out", "out of memory") and returns whatever it had already collected -- HTTP 200, valid
    JSON, fewer elements. Treating that as data is how a quadrat silently acquires a
    fraction of its ground truth: measured 2026-08-05 on the 6.61 km2 Lahore DHA-5 box,
    one pull yielded 68 installations where the correct answer is ~1,100, inside a box that
    fully contains a 1 km2 box already known to hold 1,034.
    """


class OverpassStale(RuntimeError):
    """A mirror whose database lags live OSM by more than `MAX_AGE_H` hours.

    Found 2026-11-14 on Nigeria's national pull: one 5x5 tile came back from a mirror whose
    data predated 2026-09-23, so 132 solar ways created that day (still live, version 1)
    were silently missing and the tile read 157 features against September's 289. The
    response was complete by its own measure (no `remark`), so the truncation check could
    not see it. Every Overpass reply carries `osm3s.timestamp_osm_base`; a reply older than
    the limit fails over to the next mirror like a truncated one.
    `EARTHPV_OVERPASS_MAX_AGE_H` sets the limit (default 72); 0 switches the check off.
    """


MAX_AGE_H = float(os.environ.get("EARTHPV_OVERPASS_MAX_AGE_H", "72"))


def _check_fresh(url: str, data: dict) -> None:
    base = (data.get("osm3s") or {}).get("timestamp_osm_base")
    if not base or MAX_AGE_H <= 0:
        return
    try:
        ts = datetime.fromisoformat(base.replace("Z", "+00:00"))
    except ValueError:
        return
    age_h = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    if age_h > MAX_AGE_H:
        raise OverpassStale(f"{url} serves OSM data from {base} ({age_h / 24:.1f} days old, "
                            f"limit {MAX_AGE_H:.0f} h)")


def _overpass_ch_key() -> str | None:
    """The overpass.ch key, or None without a usable key file. Its value is never logged, not
    even where someone set the variable to the key itself instead of a file holding it."""
    path, named = OVERPASS_CH_KEY_FILE, _KEY_FILE_VAR in os.environ
    shown = f"the file {_KEY_FILE_VAR} names" if named else path
    try:
        path = path.expanduser()
        if not path.is_file():
            if named:
                log.warning("Not using overpass.ch: %s does not exist", shown)
            return None
        shared = os.name == "posix" and path.stat().st_mode & 0o077
        key = path.read_text().strip()
    except (OSError, ValueError, RuntimeError) as e:  # no access, not text, no home directory
        log.warning("Not using overpass.ch: cannot read %s (%s)", shown, type(e).__name__)
        return None
    if shared:
        log.warning("Not using overpass.ch: %s is readable by other accounts (chmod 600)", shown)
        return None
    if not key or any(ch.isspace() for ch in key):
        log.warning("Not using overpass.ch: %s does not hold a single API key", shown)
        return None
    return key


def _endpoints() -> list[tuple[str, dict]]:
    """(url, headers) in the order to try. The key goes in a header, never in the URL, which
    the warnings below and `requests`' own errors quote."""
    mirrors = [(url, _HEADERS) for url in OVERPASS_ENDPOINTS]
    key = _overpass_ch_key()
    if key is None:
        return mirrors
    return [(OVERPASS_CH_ENDPOINT, {**_HEADERS, "Authorization": f"Bearer {key}"}), *mirrors]


def _run_query(query: str, timeout: int) -> dict:
    last_err = None
    for url, headers in _endpoints():
        try:
            resp = requests.post(
                url, data={"data": query}, headers=headers,
                # (connect, read): a mirror that does not accept the connection in 30 s is
                # down, and waiting the full read budget for it cost 5.5 min per query.
                timeout=(30, timeout + 30),
            )
            resp.raise_for_status()
            data = resp.json()
            remark = data.get("remark")
            if remark:
                # Not raise_for_status-able: the HTTP call succeeded. Fail over to the next
                # mirror instead of returning a truncated element list as if it were whole.
                raise OverpassTruncated(f"{url} returned a partial result: {remark}")
            if not isinstance(data.get("elements"), list):  # a gateway's own error can come as HTTP 200
                raise OverpassTruncated(f"{url} returned no elements list")
            _check_fresh(url, data)
            return data
        except Exception as e:  # noqa: BLE001 - try the next mirror
            if url == OVERPASS_CH_ENDPOINT:
                # An authenticated service can echo request details in an error.
                log.warning("Overpass endpoint %s failed: %s", url, type(e).__name__)
            else:
                log.warning("Overpass endpoint %s failed: %s", url, e)
            last_err = e
    raise RuntimeError(f"All Overpass endpoints failed: {last_err}")


def _way_geometry(el: dict) -> Point | Polygon | None:
    coords = [(pt["lon"], pt["lat"]) for pt in el.get("geometry", []) if pt]
    if len(coords) < 2:
        return None
    if len(coords) >= 4 and coords[0] == coords[-1]:
        return Polygon(coords)
    # Open way: not the closed-ring shape a mapped panel array should have; keep the
    # centroid as a point rather than drop it silently, so the mapper's edit is still
    # visible in the output (flagged via geom_type downstream).
    return Point(coords[len(coords) // 2])


def _relation_geometry(el: dict) -> Polygon | None:
    outer = [
        [(pt["lon"], pt["lat"]) for pt in m.get("geometry", [])]
        for m in el.get("members", [])
        if m.get("role") == "outer" and m.get("geometry")
    ]
    lines = [c for c in outer if len(c) >= 2]
    if not lines:
        return None
    from shapely.geometry import LineString

    polys = list(polygonize([LineString(c) for c in lines]))
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else unary_union(polys)


def _element_geometry(el: dict):
    if el["type"] == "node":
        return Point(el["lon"], el["lat"])
    if el["type"] == "way":
        return _way_geometry(el)
    if el["type"] == "relation":
        return _relation_geometry(el)
    return None


def fetch_solar_overpass(
    bbox: Bbox | None = None, place: str | None = None, timeout: int = 180,
) -> gpd.GeoDataFrame:
    """Solar generators/plants directly from live OSM via Overpass.

    Exactly one of `bbox` or `place` must be given; `place` is resolved by Overpass's
    own `area["name"=...]` matching (works for most well-known cities/regions without
    a separate geocoding step - ambiguous or unmapped names return zero results rather
    than raising, so check the row count).
    """
    if bool(bbox) == bool(place):
        raise ValueError("Pass exactly one of bbox or place")
    query = _query_bbox(bbox, timeout) if bbox else _query_place(place, timeout)
    data = _run_query(query, timeout)
    gdf = solar_elements_to_gdf(data.get("elements", []))
    log.info(
        "Overpass returned %d solar elements (%s)", len(gdf),
        f"place={place!r}" if place else f"bbox={bbox}",
    )
    return gdf


def solar_elements_to_gdf(elements: list[dict]) -> gpd.GeoDataFrame:
    """Overpass `out meta geom` elements -> the solar label schema. Split out of
    `fetch_solar_overpass` so a response saved to disk (a hand-run `newer:` diff query,
    say) parses to exactly the same rows as a live pull."""
    rows = []
    for el in elements:
        geom = _element_geometry(el)
        if geom is None or geom.is_empty:
            continue
        tags = el.get("tags", {})
        is_plant = tags.get("plant:source") == "solar"
        rows.append({
            "id": f"osm-{el['type']}/{el['id']}",
            "class": "plant" if is_plant else "generator",
            "generator_source": tags.get("generator:source"),
            "plant_source": tags.get("plant:source"),
            "generator_place": tags.get("generator:place"),
            "osm_location": tags.get("location"),
            # Last-edit time (`out meta`), a proxy for imagery date the mapper actually
            # saw -- absent, not "recent", when the endpoint omits meta (e.g. some mirrors
            # under load); do not assume freshness on a missing value.
            "osm_timestamp": el.get("timestamp"),
            # Last editor and version, also `out meta`: a country can name the accounts whose
            # polygons are traced around the panels (`osm_panel_tracers` in configs/aoi.yaml).
            "osm_user": el.get("user"),
            "osm_version": el.get("version"),
            "geometry": geom,
        })
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326") if rows else \
        gpd.GeoDataFrame(columns=["id", "class", "generator_source", "plant_source",
                                   "generator_place", "osm_location", "osm_timestamp",
                                   "osm_user", "osm_version"],
                          geometry=[], crs="EPSG:4326")
    if not gdf.empty:
        gdf["kind"] = gdf["class"].map(lambda c: "generator" if c == "generator" else "plant")
    return gdf


def _elements_by_id(ids, out: str, timeout: int, batch: int) -> list[dict]:
    """Overpass elements looked up by id (`osm-way/123`), `batch` ids per query."""
    by_type: dict[str, list[str]] = {"node": [], "way": [], "relation": []}
    for s in ids:
        typ, num = s[len("osm-"):].split("/")
        by_type[typ].append(num)
    els = []
    for typ, nums in by_type.items():
        for k in range(0, len(nums), batch):
            q = f"[out:json][timeout:{timeout}];{typ}(id:{','.join(nums[k:k + batch])});out {out};"
            for attempt in range(4):
                try:
                    els += _run_query(q, timeout).get("elements", [])
                    break
                except RuntimeError:
                    if attempt == 3:
                        raise
                    time.sleep(60)
    return els


def element_meta_by_id(ids, timeout: int = 180, batch: int = 1000) -> pd.DataFrame:
    """`id`, `osm_user`, `osm_version` of OSM elements looked up by id (`osm-way/123`), for
    a labels file pulled before those columns existed. Cheap for the server where an area
    scan is not (the same reason `drop_solar_thermal.py --by-id` exists). An element the
    lookup does not return (deleted since) is simply absent."""
    rows = [{"id": f"osm-{el['type']}/{el['id']}", "osm_user": el.get("user"),
             "osm_version": el.get("version")} for el in _elements_by_id(ids, "meta", timeout, batch)]
    return pd.DataFrame(rows, columns=["id", "osm_user", "osm_version"])


def element_tags_by_id(ids, keys=("name", "operator"), timeout: int = 180,
                       batch: int = 1000) -> pd.DataFrame:
    """`id` plus `osm_<key>` for each tag in `keys`, looked up by id like
    `element_meta_by_id`. A tag the element does not carry is None; an element the lookup
    does not return (deleted since) is absent."""
    cols = [f"osm_{k}" for k in keys]
    rows = [{"id": f"osm-{el['type']}/{el['id']}",
             **{c: el.get("tags", {}).get(k) for c, k in zip(cols, keys)}}
            for el in _elements_by_id(ids, "tags", timeout, batch)]
    return pd.DataFrame(rows, columns=["id", *cols])


def build_overpass_labels(
    out_dir: Path,
    bbox: Bbox | None = None,
    place: str | None = None,
    name: str | None = None,
    timeout: int = 180,
    iso3: str | None = None,
) -> Path:
    """Fetch + classify + write an Overpass-sourced labels parquet, mirroring
    `labels.build_labels`'s output shape (`<name>_solar.parquet`) but from live OSM.

    `iso3` routes the placement classification's building lookups to the local VIDA
    parquet (data/vida/<iso3>.parquet) instead of Overture's remote S3, which times
    out from this machine - required for countries with no rooftopsenti cache."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from earthpv import overture
    from earthpv.config import Settings
    from earthpv.labels import classify_placement, geodesic_area_m2

    settings = Settings.load()
    solar = fetch_solar_overpass(bbox=bbox, place=place, timeout=timeout)
    if solar.empty:
        raise RuntimeError(
            f"Overpass returned no solar features for {'place=' + repr(place) if place else 'bbox=' + repr(bbox)} "
            "- check the name/bbox, or the region genuinely has no generator:source=solar / "
            "plant:source=solar tags yet."
        )

    con = overture.connect()
    solar = classify_placement(solar, con, settings, settings.rooftop_overlap_frac, iso3=iso3)
    solar["area_m2"] = [geodesic_area_m2(g) for g in solar.geometry]
    solar["geom_type"] = solar.geom_type

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = name or (place.lower().replace(" ", "_").replace(",", "") if place else "overpass_region")
    out = out_dir / f"{stem}_overpass_solar.parquet"
    solar.to_parquet(out)
    n_poly = ((solar.geom_type != "Point") & (solar.area_m2 >= 10)).sum()
    log.info(
        "Wrote %s: %d features | polygons>=10m2: %d | rooftop: %d | ground: %d | unknown: %d",
        out, len(solar), n_poly,
        (solar.placement == "rooftop").sum(), (solar.placement == "ground").sum(),
        (solar.placement == "unknown").sum(),
    )
    return out

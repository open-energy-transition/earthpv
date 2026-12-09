"""Per-pixel solar glint over one window of Sentinel-2 scenes (2026-12-04).

`glint.py` reduces each scene to a few numbers per target (a percentile inside the outline, a
median in its annulus), which is what a pose fit needs. Two uses need the pixels themselves:

- **The glint panel on the review pages** (`find_flash`, `scripts/oversize_review.py
  --glint-flash`): the one Sentinel-2 scene in which an outline lit up, shown beside the
  composite panels for the reviewer. Off by default: it reads Sentinel-2 over the network, so
  it runs only when asked and, unless overridden, only when `busy_reasons` finds no compose or
  glint pull running and enough free disk.
- **The glint-extent check** (`extent`, `scripts/glint_extent_check.py`): on the dates a mapped
  solar polygon glints, which pixels glint with it. Panels of one pose light up on the same
  dates, so pixels lit well beyond the polygon and every other mapped solar flag an
  installation mapped smaller than it is: an extension built later, a part never traced.

Both give evidence for a person and decide nothing. Glint absence proves nothing (most real
arrays never glint into a near-nadir view in a year; docs/methods/glint.md), and greenhouses,
metal roofs, wind-roughened water and small clouds glint too.

**How a pixel is called lit.** Every scene is read through a WarpedVRT onto one 10 m grid in
the target's UTM zone, so tile copies from a neighbouring zone line up. A scene is usable when
SCL finds the polygon imaged (>= 90% valid), little cloud in a frame around the window (the
frame, not the window: a glint is bright and saturated, and SCL calls it cloud), almost no
cloud shadow inside the window (a cloud casts one, a glint does not), and a window background
whose median sits near its usual level in every band (haze lifts it all). On usable scenes a
pixel is lit when, in green AND near infrared alike, it rises at least `K_SIGMA` robust sigmas
and `ABS_MIN` reflectance above its own baseline and to `RATIO_MIN` times it, and the two rise
by about as much (`WHITE_RANGE`: specular sunlight is white). The baseline is the per-pixel
median over the scenes a caller marks as baseline (dates the target did not glint), or over
every usable scene. A target glinted on a scene when enough of its pixels lit and
`CORE_MIN_PX` of them reach `CORE_REFL` in both bands, as bright as real glints are and
brighter than a field turned to bare soil (constants below). A pixel lit on more than
`PERSIST_MAX` of the other dates is a surface that changed, and never counts.

**Choosing scenes without reading them.** A year holds 70 to 300 acquisitions per point, and
reading all of them for every outline costs tens of MB each. `pick_scenes` ranks acquisitions
by the chance that a typical pose glints on them, from the scene's mean sun angles (STAC
metadata) and its view angles (one granule metadata file per relative orbit and tile): fixed
panels facing the equator at about 22 deg, plus single-axis trackers rolled east or west. The
top ones are read, with a few of the least likely as the baseline. A pose outside that prior is missed; `n_glint=0` reads every
acquisition instead.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

PC = "planetary-computer"
GLINT_BANDS = ("B03", "B08")
RGB_BANDS = ("B04", "B03", "B02")
SCL_CLOUD = (8, 9, 10)      # cloud medium and high probability, thin cirrus
SCL_SHADOW = 3              # cloud shadow: a cloud casts one, a glint does not
MAX_FRAME_CLOUD = 0.20      # cloud share allowed in the frame around the window
MAX_SHADOW = 0.005          # cloud-shadow share allowed inside the window
MIN_VALID = 0.90            # share of the polygon's pixels a usable scene must image
CLOUD_FRAME_M = 300.0       # width of the frame SCL is read over around the window
K_SIGMA = 5.0               # a lit pixel rises this many robust sigmas above its baseline
ABS_MIN = 0.05              # and at least this much reflectance
RATIO_MIN = 1.5             # and to this multiple of its baseline, in each of GLINT_BANDS
SIGMA_FLOOR = 0.015         # robust sigma never below this (glint.annotate_spikes's floor)
# What tells a glint from a surface that brightened (measured 2026-12-04). On the 1,921 spike
# dates of 400 validated France pose-survey installations that agree with their fitted pose,
# the outline's brightest pixels (p98) reach green 0.42 or more on 95% of dates (median 1.16)
# and NIR 0.54, and the two rise by about the same amount (NIR over green increment: median
# 0.89, 5-95% 0.59-1.65): specular sunlight is white. A centre-pivot field in Egypt that
# turned to bare soil (blob q0003, 2026-08-10) passed the rise test with green at most 0.31
# and an increment ratio of 1.36: the brightness floor separates it, the whiteness test alone
# does not.
WHITE_RANGE = (0.5, 2.0)    # a lit pixel's NIR increment over its green increment
CORE_REFL = 0.40            # a glint date needs pixels this bright in green AND NIR ...
CORE_MIN_PX = 2             # ... at least this many of them inside the target
PERSIST_MAX = 0.2           # a pixel lit on more than this share of the other dates changed
MAX_FAILED = 0.3            # a target whose reads failed more than this is `incomplete`
FINAL = ("flash", "none", "no_data", "lit", "dark")   # results a later run need not redo
TOL_DEG = 6.0               # pose ranking: the wider specular lobe (glint_opportunity)
TRACKER_SHARE = 0.25        # pose ranking: share of single-axis trackers in the prior
_GDAL_HTTP = dict(GDAL_HTTP_TIMEOUT="60", GDAL_HTTP_CONNECTTIMEOUT="20",
                  GDAL_HTTP_LOW_SPEED_TIME="30", GDAL_HTTP_LOW_SPEED_LIMIT="1000")


# ------------------------------------------------------------------------- resources

def busy_reasons(paths: list[Path] | tuple = (), min_free_gb: float = 5.0) -> list[str]:
    """Why a Sentinel-2 pull should wait, or an empty list.

    Compose is bandwidth-bound on this machine, and a glint pull beside it slows both, so a
    running compose (the `earthpv compose` stage, `compose_loop.sh`, the compose reducer
    check) or another glint pull (`glint_pose_survey.py pull`, `glint_quadrat_year.py`, the
    extent check) is a reason; so is less than `min_free_gb` free on any of `paths` (the
    queue's own disk guard, owner 2026-11-22)."""
    reasons: list[str] = []
    mine = _ancestors()          # this process and what launched it (`pixi run ...`)
    seen: set[str] = set()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) in mine:
            continue
        try:
            args = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        args = [a.decode(errors="ignore") for a in args if a]
        if not args:
            continue
        names = [Path(a).name for a in args]
        what = None
        if "compose_loop.sh" in names or "compose_loop_preboom.sh" in names:
            what = "a compose loop"
        elif ("earthpv.cli" in args or "earthpv" in names) and "compose" in args:
            what = "earthpv compose"
        elif "compose_reducer_check.py" in names and "compose" in args:
            what = "the compose reducer check"
        elif "glint_pose_survey.py" in names and ({"pull", "parts-pull"} & set(args)):
            what = "a glint pose pull"
        elif "glint_quadrat_year.py" in names:
            what = "a glint quadrat-year pull"
        elif "glint_extent_check.py" in names:
            what = "another glint-extent check"
        if what and what not in seen:
            seen.add(what)
            aoi = args[args.index("--aoi") + 1] if "--aoi" in args[:-1] else ""
            reasons.append(f"{what} is running{f' ({aoi})' if aoi else ''}")
    for p in paths:
        p = Path(p)
        while not p.exists() and p != p.parent:
            p = p.parent
        free = shutil.disk_usage(p).free / 1e9
        if free < min_free_gb:
            reasons.append(f"{free:.1f} GB free under {p} (< {min_free_gb:.0f} GB)")
    return reasons


def _ancestors() -> set[int]:
    """This process's pid and its ancestors'."""
    out, pid = set(), os.getpid()
    while pid > 1 and pid not in out:
        out.add(pid)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return out


def default_window(days: int = 365) -> tuple[str, str]:
    """The year of Sentinel-2 ending yesterday, as ISO dates."""
    from datetime import date, timedelta

    end = date.today() - timedelta(days=1)
    return (end - timedelta(days=days)).isoformat(), end.isoformat()


# ---------------------------------------------------------------------------- grids

def utm_crs(lon: float, lat: float) -> str:
    return f"EPSG:{(32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1}"


@dataclass(frozen=True)
class Grid:
    """A north-up grid in a UTM zone: `x0` its left edge, `y1` its top edge."""
    crs: str
    x0: float
    y1: float
    width: int
    height: int
    res: float = 10.0
    truncated: bool = False

    @property
    def transform(self):
        from rasterio.transform import from_origin

        return from_origin(self.x0, self.y1, self.res, self.res)

    @property
    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    def expanded(self, m: float) -> Grid:
        n = int(np.ceil(m / self.res))
        return Grid(self.crs, self.x0 - n * self.res, self.y1 + n * self.res,
                    self.width + 2 * n, self.height + 2 * n, self.res)

    def native(self, geom):
        """A WGS84 shapely geometry in this grid's CRS."""
        from pyproj import Transformer
        from shapely.ops import transform

        tr = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
        return transform(lambda x, y, z=None: tr.transform(x, y), geom)

    def burn(self, geoms_native, all_touched: bool = False) -> np.ndarray:
        """Boolean mask of the pixels `geoms_native` (already in this CRS) cover."""
        import rasterio.features

        geoms = [g for g in geoms_native if g is not None and not g.is_empty]
        if not geoms:
            return np.zeros(self.shape, bool)
        return rasterio.features.geometry_mask(geoms, self.shape, self.transform,
                                               invert=True, all_touched=all_touched)

    def polygon_mask(self, geom_native) -> np.ndarray:
        """Pixel centres inside the polygon, or every pixel it touches when it holds none."""
        m = self.burn([geom_native])
        return m if m.any() else self.burn([geom_native], all_touched=True)


def grid_around(geom, margin_m: float = 200.0, rel_margin: float = 0.5, max_px: int = 500,
                res: float = 10.0) -> Grid:
    """A 10 m grid over `geom` (WGS84) plus a margin of `margin_m` or `rel_margin` of its
    extent, whichever is wider, snapped to whole pixels, at most `max_px` a side around the
    centre (`truncated` then says so)."""
    rep = geom.representative_point()
    crs = utm_crs(rep.x, rep.y)
    g = Grid(crs, 0, 0, 1, 1, res).native(geom)
    x0, y0, x1, y1 = g.bounds
    m = max(margin_m, rel_margin * max(x1 - x0, y1 - y0))
    x0, y0 = np.floor((x0 - m) / res) * res, np.floor((y0 - m) / res) * res
    x1, y1 = np.ceil((x1 + m) / res) * res, np.ceil((y1 + m) / res) * res
    w, h = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    truncated = False
    if w > max_px:
        x0 = np.floor(((x0 + x1) / 2 - max_px * res / 2) / res) * res
        w, truncated = max_px, True
    if h > max_px:
        y1 = np.ceil(((y0 + y1) / 2 + max_px * res / 2) / res) * res
        h, truncated = max_px, True
    return Grid(crs, float(x0), float(y1), w, h, res, truncated)


def square_grid(cx: float, cy: float, crs: str, side_m: float, px: int) -> Grid:
    """`px` x `px` pixels over a square of `side_m` centred on (cx, cy) in `crs` (a panel)."""
    res = side_m / px
    return Grid(crs, cx - side_m / 2, cy + side_m / 2, px, px, res)


# --------------------------------------------------------------------- scene search

@dataclass
class Acq:
    """One acquisition over a point: its tile copies, the one to read first first."""
    day: str
    orbit: int | None
    items: list = field(default_factory=list)

    @property
    def time(self) -> datetime:
        return self.items[0].datetime


def search_items(bbox: tuple[float, float, float, float], start: str, end: str,
                 max_cloud: int = 90, tries: int = 5) -> list:
    """Sentinel-2 L2A items over `bbox` (lon/lat) between two ISO dates, from Planetary
    Computer, retried through its 5xx storms."""
    from earthpv import glint

    last = None
    for attempt in range(tries):
        try:
            with glint._SEARCH_LOCK:
                s = glint._pc_catalog().search(
                    collections=["sentinel-2-l2a"], bbox=list(bbox),
                    datetime=f"{start}/{end}", query={"eo:cloud_cover": {"lt": max_cloud}})
                return list(s.items())
        except Exception as e:  # noqa: BLE001 -- PC search has 5xx storms
            last = e
            log.warning("STAC search failed (%s), retry %d", e, attempt + 1)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"STAC search kept failing: {last}")


def items_by_target(targets: list[tuple[str, object]], start: str, end: str,
                    tile_deg: float = 1.0, max_cloud: int = 90) -> dict[str, list]:
    """`{key: items}` for `(key, WGS84 geometry)` targets: one search per `tile_deg` group of
    targets instead of one per target."""
    groups: dict[tuple[int, int], list[tuple[str, object]]] = {}
    for key, g in targets:
        p = g.representative_point()
        groups.setdefault((int(np.floor(p.x / tile_deg)), int(np.floor(p.y / tile_deg))),
                          []).append((key, g))
    out: dict[str, list] = {}
    for members in groups.values():
        b = np.array([g.bounds for _, g in members])
        bbox = (b[:, 0].min() - 0.01, b[:, 1].min() - 0.01, b[:, 2].max() + 0.01,
                b[:, 3].max() + 0.01)
        items = search_items(bbox, start, end, max_cloud)
        for key, _ in members:
            out[key] = items
    return out


def acquisitions(items: list, lon: float, lat: float) -> list[Acq]:
    """The acquisitions over a point, oldest first: tile copies of one pass (one UTC day,
    one relative orbit) grouped, the copy with the newest processing baseline and the point
    deepest inside its footprint first. A copy whose footprint misses the point is dropped."""
    from shapely.geometry import Point, shape

    pt = Point(lon, lat)
    groups: dict[tuple, list] = {}
    for it in items:
        fp = shape(it.geometry)
        if not fp.contains(pt):
            continue
        key = (it.datetime.strftime("%Y-%m-%d"), it.properties.get("sat:relative_orbit"))
        base = float(it.properties.get("s2:processing_baseline") or 0)
        groups.setdefault(key, []).append((base, fp.boundary.distance(pt), it))
    out = []
    for (day, orbit), copies in groups.items():
        copies.sort(key=lambda c: (-c[0], -c[1]))
        out.append(Acq(day, orbit, [c[2] for c in copies]))
    return sorted(out, key=lambda a: a.time)


def boa_offset(item) -> float:
    """Planetary Computer serves raw DN; processing baseline 04.00 and later add 1,000."""
    return 1000.0 if float(item.properties.get("s2:processing_baseline") or 0) >= 4.0 else 0.0


# ------------------------------------------------------------------- scene ranking

def _sun(item, lon: float, lat: float) -> tuple[float, float]:
    p = item.properties
    if p.get("s2:mean_solar_zenith") is not None and p.get("s2:mean_solar_azimuth") is not None:
        return float(p["s2:mean_solar_zenith"]), float(p["s2:mean_solar_azimuth"])
    from earthpv import glint

    return glint.sun_position(lat, lon, item.datetime)


def pose_samples(lat: float, n: int = 2000, tracker_share: float = TRACKER_SHARE,
                 seed: int = 11) -> tuple[np.ndarray, np.ndarray]:
    """(tilt, azimuth) draws of a broad installed-pose prior: fixed panels facing the equator
    at 22 +- 8 deg (the pose surveys' fits: France median 15.8, India's south cluster 18.6,
    Pakistan's parks 20 to 26; installers tilt parks less than the latitude), and single-axis
    trackers (normal in the east-west plane) rolled up to 50 deg. For ranking scenes only,
    never for a measurement."""
    rng = np.random.default_rng(seed)
    nt = int(round(n * tracker_share))
    nf = n - nt
    tf = rng.normal(22.0, 8.0, nf).clip(3.0, 45.0)
    af = rng.normal(180.0 if lat >= 0 else 0.0, 20.0, nf)
    tt = rng.uniform(0.0, 50.0, nt)
    at = np.where(rng.random(nt) < 0.5, 90.0, 270.0) + rng.normal(0.0, 5.0, nt)
    return np.concatenate([tf, tt]), np.concatenate([af, at]) % 360.0


_VIEW: dict[tuple, object] = {}
_VIEW_LOCK = threading.Lock()


def _view(acq: Acq, lon: float, lat: float) -> tuple[float, float]:
    """(view zenith, view azimuth) of `acq` at the point, from the granule metadata of the
    first acquisition seen of the same relative orbit and tile: a sun-synchronous orbit
    repeats its track, so one 600 kB file serves the year. Nadir if it cannot be read."""
    from earthpv import glint

    it = acq.items[0]
    key = (acq.orbit, it.properties.get("s2:mgrs_tile"))
    with _VIEW_LOCK:
        ta = _VIEW.get(key)
    if ta is None:
        try:
            ta = glint._cached_tile_angles(it, PC)
        except Exception as e:  # noqa: BLE001 -- ranking falls back to a nadir view
            log.warning("view angles of %s: %s", it.id, e)
            ta = False
        with _VIEW_LOCK:
            _VIEW[key] = ta
    a = ta.at(lon, lat) if ta else None
    return (a["view_zen"], a["view_az"]) if a else (0.0, 0.0)


def glint_chance(acqs: list[Acq], lon: float, lat: float, tol_deg: float = TOL_DEG) -> np.ndarray:
    """Per acquisition, the share of `pose_samples` that would glint into its view: sun
    angles from the item (the tile mean), view angles per relative orbit (`_view`). The view
    matters: with panels tilted 20 deg, a sensor 10 deg off nadir turns the azimuth that
    glints by 20 deg or more."""
    from earthpv.glint import misalignment_deg

    if not acqs:
        return np.zeros(0)
    sun = np.array([_sun(a.items[0], lon, lat) for a in acqs])
    view = np.array([_view(a, lon, lat) for a in acqs])
    tilt, az = pose_samples(lat)
    mis = misalignment_deg(sun[None, :, 0], sun[None, :, 1], view[None, :, 0], view[None, :, 1],
                           tilt[:, None], az[:, None])
    return (mis <= tol_deg).mean(axis=0)


def pick_scenes(acqs: list[Acq], lon: float, lat: float, n_glint: int = 12,
                n_base: int = 4) -> tuple[list[int], list[int]]:
    """(likely, baseline) acquisition indices: the `n_glint` most likely to glint (chance > 0)
    and `n_base` of the least likely, spread over the year. `n_glint=0`: every acquisition,
    all of them baseline."""
    if n_glint <= 0:
        idx = list(range(len(acqs)))
        return idx, idx
    ch = glint_chance(acqs, lon, lat)
    order = np.argsort(-ch, kind="stable")
    likely = [int(i) for i in order if ch[i] > 0][:n_glint]
    rest = [int(i) for i in np.argsort(ch, kind="stable") if int(i) not in likely]
    pool = sorted(rest[:max(3 * n_base, n_base)])
    if len(pool) > n_base:
        pool = [pool[int(round(k))] for k in np.linspace(0, len(pool) - 1, n_base)]
    return likely, pool


# --------------------------------------------------------------------------- reads

def read_grid(item, band: str, grid: Grid, resampling: str = "nearest", tries: int = 4):
    """One band of one item resampled onto `grid` (raw DN, 0 = no data)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    from earthpv import glint

    last = None
    for attempt in range(tries):
        href = glint._asset_href(item, band, PC)   # re-signed at every open
        try:
            with rasterio.Env(**glint._GDAL_ENV, **_GDAL_HTTP), rasterio.open(href) as src, \
                    WarpedVRT(src, crs=grid.crs, transform=grid.transform, width=grid.width,
                              height=grid.height, resampling=Resampling[resampling],
                              src_nodata=0, nodata=0) as vrt:
                return vrt.read(1)
        except Exception as e:  # noqa: BLE001 -- retried, then raised
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{item.id} {band}: {last}")


def to_reflectance(dn: np.ndarray, offset: float) -> np.ndarray:
    r = (dn.astype("float32") - offset) / 10000.0
    r[dn == 0] = np.nan
    return r


@dataclass
class Scene:
    """One acquisition read onto a grid: `refl` holds GLINT_BANDS reflectance where usable."""
    day: str
    orbit: int | None
    item_id: str
    usable: bool
    why: str = ""
    refl: dict = field(default_factory=dict)


def read_scene(acq: Acq, grid: Grid, poly: np.ndarray, near: np.ndarray,
               bands: tuple[str, ...] = GLINT_BANDS, frame_m: float = CLOUD_FRAME_M) -> Scene:
    """`acq` on `grid`, its bands read only if SCL calls it usable (see the module doc).
    `poly` marks the target's pixels, `near` the pixels whose glint the cloud test must not
    read as cloud (the target and the ground around it). Tile copies are tried in order until
    one images the polygon."""
    big = grid.expanded(frame_m)
    n = (big.width - grid.width) // 2
    why = "no copy images the target"
    for item in acq.items:
        scl_big = read_grid(item, "SCL", big)
        scl = scl_big[n:n + grid.height, n:n + grid.width]
        valid = scl != 0
        if poly.any() and valid[poly].mean() < MIN_VALID:
            why = "target not imaged"
            continue
        frame = scl_big != 0
        frame[n:n + grid.height, n:n + grid.width] = False
        if frame.sum() < 50:      # the window sits at a swath edge: judge the window itself
            frame = np.zeros_like(scl_big, bool)
            frame[n:n + grid.height, n:n + grid.width] = valid & ~near
        cloud = float(np.isin(scl_big[frame], SCL_CLOUD).mean()) if frame.any() else 1.0
        shadow = float((scl[valid] == SCL_SHADOW).mean()) if valid.any() else 1.0
        if cloud > MAX_FRAME_CLOUD:
            return Scene(acq.day, acq.orbit, item.id, False, f"cloud {cloud:.0%} around")
        if shadow > MAX_SHADOW:
            return Scene(acq.day, acq.orbit, item.id, False, f"cloud shadow {shadow:.1%}")
        off = boa_offset(item)
        refl = {b: to_reflectance(read_grid(item, b, grid), off) for b in bands}
        return Scene(acq.day, acq.orbit, item.id, True, "", refl)
    return Scene(acq.day, acq.orbit, acq.items[0].id if acq.items else "", False, why)


def n_failed(scenes: list[Scene]) -> int:
    """Scenes whose read failed (network), as against scenes that were cloudy."""
    return sum(s.why.startswith("read failed") for s in scenes)


def read_scenes(acqs: list[Acq], grid: Grid, poly: np.ndarray, near: np.ndarray,
                workers: int = 4) -> list[Scene]:
    """`read_scene` over several acquisitions in threads; a failed read is a scene left out
    (logged), never a crash."""
    from concurrent.futures import ThreadPoolExecutor

    def one(a):
        try:
            return read_scene(a, grid, poly, near)
        except Exception as e:  # noqa: BLE001 -- one failed read must not stop the target
            log.warning("%s: read failed: %s", a.day, e)
            return Scene(a.day, a.orbit, a.items[0].id if a.items else "", False,
                         f"read failed: {e}")

    with ThreadPoolExecutor(max(1, workers)) as ex:
        return list(ex.map(one, acqs))


# ----------------------------------------------------------------------- lit pixels

@dataclass
class Lit:
    """The usable scenes of a target and, per scene, which pixels lit up."""
    scenes: list[Scene]          # usable and background-stable, in read order
    lit: np.ndarray              # (n scenes, H, W) bool
    base: dict                   # band -> per-pixel baseline reflectance
    n_read: int
    n_usable: int

    @property
    def days(self) -> list[str]:
        return [s.day for s in self.scenes]


def lit_pixels(scenes: list[Scene], poly: np.ndarray, near: np.ndarray,
               baseline_days: set[str] | None = None, bands: tuple[str, ...] = GLINT_BANDS,
               ) -> Lit | None:
    """Which pixels lit up on each usable scene (module doc), or None with fewer than three
    usable scenes. The baseline is the per-pixel median over the usable scenes whose day is in
    `baseline_days` when at least three are, else over every usable scene."""
    use = [s for s in scenes if s.usable]
    if len(use) < 3:
        return None
    R = {b: np.stack([s.refl[b] for s in use]) for b in bands}
    bg = ~near
    if bg.sum() < 20:
        bg = ~poly
    stable = np.ones(len(use), bool)
    for b in bands:
        med_t = np.array([np.nanmedian(r[bg]) if np.isfinite(r[bg]).any() else np.nan
                          for r in R[b]])
        m = np.nanmedian(med_t)
        stable &= (med_t >= 0.5 * m) & (med_t <= 1.6 * m + 0.03)
    if stable.sum() < 3:
        return None
    use = [s for s, k in zip(use, stable) if k]
    R = {b: R[b][stable] for b in bands}
    is_base = np.array([baseline_days is not None and s.day in baseline_days for s in use])
    if is_base.sum() < 3:
        is_base[:] = True
    lit = np.ones(R[bands[0]].shape, bool)
    base, rise = {}, {}
    for b in bands:
        ref = R[b][is_base]
        med = np.nanmedian(ref, axis=0)
        sig = np.maximum(1.4826 * np.nanmedian(np.abs(ref - med), axis=0), SIGMA_FLOOR)
        ex = R[b] - med
        with np.errstate(invalid="ignore"):
            lit &= (ex >= np.maximum(K_SIGMA * sig, ABS_MIN)) & (R[b] >= RATIO_MIN * med)
        base[b], rise[b] = med, ex
    if {"B03", "B08"} <= set(bands):   # white: NIR and green rise by about as much
        with np.errstate(invalid="ignore", divide="ignore"):
            q = rise["B08"] / rise["B03"]
            lit &= (q >= WHITE_RANGE[0]) & (q <= WHITE_RANGE[1])
    lit &= np.isfinite(R[bands[0]])
    return Lit(use, lit, base, len(scenes), sum(s.usable for s in scenes))


def core_counts(L: Lit, mask: np.ndarray) -> np.ndarray:
    """Per scene, the lit pixels of `mask` bright as a glint is (`CORE_REFL` in green and NIR)."""
    out = []
    for i, s in enumerate(L.scenes):
        m = L.lit[i] & mask
        with np.errstate(invalid="ignore"):
            out.append(int((m & (s.refl["B03"] >= CORE_REFL) & (s.refl["B08"] >= CORE_REFL)).sum()))
    return np.array(out)


def steady(L: Lit, days: list[int]) -> np.ndarray:
    """Pixels lit on more than `PERSIST_MAX` of the usable scenes outside `days` (when there
    are three or more): a surface that changed and stayed so, not a glint."""
    rest = [i for i in range(len(L.scenes)) if i not in set(days)]
    if len(rest) < 3:
        return np.zeros(L.lit.shape[1:], bool)
    return L.lit[rest].mean(axis=0) > PERSIST_MAX


def lit_days(L: Lit, poly: np.ndarray, min_px: int = 3, min_share: float = 0.02) -> list[int]:
    """Indices of the scenes on which the target itself glinted: at least `min_px` and
    `min_share` of its pixels lit, `CORE_MIN_PX` of them as bright as a glint is."""
    n_in = int(poly.sum())
    need = max(min_px, int(np.ceil(min_share * n_in)))
    counts = L.lit[:, poly].sum(axis=1)
    core = core_counts(L, poly)
    return [i for i, (c, k) in enumerate(zip(counts, core)) if c >= need and k >= CORE_MIN_PX]


# ---------------------------------------------------------------------------- flash

def find_flash(geom, acqs: list[Acq], n_glint: int = 12, n_base: int = 4, workers: int = 4,
               margin_m: float = 200.0, max_px: int = 400) -> dict:
    """The Sentinel-2 scene in which `geom` (WGS84) lit up most, for the review page's glint
    panel. Returns `status` (`flash`, `none` or `no_data`), and for a flash its `day`,
    `item_id`, `n_lit` (pixels lit inside the outline), `share_lit`, `n_flash_days`
    (scenes on which it lit up), plus `n_read` and `n_usable`."""
    rep = geom.representative_point()
    grid = grid_around(geom, margin_m=margin_m, rel_margin=0.25, max_px=max_px)
    gn = grid.native(geom)
    poly = grid.burn([gn], all_touched=True)
    near = grid.burn([gn.buffer(50.0)], all_touched=True)
    likely, base = pick_scenes(acqs, rep.x, rep.y, n_glint, n_base)
    order = sorted(set(likely) | set(base))
    if not order:
        return {"status": "no_data", "n_read": 0, "n_usable": 0,
                "why": "no acquisition in the window"}
    scenes = read_scenes([acqs[i] for i in order], grid, poly, near, workers)
    base_days = {acqs[i].day for i in base}
    L = lit_pixels(scenes, poly, near, base_days)
    out = {"n_read": len(scenes), "n_usable": sum(s.usable for s in scenes),
           "n_failed": n_failed(scenes), "n_candidates": len(likely),
           "truncated": grid.truncated}
    short = out["n_failed"] > MAX_FAILED * len(scenes)
    if L is None:
        return {**out, "status": "incomplete" if short else "no_data",
                "why": "fewer than three usable scenes"}
    days = lit_days(L, poly)
    if not days:
        return {**out, "status": "incomplete" if short else "none"}
    keep = poly & ~steady(L, days)
    counts = L.lit[:, keep].sum(axis=1)
    core = core_counts(L, keep)
    days = [i for i in days if core[i] >= CORE_MIN_PX]
    if not days:
        return {**out, "status": "none", "why": "only pixels that stayed bright"}
    best = max(days, key=lambda i: counts[i])
    s = L.scenes[best]
    m = L.lit[best] & keep
    return {**out, "status": "flash", "day": s.day, "item_id": s.item_id,
            "orbit": s.orbit, "n_lit": int(counts[best]), "n_core": int(core[best]),
            "green_p98": round(float(np.nanpercentile(s.refl["B03"][m], 98)), 3),
            "share_lit": round(float(counts[best] / max(1, poly.sum())), 3),
            "n_flash_days": len(days), "flash_days": [L.scenes[i].day for i in days]}


def read_rgb(item, grid: Grid) -> np.ndarray:
    """True-colour reflectance (3, H, W) of `item` on a panel grid (NaN = no data)."""
    rs = "nearest" if grid.res <= 10.0 else "average"
    off = boa_offset(item)
    return np.stack([to_reflectance(read_grid(item, b, grid, rs), off) for b in RGB_BANDS])


# --------------------------------------------------------------------------- extent

def extent(geom, grid: Grid, scenes: list[Scene], reference_native=(),
           glint_days: set[str] | None = None, baseline_days: set[str] | None = None,
           edge_m: float = 20.0) -> dict:
    """How far the glint of `geom` (WGS84) reaches on `grid`.

    The glint dates are the usable scenes on which the polygon itself lit up (`lit_days`),
    restricted to `glint_days` where a caller knows them (a pose survey's spike dates). A
    pixel belongs to the glint when it lit on at least two of them (on the one, if only one),
    joined to the polygon through lit pixels (one pixel of slack, for the gaps between rows
    and roads). The glint `outside` is the part farther than `edge_m` from the polygon and
    from every polygon in `reference_native` (the other mapped solar, in the grid's CRS).

    The null: on the usable scenes that are not glint dates, the share of pixels away from
    mapped solar that lit (`p0`) gives the area that would pass the same two-date rule by
    chance, `null_outside_m2`, treating pixels and dates as independent; the connection rule
    is ignored there, which makes it an upper bound for chance alone.

    Returns the counts and areas, and `outside` (a boolean mask on `grid`, popped by the
    caller before writing)."""
    from scipy import ndimage
    from scipy.stats import binom

    gn = grid.native(geom)
    poly = grid.polygon_mask(gn)
    near = grid.burn([gn.buffer(edge_m)], all_touched=True)
    mapped = near | grid.burn([g.buffer(edge_m) for g in reference_native], all_touched=True)
    px_m2 = grid.res ** 2
    out = {"n_read": len(scenes), "n_usable": sum(s.usable for s in scenes),
           "n_failed": n_failed(scenes), "poly_px": int(poly.sum()),
           "truncated": grid.truncated}
    short = out["n_failed"] > MAX_FAILED * max(1, len(scenes))
    L = lit_pixels(scenes, poly, near, baseline_days)
    if L is None:
        return {**out, "status": "incomplete" if short else "no_data", "n_glint_dates": 0,
                "outside": None}
    days = lit_days(L, poly)
    if glint_days is not None:
        days = [i for i in days if L.scenes[i].day in glint_days]
    out["glint_days"] = [L.scenes[i].day for i in days]
    out["n_glint_dates"] = len(days)
    if not days:
        return {**out, "status": "incomplete" if short else "dark", "outside": None}
    k = 2 if len(days) >= 2 else 1
    count = L.lit[days].sum(axis=0)
    lit = (count >= k) & ~steady(L, days)
    eight = np.ones((3, 3), bool)
    labels, _ = ndimage.label(ndimage.binary_dilation(lit, eight), eight)
    touch = np.unique(labels[near & (labels > 0)])
    glint = lit & np.isin(labels, touch[touch > 0])
    outside = glint & ~mapped
    rest = [i for i in range(len(L.scenes)) if i not in days]
    cand = ~mapped
    p0 = float(L.lit[rest][:, cand].mean()) if rest and cand.any() else float("nan")
    null = (float(cand.sum() * binom.sf(k - 1, len(days), p0) * px_m2)
            if np.isfinite(p0) else float("nan"))
    return {**out, "status": "lit", "k": k,
            "lit_inside_px": int((glint & poly).sum()),
            "lit_share_inside": round(float((glint & poly).sum() / max(1, poly.sum())), 3),
            "glint_m2": float(glint.sum() * px_m2),
            "glint_on_mapped_m2": float((glint & mapped).sum() * px_m2),
            "glint_outside_m2": float(outside.sum() * px_m2),
            "p0": p0, "null_outside_m2": null, "outside": outside}


def mask_polygons(mask: np.ndarray, grid: Grid):
    """The pixels of `mask` as WGS84 shapely polygons (one per connected patch)."""
    import rasterio.features
    from pyproj import Transformer
    from shapely.geometry import shape
    from shapely.ops import transform

    tr = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True)
    polys = [shape(g) for g, v in rasterio.features.shapes(mask.astype("uint8"), mask=mask,
                                                          transform=grid.transform) if v]
    return [transform(lambda x, y, z=None: tr.transform(x, y), p) for p in polys]

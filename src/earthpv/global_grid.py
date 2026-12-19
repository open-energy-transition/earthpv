"""One 0.1 degree grid for every country, so atlases can be combined.

Each AOI names its cells from its own lower-left corner (`compose`, `density._grid_origin`),
so `0000_0037` exists in every country and two neighbours' cells only line up when both
origins sit on the same 0.1 degree lattice. Poland, Turkey and Spain do (`grid_origin` on a
whole tenth of a degree); Germany (no `grid_origin`, origin from its border) and France
(-5.15, 41.33) do not.

The global lattice here is the one anchored at whole tenths of a degree, and a global cell
is named by its south-west corner in tenths of a degree: `E0141N490` is the cell from 14.1E,
49.0N to 14.2E, 49.1N; `W0052N413` starts at 5.2W. The name is self-describing, never
collides with an AOI's own `iiii_jjjj` cell names, and is the same whichever country's run
the cell came from.

A new AOI should put its `grid_origin` on this lattice (`scripts/new_region.py add` does);
then its own cells ARE global cells and `density` writes their global names (`gcell`) beside
its own. An AOI off the lattice can still join a combined atlas: `earthpv combine-atlas`
re-bins its detections, buildings and OSM onto global cells (`earthpv.combine`).
"""
from __future__ import annotations

import numpy as np

CELL_DEG = 0.1
# Snap tolerance, in degrees: a configured origin of 14.1 is 14.099999999999 after float
# arithmetic, and a cell corner read back from a raster's bounds is off by far more than
# that only when it is genuinely off the lattice.
LATTICE_TOL_DEG = 1e-6


def lattice_offset(x: float, y: float) -> tuple[float, float]:
    """How far (x, y) sits from the nearest global lattice corner, per axis, in degrees.
    Signed, in (-CELL_DEG/2, CELL_DEG/2]."""
    def _off(v: float) -> float:
        return float(v - np.round(v / CELL_DEG) * CELL_DEG)
    return _off(x), _off(y)


def on_lattice(origin: tuple[float, float], tol: float = LATTICE_TOL_DEG) -> bool:
    """True when a grid origin (an AOI's lower-left cell corner) is on the global lattice,
    so every one of its cells is a global cell."""
    dx, dy = lattice_offset(*origin)
    return abs(dx) <= tol and abs(dy) <= tol


def snap_down(x: float, y: float) -> tuple[float, float]:
    """The lattice corner at or south-west of (x, y), rounded to one decimal: what a new
    AOI's `grid_origin` should be for a bbox whose lower-left is (x, y)."""
    gx = np.floor(x / CELL_DEG + 1e-9) * CELL_DEG
    gy = np.floor(y / CELL_DEG + 1e-9) * CELL_DEG
    return round(float(gx), 1), round(float(gy), 1)


def index_of(lon, lat) -> tuple[np.ndarray, np.ndarray]:
    """Global (gx, gy) indices of the cells holding points (lon, lat): tenths of a degree,
    floor, so a point on a cell edge belongs to the cell east/north of it."""
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    return (np.floor(lon / CELL_DEG + 1e-9).astype(np.int64),
            np.floor(lat / CELL_DEG + 1e-9).astype(np.int64))


def corner_index(lon0, lat0) -> tuple[np.ndarray, np.ndarray]:
    """Global indices of cells given by their south-west corners. Rounds, so a corner
    carrying float noise (14.099999999) maps to its own cell; callers must check the corners
    are on the lattice first (`on_lattice`)."""
    return (np.round(np.asarray(lon0, dtype=float) / CELL_DEG).astype(np.int64),
            np.round(np.asarray(lat0, dtype=float) / CELL_DEG).astype(np.int64))


def name(gx, gy) -> np.ndarray:
    """`E0141N490`-style names for global indices."""
    gx = np.atleast_1d(np.asarray(gx, dtype=np.int64))
    gy = np.atleast_1d(np.asarray(gy, dtype=np.int64))
    return np.array([
        f"{'E' if i >= 0 else 'W'}{abs(i):04d}{'N' if j >= 0 else 'S'}{abs(j):03d}"
        for i, j in zip(gx, gy)
    ], dtype=object)


def parse(names) -> tuple[np.ndarray, np.ndarray]:
    """Inverse of `name`."""
    gx, gy = [], []
    for s in np.atleast_1d(names):
        s = str(s)
        k = s.index("N") if "N" in s else s.index("S")
        gx.append(int(s[1:k]) * (1 if s[0] == "E" else -1))
        gy.append(int(s[k + 1:]) * (1 if s[k] == "N" else -1))
    return np.asarray(gx, dtype=np.int64), np.asarray(gy, dtype=np.int64)


def names_for_points(lon, lat) -> np.ndarray:
    """Global cell names of the cells holding points (lon, lat)."""
    return name(*index_of(lon, lat))


def names_for_corners(lon0, lat0) -> np.ndarray:
    """Global cell names for cells given by their south-west corners (on-lattice only)."""
    return name(*corner_index(lon0, lat0))


def corners(gx, gy) -> tuple[np.ndarray, np.ndarray]:
    """South-west corners (lon0, lat0) of global cells, rounded to one decimal."""
    return (np.round(np.asarray(gx, dtype=float) * CELL_DEG, 1),
            np.round(np.asarray(gy, dtype=float) * CELL_DEG, 1))


def cells_covering(bounds_list) -> set[tuple[int, int]]:
    """Every global cell overlapping any of the given (minx, miny, maxx, maxy) boxes with a
    positive area (a box edge on a cell edge does not claim the neighbour)."""
    out: set[tuple[int, int]] = set()
    eps = 1e-9
    for minx, miny, maxx, maxy in bounds_list:
        x0 = int(np.floor(minx / CELL_DEG + eps))
        x1 = int(np.ceil(maxx / CELL_DEG - eps))
        y0 = int(np.floor(miny / CELL_DEG + eps))
        y1 = int(np.ceil(maxy / CELL_DEG - eps))
        for i in range(x0, max(x1, x0 + 1)):
            for j in range(y0, max(y1, y0 + 1)):
                out.add((i, j))
    return out

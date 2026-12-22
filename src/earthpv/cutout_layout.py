"""Evidence atlases on another grid: EuropePV's 0.1 degree map and its atlite layout.

Every target grid here is regular, cell centres at `x0 + k * dx`: the global 0.1 degree
lattice the country atlases share (`CutoutGrid.lattice`, the map and the per-cell data, as
on every atlas page) and an atlite cutout (`CutoutGrid.pypsa_eur`, the layout atlite reads).
Each member is split onto both from the same located items, so a country's total is the same
on either grid, to rounding.

An atlite cutout (PyPSA-Eur's default: 0.3 degree, x -12..42, y 33..72) puts its grid
points on `x0 + k * dx` and treats each as the centre of a cell reaching dx/2 either side
(atlite `Cutout.grid`). The atlases' 0.1 degree cells do not nest in those cells: on the
global lattice one column and one row in three straddle a cutout edge. Nothing is
re-estimated here. Each country's atlas is recomputed from its own inputs and must
reproduce its published Verified and Best (the control). Each 0.1 degree cell's components
are then split across the cutout cells it overlaps, using the located items behind
them:

- hand-mapped OSM (CSP plants included), at the kWp the atlas priced each installation;
- the model's detections, at each one's recall-corrected kWp (`density.candidate_estimates`);
- judged parks, at the floor they set; the per-cell floor lift, by the cell's OSM
  installations and judged parks;
- what has no located item in the cell (the below-400 m2 rows, one per 0.1 degree cell;
  farm ground PV), by area.

So every national total stays the page's, and the per-cell rules (the floor, the OSM
absorption) remain the ones defined on 0.1 degree cells. Each piece is also labelled with
its placement (rooftop, ground, CSP), its size class (the installation's own kWp; a
below-400 m2 row is small by definition; an area-split piece is "unknown") and, for
detections, whether the detection lies inside the country. A detection beyond the border
(a border cell is kept whole) is dropped when countries are summed, because the
neighbour's own run covers it.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

NATIVE_DEG = 0.1
EPS = 1e-9
# Installation size classes by the installation's own capacity (kWp). 72 kWp is 400 m2 of
# modules at the module constant (0.18 kWp/m2), the segmentation floor: S is what the
# below-400 m2 half measures.
SIZE_CLASSES = (("S", 0.0, 72.0), ("M", 72.0, 1000.0), ("L", 1000.0, 10000.0),
                ("XL", 10000.0, np.inf))
CLASS_NAMES = [c for c, _, _ in SIZE_CLASSES] + ["U"]
# "unk": a member whose inputs are not on this machine (its page cells, split by area).
PLACEMENTS = ("roof", "ground", "csp", "unk")
# Best's components per 0.1 degree cell (atlas.build_evidence_atlas): their sum is Best.
BEST_COMPONENTS = ("osm_mwp_unmatched", "mwp_large_roof", "seg_ground_mwp", "small_central",
                   "small_ground", "best_floor_lift")


@dataclass(frozen=True)
class CutoutGrid:
    """A regular cutout grid: cell centres at x0 + kx * dx, y0 + ky * dy."""
    x0: float
    y0: float
    dx: float
    dy: float
    nx: int
    ny: int

    @classmethod
    def pypsa_eur(cls) -> "CutoutGrid":
        """PyPSA-Eur's default cutout (`atlite.cutouts` in its config.default.yaml)."""
        return cls(x0=-12.0, y0=33.0, dx=0.3, dy=0.3, nx=181, ny=131)

    @classmethod
    def lattice(cls) -> "CutoutGrid":
        """The global 0.1 degree lattice (`earthpv.global_grid`): index k is the cell from
        k/10 to (k+1)/10 degrees, so `kx`, `ky` are global_grid's own indices."""
        return cls(x0=0.05, y0=0.05, dx=0.1, dy=0.1, nx=0, ny=0)

    @classmethod
    def from_coords(cls, x, y) -> "CutoutGrid":
        x, y = np.asarray(x, float), np.asarray(y, float)
        dx, dy = float(np.round(np.median(np.diff(x)), 6)), float(np.round(np.median(np.diff(y)), 6))
        if dy < 0:  # a cutout stored north to south
            y, dy = y[::-1], -dy
        return cls(x0=float(x[0]), y0=float(y[0]), dx=dx, dy=dy, nx=len(x), ny=len(y))

    def kx(self, x) -> np.ndarray:
        return np.floor((np.asarray(x, float) - self.x0) / self.dx + 0.5 + EPS).astype(np.int64)

    def ky(self, y) -> np.ndarray:
        return np.floor((np.asarray(y, float) - self.y0) / self.dy + 0.5 + EPS).astype(np.int64)

    def x(self, kx) -> np.ndarray:
        return np.round(self.x0 + np.asarray(kx) * self.dx, 6)

    def y(self, ky) -> np.ndarray:
        return np.round(self.y0 + np.asarray(ky) * self.dy, 6)

    def area_parts(self, cells: pd.DataFrame) -> pd.DataFrame:
        """Each 0.1 degree cell's overlap with cutout cells, as fractions of its area."""
        rows = []
        for cell, x0, y0 in zip(cells["cell"], cells["lon0"], cells["lat0"]):
            x1, y1 = x0 + NATIVE_DEG, y0 + NATIVE_DEG
            for kx in range(int(self.kx(x0)), int(self.kx(x1 - EPS)) + 1):
                cx = float(self.x(kx))
                ox = min(x1, cx + self.dx / 2) - max(x0, cx - self.dx / 2)
                for ky in range(int(self.ky(y0)), int(self.ky(y1 - EPS)) + 1):
                    cy = float(self.y(ky))
                    oy = min(y1, cy + self.dy / 2) - max(y0, cy - self.dy / 2)
                    if ox > EPS and oy > EPS:
                        rows.append((cell, kx, ky, ox * oy / NATIVE_DEG ** 2))
        return pd.DataFrame(rows, columns=["cell", "kx", "ky", "frac"])


def size_class(kwp) -> np.ndarray:
    kwp = np.asarray(kwp, float)
    out = np.full(kwp.shape, "U", dtype=object)
    for name, lo, hi in SIZE_CLASSES:
        out[(kwp >= lo) & (kwp < hi)] = name
    return out


# --------------------------------------------------------------------------------------
# 1. The control: the member's atlas recomputed, keeping the joins it made
# --------------------------------------------------------------------------------------

def control(inp: dict, work: Path, published_page: Path,
            check: bool = True) -> tuple[dict, list[pd.DataFrame]]:
    """`build_evidence_atlas(cells_only=True)` on the member's own inputs, keeping every
    frame it joined to its cells (OSM installations, judged parks). Refuses a member whose
    recomputed Verified or Best misses its published page by more than rounding, unless
    `check` is off (the run with EuropePV's own half below 400 m2, after the control)."""
    import geopandas

    from earthpv.atlas import build_evidence_atlas
    from earthpv.combine import CONTROL_TOL_MWP, _atlas_kwargs, member_seed, published_totals

    captured: list[pd.DataFrame] = []
    orig = geopandas.sjoin

    def _sjoin(left, right, *a, **k):
        out = orig(left, right, *a, **k)
        if "cell" in right.columns:
            captured.append(out)
        return out

    geopandas.sjoin = _sjoin
    try:
        res = build_evidence_atlas(
            inp["aoi"], Path(inp["density_dir"]), out=work / f"{inp['aoi']}_control.html",
            cells_only=True, fetch_imagery_dates=False, fetch_irradiance=False,
            # Each member's own random terms on its own permutation, the kWp constants
            # shared: draws summed over members give the joint interval (as combine.py).
            draws_seed=member_seed(inp["aoi"]),
            **_atlas_kwargs(inp, global_roofclf=False))
    finally:
        geopandas.sjoin = orig
    if not check:
        log.info("%s: with EuropePV's half below 400 m2, Verified %.1f, Best %.1f MWp",
                 inp["aoi"], res["total_verified"], res["total_best"])
        return res, captured
    pub = published_totals(published_page)
    got = {"mwp_verified": res["total_verified"], "mwp_best": res["total_best"]}
    bad = {k: (round(v, 1), pub[k]) for k, v in got.items() if abs(v - pub[k]) > CONTROL_TOL_MWP}
    if bad:
        raise RuntimeError(f"{inp['aoi']}: control does not reproduce {published_page} {bad}")
    log.info("%s: control reproduces the page, Verified %.1f, Best %.1f MWp",
             inp["aoi"], got["mwp_verified"], got["mwp_best"])
    return res, captured


def _pick(captured, test):
    for df in captured:
        if test(set(df.columns)):
            return df.dropna(subset=["cell"])
    return None


# --------------------------------------------------------------------------------------
# 2. Located items
# --------------------------------------------------------------------------------------

ITEM_COLS = ["cell", "x", "y", "sub", "w", "area_m2"]


def _items(cell, x, y, w, sub, area_m2=None) -> pd.DataFrame:
    area = np.full(len(w), np.nan) if area_m2 is None else np.asarray(area_m2, float)
    return pd.DataFrame({"cell": np.asarray(cell, dtype=object), "x": np.asarray(x, float),
                         "y": np.asarray(y, float), "sub": np.asarray(sub, dtype=object),
                         "w": np.asarray(w, dtype=float), "area_m2": area})


def detections(inp: dict, border) -> pd.DataFrame:
    """Every priced detection, as `density` priced it (checked against the run's grid):
    point, placement, recall-corrected kWp, the outline's own kWp, whether it lies inside
    the border and whether OSM maps it."""
    import geopandas as gpd

    from earthpv import capacity_calibration as cc
    from earthpv import density as dn
    from earthpv.combine import _origin_from_grid

    ddir = Path(inp["density_dir"])
    meta = json.loads((ddir / "meta.json").read_text())
    raw = gpd.read_parquet(inp["candidates"])
    table = cc.load_table(Path(meta.get("calibration") or cc.default_table_path(inp["aoi"])))
    cands, _ = dn.priced_candidates(inp["aoi"], raw, table,
                                    meta.get("max_candidate_m2", dn.MAX_CANDIDATE_M2))
    grid = gpd.read_parquet(ddir / "grid.geoparquet")
    kmod = meta.get("kwp_per_m2_module", dn.DEFAULT_KWP_PER_M2_MODULE)
    kland = meta.get("kwp_per_m2_land", dn.DEFAULT_KWP_PER_M2_LAND)
    est = dn.candidate_estimates(
        cands, table, tuple(meta.get("grid_origin") or _origin_from_grid(grid)),
        set(grid["cell"]), recall_floor=meta.get("recall_floor", cc.DEFAULT_RECALL_FLOOR),
        kwp_module=kmod, kwp_land=kland, country=border)
    est = est[est["in_manifest"].astype(bool)].copy()
    a, b = est["est_kwp_rc"].sum() / 1000, float(grid["est_mwp_rc"].sum())
    if abs(a - b) > max(0.5, 1e-4 * b):
        raise RuntimeError(f"{inp['aoi']}: priced detections give {a:,.1f} MWp against the "
                           f"density run's {b:,.1f}; not the run's population")
    roof = est["placement"].astype(str).to_numpy() == "rooftop"
    est["roof"] = roof
    est["size_kwp"] = est["area_m2"].to_numpy(float) * np.where(roof, kmod, kland)
    matched = (cands["osm_matched_id"].notna().to_numpy() if "osm_matched_id" in cands.columns
               else np.zeros(len(cands), bool))
    est["osm_matched"] = pd.Series(matched, index=cands.index).reindex(
        est["candidate_row"]).to_numpy()
    est["in_country"] = est["in_country"].astype(bool)
    return est


def member_items(inp: dict, captured, border) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Items per component (`cell, x, y, sub, w`; sub = placement|class|border), the
    located installations (OSM, and detections OSM does not map) inside the border, and the
    detections beyond it (dropped when countries are summed)."""
    osm = _pick(captured, lambda c: {"matched", "kwp", "csp", "placement"} <= c)
    if osm is None:
        raise RuntimeError(f"{inp['aoi']}: the control made no OSM join")
    jud = _pick(captured, lambda c: c - {"geometry", "index_right", "cell"} == {"mwp"})

    ox, oy = osm.geometry.x.to_numpy(), osm.geometry.y.to_numpy()
    okwp = osm["kwp"].to_numpy(float)
    oplace = np.where(osm["csp"].astype(bool), "csp",
                      np.where(osm["placement"].astype(str) == "rooftop", "roof", "ground"))
    osub = oplace + "|" + size_class(okwp) + "|in"
    counted = ~osm["matched"].astype(bool).to_numpy()
    items = {
        "osm_mwp": _items(osm["cell"], ox, oy, okwp, osub, osm["area_m2"]),
        "osm_mwp_unmatched": _items(osm["cell"], ox, oy, okwp * counted, osub,
                                    osm["area_m2"]),
        "csp_mwp": _items(osm["cell"], ox, oy, okwp * (oplace == "csp"), osub,
                          osm["area_m2"]),
        "osm_n": _items(osm["cell"], ox, oy, np.ones(len(osm)), "n", osm["area_m2"]),
    }
    # The floor lift sits on the cell's OSM installations the model matched and its judged
    # parks, as the page's size chart puts it (`atlas._size_distribution_data`); a cell
    # with neither spreads it over its other OSM installations. Never on CSP: Best always
    # counts a CSP plant in full.
    pv = oplace != "csp"
    floor = [items["osm_mwp"][pv & ~counted]]
    if jud is not None and len(jud):
        jk = jud["mwp"].to_numpy(float) * 1000
        items["judged_park_mwp"] = _items(jud["cell"], jud.geometry.x, jud.geometry.y, jk,
                                          "ground|" + size_class(jk) + "|in",
                                          jud["area_m2"] if "area_m2" in jud else None)
        floor.append(items["judged_park_mwp"])
    has = set(pd.concat(floor)["cell"])
    floor.append(items["osm_mwp"][pv & ~osm["cell"].isin(has).to_numpy()])
    items["best_floor_lift"] = pd.concat(floor, ignore_index=True)

    det = detections(inp, border)
    dsub = (np.where(det["roof"], "roof", "ground") + "|" + size_class(det["size_kwp"]) + "|"
            + np.where(det["in_country"], "in", "out"))
    d = _items(det["cell"], det["x"], det["y"], det["est_kwp_rc"], dsub, det["area_m2"])
    items["mwp_large_roof"] = d[det["roof"].to_numpy()]
    items["seg_ground_mwp"] = d[~det["roof"].to_numpy()]
    items["n_pv_buildings"] = d[det["roof"].to_numpy()].assign(w=1.0, sub="n")

    inst = pd.concat([
        pd.DataFrame({"x": ox, "y": oy, "kwp": okwp, "area_m2": osm["area_m2"].to_numpy(float),
                      "placement": oplace, "source": "osm"}),
        pd.DataFrame({"x": det["x"], "y": det["y"], "kwp": det["size_kwp"],
                      "area_m2": det["area_m2"].to_numpy(float),
                      "placement": np.where(det["roof"], "roof", "ground"), "source": "model"}
                     )[(det["in_country"] & ~det["osm_matched"].astype(bool)).to_numpy()],
    ], ignore_index=True)
    inst = inst[inst["placement"] != "csp"].reset_index(drop=True)
    # What the page counted beyond the border (a border cell is kept whole there): by the
    # page's own size bins, so the summed size chart can leave it out as the map does.
    out = det[~det["in_country"].to_numpy(bool)]
    beyond = pd.DataFrame({"area_m2": out["area_m2"].to_numpy(float),
                           "placement": np.where(out["roof"], "roof", "ground"),
                           "mwp": out["est_kwp_rc"].to_numpy(float) / 1000.0})
    return items, inst, beyond


# --------------------------------------------------------------------------------------
# 3. Splitting each 0.1 degree cell's components across cutout cells
# --------------------------------------------------------------------------------------

def split(values: pd.Series, items: pd.DataFrame, parts: pd.DataFrame,
          default_sub: str, grid: CutoutGrid) -> tuple[pd.DataFrame, float, pd.DataFrame]:
    """Spread cell values by located items and by area, preserving item-level Best values.

    Returns the grid pieces, the area-split share, and one row per located item or area
    piece with its actual component value and (where known) installation area in m2.
    """
    values = values[values != 0]
    it = items[items["cell"].isin(values.index) & (items["w"] > 0)].copy()
    it = it.assign(kx=grid.kx(it["x"]), ky=grid.ky(it["y"]))
    if len(it):
        totals = it.groupby("cell")["w"].transform("sum")
        it = it.assign(v=it["w"] / totals * it["cell"].map(values))
    else:
        it = it.assign(v=pd.Series(dtype=float))
    g = it.groupby(["cell", "kx", "ky", "sub"], as_index=False)["w"].sum()
    g["v"] = g["w"] / g.groupby("cell")["w"].transform("sum") * g["cell"].map(values)
    miss = values.index.difference(pd.Index(g["cell"].unique()))
    p = parts[parts["cell"].isin(miss)].copy()
    p["sub"] = default_sub
    p["v"] = p["frac"] * p["cell"].map(values)
    total = float(values.sum())
    by_area = float(values.loc[miss].sum()) / total if total else 0.0
    pieces = pd.concat([g[["cell", "kx", "ky", "sub", "v"]],
                        p[["cell", "kx", "ky", "sub", "v"]]], ignore_index=True)
    iv = it[["cell", "kx", "ky", "sub", "v", "area_m2", "x", "y"]]
    p["area_m2"], p["x"], p["y"] = np.nan, np.nan, np.nan
    item_values = pd.concat([iv, p[["cell", "kx", "ky", "sub", "v", "area_m2", "x", "y"]]],
                            ignore_index=True)
    return pieces, by_area, item_values


# Component -> the sub an area-split piece gets.
AREA_SUB = {
    "osm_mwp": "ground|U|in", "osm_mwp_unmatched": "ground|U|in", "csp_mwp": "csp|U|in",
    "osm_n": "n", "small_central": "roof|S|in", "small_ground": "ground|U|in",
    "mwp_large_roof": "roof|U|in", "seg_ground_mwp": "ground|U|in",
    "judged_park_mwp": "ground|U|in", "best_floor_lift": "ground|U|in", "n_pv_buildings": "n",
}


def _split_all(grid: CutoutGrid, vals: pd.DataFrame, items: dict, parts: pd.DataFrame,
               area_sub=None) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    pieces, item_pieces, by_area = [], [], {}
    empty = pd.DataFrame(columns=ITEM_COLS)
    for comp, dflt in AREA_SUB.items():
        if comp not in vals.columns:
            continue
        sub = dflt if area_sub is None else area_sub(dflt)
        p, a, iv = split(vals[comp].astype(float).fillna(0.0), items.get(comp, empty), parts,
                         sub, grid)
        by_area[comp] = round(a, 4)
        pieces.append(p.assign(comp=comp))
        item_pieces.append(iv.assign(comp=comp))
    long = pd.concat(pieces, ignore_index=True).astype({"v": float, "kx": np.int64,
                                                        "ky": np.int64})
    long = long.groupby(["kx", "ky", "comp", "sub"], as_index=False)["v"].sum()
    for comp in AREA_SUB:  # every component is only redistributed
        if comp in vals.columns:
            a, b = long.loc[long["comp"] == comp, "v"].sum(), float(vals[comp].fillna(0).sum())
            if abs(a - b) > max(1e-3, 1e-7 * abs(b)):
                raise RuntimeError(f"{comp} sums to {a} on the target grid, {b} on 0.1")
    item_long = pd.concat(item_pieces, ignore_index=True)
    return long, by_area, item_long


def _imaged(parts: pd.DataFrame, cells: pd.DataFrame) -> pd.DataFrame:
    cov = parts.merge(cells[["cell", "model_covered"]], on="cell")
    return cov.assign(img=cov["frac"] * cov["model_covered"].astype(float)).groupby(
        ["kx", "ky"], as_index=False)["img"].sum()


def build_member(grids: dict[str, CutoutGrid], inp: dict, published_page: Path,
                 work: Path, below400_cells: Path | None = None) -> dict:
    """One country on every target grid: `long[name]` (kx, ky, comp, sub, v: every
    component's pieces), `imaged[name]`, `inst` (located installations, positions),
    `best_items[name]` (actual component values with installation area where known), `beyond`
    (detections beyond the border), `draws` (the tier draw vectors) and `meta`.

    With `below400_cells` (EuropePV's own register-priced half below 400 m2,
    `scripts/europepv_below400.py`, for a country whose page has none), the member's own
    inputs must first reproduce its published page (the control); the atlas is then run
    again with the half as its `--sub400-central-cells`, exactly as a country page would
    carry it, and that run is the one split onto the grids. `meta` keeps both totals, and
    the size bins of the run with the half (`size_bins`, `size_totals`), since the page's
    own bins do not hold it."""
    from earthpv.combine import country_border

    aoi = inp["aoi"]
    res, captured = control(inp, work, published_page)
    page = {"mwp_best": res["total_best"], "mwp_verified": res["total_verified"]}
    size = None
    if below400_cells is not None:
        if inp.get("sub400_central_cells"):
            raise RuntimeError(f"{aoi}: its page already carries a half below 400 m2 "
                               f"({inp['sub400_central_cells']}); EuropePV adds none")
        inp = {**inp, "sub400_central_cells": str(below400_cells)}
        res, captured = control(inp, work, published_page, check=False)
        if abs(res["total_verified"] - page["mwp_verified"]) > 0.05:
            raise RuntimeError(f"{aoi}: the half below 400 m2 moved Verified "
                               f"({page['mwp_verified']} -> {res['total_verified']})")
        from earthpv.atlas import _size_distribution_data, size_totals
        from earthpv.combine import _atlas_kwargs

        kw = _atlas_kwargs(inp, global_roofclf=False)
        size = _size_distribution_data(
            aoi, Path(inp["density_dir"]), kw["osm_solar_path"], kw["candidates_path"],
            central_buildings_path=kw["central_buildings_path"],
            ge400_roof_buildings_path=kw["ge400_roof_buildings_path"],
            legacy_osm_addition=kw["legacy_osm_addition"],
            include_offgrid_osm=kw["include_offgrid_osm"], labels_dir=kw["labels_dir"])
        ground = float(res["cells"]["small_ground"].sum()) if "small_ground" in res["cells"] \
            else 0.0
        size = {"size_bins": size["bins"], "size_totals": size_totals(size["totals"], ground)}
    cells = res["cells"].drop(columns="geometry").copy()
    cells["cell"] = cells["cell"].astype(str)
    border = country_border(aoi)
    items, inst, beyond = member_items(inp, captured, border)
    vals = cells.set_index("cell")

    longs, imaged, by_area, best_items = {}, {}, {}, {}
    for name, grid in grids.items():
        parts = grid.area_parts(cells[["cell", "lon0", "lat0"]])
        try:
            long, by_area[name], best_items[name] = _split_all(grid, vals, items, parts)
        except RuntimeError as e:
            raise RuntimeError(f"{aoi} on {name}: {e}") from None
        best = long[long["comp"].isin(BEST_COMPONENTS)]["v"].sum()
        if abs(best - res["total_best"]) > 1e-3 * max(1.0, res["total_best"]):
            raise RuntimeError(f"{aoi}: Best's components sum to {best}, not {res['total_best']}")
        longs[name], imaged[name] = long, _imaged(parts, cells)
        log.info("%s on %s: %d cells, Best %.1f MWp", aoi, name,
                 long[["kx", "ky"]].drop_duplicates().shape[0], best)

    long0 = next(iter(longs.values()))
    out_mwp = float(long0[long0["comp"].isin(BEST_COMPONENTS)
                          & long0["sub"].str.endswith("|out")]["v"].sum())
    draws = res["uncertainty"].get("_draws") or {}
    meta = {
        "aoi": aoi, "published_page": str(published_page),
        "page_mwp_best": round(page["mwp_best"], 1),
        "page_mwp_verified": round(page["mwp_verified"], 1),
        # Best of the run split here: the page's, or with EuropePV's half below 400 m2.
        "mwp_best": round(res["total_best"], 1),
        "below400_source": ("europepv" if below400_cells is not None
                            else "page" if inp.get("sub400_central_cells") else None),
        "below400_cells": str(below400_cells) if below400_cells is not None else None,
        **(size or {}),
        "control_mwp_best_ci": res["uncertainty"]["mwp_best_ci"],
        "control_mwp_verified_ci": res["uncertainty"]["mwp_verified_ci"],
        "below400_mwp": round(float(vals["small_central"].sum()), 1),
        "n_native_cells": int(len(cells)), "share_split_by_area": by_area,
        "beyond_border_mwp": round(out_mwp, 1),
    }
    log.info("%s: Best %.1f MWp, %.1f MWp detected beyond the border", aoi,
             res["total_best"], out_mwp)
    return {"long": longs, "imaged": imaged, "inst": inst, "beyond": beyond,
            "best_items": best_items,
            "draws": {k: np.asarray(v, float) for k, v in draws.items()}, "meta": meta}


def page_member(grids: dict[str, CutoutGrid], aoi: str, published_page: Path,
                below400_cells: Path | None = None) -> dict:
    """A member whose inputs are not on this machine: its published page's 0.1 degree
    cells, split by area. Placement and size class are unknown, no installation is
    located, and its detections beyond the border cannot be told apart (kept). Its draws
    are a lognormal matched to the page's 90% interval, independent of every other
    member's: its share of any total here is small.

    With `below400_cells` (EuropePV's own half below 400 m2 for it,
    `scripts/europepv_below400.py`), the half is added to the page's cells as the atlas adds
    one (`add_page_half`): Best's per-cell floor absorbs what it can, and the added capacity
    takes the module constant's draw, as a roofband half does on a country page."""
    import re

    html = Path(published_page).read_text()
    m = re.search(r'<script id="pv" type="application/json">(.*?)</script>', html, re.S)
    data = json.loads(m.group(1))
    cells = pd.DataFrame(data["cells"], columns=data["cell_cols"])
    cells["cell"] = [f"p{i}" for i in range(len(cells))]
    if "model_covered" not in cells:
        cells["model_covered"] = True
    # The page carries the detections as one column (rooftop and ground together); it
    # stands in for both of Best's detection components here.
    vals = cells.set_index("cell").rename(columns={"mwp_large": "mwp_large_roof"})
    pb = sum(float(vals[c].fillna(0).sum()) for c in BEST_COMPONENTS if c in vals)
    t = data["totals"]
    if abs(pb - float(t["mwp_best"])) > 0.5:
        raise RuntimeError(f"{aoi}: page cells sum to {pb:.1f}, totals say {t['mwp_best']}")
    half = None
    if below400_cells is not None:
        vals, half = add_page_half(vals, below400_cells, aoi)
        pb = sum(float(vals[c].fillna(0).sum()) for c in BEST_COMPONENTS if c in vals)
    longs, imaged, best_items = {}, {}, {}
    for name, grid in grids.items():
        parts = grid.area_parts(cells[["cell", "lon0", "lat0"]])
        # Placement is unknown for the page's own components; a half below 400 m2
        # (`small_central`, EuropePV's or the page's) is rooftop below 72 kWp wherever it is.
        longs[name], _, best_items[name] = _split_all(grid, vals, {}, parts,
                                    area_sub=lambda d: d if d in ("n", "roof|S|in")
                                    else "unk|U|in")
        imaged[name] = _imaged(parts, cells)
    n = 1000
    rng = np.random.default_rng(int.from_bytes(aoi.encode(), "little") % 2**32)

    def _lognormal(point, ci):
        if not ci or point <= 0:
            return np.full(n, float(point))
        sd = np.log(max(ci[1], point) / max(ci[0], 1e-9)) / (2 * 1.6449)
        return point * np.exp(rng.normal(0.0, sd, n) - sd * sd / 2)

    meta = {"aoi": aoi, "published_page": str(published_page), "page_only": True,
            "page_mwp_best": float(t["mwp_best"]), "page_mwp_verified": float(t["mwp_verified"]),
            # Best of what is split here: the page's, or the page's with EuropePV's half.
            "mwp_best": round(pb, 1),
            "control_mwp_best_ci": t.get("mwp_best_ci"),
            "control_mwp_verified_ci": t.get("mwp_verified_ci"),
            "page_mwp_roof": t.get("mwp_roof"), "page_mwp_ground": t.get("mwp_ground"),
            "below400_source": "europepv" if half else None,
            "below400_cells": str(below400_cells) if half else None,
            "below400_mwp": float(vals["small_central"].sum()) if "small_central" in vals else 0.0,
            "n_native_cells": int(len(cells)), "share_split_by_area": 1.0,
            "beyond_border_mwp": 0.0}
    best_draws = _lognormal(float(t["mwp_best"]), t.get("mwp_best_ci"))
    if half:
        meta["below400_page_half"] = half
        # The size bins: the page's own, with the half as rooftop capacity below 400 m2
        # carried unbinned, as a country page carries a register-priced half.
        meta["size_bins"] = data.get("bins")
        meta["size_totals"] = {
            # Grand roof total grows by the floor-adjusted increment. The small-rooftop
            # component itself stays gross; the absorption is a separate negative adjustment.
            "mwp_roof": float(t.get("mwp_roof") or 0.0) + half["added_mwp"],
            "mwp_ground": float(t.get("mwp_ground") or 0.0),
            "size_unbinned_roof_mwp": float(t.get("size_unbinned_roof_mwp") or 0.0)
            + half["half_mwp"],
            "size_unbinned_ground_mwp": float(t.get("size_unbinned_ground_mwp") or 0.0),
            "floor_absorption_mwp": half["absorbed_by_floor_mwp"],
        }
        if half["absorbed_by_floor_mwp"] > 0:
            # The published page has no matched-installation sizes with which to assign the
            # reduction to its original bins. Do not invent that split.
            meta["size_component_reconciliation"] = (
                "unreconciled: floor absorption by size bin is unavailable from the published page")
        best_draws = best_draws + half["added_mwp"] * _module_factor(n)
    log.info("%s: page cells only, Best %.1f MWp split by area", aoi, pb)
    return {"long": longs, "imaged": imaged,
            "inst": pd.DataFrame(columns=["x", "y", "kwp", "area_m2", "placement", "source"]),
            "beyond": pd.DataFrame(columns=["area_m2", "placement", "mwp"]),
            "best_items": best_items,
            "draws": {"mwp_best": best_draws,
                      "mwp_verified": _lognormal(float(t["mwp_verified"]),
                                                 t.get("mwp_verified_ci"))},
            "meta": meta}


def _module_factor(n: int) -> np.ndarray:
    """The module constant's relative draw, the vector every country page multiplies its
    rooftop components by (`atlas._evidence_uncertainty`: same seed, so draw i is the same
    constant in every member)."""
    from earthpv import capacity_calibration as cc
    from earthpv.atlas import EVIDENCE_DRAWS_SEED

    k = cc.kwp_draws(n_draws=n, seed=EVIDENCE_DRAWS_SEED)["module"]
    return np.asarray(k, float) / cc.DEFAULT_KWP_PER_M2_MODULE


def add_page_half(vals: pd.DataFrame, below400_cells: Path, aoi: str
                  ) -> tuple[pd.DataFrame, dict]:
    """EuropePV's half below 400 m2 added to a page's own cells (`vals`, indexed by cell,
    with `lon0`, `lat0` and Best's components), as `atlas.build_evidence_atlas` adds a
    `--sub400-central-cells` half: the half is a component of Best (`small_central`), and
    Best's per-cell floor at Verified plus what a person judged (`best_floor_lift`) absorbs
    it first, so a cell's Best grows by max(0, half - lift). The half's rows are matched to
    the page's cells by global cell; a row in a cell the page did not image is refused."""
    from earthpv import global_grid

    h = pd.read_parquet(below400_cells, columns=["gcell", "est_kwp_sub400"])
    h = h.groupby("gcell")["est_kwp_sub400"].sum() / 1e3
    v = vals.copy()
    g = pd.Series(global_grid.names_for_corners(v["lon0"].to_numpy(float),
                                                v["lat0"].to_numpy(float)), index=v.index)
    if g.duplicated().any():
        raise RuntimeError(f"{aoi}: two page cells on one global cell")
    missing = h.index.difference(pd.Index(g.to_numpy()))
    if len(missing):
        raise RuntimeError(f"{aoi}: the half has {len(missing)} cells the page did not image "
                           f"({h.loc[missing].sum():.1f} MWp), e.g. {list(missing[:3])}")
    add = g.map(h).fillna(0.0).astype(float)
    if "small_central" in v and float(v["small_central"].fillna(0).sum()) > 0:
        raise RuntimeError(f"{aoi}: its page already carries a half below 400 m2; "
                           "EuropePV adds none")
    lift = v["best_floor_lift"].fillna(0.0).astype(float) if "best_floor_lift" in v \
        else pd.Series(0.0, index=v.index)
    new_lift = (lift - add).clip(lower=0.0)
    v["small_central"] = add
    v["best_floor_lift"] = new_lift
    grow = add - (lift - new_lift)
    if "mwp_best" in v:
        v["mwp_best"] = v["mwp_best"].fillna(0.0) + grow
    info = {"half_mwp": round(float(add.sum()), 3),
            "absorbed_by_floor_mwp": round(float((lift - new_lift).sum()), 3),
            "added_mwp": round(float(grow.sum()), 3),
            "cells_with_half": int((add > 0).sum()),
            "cells_floored_before": int((lift > 0).sum()),
            "cells_floored_after": int((new_lift > 0).sum())}
    log.info("%s: half %.1f MWp on %d page cells, %.1f absorbed by the per-cell floor, "
             "Best +%.1f MWp", aoi, info["half_mwp"], info["cells_with_half"],
             info["absorbed_by_floor_mwp"], info["added_mwp"])
    return v, info


# --------------------------------------------------------------------------------------
# 4. Summing countries, and the per-cell layers
# --------------------------------------------------------------------------------------

def member_cells(long: pd.DataFrame, drop_beyond_border: bool = True) -> pd.DataFrame:
    """One member's cutout cells: Best and Verified by placement and size class (MW)."""
    df = long.copy()
    parts = df["sub"].str.split("|", expand=True).reindex(columns=[0, 1, 2])
    df["place"], df["cls"], df["side"] = parts[0], parts[1], parts[2]
    is_best = df["comp"].isin(BEST_COMPONENTS)
    if drop_beyond_border:
        is_best &= df["side"] != "out"
    out = []
    b = df[is_best]
    out.append(b.groupby(["kx", "ky"])["v"].sum().rename("best_mw"))
    for pl in PLACEMENTS:
        out.append(b[b["place"] == pl].groupby(["kx", "ky"])["v"].sum().rename(f"best_{pl}_mw"))
    for c in CLASS_NAMES:
        out.append(b[(b["cls"] == c) & (b["place"] != "csp")].groupby(["kx", "ky"])["v"].sum()
                   .rename(f"best_size_{c}_mw"))
    v = df[df["comp"] == "osm_mwp"]
    out.append(v.groupby(["kx", "ky"])["v"].sum().rename("verified_mw"))
    for pl in PLACEMENTS:
        out.append(v[v["place"] == pl].groupby(["kx", "ky"])["v"].sum().rename(f"verified_{pl}_mw"))
    out.append(df[df["comp"] == "small_central"].groupby(["kx", "ky"])["v"].sum()
               .rename("best_below400_mw"))
    out.append(df[df["comp"].isin(BEST_COMPONENTS) & (df["side"] == "out")]
               .groupby(["kx", "ky"])["v"].sum().rename("beyond_border_mw"))
    out.append(df[df["comp"] == "osm_n"].groupby(["kx", "ky"])["v"].sum().rename("osm_n"))
    cells = pd.concat(out, axis=1).fillna(0.0).reset_index()
    return cells


# The atlas page's per-cell columns (atlas.CELL_COLS_EVIDENCE) from a member's pieces.
LATTICE_COMPONENTS = ("osm_mwp", "osm_n", "small_central", "n_pv_buildings",
                      "osm_mwp_unmatched", "best_floor_lift", "small_ground", "csp_mwp")


def lattice_cells(long: pd.DataFrame, imaged: pd.DataFrame) -> pd.DataFrame:
    """One member on the global 0.1 degree lattice, with the columns an atlas page carries
    per cell. Detections beyond the member's border are left out of Best and of
    `mwp_large`; `mwp_verified` is the hand-mapped OSM, as on every page."""
    df = long.copy()
    side = df["sub"].str.split("|").str[2]
    keep = side.fillna("in") != "out"
    out = []
    for comp in LATTICE_COMPONENTS:
        out.append(df[df["comp"] == comp].groupby(["kx", "ky"])["v"].sum().rename(comp))
    det = df["comp"].isin(["mwp_large_roof", "seg_ground_mwp"]) & keep
    out.append(df[det].groupby(["kx", "ky"])["v"].sum().rename("mwp_large"))
    out.append(df[df["comp"].isin(BEST_COMPONENTS) & keep].groupby(["kx", "ky"])["v"].sum()
               .rename("mwp_best"))
    out.append(df[df["comp"].isin(BEST_COMPONENTS) & ~keep].groupby(["kx", "ky"])["v"].sum()
               .rename("beyond_border_mwp"))
    cells = pd.concat(out, axis=1)
    cells = cells.reindex(cells.index.union(
        pd.MultiIndex.from_frame(imaged[["kx", "ky"]]))).fillna(0.0)
    cells = cells.reset_index().rename(columns={"level_0": "kx", "level_1": "ky"})
    cells = cells.merge(imaged.rename(columns={"img": "imaged_frac"}), on=["kx", "ky"],
                        how="left").fillna({"imaged_frac": 0.0})
    cells["mwp_verified"] = cells["osm_mwp"]
    cells["model_covered"] = cells["imaged_frac"] > 0
    return cells


def weighted_quantiles(values, weights, qs) -> list[float | None]:
    """Quantiles of `values` weighted by `weights` (the value below which a share q of the
    total weight lies), interpolated on the log of the value between neighbours."""
    v, w = np.asarray(values, float), np.asarray(weights, float)
    ok = (w > 0) & (v > 0) & np.isfinite(v)
    if not ok.any():
        return [None for _ in qs]
    o = np.argsort(v[ok])
    v, w = v[ok][o], w[ok][o]
    c = (np.cumsum(w) - w / 2) / w.sum()
    return [float(np.exp(np.interp(q, c, np.log(v)))) for q in qs]


def installation_sizes(inst: pd.DataFrame) -> pd.DataFrame:
    """Per cutout cell: how many installations are located, and their median size (kWp)."""
    g = inst.groupby(["kx", "ky"])["kwp"]
    return pd.DataFrame({"n_installations": g.size(), "median_kwp": g.median()}).reset_index()


def typical_class(cells: pd.DataFrame) -> pd.Series:
    """The size class holding the capacity-weighted median of the cell's PV (Best, CSP
    and area-split pieces left out): half the cell's located PV is in smaller classes."""
    cols = [f"best_size_{c}_mw" for c, _, _ in SIZE_CLASSES]
    m = cells[cols].to_numpy(float)
    tot = m.sum(axis=1)
    cum = np.cumsum(m, axis=1) / np.where(tot > 0, tot, 1)[:, None]
    idx = (cum >= 0.5).argmax(axis=1)
    out = np.array([c for c, _, _ in SIZE_CLASSES], dtype=object)[idx]
    return pd.Series(np.where(tot > 0, out, None), index=cells.index)

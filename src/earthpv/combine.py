"""Combine several countries' evidence atlases into one, on the global 0.1 degree grid.

Each country's atlas runs on its own cell grid, keeps every cell touching its border whole,
and carries its own uncertainty draws. Stacking published pages would therefore misalign
cells where a grid is off the global lattice (Germany, France), count detections in border
cells twice (both neighbours keep the strip between them), and add intervals as if every
country's constants were independent. This module rebuilds each member's per-cell figures
instead, from the same inputs its own page used:

1. **Controls.** The member's own atlas is recomputed from its own density run
   (`build_evidence_atlas(cells_only=True)`) and must reproduce the published page's
   Verified and Best, or the member is refused: the inputs are wrong.
2. **Global grid.** `density`'s recall-corrected detection figure is a pure function of the
   priced detections, the calibration table and the grid origin, so it is recomputed on the
   global lattice (`density.priced_candidates`, `candidate_cell_totals`,
   `_candidate_uncertainty`). OSM, roofclf buildings and judged parks are joined to cells by
   location inside the atlas already, so they move with the grid; Germany's roofclf half is
   split per global cell by `scripts/build_germany_sub400_atlas_inputs.py`.
3. **Partition.** Detections and OSM are counted only inside the member's border
   (`build_evidence_atlas(partition=...)`), so a border strip is counted once. roofclf
   buildings come from the country's own VIDA file, which is already one country's.
4. **Joint interval.** Every member's area-to-capacity draws use the same seed, so draw i is
   the same constant everywhere and summing draw vectors keeps it shared; each member's own
   calibration posterior is drawn from a member-specific seed and its other own terms are
   permuted (`_evidence_uncertainty(perm_seed=...)`), so they combine as independent.

The per-cell floor (Best never below Verified plus judged parks) is applied per member and
cell before summing, as each country's page applies it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml
from shapely.geometry import box

from earthpv import global_grid

log = logging.getLogger(__name__)

# Internal cell keys under this origin are `density`'s own `iiii_jjjj` format with positive
# indices everywhere on Earth; `gcell` names are derived from them (ix - 1800, iy - 900).
GLOBAL_ORIGIN = (-180.0, -90.0)
_IX0, _IY0 = 1800, 900
COMPONENT_COLS = [
    "osm_mwp", "osm_mwp_unmatched", "osm_n", "small_central",
    "small_ground", "mwp_large_roof", "seg_ground_mwp", "mwp_large", "judged_park_mwp",
    "best_floor_lift", "mwp_verified", "mwp_best", "n_pv_buildings",
]
# Published figures are rounded to 0.1 MWp; a control that moves by more is not the page.
CONTROL_TOL_MWP = 0.15


def load_config(path: Path) -> dict:
    """`configs/combined/<name>.yaml`: `name`, `title`, `members: {aoi: {...}}`."""
    cfg = yaml.safe_load(Path(path).read_text())
    for key in ("name", "members"):
        if key not in cfg:
            raise ValueError(f"{path}: missing `{key}`")
    return cfg


def member_seed(aoi: str) -> int:
    """A stable per-country integer for the country's own random terms."""
    return int(hashlib.sha256(aoi.encode()).hexdigest()[:8], 16) % 1_000_000


def member_inputs(aoi: str, spec: dict | None) -> dict:
    """A member's atlas inputs: `<density_dir>/evidence_atlas_inputs.json` (written by every
    `earthpv atlas` run since 2026-11-07) where present, overridden by the config entry."""
    from earthpv.atlas import ATLAS_INPUTS_NAME

    spec = dict(spec or {})
    # Page text (combine_page reads it) and the regional campaign's set-up block
    # (scripts/regional_atlas.py reads it) are not atlas inputs.
    for not_input in ("label", "note", "caveat", "setup"):
        spec.pop(not_input, None)
    pred_dir = Path(spec.pop("pred_dir", "data/predictions"))
    density_dir = Path(spec.pop("density_dir", pred_dir / aoi / "density"))
    rec_path = density_dir / ATLAS_INPUTS_NAME
    rec = json.loads(rec_path.read_text()) if rec_path.exists() else {}
    inputs = {
        "aoi": aoi, "pred_dir": str(pred_dir), "density_dir": str(density_dir),
        "candidates": rec.get("candidates") or str(pred_dir / aoi / "candidates.parquet"),
        "osm_solar": rec.get("osm_solar"),
        "sub400_central_cells": rec.get("sub400_central_cells"),
        "ge400_roof_cells": rec.get("ge400_roof_cells"),
        "ground_cells": rec.get("ground_cells"),
        "include_offgrid_osm": bool(rec.get("include_offgrid_osm", False)),
        "legacy_osm_addition": bool(rec.get("legacy_osm_addition", False)),
        "labels_dir": rec.get("labels_dir") or "data/labels",
        "published_page": rec.get("page"),
        # The roofclf halves split per global cell, where the country's grid is off the
        # lattice (Germany). Absent: the page's own files, joined by building position.
        "global_sub400_central_cells": None,
        "global_ge400_roof_cells": None,
    }
    unknown = set(spec) - set(inputs)
    if unknown:
        raise ValueError(f"{aoi}: unknown member keys {sorted(unknown)}")
    inputs.update(spec)
    if not inputs["osm_solar"]:
        raise ValueError(f"{aoi}: no osm_solar (no {rec_path.name} and none configured)")
    return inputs


def member_pending(aoi: str, spec: dict | None) -> str | None:
    """Why a member cannot be combined yet, or None. A regional atlas lists every country it
    will hold (configs/combined/<region>.yaml); one whose run has not reached `earthpv atlas`
    on this machine is reported as pending and left out, never counted as zero."""
    from earthpv.atlas import ATLAS_INPUTS_NAME

    spec = dict(spec or {})
    pred_dir = Path(spec.get("pred_dir", "data/predictions"))
    density_dir = Path(spec.get("density_dir", pred_dir / aoi / "density"))
    if not (density_dir / "grid.geoparquet").exists():
        return "no density run on this machine"
    if not (density_dir / ATLAS_INPUTS_NAME).exists() and not spec.get("osm_solar"):
        return "no evidence atlas built from its density run"
    return None


def published_totals(page: str | Path) -> dict:
    """Verified, Best and the page's own data block, read from a published atlas page."""
    html = Path(page).read_text()
    m = re.search(r'<script id="pv" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError(f"{page}: no `pv` data block")
    data = json.loads(m.group(1))
    t = data["totals"]
    return {"mwp_verified": float(t["mwp_verified"]), "mwp_best": float(t["mwp_best"]),
            "mwp_verified_ci": t.get("mwp_verified_ci"), "mwp_best_ci": t.get("mwp_best_ci"),
            "imagery_date_range": t.get("imagery_date_range"),
            "imagery_dates": t.get("imagery_dates"),
            "small_rooftop_status": t.get("small_rooftop_status"),
            "small_ground_status": t.get("small_ground_status"),
            "osm_combination": t.get("osm_combination")}


def country_border(aoi: str):
    """The AOI's border as one geometry, as compose and density draw it."""
    from earthpv.compose import _aoi_boundary
    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi

    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    b = _aoi_boundary(aoi, cfg, settings)
    if b is None:
        raise ValueError(f"{aoi}: no border resolved; a combined atlas needs one per member")
    return b.to_crs("EPSG:4326").union_all()


def _atlas_kwargs(inp: dict, *, global_roofclf: bool) -> dict:
    def _p(key):
        if global_roofclf and inp.get(f"global_{key}"):
            return Path(inp[f"global_{key}"])
        return Path(inp[key]) if inp.get(key) else None
    return dict(
        osm_solar_path=Path(inp["osm_solar"]), candidates_path=Path(inp["candidates"]),
        central_buildings_path=_p("sub400_central_cells"),
        ge400_roof_buildings_path=_p("ge400_roof_cells"),
        ground_cells_path=Path(inp["ground_cells"]) if inp.get("ground_cells") else None,
        include_offgrid_osm=inp["include_offgrid_osm"],
        legacy_osm_addition=inp["legacy_osm_addition"],
        labels_dir=Path(inp["labels_dir"]),
    )


def run_control(inp: dict, work_dir: Path) -> dict:
    """The member's own atlas, recomputed from its own density run, against its page."""
    from earthpv.atlas import build_evidence_atlas

    res = build_evidence_atlas(
        inp["aoi"], Path(inp["density_dir"]), out=work_dir / f"{inp['aoi']}_control.html",
        cells_only=True, **_atlas_kwargs(inp, global_roofclf=False))
    out = {"mwp_verified": round(res["total_verified"], 1), "mwp_best": round(res["total_best"], 1)}
    if inp.get("published_page"):
        pub = published_totals(inp["published_page"])
        out["published"] = {k: pub[k] for k in ("mwp_verified", "mwp_best")}
        bad = {k: (out[k], pub[k]) for k in ("mwp_verified", "mwp_best")
               if abs(out[k] - pub[k]) > CONTROL_TOL_MWP}
        if bad:
            raise RuntimeError(
                f"{inp['aoi']}: the control does not reproduce the published page {bad}; "
                "its inputs differ from the page's. Fix the member's config entry.")
    return out


def _global_cells_for(country_grid: gpd.GeoDataFrame, border) -> pd.DataFrame:
    """Global cells overlapping any of the member's processed cells and its border."""
    import shapely

    keys = global_grid.cells_covering(country_grid.geometry.bounds.to_numpy())
    gx = np.array([k[0] for k in keys], dtype=np.int64)
    gy = np.array([k[1] for k in keys], dtype=np.int64)
    lon0, lat0 = global_grid.corners(gx, gy)
    boxes = shapely.box(lon0, lat0, lon0 + global_grid.CELL_DEG, lat0 + global_grid.CELL_DEG)
    keep = shapely.intersects(boxes, border) if border is not None else np.ones(len(gx), bool)
    return pd.DataFrame({"gx": gx[keep], "gy": gy[keep]})


def build_global_density(inp: dict, border, work_dir: Path, partition: bool = True) -> Path:
    """A density directory for the member on the global grid, holding only what the
    evidence atlas reads: `grid.geoparquet` (the candidate-population columns, recomputed
    from the member's in-border detections), `meta.json` and `total_draws.parquet`."""
    from earthpv import capacity_calibration as cc
    from earthpv import density as dn
    from earthpv.atlas import EVIDENCE_DRAWS_SEED, EVIDENCE_N_DRAWS

    aoi = inp["aoi"]
    ddir = Path(inp["density_dir"])
    meta = json.loads((ddir / "meta.json").read_text())
    cand_path = Path(inp["candidates"])
    fp_path = ddir / "candidates_fingerprint.json"
    raw = gpd.read_parquet(cand_path)
    if fp_path.exists() and json.loads(fp_path.read_text()) != dn._candidates_fingerprint(
            cand_path, len(raw)):
        raise RuntimeError(f"{aoi}: {cand_path} changed since its density run; re-run density")
    table_path = Path(meta.get("calibration") or cc.default_table_path(aoi))
    table = cc.load_table(table_path) if table_path.exists() else None
    if table is None:
        raise RuntimeError(f"{aoi}: no calibration table at {table_path}")
    cands, _ = dn.priced_candidates(aoi, raw, table, meta.get("max_candidate_m2", dn.MAX_CANDIDATE_M2))
    kwp_mod = meta.get("kwp_per_m2_module", dn.DEFAULT_KWP_PER_M2_MODULE)
    kwp_land = meta.get("kwp_per_m2_land", dn.DEFAULT_KWP_PER_M2_LAND)
    recall_floor = meta.get("recall_floor", cc.DEFAULT_RECALL_FLOOR)

    # Check 1: on the member's OWN grid these candidates reproduce its density totals.
    country_grid = gpd.read_parquet(ddir / "grid.geoparquet")
    origin = tuple(meta.get("grid_origin") or _origin_from_grid(country_grid))
    own = dn.candidate_cell_totals(cands, origin, set(country_grid["cell"]))
    for col in ("pv_area_cal_total_m2", "pv_area_det_total_m2"):
        a, b = float(own[col].sum()), float(country_grid[col].sum())
        if abs(a - b) > max(1.0, 1e-6 * b):
            raise RuntimeError(f"{aoi}: priced candidates give {col} {a:,.0f} against the "
                               f"density run's {b:,.0f}; they are not the run's population")

    # In-border detections only: each is counted by exactly one member.
    reps = cands.geometry.representative_point()
    import shapely

    inside = shapely.contains_xy(border, reps.x.to_numpy(), reps.y.to_numpy())
    if not partition:  # diagnostics: the grid change alone, border strips counted as the page does
        inside = np.ones(len(cands), bool)
    cands_in = cands[inside]

    gcells = _global_cells_for(country_grid, border if partition else None)
    gcells["ix"] = gcells["gx"] + _IX0
    gcells["iy"] = gcells["gy"] + _IY0
    gcells["cell"] = [f"{a:04d}_{b:04d}" for a, b in zip(gcells.ix, gcells.iy)]
    manifest = set(gcells["cell"])

    totals = dn.candidate_cell_totals(cands_in, GLOBAL_ORIGIN, manifest)
    seeded = {**table, "seed": int(table.get("seed", cc.SEED)) + member_seed(aoi)}
    unc = dn._candidate_uncertainty(
        cands_in, seeded, GLOBAL_ORIGIN, manifest, recall_floor=recall_floor,
        kwp_module=kwp_mod, kwp_land=kwp_land, n_draws=EVIDENCE_N_DRAWS)
    if unc is None:
        raise RuntimeError(f"{aoi}: no priced detections inside its border")
    # The SAME area-to-capacity draws the atlas gives OSM and roofclf, in every member.
    unc["kwp"] = cc.kwp_draws(n_draws=EVIDENCE_N_DRAWS, module=kwp_mod, land=kwp_land,
                              seed=EVIDENCE_DRAWS_SEED)

    lon0, lat0 = global_grid.corners(gcells.gx, gcells.gy)
    grid = gpd.GeoDataFrame(
        {"cell": gcells["cell"], "ix": gcells["ix"], "iy": gcells["iy"],
         "lon0": lon0, "lat0": lat0},
        geometry=[box(x, y, x + global_grid.CELL_DEG, y + global_grid.CELL_DEG)
                  for x, y in zip(lon0, lat0)], crs="EPSG:4326")
    grid = grid.merge(totals, on="cell", how="left").merge(unc["points"], on="cell", how="left")
    for col in ("roof_area_m2", "pv_area_det_roof_m2", "pv_area_cal_roof_m2",
                "pv_area_exp_roof_m2"):
        grid[col] = 0.0
    sum_cols = [c for c in grid.columns if c.startswith("pv_area_")]
    grid[sum_cols] = grid[sum_cols].fillna(0.0)
    grid = dn._ratios(grid, pd.Series(1.0, index=grid.index), kwp_mod, kwp_land)
    grid["lon_center"] = grid.lon0 + global_grid.CELL_DEG / 2
    grid["lat_center"] = grid.lat0 + global_grid.CELL_DEG / 2
    grid["n_pv_buildings"] = _pv_buildings_per_cell(ddir, grid)
    grid["gcell"] = global_grid.name(grid.ix - _IX0, grid.iy - _IY0)

    all_rows = list(range(len(unc["cells"])))
    draws = pd.DataFrame({
        "est_mwp_rc": dn._composed_mwp_draws(unc, "rc_all", "rc_roof", all_rows),
        "est_mwp_rc_roof": dn._composed_mwp_draws(unc, "rc_roof", "rc_roof", all_rows),
        "est_mwp_cal_total": dn._composed_mwp_draws(unc, "cal_all", "cal_roof", all_rows),
    })
    draws["est_mwp_rc_ground"] = draws.est_mwp_rc - draws.est_mwp_rc_roof

    out = work_dir / (aoi if partition else f"{aoi}_nopartition") / "density"
    out.mkdir(parents=True, exist_ok=True)
    grid.to_parquet(out / "grid.geoparquet")
    draws.to_parquet(out / "total_draws.parquet")
    gmeta = {**meta, "calibration": str(table_path), "recall_floor": recall_floor,
             "combine_member_of_global_grid": True}
    for k in ("est_mwp_rc", "est_mwp_rc_roof", "est_mwp_rc_ground", "est_mwp_cal_total"):
        gmeta[f"total_{k}"] = float(grid[k].sum())
    (out / "meta.json").write_text(json.dumps(gmeta, indent=2))
    log.info("%s: global grid %d cells; %d of %d priced detections inside the border "
             "(%.1f of %.1f MWp recall-corrected)", aoi, len(grid), int(inside.sum()),
             len(cands), float(grid.est_mwp_rc.sum()),
             float(country_grid["est_mwp_rc"].sum()))
    return out


def _origin_from_grid(grid: pd.DataFrame) -> tuple[float, float]:
    return (float(np.median(grid["lon0"] - grid["ix"] * global_grid.CELL_DEG)),
            float(np.median(grid["lat0"] - grid["iy"] * global_grid.CELL_DEG)))


def _pv_buildings_per_cell(density_dir: Path, grid: pd.DataFrame) -> np.ndarray:
    """Buildings with a detection, per global cell, from the run's per-building table."""
    path = density_dir / "buildings.geoparquet"
    if not path.exists():
        return np.zeros(len(grid), dtype=int)
    b = pd.read_parquet(path, columns=["lon", "lat", "pv_area_det_m2"])
    b = b[b.pv_area_det_m2 > 0]
    gx, gy = global_grid.index_of(b.lon.to_numpy(), b.lat.to_numpy())
    keys = pd.Series([f"{a + _IX0:04d}_{c + _IY0:04d}" for a, c in zip(gx, gy)])
    return grid["cell"].map(keys.value_counts()).fillna(0).astype(int).to_numpy()


def run_member(inp: dict, work_dir: Path, border, partition: bool = True) -> dict:
    """The member's per-cell components on the global grid, inside its border.
    `partition=False` keeps the border strips as the member's own page does: the grid
    change alone, for diagnosing what moves a member's figures."""
    from earthpv.atlas import build_evidence_atlas

    gdir = build_global_density(inp, border, work_dir, partition=partition)
    res = build_evidence_atlas(
        inp["aoi"], gdir, out=work_dir / f"{inp['aoi']}_global.html", cells_only=True,
        partition=border if partition else None, draws_seed=member_seed(inp["aoi"]),
        **_atlas_kwargs(inp, global_roofclf=True))
    cells = res["cells"].copy()
    # Off-grid OSM cells the atlas added carry no `gcell`; every key is a global index.
    cells["gcell"] = _gcell_from_key(cells["cell"])
    cells["country"] = inp["aoi"]
    return {**res, "cells": cells}


def _gcell_from_key(keys: pd.Series) -> np.ndarray:
    ij = keys.astype(str).str.split("_", expand=True).astype(int)
    return global_grid.name(ij[0].to_numpy() - _IX0, ij[1].to_numpy() - _IY0)


def combine_members(results: dict[str, dict]) -> tuple[gpd.GeoDataFrame, dict]:
    """Sum members per global cell, and their tier draws per draw."""
    from earthpv import capacity_calibration as cc

    frames = []
    for aoi, r in results.items():
        c = r["cells"]
        cols = [k for k in COMPONENT_COLS if k in c.columns]
        frames.append(c[["gcell", *cols]].assign(country=aoi, model_covered=c["model_covered"]))
    long = pd.concat(frames, ignore_index=True)
    num = [k for k in COMPONENT_COLS if k in long.columns]
    agg = long.groupby("gcell")[num].sum()
    agg["model_covered"] = long.groupby("gcell")["model_covered"].any()
    for tier in ("mwp_best", "mwp_verified"):
        wide = long.pivot_table(index="gcell", columns="country", values=tier, aggfunc="sum")
        for aoi in results:
            agg[f"{tier}_{aoi}"] = wide.get(aoi, pd.Series(0.0, index=wide.index)).reindex(
                agg.index).fillna(0.0)
    agg = agg.reset_index()
    gx, gy = global_grid.parse(agg["gcell"])
    lon0, lat0 = global_grid.corners(gx, gy)
    agg["lon0"], agg["lat0"] = lon0, lat0
    grid = gpd.GeoDataFrame(
        agg, geometry=[box(x, y, x + global_grid.CELL_DEG, y + global_grid.CELL_DEG)
                       for x, y in zip(lon0, lat0)], crs="EPSG:4326")

    v = sum(r["uncertainty"]["_draws"]["mwp_verified"] for r in results.values())
    b = sum(r["uncertainty"]["_draws"]["mwp_best"] for r in results.values())

    def _ci(d):
        lo, hi = np.percentile(d, cc.CI_PCT)
        return [round(float(lo), 1), round(float(hi), 1)]

    totals = {
        "mwp_verified": round(float(grid.mwp_verified.sum()), 1),
        "mwp_best": round(float(grid.mwp_best.sum()), 1),
        "mwp_verified_ci": _ci(v), "mwp_best_ci": _ci(b),
        "ci_pct": list(cc.CI_PCT),
        "n_cells": int(len(grid)),
        "n_cells_shared": int((long.groupby("gcell")["country"].nunique() > 1).sum()),
    }
    return grid, totals


def run_combine(config_path: Path, out_dir: Path | None = None,
                skip_controls: bool = False) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(config_path)
    name = cfg["name"]
    out_dir = Path(out_dir or Path("data/combined") / name)
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)

    results, members, pending = {}, {}, {}
    for aoi, spec in cfg["members"].items():
        why = member_pending(aoi, spec)
        if why:
            pending[aoi] = why
            log.info("%s: pending (%s)", aoi, why)
            continue
        inp = member_inputs(aoi, spec)
        border = country_border(aoi)
        rec: dict = {"inputs": inp}
        if not skip_controls:
            rec["control"] = run_control(inp, work)
            log.info("%s control: %s", aoi, rec["control"])
        r = run_member(inp, work, border)
        results[aoi] = r
        unc = r["uncertainty"]
        rec["global"] = {
            "mwp_verified": round(r["total_verified"], 1), "mwp_best": round(r["total_best"], 1),
            "mwp_verified_ci": unc["mwp_verified_ci"], "mwp_best_ci": unc["mwp_best_ci"],
            "components": unc["components"],
            "n_cells_best_floored": r["n_cells_best_floored"],
        }
        if inp.get("published_page"):
            pub = published_totals(inp["published_page"])
            rec["published"] = pub
        members[aoi] = rec
        log.info("%s on the global grid inside its border: Verified %.1f, Best %.1f MWp",
                 aoi, r["total_verified"], r["total_best"])

    grid, totals = combine_members(results)
    grid.to_parquet(out_dir / "cells.geoparquet")
    summary = {
        "name": name, "title": cfg.get("title", name), "made": pd.Timestamp.now().isoformat(
            timespec="seconds"),
        "totals": totals, "members": members, "pending": pending,
        "method": ("each member recomputed on the global 0.1 degree lattice "
                   "(earthpv.global_grid), detections and OSM counted inside its own border "
                   "only, tier draws summed with shared area-to-capacity constants and "
                   "independent per-country calibration terms (earthpv.combine)"),
    }
    (out_dir / "totals.json").write_text(json.dumps(summary, indent=2, default=_jsonable))
    log.info("Combined %s: Verified %.1f (90%% %s), Best %.1f (90%% %s) MWp over %d cells -> %s",
             name, totals["mwp_verified"], totals["mwp_verified_ci"], totals["mwp_best"],
             totals["mwp_best_ci"], totals["n_cells"], out_dir)
    return out_dir


def _jsonable(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    return str(o)

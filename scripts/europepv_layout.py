#!/usr/bin/env python
"""EuropePV's data: PyPSA-Eur's countries on the global 0.1 degree lattice and on PyPSA-Eur's
atlite cutout grid.

Every country in `configs/europepv.yaml` with a published evidence atlas is rebuilt from its
own inputs (or, where they are not on this machine, from its page's cells) and split by
`earthpv.cutout_layout`, from the same located items, onto two grids:

- the **global 0.1 degree lattice**, the resolution of every country atlas: the map and the
  per-cell data on the EuropePV page, with the same columns as a country page's cells;
- **PyPSA-Eur's atlite cutout** (0.3 degree): the layout atlite reads.

Countries are then summed, each keeping only what it detected inside its own border, so
the two grids carry the same totals. Writes, under --out:

- `europepv_cells_0p1.geoparquet` / `.csv`: every 0.1 degree cell, the atlas's columns plus
  the country it belongs to and its located installations' typical size;
  `europepv_cells_0p1_by_country.parquet`, the same per country where cells are shared.
- `europepv_layout.nc`: the layout atlite reads (MW per cutout cell, on the cutout's own
  x/y). NaN is "not measured" (no member imaged the cell), never 0: fill it explicitly.
- `europepv_cutout_by_country.parquet`: per country and cutout cell (the atlite step's
  matrix); `europepv_cutout_cells.geoparquet` / `.csv`: every layer per cutout cell.
- `europepv_sizes_by_country.csv`: each country's capacity by installation size.
- `europepv_country_totals.parquet`: cell Best and separate register-level totals by country,
  including the unit, class and allocation of each estimate;
- `summary.json`: per-country totals, each checked against its published page, and
  Europe's joint 90% interval.

    pixi run python scripts/europepv_layout.py               # every member, cached
    pixi run python scripts/europepv_layout.py --only denmark --rebuild
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import cutout_layout as cl  # noqa: E402

log = logging.getLogger("europepv_layout")

CACHE_VERSION = 2
# Version 3 was written by the preserved level-only prototype. Record and input comparisons
# below invalidate changed members directly, so both cache generations remain readable.
CACHE_VERSIONS = {2, 3}
# Member-local logic changes invalidate only the affected cache. Sweden's page-only size
# accounting now carries the gross half and a separate floor-absorption adjustment (v3).
LOGIC_VERSION_BY_AOI = {"sweden": 3}


def file_sha256(path: Path) -> str:
    """Content hash of a cell input, so equal totals cannot hide changed assignments."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


LAYERS = {  # NetCDF variable -> (cells column, long name)
    "best_mw": ("best_mw", "Best estimate, all solar (MWp; CSP at its electric MW)"),
    "best_rooftop_mw": ("best_roof_mw", "Best estimate, rooftop PV (MWp)"),
    "best_ground_mw": ("best_ground_mw", "Best estimate, ground-mounted PV (MWp)"),
    "best_unsplit_mw": ("best_unk_mw", "Best estimate, PV whose placement is not split "
                                       "(a member built from its page cells; MWp)"),
    "csp_mw": ("best_csp_mw", "Solar thermal power plants (CSP), electric MW; not PV"),
    "best_below400_mw": ("best_below400_mw", "Part of best_rooftop_mw on roofs below 400 m2 "
                                             "(register-priced roof area or roofclf; MWp)"),
    "verified_mw": ("verified_mw", "Verified: PV hand-mapped in OpenStreetMap (MWp)"),
}
# The atlas pages' size bins (atlas.SIZE_BIN_EDGES_M2), m2 of installation outline.
BIN_EDGES_M2 = [0.0, 100.0, 400.0, 1000.0, 5000.0, 20000.0, 100000.0, np.inf]
# Where a bin holds capacity but no located installation, its sizes are spread evenly on a
# log scale between these outline areas (the open ends closed at 10 m2 and 1 km2).
BIN_SPAN_M2 = [10.0, 100.0, 400.0, 1000.0, 5000.0, 20000.0, 100000.0, 1.0e6]
KWP_PER_M2 = {"roof": 0.18, "ground": 0.05}
CI_PCT = (5.0, 95.0)


def load_config(path: Path) -> dict:
    cfg = yaml.safe_load(path.read_text())
    specs = yaml.safe_load(Path(cfg["members_from"]).read_text())["members"]
    cfg["specs"] = {aoi: {**(specs.get(aoi) or {}), **(cfg.get("overrides", {}).get(aoi) or {})}
                    for aoi in cfg["countries"].values() if aoi}
    return cfg


def cutout_grid(cfg: dict) -> cl.CutoutGrid:
    c = cfg["cutout"]
    nx = int(round((c["x"][1] - c["x"][0]) / c["dx"])) + 1
    ny = int(round((c["y"][1] - c["y"][0]) / c["dy"])) + 1
    return cl.CutoutGrid(x0=c["x"][0], y0=c["y"][0], dx=c["dx"], dy=c["dy"], nx=nx, ny=ny)


def page_data(page: Path) -> dict:
    """The published page's data block, its small-rooftop method and its quality level."""
    html = page.read_text()
    d = json.loads(re.search(r'<script id="pv" type="application/json">(.*?)</script>',
                             html, re.S).group(1))
    m = re.search(r'<script id="pv-smallroof" type="application/json">(.*?)</script>', html,
                  re.S)
    try:
        d["small_roof"] = json.loads(m.group(1)) if m else {}
    except json.JSONDecodeError:
        d["small_roof"] = {}
    tier = re.search(r'class="vscore vscore--(\w+)', html)
    d["tier"] = tier.group(1) if tier else None
    return d


# --------------------------------------------------------------------------------------
# Members
# --------------------------------------------------------------------------------------

def level_only_record(aoi: str, cfg: dict) -> dict | None:
    """A gross, non-spatial register total, if this member has one.

    These records are reference totals beside Best, never net increments to it. Their source
    units and class must be explicit; no AC/DC conversion or overlap is invented here.
    """
    if not (cfg.get("below400") or {}).get(aoi, {}).get("level_only"):
        return None
    p = Path(cfg.get("level_only_dir", "data/europepv/level_only")) / aoi / "level_only.json"
    if not p.exists():
        raise SystemExit(f"{aoi}: no level-only record in {p}; run "
                         f"scripts/europepv_below400.py --only {aoi}")
    rec = json.loads(p.read_text())
    if "level_mw" not in rec or rec.get("capacity_basis") not in ("DC", "AC", "unstated"):
        raise SystemExit(f"{p}: level_mw and capacity_basis (DC, AC or unstated) are required")
    return rec


def has_published_ge400(totals: dict) -> bool:
    """Whether the page's authoritative weighting schema carries ge400 replacement.

    Current pages always emit a zero `uncertainty.components.ge400_roof`, even with no
    input, so that component cannot prove presence. An empty weighting map is an explicit
    absence; a missing weighting schema is ambiguous and fails closed.
    """
    weighting = totals.get("roofclf_weighting")
    if weighting is None:
        raise SystemExit("published page has no ge400 weighting evidence; refusing to clear inputs")
    return "ge400_roof" in weighting


def level_only_inputs(inp: dict, spec: dict, page: Path, level: dict | None) -> dict:
    """Remove stale cell-priced halves a member's published page does not carry.

    This runs for every member before its control; EuropePV's own half is added afterwards.
    Sub-400 and >=400 replacement have different page evidence and are checked independently.
    Explicit member config always wins; ambiguous published evidence fails closed.
    """
    totals = page_data(page)["totals"]
    sub_keys = ("sub400_central_cells", "global_sub400_central_cells")
    ge_keys = ("ge400_roof_cells", "global_ge400_roof_cells")
    if any(key not in spec for key in sub_keys):
        measured = (totals.get("small_rooftop_status") or {}).get("measured")
        if measured is None:
            raise SystemExit("published page has no sub-400 evidence; refusing to clear inputs")
        if not measured:
            for key in sub_keys:
                if key not in spec:
                    inp[key] = None
    if any(key not in spec for key in ge_keys) and not has_published_ge400(totals):
        for key in ge_keys:
            if key not in spec:
                inp[key] = None
    return inp


def below400_half(aoi: str, cfg: dict) -> tuple[Path | None, dict | None]:
    """EuropePV's own half below 400 m2 for a country (`below400:` in the config, built by
    scripts/europepv_below400.py): the cells file and its record, or (None, None)."""
    spec = (cfg.get("below400") or {}).get(aoi) or {}
    if not spec or spec.get("level_only"):
        return None, None
    d = Path(cfg.get("below400_dir", "data/europepv/below400")) / aoi
    cells, meta = d / "sub400_central_incremental_buildings.parquet", d / "sub400_band_meta.json"
    if not cells.exists() or not meta.exists():
        raise SystemExit(f"{aoi}: no half below 400 m2 in {d}; run "
                         f"scripts/europepv_below400.py --only {aoi}")
    return cells, json.loads(meta.read_text())


def every_size_register(meta: dict) -> bool:
    """Whether a cell-priced register explicitly includes installations of every size."""
    record = meta.get("below400_record") or {}
    return any(r.get("level_overlap") for r in record.get("registers", []))


def build_or_load(grids: dict, aoi: str, cfg: dict, out: Path, rebuild: bool) -> dict | None:
    from earthpv.combine import member_inputs

    page = Path(cfg["published_pages"].format(aoi=aoi))
    if not page.exists():
        return None
    half, half_meta = below400_half(aoi, cfg)
    half_signature = file_sha256(half) if half is not None else None
    logic_version = LOGIC_VERSION_BY_AOI.get(aoi, 1)
    level = level_only_record(aoi, cfg)
    if aoi in cfg.get("page_only", []):
        input_signature = {"page_only": True, "published_page": str(page)}
    else:
        spec = cfg["specs"][aoi]
        input_signature = level_only_inputs(member_inputs(aoi, spec), spec, page, level)
    d = out / "members" / aoi
    meta_p = d / "meta.json"
    cached = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    # Compare the whole half record, not just its total: domain or register changes matter even
    # when central MWp is unchanged. Level-only inputs are signed for the same reason.
    same_half = (cached.get("below400_cells") == (str(half) if half else None)
                 and cached.get("below400_record") == half_meta
                 and cached.get("below400_cells_sha256") == half_signature)
    same_level = (cached.get("level_only_record") == level
                  and cached.get("member_input_signature",
                                 cached.get("level_only_input_signature")) == input_signature)
    same_logic = cached.get("logic_version", 1) == logic_version
    same_items = all((d / f"best_items_{g}.parquet").exists() for g in grids)
    if (not rebuild and cached.get("cache_version") in CACHE_VERSIONS
            and same_half and same_level and same_logic and same_items):
        dr = np.load(d / "draws.npz")
        return {"long": {g: pd.read_parquet(d / f"long_{g}.parquet") for g in grids},
                "imaged": {g: pd.read_parquet(d / f"imaged_{g}.parquet") for g in grids},
                "inst": pd.read_parquet(d / "inst.parquet"),
                "beyond": pd.read_parquet(d / "beyond.parquet"),
                "best_items": {g: pd.read_parquet(d / f"best_items_{g}.parquet") for g in grids},
                "draws": {k: dr[k] for k in dr.files},
                "meta": json.loads(meta_p.read_text())}
    d.mkdir(parents=True, exist_ok=True)
    if aoi in cfg.get("page_only", []):
        m = cl.page_member(grids, aoi, page, below400_cells=half)
        m["meta"]["below400_record"] = half_meta
    else:
        inp = input_signature
        m = cl.build_member(grids, inp, page, d, below400_cells=half)
        m["meta"]["below400_record"] = half_meta
    m["meta"]["member_input_signature"] = input_signature
    if level is not None:
        # Gross register metadata only: Best, cells, placement and draws are left untouched.
        m["meta"]["level_only_record"] = level
        m["meta"]["level_only_input_signature"] = input_signature
    else:
        m["meta"].pop("level_only_record", None)
        m["meta"].pop("level_only_input_signature", None)
    for g in grids:
        m["long"][g].to_parquet(d / f"long_{g}.parquet")
        m["imaged"][g].to_parquet(d / f"imaged_{g}.parquet")
    m["inst"].astype({"kwp": float, "area_m2": float}).to_parquet(d / "inst.parquet")
    m["beyond"].astype({"area_m2": float, "mwp": float}).to_parquet(d / "beyond.parquet")
    for g in grids:
        m["best_items"][g].to_parquet(d / f"best_items_{g}.parquet")
    np.savez(d / "draws.npz", **m["draws"])
    m["meta"]["below400_cells_sha256"] = half_signature
    m["meta"]["logic_version"] = logic_version
    m["meta"]["cache_version"] = CACHE_VERSION
    meta_p.write_text(json.dumps(m["meta"], indent=2))
    return m


# The plan's method families (docs/issues/europepv-below-400-release-plan.md).
FAMILY_NAME = {"M1": "roofband", "M2": "roofclf placement"}


def _and(xs: list[str]) -> str:
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def below400_status(meta: dict, sr: dict, roof_status: dict, spec: dict | None) -> dict:
    """Cell-allocated evidence, or a gross register total kept separate from Best."""
    level = meta.get("level_only_record")
    if level is not None:
        spec = spec or {}
        explicit_below400 = bool(level.get("below400_scope")) \
            and level.get("placement") == "roof" and level.get("capacity_basis") == "DC"
        return {
            "small_pv_level_only": True,
            "below400_level_only": explicit_below400,
            "below400_measured": False, "below400_source": "europepv-level-only",
            "below400_state": 3, "below400_allocation": level.get("allocation", "country"),
            "below400_allocation_detail": "gross register total only; no cells",
            "below400_method": level.get("method"),
            "below400_register": level.get("short") or level.get("register"),
            "below400_registers": [level],
            "below400_class": spec.get("class") or level.get("class"),
            "below400_scope_label": (spec.get("scope_label") or level.get("scope_label")
                                     or level.get("scope")),
            "below400_scope_kind": spec.get("scope_kind") or level.get("scope_kind"),
            "below400_tested_per": spec.get("tested_per"),
            "below400_not_measured": " ".join(str(
                spec.get("not_measured") or level.get("not_measured") or "").split())
            or "the geographic distribution and every cell below the register total",
            "below400_gross_level_mw": level["level_mw"],
            "below400_capacity_basis": level["capacity_basis"],
            "below400_size_scope": level.get("size_scope", "register_class"),
            "below400_scope": explicit_below400,
            "below400_geography": "unmeasured",
            "below400_placement": level.get("placement", "any"),
            "below400_overlap": "not computed; gross total shown separately, not added to Best",
            "below400_page_only": bool(meta.get("page_only")),
        }
    if meta.get("below400_source") == "europepv":
        rec, spec = meta["below400_record"], spec or {}
        regs = [{k: r.get(k) for k in (
            "register", "short", "name", "publisher", "url", "licence", "vintage", "quantity",
            "family", "method", "state", "kwp_per_unit", "unit", "band_m2", "loo_median_ape",
            "loo_weighted_ape", "truth_over_pred_by_size_quintile", "units_tested",
            "register_mw_tested", "register_mw_all", "municipalities_in_register",
            "roofs_priced", "priced_mw_before_dedup", "level_overlap",
            "kwp_per_unit_fitted", "partly_imaged")} for r in rec["registers"]]
        return {
            "below400_measured": True, "below400_source": "europepv",
            "below400_state": max((int(r["state"]) if str(r["state"]).isdigit() else 3
                                   for r in regs), default=1),
            "below400_allocation": "cells",
            "below400_method": _and(sorted({FAMILY_NAME[r["family"]] for r in regs})),
            "below400_register": _and([r["short"] for r in regs]),
            "below400_registers": regs,
            "below400_class": spec.get("class"), "below400_tested_per": spec.get("tested_per"),
            "below400_not_measured": " ".join(str(spec.get("not_measured") or "").split())
            or None,
            "below400_priced_mwp": rec["priced_mw_before_dedup"],
            "below400_dedup_dropped_mwp": rec["dedup_dropped_mw"],
            "below400_osm_small_rooftop_mwp": rec["osm_small_rooftop_in_registers_mw"],
            "below400_central_mwp": rec["central_mwp"],
            # its inputs are not here: the half went onto its page's own cells
            "below400_page_only": bool(rec.get("page_only")),
            "below400_absorbed_by_floor_mwp": (meta.get("below400_page_half") or {}).get(
                "absorbed_by_floor_mwp"),
        }
    measured = bool(roof_status.get("measured"))
    return {
        "below400_measured": measured, "below400_source": "page" if measured else None,
        "below400_state": 1 if measured else 5,
        "below400_allocation": "cells" if measured else None,
        "below400_method": (("roofband" if sr.get("method") == "roof_area" else "roofclf")
                            if measured else None),
        "below400_register": sr.get("register") if sr.get("method") == "roof_area" else None,
    }


def below400_domain(aoi: str, cfg: dict) -> tuple[set[str], object]:
    """A EuropePV half's measured cells: global cells with half their roofs or more inside a
    priced municipality, and the municipalities' union (a cell with no roof is measured
    where its centre lies in it)."""
    import geopandas as gpd

    d = Path(cfg.get("below400_dir", "data/europepv/below400")) / aoi
    dom = pd.read_parquet(d / "below400_domain.parquet")
    union = gpd.read_parquet(d / "below400_municipalities.geoparquet").geometry.union_all()
    return set(dom.loc[dom["share_in_register"] >= 0.5, "gcell"]), \
        (set(dom["gcell"]), union)


# --------------------------------------------------------------------------------------
# Sizes
# --------------------------------------------------------------------------------------

def _bin_of(area) -> np.ndarray:
    return np.clip(np.searchsorted(BIN_EDGES_M2, np.asarray(area, float), side="right") - 1,
                   0, len(BIN_EDGES_M2) - 2)


def member_bins(pd_: dict, beyond: pd.DataFrame, beyond_mwp: float) -> tuple[list[dict], dict]:
    """The page's own size bins, less the detections it counted beyond its border, by
    their own size and placement, scaled to what the map leaves out (`beyond_mwp`: their
    share of each cell's detection figure, which is not the sum of their own estimates)."""
    bins = [dict(b) for b in pd_["bins"]]
    if len(beyond) and beyond["mwp"].sum() > 0:
        beyond = beyond.assign(mwp=beyond["mwp"] * beyond_mwp / beyond["mwp"].sum())
    if len(bins) != len(BIN_EDGES_M2) - 1:
        raise RuntimeError(f"{len(bins)} size bins on the page, expected {len(BIN_EDGES_M2) - 1}")
    removed = {"roof": 0.0, "ground": 0.0}
    if len(beyond):
        b = beyond.assign(bin=_bin_of(beyond["area_m2"]))
        for (bi, pl), g in b.groupby(["bin", "placement"]):
            key = "roof" if pl == "roof" else "ground"
            take = min(float(g["mwp"].sum()), bins[bi][f"{key}_mwp"])
            bins[bi][f"{key}_mwp"] = round(bins[bi][f"{key}_mwp"] - take, 3)
            bins[bi][f"{key}_n"] = max(0, bins[bi][f"{key}_n"] - len(g))
            removed[key] += take
    t = pd_["totals"]
    unbinned = {"roof": float(t.get("size_unbinned_roof_mwp") or 0.0),
                "ground": float(t.get("size_unbinned_ground_mwp") or 0.0)}
    return bins, {"unbinned": unbinned, "beyond_removed": removed,
                  "floor_absorption_mwp": float(t.get("floor_absorption_mwp") or 0.0),
                  "component_reconciliation": t.get("size_component_reconciliation")}


def size_population(bins: list[dict], unbinned: dict, inst: pd.DataFrame) -> pd.DataFrame:
    """Capacity by installation size, as weighted sizes (kWp, MW): each (placement, bin)'s
    MWp spread over the country's located installations in it in proportion to their
    capacity, or evenly on a log scale where none is located; the capacity below 400 m2
    estimated as a total (Germany's, Switzerland's and the UK's roofband half) over the
    located rooftop installations below 400 m2."""
    rows = []
    loc = inst.assign(bin=_bin_of(inst["area_m2"])) if len(inst) else inst
    for pl in ("roof", "ground"):
        mine = loc[loc["placement"] == pl] if len(loc) else loc
        for bi, b in enumerate(bins):
            mwp = float(b[f"{pl}_mwp"])
            if mwp <= 0:
                continue
            here = mine[mine["bin"] == bi] if len(mine) else mine
            if len(here) and here["kwp"].sum() > 0:
                rows.append(pd.DataFrame({"kwp": here["kwp"].to_numpy(float),
                                          "mw": mwp * here["kwp"] / here["kwp"].sum(),
                                          "ge400": bi >= 2}))
            else:
                a = np.exp(np.linspace(np.log(BIN_SPAN_M2[bi]), np.log(BIN_SPAN_M2[bi + 1]), 24))
                rows.append(pd.DataFrame({"kwp": a * KWP_PER_M2[pl], "mw": mwp / len(a),
                                          "ge400": bi >= 2}))
        u = unbinned[pl]
        if u > 0:
            small = mine[mine["area_m2"] < 400.0] if len(mine) else mine
            if len(small) and small["kwp"].sum() > 0:
                rows.append(pd.DataFrame({"kwp": small["kwp"].to_numpy(float),
                                          "mw": u * small["kwp"] / small["kwp"].sum(),
                                          "ge400": False}))
            else:
                a = np.exp(np.linspace(np.log(10.0), np.log(400.0), 24))
                rows.append(pd.DataFrame({"kwp": a * KWP_PER_M2[pl], "mw": u / len(a),
                                          "ge400": False}))
    return (pd.concat(rows, ignore_index=True) if rows
            else pd.DataFrame(columns=["kwp", "mw", "ge400"]))


def _q(values, weights=None) -> list[float | None]:
    w = np.ones(len(values)) if weights is None else weights
    return cl.weighted_quantiles(values, w, (0.25, 0.5, 0.75))


def size_stats(bins: list[dict], unbinned: dict, inst: pd.DataFrame,
               pop: pd.DataFrame | None = None) -> dict:
    """Each country's sizes, as quartiles (kWp): where its capacity sits, all sizes and from
    400 m2 up (weighted by capacity: half of it is in installations smaller than the
    median), and its located installations from 400 m2 up (counted). From 400 m2 up is the
    population every country measures, so only those figures compare country to country;
    below 400 m2 rooftop PV is measured in a few only."""
    if pop is None:
        pop = size_population(bins, unbinned, inst)
    q25, q50, q75 = _q(pop["kwp"], pop["mw"])
    ge = pop[pop["ge400"]]
    g25, g50, g75 = _q(ge["kwp"], ge["mw"])
    big = inst[inst["area_m2"] >= 400.0] if len(inst) else inst
    c25, c50, c75 = _q(big["kwp"]) if len(big) else (None, None, None)
    roof = sum(b["roof_mwp"] for b in bins) + unbinned["roof"]
    ground = sum(b["ground_mwp"] for b in bins) + unbinned["ground"]
    tot = roof + ground
    lt400 = sum(b["roof_mwp"] + b["ground_mwp"] for b in bins[:2]) + unbinned["roof"] + \
        unbinned["ground"]
    return {
        "cap_p25_kwp": q25, "cap_median_kwp": q50, "cap_p75_kwp": q75,
        "cap_ge400_p25_kwp": g25, "cap_ge400_median_kwp": g50, "cap_ge400_p75_kwp": g75,
        "count_ge400_p25_kwp": c25, "count_median_ge400_kwp": c50, "count_ge400_p75_kwp": c75,
        "n_located_ge400": int(len(big)), "n_located": int(len(inst)),
        "mwp_binned_total": round(tot, 1), "share_roof": round(roof / tot, 4) if tot else None,
        "share_lt400": round(lt400 / tot, 4) if tot else None,
        "share_ge100k": round((bins[-1]["roof_mwp"] + bins[-1]["ground_mwp"]) / tot, 4)
        if tot else None,
    }


def cell_median_kwp(inst: pd.DataFrame, grid: cl.CutoutGrid) -> pd.DataFrame:
    """Per lattice cell: the capacity-weighted median size of the located installations of
    400 m2 and up (half the cell's located capacity of that size sits in smaller ones), and
    how many there are."""
    big = inst[inst["area_m2"] >= 400.0].copy()
    big["kx"], big["ky"] = grid.kx(big["x"]), grid.ky(big["y"])
    big = big.sort_values(["kx", "ky", "kwp"])
    g = big.groupby(["kx", "ky"])["kwp"]
    big["cum"] = g.cumsum() / g.transform("sum")
    med = big[big["cum"] >= 0.5].groupby(["kx", "ky"], as_index=False).first()
    med = med[["kx", "ky", "kwp"]].rename(columns={"kwp": "median_kwp_ge400"})
    n = big.groupby(["kx", "ky"]).size().rename("n_located_ge400").reset_index()
    return med.merge(n, on=["kx", "ky"])


# --------------------------------------------------------------------------------------
# Outputs
# --------------------------------------------------------------------------------------

def write_layout(cells: pd.DataFrame, grid: cl.CutoutGrid, path: Path, attrs: dict) -> None:
    """The layout on the full cutout grid, x and y ascending as atlite stores them."""
    import xarray as xr

    ds = xr.Dataset(coords={"x": grid.x(np.arange(grid.nx)), "y": grid.y(np.arange(grid.ny))})
    ix, iy = cells["kx"].to_numpy(), cells["ky"].to_numpy()
    ok = (ix >= 0) & (ix < grid.nx) & (iy >= 0) & (iy < grid.ny)
    imaged = np.zeros((grid.ny, grid.nx), "float32")
    imaged[iy[ok], ix[ok]] = cells["imaged_frac"].to_numpy(float)[ok]
    for name, (col, desc) in LAYERS.items():
        a = np.full((grid.ny, grid.nx), np.nan, "float32")
        a[imaged > 0] = 0.0
        a[iy[ok], ix[ok]] = cells[col].to_numpy(float)[ok]
        a[imaged == 0] = np.nan
        ds[name] = (("y", "x"), a, {"units": "MW", "long_name": desc})
    ds["imaged_frac"] = (("y", "x"), imaged, {
        "units": "1", "long_name": "Share of the cell imaged and run through the detectors"})
    ds["x"].attrs.update(units="degrees_east", long_name="cutout cell centre longitude")
    ds["y"].attrs.update(units="degrees_north", long_name="cutout cell centre latitude")
    ds.attrs.update(attrs)
    ds.to_netcdf(path)


def _ci(d: np.ndarray) -> list[float]:
    lo, hi = np.percentile(d, CI_PCT)
    return [round(float(lo), 1), round(float(hi), 1)]


def pooled_imagery_dates(dates: dict[str, dict]) -> dict | None:
    """One date summary for Europe from the countries' own: their quartiles pooled, each
    country weighted by the cells it imaged (an approximation of the scenes' distribution)."""
    pts, w = [], []
    for d in dates.values():
        if not d or not d.get("median"):
            continue
        for k in ("p25", "median", "p75"):
            pts.append(dt.date.fromisoformat(d[k]).toordinal())
            w.append(d.get("n_cells", 1) / 3)
    if not pts:
        return None
    o = np.argsort(pts)
    p, ww = np.asarray(pts, float)[o], np.asarray(w, float)[o]
    # Step quantiles: a pooled quartile is always one of the countries' own dates, never a
    # date interpolated between two countries' imagery windows.
    c = np.cumsum(ww) / ww.sum()
    q = [dt.date.fromordinal(int(p[min(np.searchsorted(c, x), len(p) - 1)])).isoformat()
         for x in (0.25, 0.5, 0.75)]
    vals = [d for d in dates.values() if d and d.get("median")]
    return {"median": q[1], "p25": q[0], "p75": q[2],
            "first": min(d["first"] for d in vals), "last": max(d["last"] for d in vals),
            "windows": sorted({w for d in vals for w in d.get("windows", [])}),
            "n_cells": int(sum(d.get("n_cells", 0) for d in vals)),
            "n_cells_sampled": int(sum(d.get("n_cells_sampled", 0) for d in vals)),
            "n_scene_days": int(sum(d.get("n_scene_days", 0) for d in vals)),
            "pooled": "the countries' quartiles pooled, weighted by the cells each imaged"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--out", type=Path, default=Path("data/europepv"))
    ap.add_argument("--only", nargs="*", help="build only these members (others from cache)")
    ap.add_argument("--rebuild", action="store_true", help="rebuild cached members")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("earthpv.density", "earthpv.export", "earthpv.atlas"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    cfg = load_config(args.config)
    grids = {"lattice": cl.CutoutGrid.lattice(), "cutout": cutout_grid(cfg)}
    lattice, cutout = grids["lattice"], grids["cutout"]
    args.out.mkdir(parents=True, exist_ok=True)
    lat_frames, cut_frames, insts, status, sizes = [], [], [], {}, {}
    draws_b, draws_v, dates, pops = [], [], {}, []
    for iso2, aoi in cfg["countries"].items():
        if not aoi:
            status[iso2] = {"aoi": None, "status": "not measured (no EarthPV atlas)"}
            continue
        rebuild = args.rebuild and (not args.only or aoi in args.only)
        if args.only and aoi not in args.only and not (args.out / "members" / aoi).exists():
            continue
        m = build_or_load(grids, aoi, cfg, args.out, rebuild)
        if m is None:
            status[iso2] = {"aoi": aoi, "status": "not measured (no published atlas)"}
            continue
        meta = m["meta"]
        pdata = page_data(Path(meta["published_page"]))
        t = pdata["totals"]

        # The atlite grid.
        c = cl.member_cells(m["long"]["cutout"]).merge(m["imaged"]["cutout"], on=["kx", "ky"],
                                                         how="outer").fillna(0.0)
        c.insert(0, "country", iso2)
        cut_frames.append(c)
        # The atlas grid.
        lc = cl.lattice_cells(m["long"]["lattice"], m["imaged"]["lattice"])
        lc.insert(0, "country", iso2)
        lat_frames.append(lc)
        if len(m["inst"]):
            insts.append(m["inst"].assign(country=iso2))

        layout_best = round(float(c["best_mw"].sum()), 1)
        lattice_best = round(float(lc["mwp_best"].sum()), 1)
        # The run split: the page's own, or the page's inputs with EuropePV's half below 400 m2.
        run_best = meta.get("mwp_best", meta["page_mwp_best"])
        gap = run_best - meta["beyond_border_mwp"] - layout_best
        if abs(gap) > 0.2 or abs(lattice_best - layout_best) > 0.2:
            raise RuntimeError(f"{aoi}: run {run_best} - beyond border "
                               f"{meta['beyond_border_mwp']} != layout {layout_best} "
                               f"(0.1 degree: {lattice_best})")
        # The joint interval: Best's draws less what lies beyond the border, in proportion.
        keep = layout_best / run_best if run_best else 1.0
        draws_b.append(np.asarray(m["draws"]["mwp_best"], float) * keep)
        draws_v.append(np.asarray(m["draws"]["mwp_verified"], float))

        if meta.get("size_bins"):
            # The bins of the run with EuropePV's half (the page's own do not hold it).
            pdata = {**pdata, "bins": meta["size_bins"],
                     "totals": {**t, **meta["size_totals"]}}
        bins, extra = member_bins(pdata, m["beyond"], meta["beyond_border_mwp"])
        pop = size_population(bins, extra["unbinned"], m["inst"])
        pops.append(pop)
        st = size_stats(bins, extra["unbinned"], m["inst"], pop)
        absorption = float(extra.get("floor_absorption_mwp") or 0.0)
        size_best = (sum(b["roof_mwp"] + b["ground_mwp"] for b in bins)
                     + sum(extra["unbinned"].values()) - absorption)
        size_difference = size_best - layout_best
        size_tolerance = max(1.0, 0.02 * layout_best)
        if abs(size_difference) > size_tolerance:
            raise RuntimeError(f"{aoi}: size bins total {size_best:.1f} MWp against Best "
                               f"{layout_best:.1f} MWp (difference {size_difference:.1f}, "
                               f"tolerance {size_tolerance:.1f})")
        st["size_best_mwp"] = round(size_best, 1)
        st["size_best_difference_mwp"] = round(size_difference, 1)
        st["size_floor_absorption_mwp"] = round(absorption, 3)
        if meta.get("page_only") and not extra.get("component_reconciliation"):
            extra["component_reconciliation"] = (
                "unreconciled: published page does not carry installation size classes")
        st["component_reconciliation"] = extra.get("component_reconciliation")
        if every_size_register(meta):
            # These registers count every size and explicitly leave missed >=72 kWp roofs in
            # the component. It is not a verified below-400 split, so do not certify one.
            extra["component_reconciliation"] = (
                "unreconciled: register class includes installations at and above 72 kWp")
            st["component_reconciliation"] = extra["component_reconciliation"]
        bi = m["best_items"]["lattice"]
        comp = bi["comp"]
        area = bi["area_m2"]
        is_best = comp.isin(cl.BEST_COMPONENTS)
        is_pv = ~bi["sub"].astype(str).str.startswith("csp")
        located_small = is_best & is_pv & area.notna() & (area < 400.0)
        unlocated_small = is_best & area.isna() & comp.isin(["small_central", "small_ground"])
        below_best = float(bi.loc[located_small | unlocated_small, "v"].sum())
        unknown_area = is_best & is_pv & area.isna() & ~comp.isin(["small_central", "small_ground"])
        if float(bi.loc[unknown_area, "v"].sum()) > 1e-6 and not extra.get(
                "component_reconciliation"):
            extra["component_reconciliation"] = (
                "unreconciled: area-split Best components have no installation area")
            st["component_reconciliation"] = extra["component_reconciliation"]
        if not extra.get("component_reconciliation"):
            below_size = (sum(b["roof_mwp"] + b["ground_mwp"] for b in bins[:2])
                          + sum(extra["unbinned"].values()))
            below_difference = below_size - below_best
            below_tolerance = max(1.0, 0.02 * below_best)
            if abs(below_difference) > below_tolerance:
                raise RuntimeError(f"{aoi}: below-400 size components total {below_size:.1f} "
                                   f"MWp against Best's {below_best:.1f} MWp "
                                   f"(difference {below_difference:.1f}, "
                                   f"tolerance {below_tolerance:.1f})")
            st["size_below400_mwp"] = round(below_size, 1)
            st["size_below400_best_mwp"] = round(below_best, 1)
            st["size_below400_difference_mwp"] = round(below_difference, 1)
        else:
            st["size_below400_mwp"] = None
            st["size_below400_best_mwp"] = round(below_best, 1)
            st["size_below400_difference_mwp"] = None
        sr = pdata.get("small_roof") or {}
        roof_status = t.get("small_rooftop_status") or {}
        b4 = below400_status(meta, sr, roof_status, cfg.get("below400", {}).get(aoi))
        sizes[iso2] = {"bins": bins, **extra, **st}
        dates[iso2] = t.get("imagery_dates")
        status[iso2] = {
            "aoi": aoi, "status": "page cells only" if meta.get("page_only") else "rebuilt",
            "tier": pdata.get("tier"),
            "page_mwp_best": meta["page_mwp_best"], "page_mwp_verified": meta["page_mwp_verified"],
            "page_mwp_best_ci": t.get("mwp_best_ci"),
            "run_mwp_best": run_best,
            "run_mwp_best_ci": meta.get("control_mwp_best_ci"),
            "layout_mwp_best": layout_best,
            "beyond_border_left_out_mwp": meta["beyond_border_mwp"],
            **b4,
            "farm_ground_measured": bool((t.get("small_ground_status") or {}).get("measured")),
            "csp_checked": (t.get("csp_status") or {}).get("checked"),
            **{k: round(float(c[v].sum()), 1) for k, (v, _) in LAYERS.items()},
            "share_split_by_area": meta["share_split_by_area"],
        }

    # ---- 0.1 degree lattice: the atlas's cells
    by_lat = pd.concat(lat_frames, ignore_index=True)
    num = [c for c in by_lat.columns if c not in ("country", "kx", "ky", "model_covered")]
    cells = by_lat.groupby(["kx", "ky"], as_index=False)[num].sum()
    cells["imaged_frac"] = cells["imaged_frac"].clip(upper=1.0)
    cells["model_covered"] = cells["imaged_frac"] > 0
    lead = by_lat.sort_values(["mwp_best", "imaged_frac"]).groupby(["kx", "ky"]).tail(1)
    cells = cells.merge(lead[["kx", "ky", "country"]], on=["kx", "ky"], how="left")
    share = by_lat.groupby(["kx", "ky"])["country"].agg(lambda s: ",".join(sorted(set(s))))
    cells = cells.merge(share.rename("countries").reset_index(), on=["kx", "ky"])
    measured400 = {iso for iso, s in status.items() if s.get("below400_measured")}
    # Per country and cell: a page's half covers its whole country; EuropePV's covers the
    # registers' municipalities only (Brussels, the Azores and Madeira are not measured).
    import shapely

    from earthpv import global_grid
    by_lat["gcell"] = global_grid.name(by_lat["kx"], by_lat["ky"])
    meas = by_lat["country"].isin(measured400).to_numpy().copy()
    for iso, s in status.items():
        if s.get("below400_source") != "europepv":
            continue
        inside, (with_roofs, union) = below400_domain(s["aoi"], cfg)
        rows = (by_lat["country"] == iso).to_numpy()
        g = by_lat.loc[rows, "gcell"]
        ok = g.isin(inside).to_numpy().copy()  # pandas hands out a read-only view
        no_roof = ~g.isin(with_roofs).to_numpy()
        if no_roof.any():
            x0, y0 = global_grid.corners(by_lat.loc[rows, "kx"], by_lat.loc[rows, "ky"])
            shapely.prepare(union)
            ok |= no_roof & shapely.contains_xy(union, np.asarray(x0) + 0.05,
                                                np.asarray(y0) + 0.05)
        meas[rows] = ok
        s["below400_cells_measured"] = int(ok.sum())
        s["below400_cells_not_measured"] = int((~ok).sum())
    by_lat["below400_measured"] = meas
    cells = cells.merge(by_lat.groupby(["kx", "ky"], as_index=False)["below400_measured"].all(),
                        on=["kx", "ky"], how="left")
    inst = pd.concat(insts, ignore_index=True)
    cells = cells.merge(cell_median_kwp(inst, lattice), on=["kx", "ky"], how="left")
    cells["n_located_ge400"] = cells["n_located_ge400"].fillna(0).astype(int)
    cells["gcell"] = global_grid.name(cells["kx"], cells["ky"])
    cells["lon0"], cells["lat0"] = global_grid.corners(cells["kx"], cells["ky"])
    cells = cells[(cells["imaged_frac"] > 0) | (cells["mwp_best"] > 0)].reset_index(drop=True)
    first = ["gcell", "lon0", "lat0", "country", "countries", "mwp_best", "mwp_verified",
             "osm_mwp", "osm_n", "mwp_large", "small_central", "small_ground", "csp_mwp",
             "osm_mwp_unmatched", "best_floor_lift", "n_pv_buildings", "imaged_frac",
             "model_covered", "below400_measured", "median_kwp_ge400", "n_located_ge400",
             "beyond_border_mwp", "kx", "ky"]
    cells = cells[first]

    import geopandas as gpd
    from shapely.geometry import box
    geo = [box(x, y, x + 0.1, y + 0.1) for x, y in zip(cells["lon0"], cells["lat0"])]
    gpd.GeoDataFrame(cells.drop(columns=["kx", "ky", "beyond_border_mwp"]), geometry=geo,
                     crs="EPSG:4326").to_parquet(args.out / "europepv_cells_0p1.geoparquet")
    cells.drop(columns=["kx", "ky", "beyond_border_mwp"]).to_csv(
        args.out / "europepv_cells_0p1.csv", index=False, float_format="%.4f")
    by_lat.drop(columns=["kx", "ky"]).to_parquet(
        args.out / "europepv_cells_0p1_by_country.parquet")
    inst.to_parquet(args.out / "europepv_installations.parquet")

    def scope_display(s: dict) -> str | None:
        if s.get("below400_scope_kind") == "region" and s.get("below400_scope_label"):
            country_label = cfg["specs"][s["aoi"]].get("label", s["aoi"])
            return f"{s['below400_scope_label']} ({country_label})"
        return None

    country_rows = []
    for iso, s in status.items():
        if not s.get("aoi") or "layout_mwp_best" not in s:
            continue
        country_rows.append({
            "country": iso, "aoi": s["aoi"],
            "best_cells_mwp": s["layout_mwp_best"], "best_total_mwp": s["layout_mwp_best"],
            "below400_state": s.get("below400_state", 5),
            "below400_allocation": s.get("below400_allocation"),
            "small_rooftop_cells_mwp": s.get("best_below400_mw", 0.0),
            "small_pv_level_only": bool(s.get("small_pv_level_only")),
            "register_level_mw": s.get("below400_gross_level_mw"),
            "register_capacity_basis": s.get("below400_capacity_basis"),
            "register_size_scope": s.get("below400_size_scope"),
            "register_scope_label": s.get("below400_scope_label"),
            "register_scope_kind": s.get("below400_scope_kind"),
            "register_scope_display": scope_display(s),
            "register_class": s.get("below400_class"),
            "rooftop_below400_register_level_mw": (
                s.get("below400_gross_level_mw") if s.get("below400_level_only") else None),
            "verified_mwp": s.get("verified_mw", 0.0),
            "page_mwp_best": s.get("page_mwp_best"),
            "layout_mwp_best": s["layout_mwp_best"],
        })
    pd.DataFrame(country_rows).to_parquet(args.out / "europepv_country_totals.parquet")

    # ---- atlite cutout
    by_cut = pd.concat(cut_frames, ignore_index=True).rename(columns={"img": "imaged_frac"})
    by_cut.to_parquet(args.out / "europepv_cutout_by_country.parquet")
    num = [c for c in by_cut.columns if c not in ("country", "kx", "ky")]
    ccells = by_cut.groupby(["kx", "ky"], as_index=False)[num].sum()
    ccells["imaged_frac"] = ccells["imaged_frac"].clip(upper=1.0)
    lead = by_cut.sort_values("best_mw").groupby(["kx", "ky"]).tail(1)
    ccells = ccells.merge(lead[["kx", "ky", "country"]], on=["kx", "ky"], how="left")
    ccells["typical_class"] = cl.typical_class(ccells)
    ccells["x"], ccells["y"] = cutout.x(ccells["kx"]), cutout.y(ccells["ky"])
    ccells = ccells[ccells["imaged_frac"] > 0].reset_index(drop=True)
    # Capacity outside the cutout (the Canary Islands, Madeira, the Azores: PyPSA-Eur leaves
    # them out too) is in no layout: say how much, per country.
    off = ~((by_cut["kx"] >= 0) & (by_cut["kx"] < cutout.nx) & (by_cut["ky"] >= 0)
            & (by_cut["ky"] < cutout.ny))
    outside = by_cut[off].groupby("country")["best_mw"].sum()
    for iso, v in outside.items():
        if iso in status and v > 0:
            status[iso]["outside_cutout_mw"] = round(float(v), 1)
    hx, hy = cutout.dx / 2, cutout.dy / 2
    gpd.GeoDataFrame(ccells, geometry=[box(x - hx, y - hy, x + hx, y + hy) for x, y in
                                       zip(ccells["x"], ccells["y"])], crs="EPSG:4326").to_parquet(
        args.out / "europepv_cutout_cells.geoparquet")
    ccells.to_csv(args.out / "europepv_cutout_cells.csv", index=False, float_format="%.4f")
    c = cfg["cutout"]
    write_layout(ccells, cutout, args.out / "europepv_layout.nc", {
        "title": "EuropePV: solar capacity on PyPSA-Eur's atlite cutout grid",
        "cutout": c["name"], "grid": f"x {c['x']}, y {c['y']}, dx {c['dx']}, dy {c['dy']}",
        "source": "EarthPV evidence atlases (https://github.com/open-energy-transition/earthpv)",
        "capacity": "module (DC) capacity, MWp; CSP in electric MW",
        "not_measured": "NaN = no country imaged the cell; fill 0 explicitly. Below 400 m2 of "
                        "roof is measured only where below400_measured is listed",
        "below400_measured": ",".join(sorted(measured400)),
        "register_level_only": ",".join(sorted(
            iso for iso, s in status.items() if s.get("small_pv_level_only"))),
        "register_level_only_note": "Gross register totals are excluded from cells and atlite",
        "outside_cutout_mw": round(float(outside.sum()), 1),
        "outside_cutout": ", ".join(f"{k} {v:.1f} MW" for k, v in outside.items() if v > 0),
        "crs": "EPSG:4326"})

    # ---- sizes and totals
    rows = []
    for iso, s in sizes.items():
        r = {"country": iso, "aoi": status[iso]["aoi"],
             "below400_measured": status[iso]["below400_measured"],
             "small_pv_level_only": bool(status[iso].get("small_pv_level_only")),
             "register_level_mw": status[iso].get("below400_gross_level_mw"),
             "register_capacity_basis": status[iso].get("below400_capacity_basis"),
             "register_scope_label": status[iso].get("below400_scope_label"),
             "register_scope_kind": status[iso].get("below400_scope_kind"),
             "register_scope_display": scope_display(status[iso]),
             **{k: v for k, v in s.items() if k not in ("bins", "unbinned", "beyond_removed")},
             "unbinned_roof_mwp": s["unbinned"]["roof"],
             "unbinned_ground_mwp": s["unbinned"]["ground"]}
        for b in s["bins"]:
            r[f"roof_mwp {b['label']}"] = b["roof_mwp"]
            r[f"ground_mwp {b['label']}"] = b["ground_mwp"]
        rows.append(r)
    pd.DataFrame(rows).to_csv(args.out / "europepv_sizes_by_country.csv", index=False,
                              float_format="%.4f")
    db, dv = sum(draws_b), sum(draws_v)
    register_dc = round(sum(float(s.get("below400_gross_level_mw") or 0.0)
                            for s in status.values()
                            if s.get("small_pv_level_only")
                            and s.get("below400_capacity_basis") == "DC"), 1)
    register_ac = round(sum(float(s.get("below400_gross_level_mw") or 0.0)
                            for s in status.values()
                            if s.get("small_pv_level_only")
                            and s.get("below400_capacity_basis") == "AC"), 1)
    register_unstated = round(sum(float(s.get("below400_gross_level_mw") or 0.0)
                                  for s in status.values()
                                  if s.get("small_pv_level_only")
                                  and s.get("below400_capacity_basis") == "unstated"), 1)
    # Europe as one population: every country's sizes pooled.
    eu_bins = [{k: (sum(sizes[i]["bins"][j][k] for i in sizes) if k != "label"
                    else sizes[next(iter(sizes))]["bins"][j]["label"])
                for k in sizes[next(iter(sizes))]["bins"][j]}
               for j in range(len(BIN_EDGES_M2) - 1)]
    eu_unb = {k: sum(sizes[i]["unbinned"][k] for i in sizes) for k in ("roof", "ground")}
    eu_absorption = sum(float(sizes[i].get("size_floor_absorption_mwp") or 0.0)
                        for i in sizes)
    eu_unreconciled = [i for i in sizes if sizes[i].get("component_reconciliation")]
    europe_sizes = {"bins": eu_bins, "unbinned": eu_unb,
                    "floor_absorption_mwp": round(eu_absorption, 3),
                    "component_reconciliation": (
                        f"includes unreconciled floor split in {_and(eu_unreconciled)}"
                        if eu_unreconciled else None),
                    **size_stats(eu_bins, eu_unb, inst, pd.concat(pops, ignore_index=True))}
    summary = {
        "made": dt.date.today().isoformat(),
        "grids": {"lattice": "global 0.1 degree lattice (earthpv.global_grid)", "cutout": c},
        "countries": status,
        "sizes": sizes, "europe_sizes": europe_sizes,
        "imagery_dates": pooled_imagery_dates(dates),
        "totals": {
            **{k: round(float(ccells[v].sum()), 1) for k, (v, _) in LAYERS.items()},
            "register_level_only_dc_mwp": register_dc,
            "register_level_only_ac_mw": register_ac,
            "register_level_only_unstated_mw": register_unstated,
            "register_level_only_note": (
                "Sums of displayed gross totals (mixed classes and vintages); not added to Best "
                "or a like-for-like Europe total"),
            "mwp_best_0p1": round(float(cells["mwp_best"].sum()), 1),
            "mwp_verified_0p1": round(float(cells["mwp_verified"].sum()), 1),
            "mwp_best_ci": _ci(db), "mwp_verified_ci": _ci(dv), "ci_pct": list(CI_PCT),
            "layout_mw_inside_cutout": round(float(ccells.loc[
                (ccells["kx"] < cutout.nx) & (ccells["ky"] >= 0) & (ccells["ky"] < cutout.ny)
                & (ccells["kx"] >= 0), "best_mw"].sum()), 1),
            "outside_cutout_mw": round(float(outside.sum()), 1),
            "n_draws": int(len(db)),
        },
        "interval": ("each country's tier draws from its own control (kWp constants shared, its "
                     "other terms on its own permutation, as earthpv.combine), Best's scaled to "
                     "the share inside its border, summed"),
        "n_cells_0p1": int(len(cells)), "n_cells_cutout": int(len(ccells)),
        "n_installations": int(len(inst)),
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    log.info("EuropePV: %d 0.1 degree cells, %d cutout cells, Best %.1f (90%% %s), Verified "
             "%.1f MWp; separate gross register totals %.1f MWp DC, %.1f MW AC and "
             "%.1f MW with basis unstated",
             len(cells), len(ccells), summary["totals"]["mwp_best_0p1"],
             summary["totals"]["mwp_best_ci"], summary["totals"]["mwp_verified_0p1"],
             register_dc, register_ac, register_unstated)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""EuropePV's half below 400 m2 from the register fits: release 1 of
docs/issues/europepv-below-400-release-plan.md, built into the Europe atlas.

For each country under `below400:` in `configs/europepv.yaml`, each of its registers is
priced by the method `register_placement_test.py choose` picked for it
(`results/register_placement/release1_methods.csv`: roofband, M1, or Pakistan's roofclf as
the placement, M2) at the constant the test fitted
(`results/register_placement/<register>_summary.json`, `pricing.<method>.kwp_per_unit`: the
register's capacity over the estimator's sum, on the municipalities fully imaged). Every roof
the test priced (`data/register_placement/<aoi>/features/`: VIDA with its OSM fill, 25-400
m2, in the atlas's composed cells, with the donor's probability) gets constant x its weight
(`register_placement_test.roof_weight`), but only inside the register's own municipalities:
a roof no register covers (Brussels, the Walloon communes outside ORES, the Azores and
Madeira) is not measured, never priced at a borrowed constant (decision 11 of the plan).

Then, as `sub400_band.py build` makes Germany's, the United Kingdom's and Switzerland's
halves (`earthpv.band_roof`): a roof under a segmentation candidate or a mapped OSM polygon
is dropped (that capacity is theirs), and mapped OSM rooftop PV below 400 m2 inside the
register's municipalities is combined per cell, not added: max(0, priced - mapped). Writes,
per country, under `data/europepv/below400/<aoi>/`:

- `sub400_central_incremental_buildings.parquet` (and its all-zero floor twin): what
  `earthpv atlas --sub400-central-cells` reads, one row per (country cell, global cell);
- `below400_domain.parquet`: per global 0.1 degree cell, the roofs of 25-400 m2 and the
  share inside a priced municipality (the map's "measured below 400 m2" per cell), and
  `below400_municipalities.geoparquet`, the municipalities priced (a cell with no roof is
  measured where its centre lies in one);
- `sub400_band_meta.json`: per register the method, constant, unit tested, errors, size
  class and vintage, and the MW before and after the deduplication.

A register that counts installations of EVERY size (Lithuania's on-site prosumers, Lower
Austria's PV league; `level_overlap:` in the country's config) also counts what the member's
atlas already credits there: rooftop arrays of 400 m2 and up (detected or mapped), and with
`ground_unmapped` the ground PV Best credits beyond the mapped parks the register's truth
left out. Its constant is scaled by (register - that) / register over the register's
municipalities (combine, don't add), read from the member's own split atlas
(`data/europepv/members/<aoi>/long_lattice.parquet`, `scripts/europepv_layout.py`); what is
left still holds the rooftops of 72 kWp and up the detector missed, so the class says so.

With `partly_imaged: register`, a municipality the register test left out because the
member's atlas imaged under 95% of its roofs (`municipal.parquet`, `imaged_share`) is not
priced at the tested constant: it gets its own register figure times the share of its
roofs imaged, spread over those roofs by the same weights. The constant comes from the
fully imaged municipalities, which in a country imaged only where it is settled are the
denser ones; on the rest it over-prices (2026-12-17: Sweden's 193 partly imaged kommuner
1,595 MWp at the constant against 1,144 by their own figures; Lithuania's 23, 270 against 191).

A member built from its published page only (`page_only:`, Sweden) has no candidates and no
OSM pull of the run that made it: roofs under a mapped OSM polygon of the register test's
own pull (`inputs.json`, `osm_pull_path`) are dropped and its small rooftop PV is combined
as elsewhere, but no roof is dropped under a detection (elsewhere that drops 0.03-0.3%).

    PYTHONPATH=src pixi run python scripts/europepv_below400.py           # every country
    PYTHONPATH=src pixi run python scripts/europepv_below400.py --only belgium

State-3 entries (`level_only: true`) instead write `data/europepv/level_only/<aoi>/level_only.json`:
a gross, non-spatial register total and scope. They never write cell inputs and are shown
beside Best, not added to it: no overlap or AC/DC conversion is invented. `level_mw` keeps the
source unit and a declared `capacity_basis` (DC, AC or unstated) is required. `size_scope: register_class` (the
default) keeps the register's own size and placement class explicit; only `below400_scope: true`
with `placement: roof` and `capacity_basis: DC` marks a total as rooftop PV below 400 m2.
A register total is not a roofband fit and needs no national classifier scoring.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

log = logging.getLogger("europepv_below400")

RESULTS = REPO / "results" / "register_placement"
DATA = REPO / "data" / "register_placement"


def release1_methods() -> pd.DataFrame:
    t = pd.read_csv(RESULTS / "release1_methods.csv")
    return t.set_index("register")


def load_config(path: Path) -> dict:
    import yaml

    cfg = yaml.safe_load(path.read_text())
    if not cfg.get("below400"):
        raise SystemExit(f"{path}: no `below400` block")
    return cfg


def register_spec(name: str, methods: pd.DataFrame, allow_states: set[int]) -> dict:
    """One register's release-1 pricing: method, constant and the test's own record."""
    import sub400_band as sb

    if name not in methods.index:
        raise SystemExit(f"{name}: not in release1_methods.csv (run "
                         "`register_placement_test.py price` and `choose`)")
    row = methods.loc[name]
    state = int(row["state"])
    if state not in allow_states:
        raise SystemExit(f"{name}: release 1 state {state}, not in {sorted(allow_states)}")
    summ = json.loads((RESULTS / f"{name}_summary.json").read_text())
    method = str(row["method"])
    pr = summ["pricing"][method]
    if "kwp_per_unit" not in pr:
        raise SystemExit(f"{name}: priced per region ({sorted(pr.get('kwp_per_unit_by', {}))}); "
                         "a constant per region is not built here yet")
    reg = sb.registers()[name]
    wd = DATA / name
    inputs = json.loads((wd / "inputs.json").read_text())
    mu = summ["municipalities"]
    return {
        "register": name, "aoi": inputs["aoi"], "method": method,
        "family": str(row["family"]), "state": state,
        "kwp_per_unit": float(pr["kwp_per_unit"]),
        "unit": "kW per m2 of roof" if "area" in method or method.startswith("band")
        else "kW per roof (probability-weighted)",
        "band_m2": [float(v) for v in summ["band_m2"]],
        "loo_median_ape": pr["loo_median_ape"], "loo_weighted_ape": pr["loo_weighted_ape"],
        "truth_over_pred_by_size_quintile": pr["truth_over_pred_by_size_quintile"],
        "spearman": pr["spearman"],
        "units_tested": int(mu["common_set"]), "register_mw_tested": mu["register_mw_common_set"],
        "register_mw_all": mu["register_mw_all"],
        "short": reg.get("short"), "name": reg.get("name"), "publisher": reg.get("publisher"),
        "url": reg.get("url"), "licence": reg.get("licence"), "vintage": reg.get("vintage"),
        "quantity": " ".join(str(reg.get("quantity", "")).split()),
        "muni_key": inputs["muni_key"], "work_dir": str(wd),
        "_reg": reg,
    }


def features_dir(aoi: str, regs: list[dict]) -> Path:
    """Where the country's priced roofs are: the AOI's own work dir, else that of its first
    register with features (Lower Austria's, read from Austria's atlas, sit under
    `lower_austria`)."""
    for d in [DATA / aoi] + [Path(r["work_dir"]) for r in regs]:
        if (d / "features").is_dir():
            return d
    raise SystemExit(f"{DATA / aoi}/features: no feature files (run "
                     f"`register_placement_test.py features --aoi {aoi}`)")


def read_features(aoi: str, wd: Path | None = None) -> pd.DataFrame:
    from register_placement_test import _feature_files, _read_cols, fill_donor_p

    files = _feature_files(wd or DATA / aoi)
    if not files:
        raise SystemExit(f"{wd or DATA / aoi}/features: no feature files (run "
                         f"`register_placement_test.py features --aoi {aoi}`)")
    t = _read_cols(files, ["lon", "lat", "roof_area_m2", "p_donor", "cell"])
    t["p_donor"] = fill_donor_p(t["p_donor"], t["cell"])
    log.info("%s: %d roofs 25-400 m2 in %d cells", aoi, len(t), t["cell"].nunique())
    return t


def assign_municipality(lon: np.ndarray, lat: np.ndarray, munis) -> np.ndarray:
    """Index into `munis` of the polygon each point lies in, -1 for none (the first polygon
    in `munis` order wins; municipalities do not overlap, so that only settles nothing).

    Each polygon is prepared and tested only on the points inside its bounding box. An
    STRtree `within` query on the points tests them against unprepared polygons, which on
    coastlines of 10^4 to 10^5 vertices (France's departements, Portugal's concelhos,
    Greece's regional units) runs for hours; this takes seconds. Boundary points are outside
    in both (`contains_xy` and `within` exclude the boundary)."""
    import shapely

    out = np.full(len(lon), -1, dtype=np.int64)
    geoms = munis.geometry.to_numpy()
    bounds = shapely.bounds(geoms)
    for i, g in enumerate(geoms):
        x0, y0, x1, y1 = bounds[i]
        cand = np.flatnonzero((out < 0) & (lon >= x0) & (lon <= x1)
                              & (lat >= y0) & (lat <= y1))
        if not cand.size:
            continue
        shapely.prepare(g)
        out[cand[shapely.contains_xy(g, lon[cand], lat[cand])]] = i
    return out


# What a member's split atlas credits that an every-size register also counts: the
# components of Best (`cutout_layout.BEST_COMPONENTS`) by placement and size class
# (`cutout_layout.SIZE_CLASSES`: S below 72 kWp, M, L, XL above).
OVERLAP_KINDS = ("roof", "ground_unmapped")


def level_overlap(aoi: str, munis, truth: pd.DataFrame, key: str, kinds: list[str],
                  cfg: dict) -> dict:
    """The share of an every-size register's level that the member's atlas already counts
    inside the register's municipalities, and the scale (1 - share) for its constant.

    `roof`: rooftop arrays of 400 m2 and up in Best: the model's rooftop detections
    (`mwp_large_roof`, every size class it located) and mapped rooftop PV of 72 kWp and up
    no detection matched (`osm_mwp_unmatched`; the mapped rooftop PV below that is combined
    per cell already). `ground_unmapped`: ground PV Best credits beyond the mapped parks
    (`seg_ground_mwp` + unmatched mapped ground - all mapped ground), for a register whose
    truth is every size less the mapped parks (Lower Austria). The member's 0.1 degree cells
    are assigned by centre, and its split is read from the layout's member cache, which
    must exist (`europepv_layout.py` once without the half: these components do not move
    with it)."""
    from earthpv.cutout_layout import CutoutGrid

    bad = set(kinds) - set(OVERLAP_KINDS)
    if bad:
        raise SystemExit(f"{aoi}: unknown level_overlap {sorted(bad)} ({OVERLAP_KINDS})")
    p = Path(cfg.get("members_dir", "data/europepv/members")) / aoi / "long_lattice.parquet"
    if not p.exists():
        raise SystemExit(f"{p}: no split of {aoi}'s atlas (run scripts/europepv_layout.py "
                         f"--only {aoi} once without its half)")
    long = pd.read_parquet(p)
    grid = CutoutGrid.lattice()
    cx = grid.x(long["kx"].to_numpy())   # the lattice's x, y are cell centres
    cy = grid.y(long["ky"].to_numpy())
    sub = long["sub"].astype(str).str.split("|")
    place, cls = sub.str[0], sub.str[1]
    # what lies beyond the member's border is left out of the Europe atlas, so of this too
    inside = ((assign_municipality(np.asarray(cx, float), np.asarray(cy, float), munis) >= 0)
              & (sub.str[2].fillna("in") != "out").to_numpy())
    comp, v = long["comp"], long["v"].astype(float)
    parts = {}
    if "roof" in kinds:
        parts["roof_detected_mwp"] = float(v[inside & (comp == "mwp_large_roof")].sum())
        parts["roof_mapped_ge72kwp_mwp"] = float(v[inside & (comp == "osm_mwp_unmatched")
                                                   & (place == "roof")
                                                   & cls.isin(["M", "L", "XL"])].sum())
    if "ground_unmapped" in kinds:
        best_g = float(v[inside & comp.isin(["seg_ground_mwp", "osm_mwp_unmatched"])
                         & (place == "ground")].sum())
        mapped_g = float(v[inside & (comp == "osm_mwp") & (place == "ground")].sum())
        parts["ground_beyond_mapped_mwp"] = max(0.0, best_g - mapped_g)
    t_mw = float(truth[truth[key].astype(str).isin(munis[key].astype(str))]["truth_kw"].sum()
                 / 1e3)
    d_mw = sum(parts.values())
    scale = max(0.0, 1.0 - d_mw / t_mw) if t_mw > 0 else 1.0
    out = {"kinds": list(kinds), **{k: round(x, 1) for k, x in parts.items()},
           "overlap_mwp": round(d_mw, 1), "register_mwp": round(t_mw, 1),
           "scale": round(scale, 5), "source": str(p)}
    log.info("%s: every-size register %.1f MW, of which the atlas already credits %.1f MWp "
             "(%s): constant x %.4f", aoi, t_mw, d_mw,
             ", ".join(f"{k} {x:.1f}" for k, x in parts.items()), scale)
    return out


def partly_imaged_at_register(kwp: np.ndarray, w: np.ndarray, m: np.ndarray,
                              claim: np.ndarray, covered, key: str, r: dict,
                              scale: float) -> dict:
    """Reprice, in place in `kwp`, the roofs of every municipality the register test left
    out for imaging (`imaged_share` below the test's `min_imaged_share`): the register's own
    figure for it x the share of its 50-400 m2 roofs imaged (x `scale`, an every-size
    register's overlap cut), spread over its claimed roofs by their weights `w`."""
    summ = json.loads((RESULTS / f"{r['register']}_summary.json").read_text())
    lo = float(summ["municipalities"].get("min_imaged_share", 0.95))
    g = pd.read_parquet(Path(r["work_dir"]) / "municipal.parquet")
    g = g.set_index(g[key].astype(str))
    ck = covered[key].astype(str).to_numpy()
    share = g["imaged_share"].reindex(ck).to_numpy(float)
    truth = g["truth_kw"].reindex(ck).fillna(0.0).to_numpy(float)
    out = {"min_imaged_share": lo, "municipalities": 0, "roofs": 0,
           "mwp_at_constant": 0.0, "mwp_at_register": 0.0}
    sel = claim & (m >= 0)
    idx = np.flatnonzero(sel)
    mm = m[idx]
    wsum = np.bincount(mm, weights=w[idx], minlength=len(covered))
    for k in np.flatnonzero((np.nan_to_num(share, nan=0.0) < lo) & (wsum > 0)):
        rows = idx[mm == k]
        level = truth[k] * float(np.nan_to_num(share[k], nan=0.0)) * scale
        out["municipalities"] += 1
        out["roofs"] += int(len(rows))
        out["mwp_at_constant"] += float(kwp[rows].sum()) / 1e3
        kwp[rows] = level * w[rows] / wsum[k]
        out["mwp_at_register"] += level / 1e3
    out["mwp_at_constant"] = round(out["mwp_at_constant"], 1)
    out["mwp_at_register"] = round(out["mwp_at_register"], 1)
    log.info("%s: %d partly imaged municipalities priced at their own figure x share imaged: "
             "%.1f MWp (%.1f at the constant)", r["register"], out["municipalities"],
             out["mwp_at_register"], out["mwp_at_constant"])
    return out


def build_country(aoi: str, spec: dict, cfg: dict, methods: pd.DataFrame,
                  out_root: Path) -> dict:
    import geopandas as gpd

    import sub400_band as sb
    from earthpv import band_roof as br
    from earthpv import global_grid
    from earthpv.combine import member_inputs
    from europepv_layout import load_config as layout_config

    allow = set(spec.get("states", [1]))
    regs = [register_spec(r, methods, allow) for r in spec["registers"]]
    for r in regs:
        if r["aoi"] != aoi:
            raise SystemExit(f"{r['register']}: its roofs are {r['aoi']}'s, not {aoi}'s")
    page_only = aoi in (cfg.get("page_only") or [])
    if page_only:
        # Its inputs are not on this machine: the register test's own OSM pull, no
        # candidates, the grid origin the test named its cells by.
        first = json.loads((Path(regs[0]["work_dir"]) / "inputs.json").read_text())
        if not first.get("osm_pull_path"):
            raise SystemExit(f"{aoi}: page-only, and its register test names no OSM pull")
        inp = {"osm_solar": first["osm_pull_path"], "candidates": "", "density_dir": "",
               "_origin": first["grid_origin"]}
    else:
        inp = member_inputs(aoi, layout_config(Path(cfg["_path"]))["specs"][aoi])
    fdir = features_dir(aoi, regs)
    feats = read_features(aoi, fdir)
    lon, lat = feats["lon"].to_numpy(), feats["lat"].to_numpy()
    a = feats["roof_area_m2"].to_numpy(float)
    p = feats["p_donor"].to_numpy(float)

    kwp = np.zeros(len(feats))
    owner = np.full(len(feats), -1, dtype=np.int64)  # which register priced the roof
    in_muni = np.zeros(len(feats), dtype=bool)        # inside any register's municipalities
    priced_munis = []
    from register_placement_test import roof_weight

    for i, r in enumerate(regs):
        munis = gpd.read_parquet(Path(r["work_dir"]) / "munis.parquet")
        key = r["muni_key"]
        truth = sb.truth_table(aoi, r["_reg"])
        covered = munis[munis[key].astype(str).isin(truth[key].astype(str))].reset_index(drop=True)
        r["municipalities_in_register"] = int(len(covered))
        r["municipalities_without_register_row"] = int(len(munis) - len(covered))
        if spec.get("level_overlap"):
            ov = level_overlap(aoi, covered, truth, key, spec["level_overlap"], cfg)
            r["level_overlap"] = ov
            r["kwp_per_unit_fitted"] = r["kwp_per_unit"]
            r["kwp_per_unit"] = round(r["kwp_per_unit"] * ov["scale"], 8)
        m = assign_municipality(lon, lat, covered)
        claim = (m >= 0) & (owner < 0)
        r["roofs_also_in_an_earlier_register"] = int(((m >= 0) & (owner >= 0)).sum())
        w = roof_weight(r["method"], a, p, r["band_m2"])
        owner[claim] = i
        in_muni |= m >= 0
        kwp[claim] = r["kwp_per_unit"] * w[claim]
        if spec.get("partly_imaged") == "register":
            r["partly_imaged"] = partly_imaged_at_register(
                kwp, w, m, claim, covered, key, r, (r.get("level_overlap") or {}).get("scale", 1.0))
        elif spec.get("partly_imaged") is not None:
            raise SystemExit(f"{aoi}: partly_imaged must be 'register' or absent")
        r["roofs_in_municipalities"] = int(claim.sum())
        r["roofs_priced"] = int((claim & (w > 0)).sum())
        r["priced_mw_before_dedup"] = round(float(kwp[claim].sum() / 1e3), 1)
        priced_munis.append(covered[[key, "geometry"]].rename(columns={key: "key"})
                            .assign(register=r["register"], key=lambda d: d["key"].astype(str)))
        log.info("%s / %s (%s, %s): %d of %d municipalities in the register, %d roofs priced, "
                 "%.1f MWp before deduplication (register %.1f MW in all)", aoi, r["register"],
                 r["family"], r["method"], len(covered), len(munis), r["roofs_priced"],
                 r["priced_mw_before_dedup"], r["register_mw_all"])

    priced = kwp > 0
    allm = gpd.GeoDataFrame(pd.concat(priced_munis, ignore_index=True), geometry="geometry",
                            crs="EPSG:4326")
    b = pd.DataFrame({"lon": lon[priced], "lat": lat[priced], "area_m2": a[priced],
                      "kwp": kwp[priced]})
    osm = Path(inp["osm_solar"])
    cands = Path(inp["candidates"]) if inp["candidates"] else Path("/nonexistent")
    keep = br.incremental_mask(b, osm if osm.exists() else None,
                               cands if cands.exists() else None,
                               osm_rooftop_combined_below_m2=br.BAND_MAX_M2)
    kept = b[keep].reset_index(drop=True)
    # Mapped small rooftop PV inside the registers' municipalities only: what a register
    # counts is what the band is combined with.
    osm_small = br.osm_small_rooftop(osm if osm.exists() else None)
    if len(osm_small):
        inside = assign_municipality(osm_small["lon"].to_numpy(), osm_small["lat"].to_numpy(),
                                     allm) >= 0
        osm_small = osm_small[inside].reset_index(drop=True)
    meta_path = Path(inp["density_dir"]) / "meta.json" if inp["density_dir"] else None
    origin = (inp.get("_origin") or (json.loads(meta_path.read_text()).get("grid_origin")
                                     if meta_path is not None and meta_path.exists() else None))
    if origin is None:
        from earthpv.config import Settings
        from earthpv.density import _grid_origin
        origin = _grid_origin(aoi, Settings.load().aois[aoi], Settings.load())
    rows = br.cell_rows(kept, (kept["kwp"] / kept["area_m2"]).to_numpy(float), origin,
                        osm_small)

    # Per global cell: the share of its roofs inside a priced municipality.
    g_all = global_grid.names_for_points(lon, lat)
    dom = pd.DataFrame({"gcell": g_all, "in_register": in_muni}).groupby("gcell").agg(
        roofs=("in_register", "size"), roofs_in_register=("in_register", "sum")).reset_index()
    dom["share_in_register"] = (dom["roofs_in_register"] / dom["roofs"]).round(4)

    out_dir = out_root / aoi
    dropped = b[~keep]
    meta = {
        "aoi": aoi, "method": "EuropePV release 1 (scripts/europepv_below400.py)",
        "registers": [{k: v for k, v in r.items() if not k.startswith("_")} for r in regs],
        "features": str((fdir / "features").resolve()),
        "roofs_in_features": int(len(feats)),
        "roofs_priced": int(priced.sum()),
        "priced_mw_before_dedup": round(float(kwp.sum() / 1e3), 1),
        "dedup_dropped_roofs": int((~keep).sum()),
        "dedup_dropped_mw": round(float(dropped["kwp"].sum() / 1e3), 1),
        "osm_combination": "per cell: max(0, priced - mapped small rooftop PV in the "
                           "registers' municipalities)",
        "osm_small_rooftop_in_registers_mw": round(float(osm_small["kwp"].sum() / 1e3), 1)
        if len(osm_small) else 0.0,
        "osm_solar": str(osm), "candidates": str(cands) if cands.exists() else None,
        "page_only": page_only,
        "grid_origin": list(origin),
        "cells_with_roofs": int(len(dom)),
        "cells_half_or_more_in_register": int((dom["share_in_register"] >= 0.5).sum()),
    }
    br.write_atlas_inputs(rows, out_dir, meta)
    dom.to_parquet(out_dir / "below400_domain.parquet")
    allm.to_parquet(out_dir / "below400_municipalities.geoparquet")
    meta = json.loads((out_dir / "sub400_band_meta.json").read_text())
    log.info("%s: %.1f MWp priced, %.1f MWp under candidates or OSM polygons dropped, "
             "%.1f MWp after the OSM combination", aoi, meta["priced_mw_before_dedup"],
             meta["dedup_dropped_mw"], meta["central_mwp"])
    return meta


def build_level_only(aoi: str, spec: dict, out_root: Path) -> dict:
    """Write a non-spatial state-3 register record; never write cell inputs.

    The level comes straight from the register entry (or its truth table), not from a
    roofband constant. `max_kwp` records the class edge for display and validation only; no
    overlap is computed. `below400_scope` must be set explicitly, and only for a DC rooftop
    class that really stops at about 72 kWp. Every record declares DC, AC or an unstated basis.
    """
    import sub400_band as sb

    names = spec.get("registers") or []
    if len(names) != 1:
        raise SystemExit(f"{aoi}: a level-only half needs exactly one register")
    reg = sb.registers().get(names[0])
    if not reg:
        raise SystemExit(f"{aoi}: no register named {names[0]}")
    basis = spec.get("capacity_basis")
    if basis not in ("DC", "AC", "unstated"):
        raise SystemExit(f"{aoi}: level_only requires `capacity_basis: DC`, `AC` or `unstated`")
    if spec.get("below400_scope") and spec.get("placement", "any") != "roof":
        raise SystemExit(f"{aoi}: below400_scope requires `placement: roof`")
    if spec.get("below400_scope") and float(spec.get("max_kwp", 72)) > 72.0:
        raise SystemExit(f"{aoi}: below400_scope cannot use a class above 72 kWp")
    if spec.get("below400_scope") and spec.get("capacity_basis") != "DC":
        raise SystemExit(f"{aoi}: below400_scope requires an explicit `capacity_basis: DC`")

    source = Path("configs/external/pv_registers.yaml")
    source_fit = None
    if reg.get("resolution") == "national":
        level_mw = float(reg["national"]["small_rooftop_mw"])
        fit_path = Path("results/sub400_band") / f"{aoi}_fit.json"
        if fit_path.exists():
            fit = json.loads(fit_path.read_text())
            if fit.get("resolution") != "national" or fit.get("geography") != "unmeasured":
                raise SystemExit(f"{fit_path}: not a national, geography-unmeasured fit")
            if abs(float(fit["truth_mw"]) - level_mw) > 0.05:
                raise SystemExit(f"{fit_path}: truth {fit['truth_mw']} MW != register "
                                 f"{level_mw} MW")
            source_fit = str(fit_path)
    else:
        level_mw = float(sb.truth_table(aoi, reg)["truth_kw"].sum() / 1000.0)
        source = Path(reg["truth"]["path"])
        summary_path = Path("results/register_placement") / f"{names[0]}_summary.json"
        if summary_path.exists():
            source_fit = str(summary_path)

    scope = spec.get("scope", "country")
    rec = {
        "aoi": aoi, "register": names[0], "short": reg.get("short") or reg.get("name"),
        "scope": scope, "scope_label": spec.get("scope_label", scope),
        "scope_kind": spec.get("scope_kind", "country" if scope == "country" else "register"),
        "state": 3, "allocation": spec.get("allocation", "country"),
        "level_mw": level_mw, "max_kwp": float(spec.get("max_kwp", 72)),
        "placement": spec.get("placement", "any"),
        "capacity_basis": basis,
        "size_scope": spec.get("size_scope", "register_class"),
        "below400_scope": bool(spec.get("below400_scope", False)),
        "method": spec.get("method", "register total"), "vintage": reg.get("vintage"),
        "class": spec.get("class"), "not_measured": spec.get("not_measured"),
        "quantity": reg.get("quantity"), "publisher": reg.get("publisher"),
        "url": reg.get("url"), "licence": reg.get("licence"),
        "licence_url": reg.get("licence_url"),
        "processing": spec.get("processing") or reg.get("processing"),
        "retrieved": spec.get("retrieved") or reg.get("retrieved"),
        "source": str(source), "source_fit": source_fit,
    }
    out_dir = Path(out_root) / aoi
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "level_only.json").write_text(json.dumps(rec, indent=2) + "\n")
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--out", type=Path, default=Path("data/europepv/below400"))
    ap.add_argument("--level-only-out", type=Path, default=Path("data/europepv/level_only"))
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    cfg["_path"] = str(args.config)
    methods = release1_methods()
    done = {}
    for aoi, spec in cfg["below400"].items():
        if args.only and aoi not in args.only:
            continue
        if spec.get("level_only"):
            rec = build_level_only(aoi, spec, args.level_only_out)
            done[aoi] = {"state": 3, "allocation": rec["allocation"],
                         "level_mw": rec["level_mw"], "capacity_basis": rec["capacity_basis"],
                         "register": rec["register"], "size_scope": rec["size_scope"]}
        else:
            m = build_country(aoi, spec, cfg, methods, args.out)
            done[aoi] = {"central_mwp": m["central_mwp"],
                         "priced_mw_before_dedup": m["priced_mw_before_dedup"],
                         "registers": [r["register"] for r in m["registers"]]}
    print(json.dumps(done, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

    PYTHONPATH=src pixi run python scripts/europepv_below400.py           # every country
    PYTHONPATH=src pixi run python scripts/europepv_below400.py --only belgium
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


def read_features(aoi: str) -> pd.DataFrame:
    from register_placement_test import _feature_files, _read_cols, fill_donor_p

    files = _feature_files(DATA / aoi)
    if not files:
        raise SystemExit(f"{DATA / aoi}/features: no feature files (run "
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
    inp = member_inputs(aoi, layout_config(Path(cfg["_path"]))["specs"][aoi])
    feats = read_features(aoi)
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
        m = assign_municipality(lon, lat, covered)
        claim = (m >= 0) & (owner < 0)
        r["roofs_also_in_an_earlier_register"] = int(((m >= 0) & (owner >= 0)).sum())
        w = roof_weight(r["method"], a, p, r["band_m2"])
        owner[claim] = i
        in_muni |= m >= 0
        kwp[claim] = r["kwp_per_unit"] * w[claim]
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
    cands = Path(inp["candidates"])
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
    meta_path = Path(inp["density_dir"]) / "meta.json"
    origin = json.loads(meta_path.read_text()).get("grid_origin") if meta_path.exists() else None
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
        "features": str((DATA / aoi / "features").resolve()),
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--out", type=Path, default=Path("data/europepv/below400"))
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
        m = build_country(aoi, spec, cfg, methods, args.out)
        done[aoi] = {"central_mwp": m["central_mwp"],
                     "priced_mw_before_dedup": m["priced_mw_before_dedup"],
                     "registers": [r["register"] for r in m["registers"]]}
    print(json.dumps(done, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

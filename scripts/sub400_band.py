#!/usr/bin/env python
"""The register-calibrated half below 400 m2 for any country (EuropePV), by roofband: fit, then build.

    # 1. fit kW per m2 of 200-400 m2 roof against the country's register, per municipality
    python scripts/sub400_band.py fit --aoi germany
    # 2. write the atlas inputs at that constant (earthpv atlas --sub400-central-cells ...)
    python scripts/sub400_band.py build --aoi germany
    # before 1, for a new country: score the candidate roof bands, keep one by the rule
    python scripts/sub400_band.py bands --aoi united_kingdom

Both read `configs/external/pv_registers.yaml`, one entry per country: which register, at
what resolution, and for a municipal one the boundary file and the truth table (a parquet
or CSV with the join key and the small-rooftop kW column). `fit` writes
`results/sub400_band/<aoi>_fit.json` (constant, bootstrap interval, leave-one-out municipal
error, rank correlation) and the per-municipality table beside it; `build` reads that fit
(or `--kwp-per-m2`) and writes `<pred_dir>/<aoi>/sub400_band/` (or `--out-dir`), made
incremental against the country's OSM solar file and segmentation candidates
(earthpv.band_roof: roofs under a candidate or plant dropped, mapped small rooftop PV
combined per cell).

A register that gives only a national figure (`resolution: national`) sets the level:
constant = national small-rooftop kW / national band roof area; there is no municipal error
to report and the atlas must say the geography is unmeasured (`fit` records
`geography: unmeasured`). `fit --transfer-from <aoi>` scores another country's constant on
this country's municipalities: the cross-regime transfer test of the plan.

The band defaults to 200-400 m2 (Germany's). `bands` fits every `band_roof.BAND_CANDIDATES`
band against a municipal register, writes `results/sub400_band/<aoi>_bands.csv` and prints
the band `band_roof.choose_band` keeps; a band other than the default goes into the
country's register entry as `band_m2`, which `fit` and `build` then use (flags override).

A register entry with `constant_per` (`name`, and `key_prefix` mapping the start of a
municipality code to its region) fits one constant per region, each municipality left out
within its region (`band_roof.fit_constant_by`; the fit also records the single pooled
constant's errors beside it), and `build` prices each roof at the constant of the region its
municipality lies in. The UK's is per nation (2026-12-03). `bands` still compares bands at
one pooled constant.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import geopandas as gpd  # noqa: E402
import pandas as pd  # noqa: E402

from earthpv import band_roof as br  # noqa: E402

log = logging.getLogger("sub400_band")
REGISTERS = REPO / "configs" / "external" / "pv_registers.yaml"
OUT = REPO / "results" / "sub400_band"


def registers() -> dict:
    import yaml

    return yaml.safe_load(REGISTERS.read_text()) or {}


def aoi_cfg(aoi: str) -> dict:
    from earthpv.config import Settings

    return Settings.load().aois[aoi]


def iso3_of(aoi: str) -> str:
    """`buildings._iso3_for`: division.iso3, else the ISO2 fallback (Germany, Pakistan, India)."""
    from earthpv.buildings import _iso3_for

    iso3 = _iso3_for(aoi_cfg(aoi))
    if not iso3:
        raise SystemExit(f"{aoi}: no ISO3 (add division.iso3 to configs/aoi.yaml)")
    return iso3


def _read_table(spec: dict) -> pd.DataFrame:
    p = REPO / spec["path"]
    if p.suffix == ".parquet":
        d = pd.read_parquet(p)
    else:
        d = pd.read_csv(p, sep=spec.get("sep", ","), dtype={spec["key"]: str},
                        encoding=spec.get("encoding", "utf-8"))
    return d


def border_of(aoi: str):
    """The outline the band's roofs are clipped to: a country's ADM1 union (what
    `band_roof.country_border` gives) inside the AOI's bbox, a state or province's own polygon
    (California's footprint file also holds Texas). `density.aoi_border` decides both. The
    bbox matters where the AOI leaves part of the country out: Australia's ADM1 holds
    Norfolk, Christmas and the Cocos Islands, which no cell of the atlas covers. It clips
    nothing from the United Kingdom, Switzerland or Hungary (checked 2026-12-04)."""
    from shapely.geometry import box

    from earthpv.config import Settings
    from earthpv.density import aoi_border, is_subnational

    settings = Settings.load()
    cfg = settings.aois[aoi]
    if not is_subnational(cfg):
        return br.country_border(iso3_of(aoi)).intersection(box(*cfg["bbox"]))
    b = aoi_border(aoi, cfg, settings)
    if b is None:
        raise SystemExit(f"{aoi}: no boundary for a sub-national AOI")
    return b


def truth_table(aoi: str, reg: dict) -> pd.DataFrame:
    """Per municipality: key, truth_kw (the register's small-rooftop kW)."""
    t = reg["truth"]
    d = _read_table(t)
    key, col = t["key"], t["column"]
    d = d[[key, col]].rename(columns={col: "truth_kw"})
    d[key] = d[key].astype(str)
    if t.get("unit", "kW") == "MW":
        d["truth_kw"] = d.truth_kw * 1000.0
    return d.groupby(key, as_index=False)["truth_kw"].sum()


def municipalities(reg: dict) -> tuple[gpd.GeoDataFrame, str]:
    m = reg["municipalities"]
    g = gpd.read_parquet(REPO / m["path"]) if m["path"].endswith(".parquet") else \
        gpd.read_file(REPO / m["path"])
    key = m["key"]
    if m.get("filter"):
        col, val = m["filter"]
        g = g[g[col] == val]
    g[key] = g[key].astype(str)
    return g[[key, "geometry"]].reset_index(drop=True), key


def resolve_band(args, reg: dict) -> None:
    """--min-m2/--max-m2, else the register entry's `band_m2`, else the default band."""
    band = (reg or {}).get("band_m2") or [br.BAND_MIN_M2, br.BAND_MAX_M2]
    if args.min_m2 is None:
        args.min_m2 = float(band[0])
    if args.max_m2 is None:
        args.max_m2 = float(band[1])


def band_for(aoi: str, args) -> pd.DataFrame:
    iso3 = iso3_of(aoi)
    return br.band_buildings(iso3, args.min_m2, args.max_m2, border=border_of(aoi))


def strata_cfg(reg: dict) -> dict | None:
    """The register entry's `constant_per` ({name, key_prefix}), or None for one constant."""
    c = (reg or {}).get("constant_per")
    if c and not (c.get("name") and c.get("key_prefix")):
        raise SystemExit(f"{REGISTERS.relative_to(REPO)}: `constant_per` needs `name` and "
                         "`key_prefix`")
    return c or None


def municipal_table(aoi: str, reg: dict, b: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Per municipality: band roof area, roof count and register kW (0 where absent), plus
    the register rows no polygon took."""
    munis, key = municipalities(reg)
    mb = br.municipal_band(b, munis, key)
    tt = truth_table(aoi, reg)
    d = munis[[key]].merge(mb, on=key, how="left").merge(tt, on=key, how="left")
    d[["band_m2", "n_band", "truth_kw"]] = d[["band_m2", "n_band", "truth_kw"]].fillna(0)
    return d, tt[~tt[key].isin(munis[key])], key


def cmd_bands(args) -> int:
    reg = registers().get(args.aoi)
    if not reg:
        raise SystemExit(f"{args.aoi}: no entry in {REGISTERS.relative_to(REPO)}")
    if reg["resolution"] == "national":
        raise SystemExit(f"{args.aoi}: a national figure cannot choose a band (no municipalities)")
    OUT.mkdir(parents=True, exist_ok=True)
    iso3 = iso3_of(args.aoi)
    lo = min(c[0] for c in br.BAND_CANDIDATES)
    hi = max(c[1] for c in br.BAND_CANDIDATES)
    every = br.band_buildings(iso3, lo, hi, border=border_of(args.aoi))
    rows = []
    for mn, mx in br.BAND_CANDIDATES:
        b = every[(every.area_m2 >= mn) & (every.area_m2 < mx)]
        d, _, _ = municipal_table(args.aoi, reg, b)
        f = br.fit_constant(d)
        rows.append({"min_m2": mn, "max_m2": mx, **{k: f[k] for k in (
            "kwp_per_m2", "n_municipalities", "loo_median_ape", "loo_weighted_ape", "spearman")}})
    t = pd.DataFrame(rows)
    t.to_csv(OUT / f"{args.aoi}_bands.csv", index=False)
    mn, mx = br.choose_band(t)
    print(t.to_string(index=False))
    current = reg.get("band_m2") or [br.BAND_MIN_M2, br.BAND_MAX_M2]
    print(f"\nkeep {mn:g}-{mx:g} m2 (rule: band_roof.choose_band); register entry has "
          f"{float(current[0]):g}-{float(current[1]):g}"
          + ("" if [mn, mx] == [float(current[0]), float(current[1])]
             else f": set `band_m2: [{mn:g}, {mx:g}]` in {REGISTERS.relative_to(REPO)}"))
    return 0


def cmd_fit(args) -> int:
    reg = registers().get(args.aoi)
    if not reg:
        raise SystemExit(f"{args.aoi}: no entry in {REGISTERS.relative_to(REPO)}")
    OUT.mkdir(parents=True, exist_ok=True)
    resolve_band(args, reg)
    b = band_for(args.aoi, args)
    rec = {"aoi": args.aoi, "register": reg.get("name"), "vintage": reg.get("vintage"),
           "resolution": reg["resolution"], "band_m2": [args.min_m2, args.max_m2],
           "footprints": str(br.vida_path(iso3_of(args.aoi)).resolve())}
    if reg["resolution"] == "national":
        kw = float(reg["national"]["small_rooftop_mw"]) * 1000.0
        rec.update({"kwp_per_m2": round(kw / b.area_m2.sum(), 6), "truth_mw": kw / 1000.0,
                    "band_km2": round(float(b.area_m2.sum() / 1e6), 3),
                    "geography": "unmeasured", "level_from": reg["national"].get("source")})
    else:
        d, unmatched, key = municipal_table(args.aoi, reg, b)
        rec["register_rows_without_polygon"] = {"n": int(len(unmatched)),
                                                "mw": round(float(unmatched.truth_kw.sum() / 1e3), 1)}
        strata = strata_cfg(reg)
        if strata:
            name = strata["name"]
            d[name] = br.strata_of(d[key], strata["key_prefix"])
            rec.update(br.fit_constant_by(d, name))
            pooled = br.fit_constant(d)
            rec["one_constant"] = {k: pooled[k] for k in (
                "kwp_per_m2", "loo_median_ape", "loo_weighted_ape", "spearman")}
            for s_name, s_rec in rec["strata"].items():
                log.info("%s: %.6f kW/m2 over %d municipalities, leave-one-out median %.1f%%",
                         s_name, s_rec["kwp_per_m2"], s_rec["n_municipalities"],
                         100 * s_rec["loo_median_ape"])
        else:
            rec.update(br.fit_constant(d))
        rec["geography"] = "measured per municipality"
        if args.transfer_from:
            src = json.loads((OUT / f"{args.transfer_from}_fit.json").read_text())
            if "kwp_per_m2" not in src:
                raise SystemExit(f"{args.transfer_from}: fitted per region; transfer needs one constant")
            k = float(src["kwp_per_m2"])
            dd = d[(d.band_m2 > 0) & (d.truth_kw > 0)]
            pred = dd.band_m2 * k
            ape = (pred - dd.truth_kw).abs() / dd.truth_kw
            rec["transfer"] = {"from": args.transfer_from, "kwp_per_m2": k,
                               "national_ratio": round(float(pred.sum() / dd.truth_kw.sum()), 4),
                               "median_ape": round(float(ape.median()), 4)}
        d.to_csv(OUT / f"{args.aoi}_municipal.csv", index=False)
    (OUT / f"{args.aoi}_fit.json").write_text(json.dumps(rec, indent=2))
    print(json.dumps(rec, indent=2))
    return 0


def cmd_build(args) -> int:
    from earthpv.config import Settings

    cfg = aoi_cfg(args.aoi)
    fit_path = OUT / f"{args.aoi}_fit.json"
    fit = json.loads(fit_path.read_text()) if fit_path.exists() else {}
    by = None  # {region: constant} when the fit is per region (`constant_per`)
    if args.kwp_per_m2 is None:
        if not fit:
            raise SystemExit(f"{fit_path}: no fit; run `fit --aoi {args.aoi}` or pass --kwp-per-m2")
        source = f"results/sub400_band/{args.aoi}_fit.json"
        if fit.get("kwp_per_m2_by"):
            by = {s: float(v) for s, v in fit["kwp_per_m2_by"].items()}
        else:
            k = float(fit["kwp_per_m2"])
    else:
        k, source = float(args.kwp_per_m2), "--kwp-per-m2"
    # Provenance for the record beside the cells: the register entry and the fit's own error.
    # The PAGE names this half from the country's atlas config, not from here: on the
    # published branch `small_rooftop: {method: roof_area, ...}` in configs/atlas/<aoi>.yaml
    # (atlas.small_rooftop_json) makes it "Roof area priced against <register>", never
    # roofclf; the block is printed below to be added there.
    reg = registers().get(args.aoi) or {}
    resolve_band(args, reg)
    if fit and args.kwp_per_m2 is None and list(fit.get("band_m2", [])) != [args.min_m2, args.max_m2]:
        raise SystemExit(f"{fit_path} was fitted on {fit.get('band_m2')} m2, not "
                         f"{[args.min_m2, args.max_m2]}: refit, or pass --kwp-per-m2")
    register = {key: reg.get(key) for key in ("name", "publisher", "url", "vintage",
                                              "resolution", "quantity") if reg.get(key)}
    register.update({key: fit[key] for key in ("loo_median_ape", "n_municipalities",
                                               "geography") if key in fit})
    pred_dir = Path(args.pred_dir)
    osm = Path(args.osm_solar or f"data/labels/{args.aoi}_national_osm_solar.parquet")
    cands = Path(args.candidates or pred_dir / args.aoi / "candidates.parquet")
    b = band_for(args.aoi, args)
    # Per roof: a roof under a candidate, an OSM plant or a mapped rooftop array of 400 m2
    # and up is theirs. Mapped rooftop PV below 400 m2 is combined per cell, not added
    # (band_roof.cell_rows): the register counted it too.
    keep = br.incremental_mask(b, osm if osm.exists() else None,
                               cands if cands.exists() else None,
                               osm_rooftop_combined_below_m2=br.BAND_MAX_M2)
    kept = b[keep].reset_index(drop=True)
    strata_meta = {}
    if by is not None:
        # Each roof at its region's constant: the region of the municipality its point lies in.
        strata = strata_cfg(reg)
        if not strata or strata["name"] != fit.get("constant_per"):
            raise SystemExit(f"{fit_path} is fitted per {fit.get('constant_per')}, but the "
                             f"register entry's `constant_per` is {strata}: refit")
        munis, key = municipalities(reg)
        munis[strata["name"]] = br.strata_of(munis[key], strata["key_prefix"]).to_numpy()
        region, nearest = br.roof_strata(kept, munis, strata["name"])
        missing = sorted(set(region) - set(by))
        if missing:
            raise SystemExit(f"{fit_path}: no constant for {missing}")
        k = pd.Series(region).map(by).to_numpy(float)
        strata_meta = {
            "constant_per": strata["name"], "kwp_per_m2_by": by,
            "roofs_by_region": {s: int((region == s).sum()) for s in by},
            "band_km2_by_region": {s: round(float(kept.area_m2[region == s].sum() / 1e6), 3)
                                   for s in by},
            "roofs_placed_by_nearest_municipality": nearest}
        log.info("roofs per region %s; %d outside every municipality took the nearest",
                 strata_meta["roofs_by_region"], nearest)
    osm_small = br.osm_small_rooftop(osm if osm.exists() else None)
    # The origin density named the cells by: its own record, else recomputed exactly as density
    # does (density._grid_origin snaps the border's lower-left onto `grid_origin`, so the raw
    # config value can sit whole cells off, as Poland's did; Germany's run records none).
    meta_path = pred_dir / args.aoi / "density" / "meta.json"
    origin = (json.loads(meta_path.read_text()) if meta_path.exists() else {}).get("grid_origin")
    if origin is None:
        from earthpv.density import _grid_origin
        origin = _grid_origin(args.aoi, cfg, Settings.load())
    rows = br.cell_rows(kept, k, origin, osm_small)
    out_dir = Path(args.out_dir or pred_dir / args.aoi / "sub400_band")
    br.write_atlas_inputs(rows, out_dir, {
        "aoi": args.aoi, "method": "size_band (earthpv.band_roof)",
        **({"kwp_per_m2": k} if by is None else strata_meta),
        "constant_from": source, "band_m2": [args.min_m2, args.max_m2],
        "register": register,
        "footprints_in_band": int(len(b)), "kept_after_candidate_dedup": int(len(kept)),
        "osm_combination": "per cell: max(0, band - mapped small rooftop PV)",
        "osm_solar": str(osm) if osm.exists() else None,
        "candidates": str(cands) if cands.exists() else None,
        "grid_origin": list(origin)})
    short = reg.get("short") or reg.get("name") or "a PV register"
    rate = (f"{k:.5f}" if by is None else
            "{" + ", ".join(f"{s}: {v:.5f}" for s, v in by.items()) + "}"
            + f"\n  constant_per: {strata_meta['constant_per']}")
    print(f"\nAdd to configs/atlas/{args.aoi}.yaml before the atlas is built, so the page names "
          "this half by its method (roof area, not roofclf):\n"
          f"small_rooftop:\n  method: roof_area\n  roof_m2: [{args.min_m2:g}, {args.max_m2:g}]\n"
          f"  kwp_per_m2: {rate}\n  register: {short}")
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("bands")
    s.add_argument("--aoi", required=True)
    for name in ("fit", "build"):
        s = sub.add_parser(name)
        s.add_argument("--aoi", required=True)
        s.add_argument("--min-m2", type=float, default=None,
                       help="default: the register entry's band_m2, else 200")
        s.add_argument("--max-m2", type=float, default=None,
                       help="default: the register entry's band_m2, else 400")
        if name == "fit":
            s.add_argument("--transfer-from", default=None)
        else:
            s.add_argument("--kwp-per-m2", type=float, default=None)
            s.add_argument("--pred-dir", default="data/predictions")
            s.add_argument("--osm-solar", default=None)
            s.add_argument("--candidates", default=None)
            s.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    return {"bands": cmd_bands, "fit": cmd_fit, "build": cmd_build}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

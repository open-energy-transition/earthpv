#!/usr/bin/env python
"""Turn a country's downloaded PV register into the tables `scripts/sub400_band.py fit` reads.

EuropePV prices the half below 400 m2 as band roof area times a constant fitted against a
register (earthpv.band_roof). `configs/external/pv_registers.yaml` names, per AOI, a
municipality polygon file and a truth table (per municipality, the register's small rooftop
kW). This script writes both from the raw download, one function per register:

    python scripts/pv_register_prep.py switzerland

Raw downloads and outputs live in `data/registers/<aoi>/` (a link to
/home/tobi/earthpv_data/registers, never aidisc). Each function records its filter, cut-off
date and the share of the register it could place in `<aoi>/truth_meta.json`, which the fit
record cites.

Switzerland (2026-11-25): BFE "Elektrizitaetsproduktionsanlagen", every plant in the
guarantee-of-origin system (all above 30 kVA, smaller ones registered voluntarily or for the
one-off subsidy), one row per unit with LV95 coordinates and a placement category. Truth =
photovoltaic units of at most 100 kW, attached or integrated (plantcat_8/9, i.e. on a
building), in operation by the cut-off, summed per municipality (swissBOUNDARIES3D
Gemeindegebiet, BFS number) by point in polygon. The cut-off is 2026-06-30: registrations
lag commissioning by months (monthly additions fall from ~1,500 through June 2026 to 96 in
September), and the imagery window is May-September 2026. The register runs ~9% below the
federal statistic at the end of 2025 (8,659 against 9,498.6 MW), so the constant it fits is
a register-consistent one, slightly low against the statistic.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "data" / "registers"
# osmium-tool, for registers keyed to OSM boundaries (Hungary): PATH first, then the binaries
# this machine has (the sibling subdetect project's pixi env, the system package).
OSMIUM_CANDIDATES = [REPO.parent / "subdetect" / ".pixi" / "envs" / "default" / "bin" / "osmium",
                     Path("/usr/bin/osmium")]


def xlsx_sheet(path: Path, name: str) -> list[dict]:
    """One named sheet of an .xlsx as a list of {column letter: text} rows, stdlib only (no
    environment here carries openpyxl; `official_capacity.xlsx_rows` reads the first sheet)."""
    import re
    import xml.etree.ElementTree as ET
    import zipfile

    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(m + "t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(m + "si")]
    sheets = {s.get("name"): s.get(rel)
              for s in ET.fromstring(z.read("xl/workbook.xml")).iter(m + "sheet")}
    if name not in sheets:
        raise KeyError(f"{path.name}: no sheet {name!r} (has {sorted(sheets)})")
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = next(r.get("Target") for r in rels if r.get("Id") == sheets[name])
    target = target.lstrip("/")
    target = target if target.startswith("xl/") else "xl/" + target
    rows = []
    for row in ET.fromstring(z.read(target)).iter(m + "row"):
        out = {}
        for c in row.findall(m + "c"):
            v = c.find(m + "v")
            if c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(m + "t"))
            elif v is None:
                continue
            else:
                val = shared[int(v.text)] if c.get("t") == "s" else v.text
            out[re.match(r"[A-Z]+", c.get("r")).group()] = val
        rows.append(out)
    return rows


def switzerland(raw: str = "raw_20261125", cutoff: str = "2026-06-30",
                max_kw: float = 100.0) -> dict:
    d = REG / "switzerland"
    r = d / raw
    p = pd.read_csv(r / "ElectricityProductionPlant.csv",
                    usecols=["xtf_id", "BeginningOfOperation", "TotalPower", "SubCategory",
                             "PlantCategory", "Canton", "_x", "_y"])
    pv = p[p.SubCategory == "subcat_2"].copy()
    pv["begin"] = pd.to_datetime(pv.BeginningOfOperation, errors="coerce")
    sel = pv[(pv.TotalPower <= max_kw) & pv.PlantCategory.isin(["plantcat_8", "plantcat_9"])
             & (pv.begin <= pd.Timestamp(cutoff))]
    located = sel.dropna(subset=["_x", "_y"])

    m = gpd.read_file(r / "swissBOUNDARIES3D_1_5_LV95_LN02.gpkg", layer="tlm_hoheitsgebiet",
                      columns=["bfs_nummer", "name", "objektart", "icc"])
    m = m[(m.icc == "CH") & (m.objektart == "Gemeindegebiet")]
    m = m[["bfs_nummer", "name", "geometry"]].rename(columns={"bfs_nummer": "bfs"})
    m["bfs"] = m.bfs.astype(int).astype(str)
    m["geometry"] = m.geometry.force_2d()

    pts = gpd.GeoDataFrame(located[["xtf_id", "TotalPower"]],
                           geometry=gpd.points_from_xy(located._x, located._y), crs=m.crs)
    j = gpd.sjoin(pts, m[["bfs", "geometry"]], predicate="within", how="left")
    j = j[~j.index.duplicated()]
    placed = j.dropna(subset=["bfs"])
    truth = placed.groupby("bfs", as_index=False).TotalPower.sum().rename(
        columns={"TotalPower": "kw_rooftop_le100"})
    truth["n_units"] = placed.groupby("bfs").size().reindex(truth.bfs).to_numpy()

    m.to_crs("EPSG:4326").to_parquet(d / "municipalities.parquet")
    truth.to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "BFE Elektrizitaetsproduktionsanlagen (ch.bfe.elektrizitaetsproduktionsanlagen)",
        "raw": str((r).relative_to(REPO)), "boundaries": "swisstopo swissBOUNDARIES3D 2026-01, "
        "tlm_hoheitsgebiet, icc CH, Gemeindegebiet",
        "filter": f"SubCategory subcat_2 (PV), TotalPower <= {max_kw} kW, PlantCategory "
                  f"plantcat_8/9 (attached, integrated), BeginningOfOperation <= {cutoff}",
        "cutoff": cutoff,
        "units_selected": int(len(sel)), "kw_selected": round(float(sel.TotalPower.sum()), 1),
        "units_with_coordinates": int(len(located)),
        "units_placed": int(len(placed)), "kw_placed": round(float(placed.TotalPower.sum()), 1),
        "municipalities": int(len(m)), "municipalities_with_units": int(len(truth)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def united_kingdom(raw: str = "raw_20261125") -> dict:
    """DESNZ "Solar photovoltaics deployment" (October 2026 edition, OGL v3), sheet
    Table_3_dom_by_PC: domestic PV (on a domestic property, per MCS or the Central FiT
    Register) per Westminster constituency at the end of September 2026. Boundaries: ONS
    Westminster Parliamentary Constituencies (July 2024) BGC, OGL, key PCON24CD, fetched as
    GeoJSON pages (`pcon24_bgc_<offset>.geojson`; the full-resolution BFC layer is too
    heavy for the service). The truth is household PV, not all PV up to 100 kW: the
    constant converts band roof area into domestic capacity."""
    d = REG / "united_kingdom"
    r = d / raw
    rows = xlsx_sheet(r / "ET_6.3_SOLAR_PV_OCT_26.xlsx", "Table_3_dom_by_PC")
    hdr = next(i for i, x in enumerate(rows) if x.get("A") == "Constituency Code")
    if rows[hdr].get("D") != "Installed capacity (MW)":
        raise SystemExit(f"Table_3_dom_by_PC: unexpected header {rows[hdr]}")
    t = pd.DataFrame([x for x in rows[hdr + 1:] if str(x.get("A", ""))[:3] in
                      ("E14", "W07", "S14", "N05")])
    truth = pd.DataFrame({"pcon24cd": t.A, "kw_domestic": t.D.astype(float) * 1000.0,
                          "n_units": t.E.astype(int)})
    feats = []
    for f in sorted(r.glob("pcon24_bgc_*.geojson")):
        feats.append(gpd.read_file(f))
    m = pd.concat(feats, ignore_index=True).drop_duplicates("PCON24CD")
    m = gpd.GeoDataFrame(m.rename(columns={"PCON24CD": "pcon24cd", "PCON24NM": "name"})
                         [["pcon24cd", "name", "geometry"]], crs=feats[0].crs).to_crs("EPSG:4326")
    if len(m) != 650 or set(truth.pcon24cd) != set(m.pcon24cd):
        raise SystemExit(f"UK: {len(m)} constituencies; codes differ from the table: "
                         f"{sorted(set(truth.pcon24cd) ^ set(m.pcon24cd))[:10]}")
    m.to_parquet(d / "municipalities.parquet")
    truth.to_parquet(d / "municipal_truth.parquet", index=False)
    all_row = next(x for x in rows if x.get("A") == "All constituencies")
    meta = {
        "register": "DESNZ Solar photovoltaics deployment, Table_3_dom_by_PC (Sep 2026)",
        "raw": str(r.relative_to(REPO)),
        "boundaries": "ONS Westminster Parliamentary Constituencies (July 2024) BGC, PCON24CD",
        "filter": "constituency rows (E14, W07, S14, N05), domestic installations",
        "cutoff": "2026-09-30",
        "kw_placed": round(float(truth.kw_domestic.sum()), 1),
        "kw_table_total": round(float(all_row["D"]) * 1000.0, 1),
        "units_placed": int(truth.n_units.sum()),
        "municipalities": int(len(m)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def osm_admin_polygons(pbf: Path, levels: tuple[str, ...], work: Path) -> gpd.GeoDataFrame:
    """Administrative boundary polygons from a Geofabrik extract (ODbL), with their
    `name`, `admin_level` and any `ref*` tags: osmium tags-filter to the boundary relations,
    then osmium export to GeoJSON lines. For registers keyed by settlement name or code where
    no open official boundary file joins (Hungary: geoBoundaries ADM3 names are corrupt,
    GISCO LAU is non-commercial)."""
    import shutil
    import subprocess

    osmium = shutil.which("osmium") or next(
        (str(p) for p in OSMIUM_CANDIDATES if p.exists()), None)
    if osmium is None:
        raise SystemExit("no osmium binary (PATH, " + ", ".join(map(str, OSMIUM_CANDIDATES)) + ")")
    work.mkdir(parents=True, exist_ok=True)
    adm = work / "admin.osm.pbf"
    seq = work / "admin.geojsonseq"
    # Every administrative level is exported, the levels are picked below, so an export made
    # from this same extract is reused rather than redone.
    if not (seq.exists() and seq.stat().st_mtime > Path(pbf).stat().st_mtime):
        subprocess.run([osmium, "tags-filter", str(pbf), "r/boundary=administrative",
                        "-o", str(adm), "--overwrite"], check=True)
        subprocess.run([osmium, "export", str(adm), "-f", "geojsonseq",
                        "--geometry-types=polygon", "-o", str(seq), "--overwrite"], check=True)
    g = gpd.read_file(seq, driver="GeoJSONSeq")
    g = g[g.get("admin_level").isin(levels) & g.get("boundary").eq("administrative")]
    keep = [c for c in g.columns if c in ("name", "admin_level", "geometry") or c.startswith("ref")]
    return g[keep].set_crs("EPSG:4326", allow_override=True).reset_index(drop=True)


def hungary(raw: str = "raw_20261125") -> dict:
    """MEKH "HMKE_2025_Statisztika.xlsx", sheet "HMKE PV telepulesi bontasban": household-sized
    PV plants (HMKE, up to 50 kVA) per settlement at the end of 2025, from the grid operators'
    reports (3,155 settlements, Budapest one row; settlement names are unique in Hungary).
    Polygons: the Geofabrik extract's admin_level=8 boundaries (settlements; Budapest is
    mapped at level 8 as well as level 6, so the level-8 polygon is the one taken), inside
    the extract's own admin_level=2 polygon of Hungary, joined by name. The border is OSM's,
    not geoBoundaries': geoBoundaries' outline is coarse enough to put the representative
    point of border villages (Nagylak, Zakany, Artand, ...) outside the country, while the
    extract also holds neighbouring countries' level-8 units, so some border test is needed.
    Refuses a join that places less than 97% of the register's capacity."""
    d = REG / "hungary"
    rows = xlsx_sheet(d / raw / "HMKE_2025_Statisztika.xlsx", "HMKE PV települési bontásban")
    hdr = next(i for i, x in enumerate(rows) if x.get("A") == "Település neve")
    if rows[hdr - 1].get("D") != "2025" or rows[hdr].get("D") != "HMKE PV BT (kW)":
        raise SystemExit(f"HMKE sheet: unexpected header {rows[hdr - 1]} {rows[hdr]}")
    t = pd.DataFrame([x for x in rows[hdr + 1:] if x.get("A") and x.get("D")])
    truth = pd.DataFrame({"name": t.A.str.strip(), "kw_hmke": t.D.astype(float),
                          "n_units": t.E.astype(float).astype(int)})
    gf = Path("/home/tobi/earthpv_data/geofabrik")
    pbfs = [p for p in sorted(gf.glob("hungary_*/hungary-*.osm.pbf")) if Path(f"{p}.ok").exists()]
    if not pbfs:
        raise SystemExit("hungary: no md5-checked Geofabrik extract in geofabrik/hungary_*/ yet")
    g = osm_admin_polygons(pbfs[-1], ("2", "8"), d / "osm_admin")
    country = g[(g["admin_level"] == "2") & (g["name"] == "Magyarország")]
    if len(country) != 1:
        raise SystemExit(f"hungary: {len(country)} admin_level=2 'Magyarország' polygons in the extract")
    border = country.geometry.iloc[0]
    g = g[g["admin_level"] == "8"]
    g = g[g.geometry.representative_point().within(border)]
    dup = g["name"][g["name"].duplicated(keep=False)]
    g = g[~g["name"].isin(dup)][["name", "geometry"]].reset_index(drop=True)
    placed = truth["name"].isin(set(g["name"]))
    share = float(truth.loc[placed, "kw_hmke"].sum() / truth.kw_hmke.sum())
    if share < 0.97:
        miss = truth.loc[~placed].sort_values("kw_hmke", ascending=False).head(15)
        raise SystemExit(f"hungary: name join places {share:.1%} of HMKE kW; largest misses:\n{miss}")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "MEKH HMKE_2025_Statisztika.xlsx, HMKE PV telepulesi bontasban (2025)",
        "raw": str((d / raw).relative_to(REPO)), "extract": str(pbfs[-1]),
        "boundaries": "OpenStreetMap admin_level=8 settlements inside the extract's "
                      "admin_level=2 polygon of Hungary, joined by name",
        "filter": "household-sized PV plants (HMKE, <= 50 kVA), end of 2025",
        "cutoff": "2025-12-31",
        "kw_register": round(float(truth.kw_hmke.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_hmke"].sum()), 1),
        "settlements_placed": int(placed.sum()), "settlements": int(len(truth)),
        "osm_names_dropped_as_duplicates": int(dup.nunique()),
        "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def australia(raw: str = "raw_20261204", cutoff: str = "2026-03") -> dict:
    """Clean Energy Regulator, small-scale installation postcode data (current to 31 October
    2026, CC BY 4.0: "Based on Clean Energy Regulator material licensed under a Creative
    Commons Attribution 4.0 licence"), SGU-Solar rated output in kW per installation postcode:
    the 2001-2010 total plus every month from January 2011 to the cut-off, the end of
    Australia's imagery window (March 2026; a system can be claimed up to twelve months after
    installation, so the last months before the data date are still filling, which a March
    cut-off seven months back mostly avoids). Small-scale is up to 100 kW under the Small-scale
    Renewable Energy Scheme, any placement (no placement field), and the record is cumulative:
    replaced or removed systems are not subtracted, so the constant converts band roof area
    into registered small-scale capacity, slightly above what is still on the roofs.
    Boundaries: ABS ASGS Edition 3 Postal Areas 2021 (CC BY 4.0), POA_CODE21 = the postcode;
    PO-box and other non-geographic postcodes have no polygon and are counted as unplaced."""
    d = REG / "australia"
    r = d / raw
    c = pd.read_csv(r / "cer" / "sgu-solar-capacity-2011-to-present-and-totals.csv", dtype=str)
    key = "Small Unit Installation Postcode"
    months = [col for col in c.columns if col.endswith(" - Rated Power Output in kW")]
    stamp = {col: pd.Timestamp(col.split(" - ")[0]).strftime("%Y-%m") for col in months}
    keep = [col for col in months if stamp[col] <= cutoff]
    hist = "Historic Total Rated Power Output In kW (2001 - 2010)"
    total = "Total Rated Power Output In kW"

    def kw(df: pd.DataFrame) -> pd.DataFrame:
        # Values above 999.999 kW are quoted with a thousands separator ("1,234.500").
        return df.apply(lambda x: pd.to_numeric(x.str.strip().str.replace(",", "", regex=False),
                                                errors="raise")).fillna(0.0)

    num = kw(c[[hist, *months, total]])
    # The file's own total must be the historic column plus every month, and the 2001-2010
    # file's monthly sum the historic column, or a column was misread.
    if (num[total] - num[hist] - num[months].sum(axis=1)).abs().max() > 0.1:
        raise SystemExit("CER: a postcode's total is not its historic column plus its months")
    h = pd.read_csv(r / "cer" / "sgu-solar-capacity-2001-to-2010.csv", dtype=str)
    h_sum = kw(h.drop(columns=[key])).sum().sum()
    if abs(h_sum - num[hist].sum()) > 1e-3 * max(h_sum, 1.0):
        raise SystemExit(f"CER: 2001-2010 file sums to {h_sum:.1f} kW, the historic column "
                         f"to {num[hist].sum():.1f}")
    truth = pd.DataFrame({"poa": c[key].str.strip().str.zfill(4),
                          "kw_small_scale": num[hist] + num[keep].sum(axis=1)})
    truth = truth.groupby("poa", as_index=False).kw_small_scale.sum()

    m = gpd.read_file(f"zip://{r / 'abs_poa' / 'POA_2021_AUST_GDA2020_SHP.zip'}",
                      columns=["POA_CODE21"])
    m = m[m.geometry.notna() & ~m.geometry.is_empty].rename(columns={"POA_CODE21": "poa"})
    m = m[["poa", "geometry"]].to_crs("EPSG:4326")
    m["name"] = m.poa
    # Postal areas the AOI leaves out (Norfolk, Christmas and the Cocos Islands, east or west
    # of its bbox) are dropped, and their register rows then count as unplaced.
    from shapely.geometry import box

    sys.path.insert(0, str(REPO / "src"))
    from earthpv.config import Settings
    from earthpv.density import fetch_geoboundaries

    inside = m.representative_point().within(box(*Settings.load().aois["australia"]["bbox"]))
    outside_aoi = sorted(m.poa[~inside])
    m = m[inside.to_numpy()].reset_index(drop=True)
    # Each postal area's state, the one holding most of its area (geoBoundaries ADM1, the
    # outline compose clips to), written into the key as "NSW-2000" so `constant_per` can
    # select a state by prefix. Postcode digits cannot: the ACT's 2600-2618 and 2900-2920 sit
    # inside New South Wales's 2xxx, and a few areas straddle a state border.
    abbr = {"New South Wales": "NSW", "Victoria": "VIC", "Queensland": "QLD",
            "South Australia": "SA", "Western Australia": "WA", "Tasmania": "TAS",
            "Northern Territory": "NT", "Australian Capital Territory": "ACT"}
    adm1 = fetch_geoboundaries("AUS", "ADM1").to_crs("EPSG:3577")
    adm1["state"] = adm1.name.map(abbr)  # "Other Territories" (Jervis Bay, the islands): none
    adm1 = adm1[adm1.state.notna()][["state", "geometry"]]
    if len(adm1) != len(abbr):
        raise SystemExit(f"geoBoundaries AUS ADM1: expected {sorted(abbr)}, got {sorted(adm1.state)}")
    parts = gpd.overlay(m[["poa", "geometry"]].to_crs("EPSG:3577"), adm1, how="intersection",
                        keep_geom_type=True)
    parts["a"] = parts.area
    state = parts.sort_values("a").groupby("poa").state.last()
    if m.poa.map(state).isna().any():
        raise SystemExit("ABS POA: postal areas overlapping no state: "
                         f"{sorted(m.poa[m.poa.map(state).isna()])[:10]}")
    m["state"] = m.poa.map(state)
    m["poa"] = m.state + "-" + m.poa
    truth["poa"] = truth.poa.map(dict(zip(m.name, m.poa))).fillna(truth.poa)
    placed = truth[truth.poa.isin(set(m.poa))]
    m.to_parquet(d / "municipalities.parquet")
    placed.to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "Clean Energy Regulator, SRES postcode data, SGU-Solar capacity "
                    "(current to 2026-10-31)",
        "raw": str(r.relative_to(REPO)),
        "boundaries": "ABS ASGS Edition 3 Postal Areas 2021 (POA_CODE21), GDA2020",
        "filter": f"SGU-Solar rated output, 2001-2010 total plus months to {cutoff}",
        "cutoff": cutoff,
        "kw_selected": round(float(truth.kw_small_scale.sum()), 1),
        "kw_placed": round(float(placed.kw_small_scale.sum()), 1),
        "kw_register_total_to_data_date": round(float(num[total].sum()), 1),
        "postcodes": int(len(truth)), "postcodes_placed": int(len(placed)),
        "unplaced_postcodes": sorted(set(truth.poa) - set(m.poa))[:40],
        "postal_areas_outside_aoi": outside_aoi,
        "municipalities": int(len(m)),
        "municipalities_by_state": {k: int(v) for k, v in m.state.value_counts().items()},
        "kw_placed_by_state": {k: round(float(v), 1) for k, v in placed.groupby(
            placed.poa.str.split("-").str[0]).kw_small_scale.sum().items()},
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


PREP = {"switzerland": switzerland, "united_kingdom": united_kingdom, "hungary": hungary,
        "australia": australia}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("aoi", choices=sorted(PREP))
    a = ap.parse_args()
    print(json.dumps(PREP[a.aoi](), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

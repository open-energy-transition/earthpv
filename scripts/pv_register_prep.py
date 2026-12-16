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


NORWAY_PBF = Path("/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/geofabrik/"
                  "norway_20261203/norway-261203.osm.pbf")


def norway(raw: str = "elhub_municipality_capacity_20260930.json") -> dict:
    """Elhub's installed capacity per metering point type and municipality on 2026-09-30, the
    last day of Norway's imagery window (CC BY 4.0; the response of
    `official_capacity.ELHUB_URL`, saved 2026-12-02). Truth = solar on combined metering
    points (type E19), Norway's prosumers ("plusskunder", who may feed at most 100 kW into
    the grid at any time): household and small commercial rooftops. Solar on production
    metering points (E18, 75.6 MW nationally, power plants) is left out and recorded.
    Capacity is registered as inverter (AC) kW. Polygons: the Geofabrik extract's
    admin_level=7 boundaries (kommuner, 2024 numbering in `ref`) inside geoBoundaries'
    Norway, joined by municipality number. Refuses a join placing < 97% of the kW."""
    d = REG / "norway"
    rows = json.loads((d / raw).read_text())["data"]
    recs = []
    for r in rows:
        a = r["attributes"]
        for x in a["installedCapacityPerMeteringPointTypeGroupMunicipalityDaily"]:
            if x["productionGroup"] == "solar":
                recs.append({"knr": a["municipalityNumber"], "name": a["name"],
                             "type": x["meteringPointTypeCode"], "kw": float(x["installedCapacity"])})
    t = pd.DataFrame(recs)
    truth = (t[t.type == "E19"].groupby(["knr", "name"], as_index=False)["kw"].sum()
             .rename(columns={"kw": "kw_prosumer_solar"}))
    e18 = float(t.loc[t.type == "E18", "kw"].sum())
    if not NORWAY_PBF.exists():
        raise SystemExit(f"norway: no extract at {NORWAY_PBF} (is the SD card mounted?)")
    g = osm_admin_polygons(NORWAY_PBF, ("7",), d / "osm_admin")
    # The extract's admin_level=2 relation of Norway does not assemble (its sea boundary is
    # cut), and kommune polygons reach out to sea, so a representative point can fall outside
    # any land outline. The extract holds only Norwegian kommuner at level 7 (no Swedish
    # kommun has a `ref`); each must still touch geoBoundaries' NOR ADM1 union.
    from earthpv.band_roof import country_border

    border = country_border("NOR")
    g = g[g["ref"].notna() & g.geometry.intersects(border)]
    g = g.rename(columns={"ref": "knr"})
    dup = g["knr"][g["knr"].duplicated(keep=False)]
    g = g[~g["knr"].isin(dup)][["knr", "name", "geometry"]].reset_index(drop=True)
    placed = truth["knr"].isin(set(g["knr"]))
    share = float(truth.loc[placed, "kw_prosumer_solar"].sum() / truth.kw_prosumer_solar.sum())
    if share < 0.97:
        miss = truth.loc[~placed].sort_values("kw_prosumer_solar", ascending=False).head(15)
        raise SystemExit(f"norway: number join places {share:.1%} of prosumer kW; misses:\n{miss}")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "Elhub energy data, INSTALLED_CAPACITY_PER_METERING_POINT_TYPE_GROUP_"
                    "MUNICIPALITY_DAILY, 2026-09-30 (CC BY 4.0)",
        "raw": str((d / raw).relative_to(REPO)), "extract": str(NORWAY_PBF),
        "boundaries": "OpenStreetMap admin_level=7 kommuner (with a ref, touching geoBoundaries' "
                      "NOR ADM1 union), joined by municipality number (ref)",
        "filter": "solar on combined (prosumer, E19) metering points; AC kW",
        "cutoff": "2026-09-30",
        "kw_register": round(float(truth.kw_prosumer_solar.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_prosumer_solar"].sum()), 1),
        "kw_production_points_left_out": round(e18, 1),
        "municipalities_placed": int(placed.sum()), "municipalities_in_register": int(len(truth)),
        "osm_refs_dropped_as_duplicates": int(dup.nunique()),
        "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def netherlands(raw: str = "raw_20261216", period: str = "2026JJ00") -> dict:
    """CBS StatLine 85005NED "Zonnestroom; vermogen en vermogensklasse, bedrijven en woningen,
    regio" (CC BY 4.0), class A050176 "Paneelvermogen: klein (tot en met 15 kWp)": panel (DC)
    kWp of every installation up to 15 kWp, homes and businesses together, per gemeente, at
    the end of the period (2026JJ00 = 30 June 2026, provisional, inside the May-September
    2026 imagery window). Larger rooftops (above 15 kWp) are only published together with
    every roof of any size, so the class edge sits well below 400 m2 of modules (the size-class
    bridge of the plan). Polygons: CBS gebiedsindelingen 2026, gemeente_gegeneraliseerd,
    from PDOK (CC BY 4.0), the indeling the 2026 figures use. GM0000 (not placeable,
    670 kWp) is left out. Refuses a join placing < 97% of the kWp."""
    d = REG / "netherlands"
    v = json.loads((d / raw / "cbs_85005NED_A050176.json").read_text())["value"]
    t = pd.DataFrame([x for x in v if x["Perioden"] == period and x["RegioS"].startswith("GM")])
    t["statcode"] = t["RegioS"].str.strip()
    t = t[t["OpgesteldVermogenVanZonnepanelen_2"].notna()]
    truth = pd.DataFrame({"statcode": t.statcode,
                          "kwp_le15": t["OpgesteldVermogenVanZonnepanelen_2"].astype(float),
                          "kw_inverter_le15": t["OpgesteldVermogenOmvormers_3"].astype(float),
                          "n_installations": t["Installaties_1"].astype(float)})
    nat = next(x for x in v if x["Perioden"] == period and x["RegioS"].startswith("NL"))
    g = gpd.read_file(d / raw / "gemeente_2026.json")[["statcode", "statnaam", "geometry"]]
    g = g.to_crs(4326)
    placed = truth["statcode"].isin(set(g["statcode"]))
    share = float(truth.loc[placed, "kwp_le15"].sum() / truth.kwp_le15.sum())
    if share < 0.97:
        raise SystemExit(f"netherlands: code join places {share:.1%} of the kWp")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": f"CBS StatLine 85005NED, class A050176 (<= 15 kWp), period {period} "
                    "(stand at 2026-06-30, provisional; table modified 2026-11-13)",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "CBS gebiedsindelingen 2026 gemeente_gegeneraliseerd (PDOK WFS)",
        "filter": "every solar installation of at most 15 kWp panel capacity, homes and "
                  "businesses; panel (DC) kWp",
        "cutoff": "2026-06-30",
        "kw_register_national": float(nat["OpgesteldVermogenVanZonnepanelen_2"]),
        "kw_register": round(float(truth.kwp_le15.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kwp_le15"].sum()), 1),
        "dc_over_ac": round(float(truth.kwp_le15.sum() / truth.kw_inverter_le15.sum()), 4),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def luxembourg(raw: str = "raw_20261216",
               csv_name: str = "open-data-power-generation-weekly-2026-12-14-not-grouped.csv",
               max_kw: float = 72.0) -> dict:
    """Leneda (Creos) "La production d'energie electrique au Luxembourg", weekly file of
    2026-12-14, not grouped (CC0): one row per production installation with its commune
    (LAU2), canton, type and installed kW, no coordinates, no rooftop flag, no commissioning
    date. Truth = photovoltaic installations of at most `max_kw` (72 kW, about 400 m2 of
    modules at 0.18 kWp/m2, so no size-class bridge is needed), summed per commune. The
    file postdates the May-September 2026 imagery window by about three months and cannot be
    cut back to it. Polygons: the cadastre's communes (communes4326.geojson, CC0, 100
    communes, the 2023 boundaries the register's LAU2 codes use)."""
    d = REG / "luxembourg"
    t = pd.read_csv(d / raw / csv_name, dtype=str)
    t["kw"] = t["Puissance installée [kW]"].astype(float)
    pv = t[t["Type d'installation"] == "Installation photovoltaïque"]
    small = pv[pv.kw <= max_kw]
    truth = (small.groupby("LAU2", as_index=False)
             .agg(kw_pv_le72=("kw", "sum"), n_units=("kw", "size")))
    g = gpd.read_file(d / raw / "communes4326.geojson")[["LAU2", "COMMUNE", "geometry"]]
    g = g.to_crs(4326)
    placed = truth["LAU2"].isin(set(g["LAU2"]))
    share = float(truth.loc[placed, "kw_pv_le72"].sum() / truth.kw_pv_le72.sum())
    if share < 0.97:
        raise SystemExit(f"luxembourg: LAU2 join places {share:.1%} of the kW")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": f"Leneda open data, {csv_name} (CC0)",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "PCN communes4326.geojson (data.public.lu, CC0), joined by LAU2",
        "filter": f"photovoltaic installations of at most {max_kw:g} kW, as registered",
        "cutoff": "2026-12-14",
        "kw_pv_all": round(float(pv.kw.sum()), 1), "n_pv_all": int(len(pv)),
        "kw_register": round(float(truth.kw_pv_le72.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_pv_le72"].sum()), 1),
        "kw_pv_le30": round(float(pv.kw[pv.kw <= 30].sum()), 1),
        "kw_pv_le100": round(float(pv.kw[pv.kw <= 100].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def belgium(raw: str = "raw_20261216", max_kva: float = 72.0) -> dict:
    """Flanders only, from Fluvius open data (the "Open data license - FLUVIUS": free reuse,
    commercial included, crediting Fluvius and the date of the last update).

    Truth = dataset 1_20 "Lijst van decentrale productie-installaties gekoppeld aan het
    distributienet", peildatum 2026-11-30: one row per installation with postcode, year in
    service, voltage level and installed kVA (inverter, AC). Photovoltaic rows of at most
    `max_kva` (72 kVA, about 400 m2 of modules), summed per municipality. The year in service
    is all the file dates, so units of 2026 after the May-September imagery window stay in
    (5.1% of the small kVA was commissioned in 2026). Postcode -> municipality: dataset 1_17
    (active access points by delivery address, September 2026), where every Flemish postcode
    lies in exactly one municipality; municipality name -> NIS code and polygon: Digitaal
    Vlaanderen's VRBG Refgem (the 285 municipalities of 2025, Modellicentie gratis
    hergebruik). Wallonia (ORES, RESA) and Brussels (Sibelga) are not in it; their roofs fall
    outside every polygon and are not priced. Refuses a join placing < 97% of the kVA."""
    import unicodedata

    d = REG / "belgium"
    t = pd.read_csv(d / raw / "fluvius_1_20_pv.csv", sep=";", encoding="utf-8-sig",
                    dtype={"postcode": str, "jaartal_in_dienstname": str})
    if not t["counter"].is_unique:
        raise SystemExit("belgium: 1_20 counter is no longer a row id; one row = one unit fails")
    kva = t["geinstalleerd_productievermogen_kva"].astype(float)
    small = t[kva <= max_kva].assign(kva=kva[kva <= max_kva])
    pcm = pd.DataFrame(json.loads((d / raw / "fluvius_1_17_postcode_gemeente_202609.json")
                                  .read_text())["results"])
    if pcm.groupby("leveringsadres_postcode")["leveringsadres_gemeente"].nunique().max() > 1:
        raise SystemExit("belgium: a postcode spans two municipalities; weight the split")
    g = gpd.read_file(d / raw / "refgem.json")[["NISCODE", "NAAM", "geometry"]].to_crs(4326)

    def norm(s) -> str:
        s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
        return s.upper().replace("-", " ").replace("'", " ").strip()

    nis = {norm(n): c for n, c in zip(g["NAAM"], g["NISCODE"])}
    pcm["NISCODE"] = pcm["leveringsadres_gemeente"].map(lambda s: nis.get(norm(s)))
    pc2nis = dict(zip(pcm["leveringsadres_postcode"], pcm["NISCODE"]))
    small = small.assign(NISCODE=small["postcode"].map(pc2nis))
    truth = (small.dropna(subset=["NISCODE"]).groupby("NISCODE", as_index=False)
             .agg(kva_pv_le72=("kva", "sum"), n_units=("kva", "size")))
    share = float(truth.kva_pv_le72.sum() / small.kva.sum())
    if share < 0.97:
        raise SystemExit(f"belgium: postcode join places {share:.1%} of the kVA")
    g.to_parquet(d / "municipalities.parquet")
    truth.to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "Fluvius open data 1_20 (per installation), peildatum 2026-11-30",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "Digitaal Vlaanderen VRBG Refgem (285 municipalities of 2025), joined "
                      "by name through Fluvius 1_17's postcode -> municipality pairs",
        "filter": f"photovoltaic installations of at most {max_kva:g} kVA (inverter, AC), "
                  "Fluvius's grid (Flanders)",
        "cutoff": "2026-11-30",
        "kva_pv_all": round(float(kva.sum()), 1), "n_pv_all": int(len(t)),
        "kw_register": round(float(small.kva.sum()), 1),
        "kw_placed": round(float(truth.kva_pv_le72.sum()), 1),
        "share_commissioned_2026": round(float(
            small.kva[small["jaartal_in_dienstname"] == "2026"].sum() / small.kva.sum()), 4),
        "municipalities_placed": int(len(truth)), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


PT_SMALL = ("]0, 4]", "]4, 20.7]", "]20.7, 30]")


def portugal(raw: str = "raw_20261216", month: str = "20260901") -> dict:
    """E-REDES open data "8-total-upac-mensal" (CC BY 4.0): self-consumption production
    units (UPAC) with an active contract on the last day of the month, per parish (freguesia,
    DICOFRE code), power class, voltage level and technology. Truth = solar ("Solar",
    "Fotovoltaica") in the classes up to 30 kW, every voltage level, at the end of September
    2026 (the last month of the imagery window). The next class runs 30-1000 kW, so rooftops
    of 30 to about 72 kWp are not in it (the size-class bridge). E-REDES serves mainland
    Portugal only: the Azores (EDA) and Madeira (EEM) are not in it and get no polygon.
    Polygons: DGT's CAOP 2025, mainland parishes (cont_freguesias, CC BY 4.0), joined by
    DICOFRE. Refuses a join placing < 97% of the kW."""
    d = REG / "portugal"
    u = pd.read_csv(d / raw / f"upac_{month}.csv", sep=";", dtype=str, encoding="utf-8-sig")
    u["kw"] = u["potencia_instalada_upac_kw"].astype(float)
    solar = u[u["tipo_de_tecnologia"].isin(["Solar", "Fotovoltaica"])]
    small = solar[solar["escalao_de_potencia_instalada"].isin(PT_SMALL)]
    truth = (small.groupby("codfreguesia", as_index=False)
             .agg(kw_upac_le30=("kw", "sum"),
                  n_units=("numero_de_instalacoes", lambda s: s.astype(float).sum())))
    g = gpd.read_file(d / raw / "caop2025" / "Continente_CAOP2025.gpkg", layer="cont_freguesias")
    g = g.rename(columns={"dtmnfr": "codfreguesia"})[["codfreguesia", "freguesia", "municipio",
                                                       "geometry"]].to_crs(4326)
    placed = truth["codfreguesia"].isin(set(g["codfreguesia"]))
    share = float(truth.loc[placed, "kw_upac_le30"].sum() / truth.kw_upac_le30.sum())
    if share < 0.97:
        raise SystemExit(f"portugal: DICOFRE join places {share:.1%} of the kW")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": f"E-REDES 8-total-upac-mensal, month {month[:4]}-{month[4:6]} (CC BY 4.0)",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "DGT CAOP 2025 mainland parishes (cont_freguesias), joined by DICOFRE",
        "filter": "solar UPAC in the classes ]0,4], ]4,20.7], ]20.7,30] kW, all voltage levels",
        "cutoff": "2026-09-30",
        "kw_solar_all": round(float(solar.kw.sum()), 1),
        "kw_register": round(float(small.kw.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_upac_le30"].sum()), 1),
        "parishes_placed": int(placed.sum()), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def france(target: str = "2024-07-31") -> dict:
    """ODRE's national register of production installations (Licence Ouverte), the
    year-end vintages already on disk for France's validation (`data/register/
    odre_solaire_3112*.csv`, `france_validation.load_vintages`). Truth = `kw_le_72` per
    commune (`france_validation.commune_capacity`): the per-commune aggregates of units
    below 36 kW plus individual units up to 72 kW, i.e. every PV unit up to about 400 m2 of
    modules, rooftop and ground together (the register has no placement), read back to the
    median scene date of France's composites (2024-07-31, May-September 2024) by linear
    interpolation between the end-2023 and end-2024 vintages (`interpolate_to_date`).
    Polygons: geo.api.gouv.fr communes (`data/labels/france_communes.parquet`, the layer the
    validation uses, Licence Ouverte), joined by INSEE code. Arrondissement codes of Paris,
    Lyon and Marseille in the register are folded into their commune. Refuses a join placing
    < 97% of the kW."""
    import logging

    from earthpv import france_validation as fv

    logging.getLogger("earthpv.france_validation").setLevel(logging.WARNING)
    d = REG / "france"
    d.mkdir(parents=True, exist_ok=True)
    vint = fv.load_vintages(REPO / "data" / "register")
    use = {k: v for k, v in vint.items() if k in ("2023-12-31", "2024-12-31")}
    if len(use) != 2:
        raise SystemExit(f"france: need the 2023 and 2024 vintages, have {sorted(vint)}")
    s = fv.interpolate_to_date(use, pd.Timestamp(target), column="kw_le_72")
    truth = s.rename("kw_le72").reset_index().rename(columns={"index": "insee"})
    truth["insee"] = truth["insee"].astype(str).str.zfill(5)
    arr = {**{f"751{i:02d}": "75056" for i in range(1, 21)},
           **{f"6938{i}": "69123" for i in range(1, 10)},
           **{f"132{i:02d}": "13055" for i in range(1, 17)}}
    truth["insee"] = truth["insee"].replace(arr)
    truth = truth.groupby("insee", as_index=False)["kw_le72"].sum()
    g = gpd.read_parquet(REPO / "data" / "labels" / "france_communes.parquet")
    g = g[["insee", "nom", "geometry"]].to_crs(4326)
    placed = truth["insee"].isin(set(g["insee"]))
    share = float(truth.loc[placed, "kw_le72"].sum() / truth.kw_le72.sum())
    if share < 0.97:
        miss = truth.loc[~placed].sort_values("kw_le72", ascending=False).head(15)
        raise SystemExit(f"france: INSEE join places {share:.1%} of the kW; misses:\n{miss}")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": "ODRE registre national des installations de production et de stockage, "
                    "year-end vintages 2023 and 2024, interpolated to " + target,
        "raw": "data/register/odre_solaire_311223.csv, odre_solaire_311224.csv",
        "boundaries": "geo.api.gouv.fr communes (data/labels/france_communes.parquet)",
        "filter": "PV: per-commune aggregates of units < 36 kW plus individual units <= 72 kW",
        "cutoff": target,
        "kw_register": round(float(truth.kw_le72.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_le72"].sum()), 1),
        "communes_placed": int(placed.sum()), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def catalonia(raw: str = "raw_20261216", max_kw: float = 72.0) -> dict:
    """Catalonia's register of electricity production installations, individual data
    (Generalitat de Catalunya, dataset arbg-m6sq on analisi.transparenciacatalunya.cat; the
    portal's "See Terms of Use", its open-use licence with attribution, NOT checked further
    before use on a page): one row per installation PER YEAR (a yearly
    snapshot series; summing every row counts each plant once per year), with municipality
    (INE code with check digit), technology, kW and a self-consumption flag, names withheld.
    Truth = photovoltaic installations of at most `max_kw` (72 kW, about 400 m2 of modules)
    in the latest year present (2023, 1,272 MW of PV in all), summed per municipality. The
    vintage is about three years older than Spain's May-September 2026 imagery: a test of
    placement, not a level for 2026. Polygons: ICGC Divisions administratives v2.2
    (2026-01-20, CC BY 4.0), municipis at 1:50,000, joined by CODIMUNI."""
    d = REG / "catalonia"
    t = pd.read_csv(d / raw / "cat_installacions_pv.csv", dtype={"codi_municipi": str, "any": str})
    t["kw"] = t["pot_ncia_kw"].astype(float)
    year = t["any"].max()
    last = t[t["any"] == year]
    small = last[last.kw <= max_kw]
    truth = (small.groupby("codi_municipi", as_index=False)
             .agg(kw_pv_le72=("kw", "sum"), n_units=("kw", "size"))
             .rename(columns={"codi_municipi": "CODIMUNI"}))
    g = gpd.read_file(d / raw / "icgc" / "divisions-administratives-v2r2-20260120.gpkg",
                      layer="_62_municipis-50000")[["CODIMUNI", "NOMMUNI", "geometry"]].to_crs(4326)
    placed = truth["CODIMUNI"].isin(set(g["CODIMUNI"]))
    share = float(truth.loc[placed, "kw_pv_le72"].sum() / truth.kw_pv_le72.sum())
    if share < 0.97:
        raise SystemExit(f"catalonia: code join places {share:.1%} of the kW")
    g.to_parquet(d / "municipalities.parquet")
    truth[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = {
        "register": f"Generalitat de Catalunya, arbg-m6sq, year {year}",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "ICGC Divisions administratives v2r2 20260120, _62_municipis-50000",
        "filter": f"photovoltaic installations of at most {max_kw:g} kW in {year}",
        "cutoff": f"{year}-12-31",
        "kw_pv_all": round(float(last.kw.sum()), 1), "n_pv_all": int(len(last)),
        "kw_register": round(float(small.kw.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_pv_le72"].sum()), 1),
        "share_self_consumption": round(float(
            small.kw[small["autoconsum_fot"] == "Sí"].sum() / small.kw.sum()), 4),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(g)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def wallonia(raw: str = "raw_20261216", year: str = "2025") -> dict:
    """ORES open data 024 "Puissance des productions decentralisees par localite (Annuel)"
    on ODWB (CC0): installed power (MVA, inverter) of decentralised production per localite,
    production type and producer class (P <= 10 kVA, P > 10 kVA), stock at 31 December.
    Truth = photovoltaic producers of at most 10 kVA in `year`, summed per COMMUNE: the
    dataset's "Geoshape" is the commune's polygon repeated on each of its localites (199
    distinct shapes for 1,173 localites, 2026-12-16), so localites cannot be placed apart.
    ORES serves most of Wallonia; RESA (Liege), AIEG, AIESH, REW and Brussels (Sibelga) are
    not in it, and a commune that ORES serves only in part reads low here. Localites that
    ORES groups under "EXC" for privacy are not in any commune. The 10 kVA edge is
    Wallonia's compensation-scheme limit; Flanders' per-unit register puts capacity up to
    72 kVA at 1.10x capacity up to 10 kVA (`scripts/size_class_bridge.py`)."""
    d = REG / "wallonia"
    g = gpd.read_file(d / raw / "ores_024_puissance.geojson")
    g["annee"] = g["annee"].astype(str).str[:4]
    y = g[(g["annee"] == year) & (g["type_de_production"] == "Photovoltaïque")]
    small = y[y["categorie_producteur"] == "P ≤ 10 kVA"].copy()
    small["key"] = small["nom_commune"].astype(str)
    truth = (small.groupby("key", as_index=False)["puissance_installation_mva"].sum()
             .rename(columns={"puissance_installation_mva": "mva_pv_le10"}))
    truth["kva_pv_le10"] = truth.mva_pv_le10 * 1000.0
    loc = small.groupby("key")["localite_lc"].nunique().rename("localites")
    truth = truth.merge(loc, on="key")
    poly = small[small.geometry.notna()].drop_duplicates("key")[["key", "geometry"]]
    poly = gpd.GeoDataFrame(poly, geometry="geometry", crs=g.crs).to_crs(4326)
    if poly.geometry.to_wkb().nunique() != len(poly):
        raise SystemExit("wallonia: two communes share a polygon")
    placed = truth["key"].isin(set(poly["key"]))
    share = float(truth.loc[placed, "kva_pv_le10"].sum() / truth.kva_pv_le10.sum())
    if share < 0.95:
        raise SystemExit(f"wallonia: polygons cover {share:.1%} of the kVA")
    poly.reset_index(drop=True).to_parquet(d / "municipalities.parquet")
    truth.loc[placed, ["key", "kva_pv_le10", "localites"]].to_parquet(
        d / "municipal_truth.parquet", index=False)
    meta = {
        "register": f"ORES open data 024 (ODWB, CC0), year {year} (stock at 31 December)",
        "raw": str((d / raw).relative_to(REPO)),
        "boundaries": "the dataset's own Geoshape, which is the commune polygon",
        "filter": f"Photovoltaique, P <= 10 kVA, {year}; inverter kVA; summed per commune",
        "cutoff": f"{year}-12-31",
        "kva_pv_all": round(float(y.puissance_installation_mva.sum() * 1000), 1),
        "kw_register": round(float(truth.kva_pv_le10.sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kva_pv_le10"].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(poly)),
    }
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def portugal_concelho() -> dict:
    """Portugal's parish register summed to the 278 mainland concelhos (the first four digits
    of DICOFRE), with the CAOP parishes dissolved. Parishes are too small to price one by one
    (median a few hundred kW; leave-one-out error 46% at the median for every estimator,
    2026-12-16); a concelho is nearer in size to a German Gemeinde. Run `portugal` first."""
    src, d = REG / "portugal", REG / "portugal_concelho"
    d.mkdir(parents=True, exist_ok=True)
    m = gpd.read_parquet(src / "municipalities.parquet")
    t = pd.read_parquet(src / "municipal_truth.parquet")
    m["dico"] = m["codfreguesia"].astype(str).str[:4]
    t["dico"] = t["codfreguesia"].astype(str).str[:4]
    poly = m.dissolve(by="dico", aggfunc={"municipio": "first"}).reset_index()
    truth = t.groupby("dico", as_index=False)[["kw_upac_le30", "n_units"]].sum()
    placed = truth["dico"].isin(set(poly["dico"]))
    poly.to_parquet(d / "municipalities.parquet")
    truth.loc[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = json.loads((src / "truth_meta.json").read_text())
    meta.update({
        "aggregation": "parishes summed to concelhos by the first four digits of DICOFRE",
        "kw_placed": round(float(truth.loc[placed, "kw_upac_le30"].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(poly)),
    })
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def catalonia_comarca(raw: str = "raw_20261216") -> dict:
    """Catalonia's register summed to its 43 comarques (CODICOMAR of each municipality in
    the ICGC 1:50,000 municipis layer; the comarca polygons of the same release). Catalan
    municipalities are small (947): priced one by one, every estimator missed by about 60%
    at the median and the smallest fifth carried 2.3x its roof area (2026-12-16). Run
    `catalonia` first."""
    src, d = REG / "catalonia", REG / "catalonia_comarca"
    d.mkdir(parents=True, exist_ok=True)
    gpkg = next((src / raw / "icgc").glob("divisions-administratives-*.gpkg"))
    mu = gpd.read_file(gpkg, layer="_62_municipis-50000", ignore_geometry=True)
    co = gpd.read_file(gpkg, layer="_52_comarques-50000").to_crs(4326)
    look = dict(zip(mu["CODIMUNI"].astype(str), mu["CODICOMAR"].astype(str)))
    t = pd.read_parquet(src / "municipal_truth.parquet")
    t["CODICOMAR"] = t["CODIMUNI"].astype(str).map(look)
    miss = t["CODICOMAR"].isna()
    truth = t[~miss].groupby("CODICOMAR", as_index=False)[["kw_pv_le72", "n_units"]].sum()
    poly = co[["CODICOMAR", "NOMCOMAR", "geometry"]].copy()
    poly["CODICOMAR"] = poly["CODICOMAR"].astype(str)
    placed = truth["CODICOMAR"].isin(set(poly["CODICOMAR"]))
    poly.to_parquet(d / "municipalities.parquet")
    truth.loc[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = json.loads((src / "truth_meta.json").read_text())
    meta.update({
        "aggregation": "municipalities summed to comarques by CODICOMAR (ICGC municipis layer)",
        "municipalities_without_comarca": int(miss.sum()),
        "kw_placed": round(float(truth.loc[placed, "kw_pv_le72"].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(poly)),
    })
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def hungary_district() -> dict:
    """Hungary's settlement register summed to its 174 districts (jaras, OSM admin_level=7 in
    the export `hungary` read) plus Budapest as one unit: each settlement polygon goes to the
    district holding its representative point. Roof area was 87.9% per settlement and 43% per
    district (2026-12-02); this tests the donor placement at the coarser unit. Run `hungary`
    first."""
    src, d = REG / "hungary", REG / "hungary_district"
    d.mkdir(parents=True, exist_ok=True)
    m = gpd.read_parquet(src / "municipalities.parquet")
    t = pd.read_parquet(src / "municipal_truth.parquet")
    adm = gpd.read_file(src / "osm_admin" / "admin.geojsonseq")
    jar = adm[(adm["admin_level"].astype(str) == "7") & adm.geom_type.isin(["Polygon", "MultiPolygon"])]
    jar = jar[jar["name"].astype(str).str.endswith("járás")][["name", "geometry"]].rename(
        columns={"name": "district"}).to_crs(4326)
    pts = gpd.GeoDataFrame(m[["name"]], geometry=m.geometry.representative_point(), crs=m.crs)
    j = gpd.sjoin(pts, jar, how="left", predicate="within").drop_duplicates("name")
    look = dict(zip(j["name"], j["district"]))
    look["Budapest"] = "Budapest"
    t["district"] = t["name"].map(look)
    m["district"] = m["name"].map(look)
    miss = t["district"].isna()
    truth = t[~miss].groupby("district", as_index=False)[["kw_hmke", "n_units"]].sum()
    poly = m[m["district"].notna()].dissolve(by="district").reset_index()[["district", "geometry"]]
    placed = truth["district"].isin(set(poly["district"]))
    poly.to_parquet(d / "municipalities.parquet")
    truth.loc[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = json.loads((src / "truth_meta.json").read_text())
    meta.update({
        "aggregation": "settlements summed to districts (OSM admin_level=7) by representative point; Budapest one unit",
        "settlements_without_district": int(miss.sum()),
        "kw_without_district": round(float(t.loc[miss, "kw_hmke"].sum()), 1),
        "kw_placed": round(float(truth.loc[placed, "kw_hmke"].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(poly)),
    })
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def france_departement() -> dict:
    """France's commune register summed to the 96 metropolitan departements (`dep` of
    data/labels/france_communes.parquet; polygons data/labels/france_districts.parquet).
    The median commune holds 82 kW of the register and a third of the communes have no row;
    priced per commune every estimator missed by 40% or more at the median (2026-12-16). Run
    `france` first."""
    src, d = REG / "france", REG / "france_departement"
    d.mkdir(parents=True, exist_ok=True)
    c = pd.read_parquet(REPO / "data" / "labels" / "france_communes.parquet", columns=["insee", "dep"])
    look = dict(zip(c["insee"].astype(str), c["dep"].astype(str)))
    t = pd.read_parquet(src / "municipal_truth.parquet")
    t["dep"] = t["insee"].astype(str).map(look)
    miss = t["dep"].isna()
    truth = t[~miss].groupby("dep", as_index=False)["kw_le72"].sum()
    truth["dep"] = "FR-DEP-" + truth["dep"]
    poly = gpd.read_parquet(REPO / "data" / "labels" / "france_districts.parquet")[["id", "geometry"]]
    poly = poly.rename(columns={"id": "dep"}).to_crs(4326)
    placed = truth["dep"].isin(set(poly["dep"]))
    poly.to_parquet(d / "municipalities.parquet")
    truth.loc[placed].to_parquet(d / "municipal_truth.parquet", index=False)
    meta = json.loads((src / "truth_meta.json").read_text())
    meta.update({
        "aggregation": "communes summed to departements (france_communes.dep)",
        "communes_without_dep": int(miss.sum()),
        "kw_placed": round(float(truth.loc[placed, "kw_le72"].sum()), 1),
        "municipalities_placed": int(placed.sum()), "municipalities": int(len(poly)),
    })
    (d / "truth_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


PREP = {"switzerland": switzerland, "united_kingdom": united_kingdom, "hungary": hungary,
        "australia": australia, "norway": norway, "netherlands": netherlands,
        "luxembourg": luxembourg, "belgium": belgium, "portugal": portugal, "france": france,
        "catalonia": catalonia, "wallonia": wallonia,
        "portugal_concelho": portugal_concelho,
        "catalonia_comarca": catalonia_comarca,
        "hungary_district": hungary_district,
        "france_departement": france_departement}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("aoi", choices=sorted(PREP))
    a = ap.parse_args()
    print(json.dumps(PREP[a.aoi](), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

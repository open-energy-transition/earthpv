#!/usr/bin/env python
"""Building footprints for China from CMAB, written as a VIDA file.

VIDA (Google + Microsoft) holds no footprint at all in Shandong or Jiangsu: its whole China
file is 2.7M rows elsewhere (checked 2026-12-04), and its three boxes over Xinjiang, Inner
Mongolia and Jiangsu hold 3,534 (2026-12-07). The owner chose CMAB for China (2026-12-04):
Zhang, Zhao & Long, "CMAB: A Multi-Attribute Building Dataset of China", Sci Data 12, 430
(2025), doi:10.1038/s41597-025-04730-5; about 31 million rooftop polygons in 3,667 natural
cities, extracted from high-resolution imagery with OCRNet.

**Licence.** The data come from the Mendeley Data record (doi:10.17632/b4t2wxhn2y.5, the
"original version", `CMAB_origin.rar`), which states CC BY 4.0. The figshare record of the
processed version (doi:10.6084/m9.figshare.27992417) states no licence, so it is not used.

The archive is one non-solid RAR (v6 method; 7-Zip 23 or later reads it) laid out as
`province/<省>/<natural city>_<date>.shp`, one shapefile per natural city (28 of the largest
by name, see CITY_RE) in EPSG:3857, each with about 200 attribute columns. Only the geometry
is read: the `.shp`, `.shx` and `.prj` are extracted and the `.dbf` (tens of GB per province)
never leaves the archive. A natural city can cross a province line (Shanghai's reaches into
Zhejiang), so a province subset reads the neighbouring folders too and keeps every footprint
whose representative point lies in one of the boxes, from whichever folder it comes. Where
city files overlap in extent (the seven Pearl River Delta parts, Wuhan's two halves), no
footprint of one lies inside a footprint of another (checked 2026-12-09 over Shanghai,
Jiangsu, Guangdong and Hubei: 0 of 7.0M), so nothing is de-duplicated.

Output: VIDA's schema and layout, as `fill_vida_from_osm.py` writes it: `bf_source = 'cmab'`,
NULL `confidence`, geodesic `area_in_meters`, `country_iso`, the `bbox` struct readers prune
on, ordered in 0.05 degree blocks with 5,000-row groups, and `<out>.json` with the source,
licence, folders, boxes and counts. Installed as data/vida/CHN.parquet, a box subset would hold
nothing outside its boxes, so the installed file is the whole archive (`--province all` and one
box around the country, 2026-12-09): any Chinese AOI finds its footprints without a rebuild.
CMAB maps natural cities only, from images mostly of 2021 to 2023 (2013 to 2024 in all), so
villages and farms outside them stay empty until the OSM fill below.

    python scripts/footprints_cmab.py --rar <sd>/earthpv/cmab/CMAB_origin.rar \\
        --province all --box=73,18,135.2,53.7 \\
        --out <sd>/earthpv/vida/CHN_cmab.parquet --cache <sd>/earthpv/cmab/cities

A province subset: `--province jiangsu --neighbour shanghai ... --box=116.4,30.8,122.0,35.2`.

`prepare_country_vida.sh` (or `fill_vida_from_osm.py` by hand) then fills holes from the OSM
extract and installs it, as for any country.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from earthpv import overture  # noqa: E402

log = logging.getLogger("footprints_cmab")

# The archive's province folders, by the pinyin the figshare record names them with.
PROVINCES = {
    "beijing": "北京市", "tianjin": "天津市", "hebei": "河北省", "shanxisheng": "山西省",
    "neimenggu": "内蒙古自治区", "liaoning": "辽宁省", "jilin": "吉林省",
    "heilongjiang": "黑龙江省", "shanghai": "上海市", "jiangsu": "江苏省", "zhejiang": "浙江省",
    "anhui": "安徽省", "fujian": "福建省", "jiangxi": "江西省", "shandong": "山东省",
    "henan": "河南省", "hubei": "湖北省", "hunan": "湖南省", "guangdong": "广东省",
    "guangxi": "广西壮族自治区", "hainan": "海南省", "chongqing": "重庆市", "sichuan": "四川省",
    "guizhou": "贵州省", "yunnan": "云南省", "xizang": "西藏自治区", "shanxi": "陕西省",
    "gansu": "甘肃省", "qinghai": "青海省", "ningxia": "宁夏回族自治区",
    "xinjiang": "新疆维吾尔自治区",
}
SOURCE = {
    "source": "CMAB (Zhang, Zhao & Long 2025, Sci Data 12, 430)",
    "paper_doi": "10.1038/s41597-025-04730-5",
    "data_doi": "10.17632/b4t2wxhn2y.5",
    "file": "CMAB_origin.rar",
    "licence": "CC BY 4.0",
}
CLUSTER_PER_DEG = 20  # output row order in 0.05 degree blocks, as fill_vida_from_osm.py
SEVEN_ZIP = os.environ.get("SEVEN_ZIP") or shutil.which("7z") or str(Path.home() / ".pixi/bin/7z")
# Most files are `<natural city id>_<YYYYMMDD>.shp`; 28 of the largest cities are named instead,
# with or without the underscore (`shanghai_20201231`, `nanjing_20201231`, `beijing20230701`,
# the Pearl River Delta in seven parts `zhusanjiaoyi20220302` ... `zhusanjiaoqi20230302`).
CITY_RE = re.compile(r"^province/([^/]+)/([^/]+?)_?(\d{8})\.shp$")


def listing(rar: Path) -> list[str]:
    out = subprocess.run([SEVEN_ZIP, "l", "-slt", "-ba", str(rar)], check=True,
                         capture_output=True, text=True).stdout
    return [ln[len("Path = "):] for ln in out.splitlines() if ln.startswith("Path = ")]


def folders_for(names: list[str], paths: list[str]) -> dict[str, str]:
    have = {p.split("/")[1] for p in paths if p.startswith("province/") and p.count("/") >= 2}
    if [n.lower() for n in names] == ["all"]:
        by_folder = {v: k for k, v in PROVINCES.items()}
        return {by_folder.get(f, f): f for f in sorted(have)}
    out = {}
    for n in names:
        folder = PROVINCES.get(n.lower(), n)
        if folder not in have:
            raise SystemExit(f"{n}: no folder {folder!r} in the archive; it has {sorted(have)}")
        out[n] = folder
    return out


def extract(rar: Path, members: list[str], dest: Path) -> None:
    lst = dest / "members.txt"
    lst.write_text("\n".join(members) + "\n", encoding="utf-8")
    subprocess.run([SEVEN_ZIP, "x", "-y", f"-o{dest}", "-scsUTF-8", str(rar), f"@{lst}"],
                   check=True, stdout=subprocess.DEVNULL)


def city_to_parquet(shp: Path, out: Path) -> int:
    """One natural city's footprints, geometry only, to EPSG:4326 GeoParquet."""
    import geopandas as gpd
    import numpy as np
    import pyogrio
    import shapely

    df = pyogrio.read_dataframe(shp, columns=[])
    if df.crs is None:
        raise RuntimeError(f"{shp.name}: no .prj")
    df = df.to_crs(4326)
    g = shapely.make_valid(df.geometry.values)
    # make_valid can return a collection; keep its polygonal part, as VIDA holds polygons only
    coll = shapely.get_type_id(g) == 7
    if coll.any():
        g[coll] = [shapely.union_all([p for p in shapely.get_parts(x)
                                      if shapely.get_type_id(p) in (3, 6)]) for x in g[coll]]
    g = g[np.isin(shapely.get_type_id(g), (3, 6)) & ~shapely.is_empty(g)]

    gpd.GeoDataFrame(geometry=g, crs=4326).to_parquet(out)
    return int(len(g))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rar", required=True, type=Path)
    ap.add_argument("--province", action="append", required=True,
                    help="province whose footprints the boxes are for (pinyin or folder name), "
                         "or 'all' for every folder in the archive")
    ap.add_argument("--neighbour", action="append", default=[],
                    help="a neighbouring province to read for natural cities crossing the line")
    ap.add_argument("--box", action="append", required=True,
                    help="minlon,minlat,maxlon,maxlat (repeatable; write --box=116.4,...)")
    ap.add_argument("--iso3", default="CHN")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--cache", type=Path, default=None,
                    help="per-city parquet cache (default <out dir>/cmab_cities)")
    ap.add_argument("--memory", default="6GB", help="DuckDB memory limit; it spills past it")
    a = ap.parse_args()
    boxes = [tuple(float(v) for v in b.split(",")) for b in a.box]
    cache = a.cache or a.out.parent / "cmab_cities"
    cache.mkdir(parents=True, exist_ok=True)

    paths = listing(a.rar)
    folders = folders_for(a.province + a.neighbour, paths)
    counts: dict[str, dict] = {}
    dates: set[str] = set()
    for name, folder in folders.items():
        shps = [p for p in paths if (m := CITY_RE.match(p)) and m.group(1) == folder]
        todo = [p for p in shps if not (cache / f"{folder}_{Path(p).stem}.parquet").exists()]
        log.info("%s (%s): %d natural cities, %d to convert", name, folder, len(shps), len(todo))
        if todo:
            with tempfile.TemporaryDirectory(dir=cache) as td:
                members = [p[:-4] + ext for p in todo for ext in (".shp", ".shx", ".prj")]
                extract(a.rar, members, Path(td))
                for p in todo:
                    part = cache / f"{folder}_{Path(p).stem}.parquet"
                    tmp = part.with_suffix(".parquet.tmp")
                    n = city_to_parquet(Path(td) / p, tmp)
                    os.replace(tmp, part)
                    log.info("  %s: %d footprints", Path(p).stem, n)
        dates.update(CITY_RE.match(p).group(3) for p in shps)
        counts[name] = {"folder": folder, "natural_cities": len(shps)}

    con = overture.connect()
    # A whole-country sort spills: keep it beside the cache, not in the working directory.
    con.execute(f"SET memory_limit='{a.memory}'")
    con.execute(f"SET temp_directory='{cache / '.duckdb_tmp'}'")
    con.execute("SET preserve_insertion_order=false")
    sel = []
    for name, rec in counts.items():
        sel.append(f"SELECT '{name}' AS src, geometry FROM read_parquet('{cache}/{rec['folder']}_*.parquet')")
    in_box = " OR ".join(f"(cx >= {b[0]} AND cx < {b[2]} AND cy >= {b[1]} AND cy < {b[3]})"
                         for b in boxes)
    con.execute(f"""
        CREATE TEMP TABLE fp AS
        SELECT src, g, ST_XMin(g) AS xmin, ST_YMin(g) AS ymin, ST_XMax(g) AS xmax,
               ST_YMax(g) AS ymax
        FROM (
            SELECT src, g, ST_X(p) AS cx, ST_Y(p) AS cy
            FROM (SELECT src, geometry AS g, ST_PointOnSurface(geometry) AS p
                  FROM ({' UNION ALL '.join(sel)}))
        )
        WHERE {in_box}
    """)
    for name, n in con.execute("SELECT src, count(*) FROM fp GROUP BY src").fetchall():
        counts[name]["kept_in_boxes"] = int(n)
    expect = con.execute("SELECT count(*) FROM fp").fetchone()[0]
    tmp = a.out.with_name(a.out.name + ".tmp")
    log.info("writing %s (%d footprints)", a.out, expect)
    con.execute(f"""
        COPY (
            SELECT NULL::BIGINT AS boundary_id, 'cmab' AS bf_source, NULL::DOUBLE AS confidence,
                   ST_Area_Spheroid(ST_FlipCoordinates(g)) AS area_in_meters,
                   NULL::BIGINT AS s2_id, '{a.iso3.upper()}' AS country_iso,
                   NULL::VARCHAR AS geohash, g AS geometry,
                   {{'xmin': xmin, 'ymin': ymin, 'xmax': xmax, 'ymax': ymax}} AS bbox
            FROM fp
            ORDER BY floor(((ymin + ymax) / 2) * {CLUSTER_PER_DEG}),
                     floor(((xmin + xmax) / 2) * {CLUSTER_PER_DEG})
        ) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 5000)
    """)
    got = con.execute(f"SELECT count(*) FROM read_parquet('{tmp}')").fetchone()[0]
    if got != expect or got == 0:
        log.error("wrote %d rows, expected %d; keeping %s for inspection", got, expect, tmp)
        return 1
    os.replace(tmp, a.out)
    Path(str(a.out) + ".json").write_text(json.dumps({
        "iso3": a.iso3.upper(), **SOURCE, "provinces": a.province, "neighbours": a.neighbour,
        "boxes": boxes, "rows": int(got), "image_dates_in_file_names": sorted(dates),
        "by_folder": counts}, indent=1, ensure_ascii=False))
    log.info("FOOTPRINTS_OK %d footprints, %.2f GB", got, a.out.stat().st_size / 1e9)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

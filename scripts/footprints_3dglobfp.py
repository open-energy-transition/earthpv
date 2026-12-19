#!/usr/bin/env python
"""Building footprints for Chinese provinces from 3D-GloBFP, written as a VIDA file.

VIDA (Google + Microsoft) holds no footprint at all in Shandong or Jiangsu: its whole China
file is 2.7M rows elsewhere (checked 2026-12-04). 3D-GloBFP (Che et al. 2024, "3D-GloBFP: the
first global three-dimensional building footprint dataset", Earth Syst. Sci. Data 16,
5357-5374; data DOI 10.5281/zenodo.11397014, CC BY 4.0) covers China province by province:
footprints for 2020 with an estimated height, as zipped shapefiles in EPSG:4326 on figshare,
one zip per grid tile, named `<grid>_<lon1>_<lat1>_<lon2>_<lat2>_<regions>.zip` with Chinese
provinces as `<province>CN` (readme.txt of the Zenodo record).

This script downloads every tile naming one of the requested provinces (md5-checked,
resumable), keeps the footprints whose bbox corner (xmin, ymin) lies inside the tile's own
bounds (so a footprint cut at a tile edge is not kept twice) and inside one of the boxes,
and writes them with VIDA's schema and layout: `bf_source = '3dglobfp'`, NULL `confidence`,
geodesic `area_in_meters`, `country_iso`, the `bbox` struct readers prune on, ordered in 0.05
degree blocks with 5,000-row groups, exactly as `fill_vida_from_osm.py` writes its output.
The heights are dropped (no reader uses them). Like `vida_subset.py` it is a box subset:
installed as `data/vida/CHN.parquet` it holds NOTHING outside its boxes, and another Chinese
AOI needs the file redone with its province added (`<out>.json` lists them).

    python scripts/footprints_3dglobfp.py --province shandong --province jiangsu \\
        --box=114.9,34.5,122.7,38.4 --box=116.4,30.8,122.0,35.2 \\
        --out <sd>/earthpv/CHN_china_boxes.parquet

`prepare_country_vida.sh` then fills holes from the OSM extract and installs it, as for any
country (`VIDA_BOXES` set, so it takes this file as its raw VIDA).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from earthpv import overture  # noqa: E402

log = logging.getLogger("footprints_3dglobfp")

# The ten figshare articles data_links.txt (Zenodo record 15487006) lists, grid IDs 0-2554.
FIGSHARE_ARTICLES = (28879733, 28881749, 28882700, 28889813, 28890593, 28891631, 28903454,
                     28903853, 28904453, 28906499)
UA = "earthpv-prep/1.0"
CLUSTER_PER_DEG = 20  # as fill_vida_from_osm.py: output row order in 0.05 degree blocks
TILE_RE = re.compile(r"^(\d+)_(-?[\d.]+)_(-?[\d.]+)_(-?[\d.]+)_(-?[\d.]+)_(.+)\.zip$")


def _get_json(url: str):
    for i in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s (attempt %d)", url, e, i + 1)
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"could not read {url}")


def tiles_for(provinces: list[str]) -> list[dict]:
    want = [f"{p.lower()}CN" for p in provinces]
    out = []
    for art in FIGSHARE_ARTICLES:
        for f in _get_json(f"https://api.figshare.com/v2/articles/{art}/files?page_size=1000"):
            m = TILE_RE.match(f["name"])
            if not m:
                continue
            regions = m.group(6).split("_")
            if any(w in regions for w in want):
                out.append({**f, "article": art, "grid": int(m.group(1)),
                            "bounds": tuple(float(m.group(k)) for k in (2, 3, 4, 5))})
    return sorted(out, key=lambda f: f["grid"])


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(f: dict, cache: Path) -> Path:
    dst = cache / f["name"]
    ok = Path(str(dst) + ".ok")
    if dst.exists() and ok.exists():
        return dst
    want = f.get("computed_md5") or f.get("supplied_md5")
    for i in range(8):
        try:
            part = Path(str(dst) + ".part")
            req = urllib.request.Request(f["download_url"], headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r, open(part, "wb") as fh:
                shutil.copyfileobj(r, fh, 1 << 20)
            if want and _md5(part) != want:
                raise RuntimeError(f"md5 mismatch for {f['name']}")
            part.rename(dst)
            ok.touch()
            return dst
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s (attempt %d)", f["name"], e, i + 1)
            time.sleep(30 * (i + 1))
    raise RuntimeError(f"could not download {f['name']}")


def convert(zpath: Path, bounds: tuple, boxes: list, iso3: str, out: Path, con) -> int:
    """One tile's footprints in VIDA's columns, kept by their bbox corner (tile and boxes)."""
    import zipfile

    x0, y0, x1, y1 = bounds
    in_box = " OR ".join(f"(xmin >= {b[0]} AND xmin < {b[2]} AND ymin >= {b[1]} AND ymin < {b[3]})"
                         for b in boxes)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(td)
        shps = sorted(Path(td).rglob("*.shp"))
        if not shps:
            raise RuntimeError(f"{zpath.name}: no shapefile inside")
        src = " UNION ALL ".join(f"SELECT geom FROM ST_Read('{s}')" for s in shps)
        tmp = Path(str(out) + ".tmp")
        con.execute(f"""
            COPY (
                SELECT NULL::BIGINT AS boundary_id, '3dglobfp' AS bf_source,
                       NULL::DOUBLE AS confidence,
                       ST_Area_Spheroid(ST_FlipCoordinates(g)) AS area_in_meters,
                       NULL::BIGINT AS s2_id, '{iso3}' AS country_iso, NULL::VARCHAR AS geohash,
                       g AS geometry,
                       {{'xmin': xmin, 'ymin': ymin, 'xmax': xmax, 'ymax': ymax}} AS bbox
                FROM (
                    SELECT g, ST_XMin(g) AS xmin, ST_YMin(g) AS ymin, ST_XMax(g) AS xmax,
                           ST_YMax(g) AS ymax
                    FROM (SELECT ST_MakeValid(geom) AS g FROM ({src}))
                    WHERE g IS NOT NULL AND NOT ST_IsEmpty(g)
                )
                WHERE xmin >= {x0} AND xmin < {x1} AND ymin >= {y0} AND ymin < {y1}
                  AND ({in_box})
            ) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd)
        """)
        n = con.execute(f"SELECT count(*) FROM read_parquet('{tmp}')").fetchone()[0]
        os.replace(tmp, out)
    return int(n)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--province", action="append", required=True,
                    help="3D-GloBFP province token without 'CN' (shandong, jiangsu, ...)")
    ap.add_argument("--box", action="append", required=True,
                    help="minlon,minlat,maxlon,maxlat (repeatable; write --box=114.9,...)")
    ap.add_argument("--iso3", default="CHN")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--cache", type=Path, default=None,
                    help="zip and per-tile parquet cache (default <out dir>/3dglobfp)")
    a = ap.parse_args()
    boxes = [tuple(float(v) for v in b.split(",")) for b in a.box]
    cache = a.cache or a.out.parent / "3dglobfp"
    (cache / "zips").mkdir(parents=True, exist_ok=True)
    (cache / "tiles").mkdir(parents=True, exist_ok=True)

    tiles = tiles_for(a.province)
    if not tiles:
        log.error("no 3D-GloBFP tile names %s", a.province)
        return 1
    log.info("%d tiles, %.2f GB zipped", len(tiles), sum(t["size"] for t in tiles) / 1e9)
    con = overture.connect()
    counts = {}
    for t in tiles:
        part = cache / "tiles" / f"{t['grid']}.parquet"
        if not part.exists():
            z = download(t, cache / "zips")
            counts[t["name"]] = convert(z, t["bounds"], boxes, a.iso3.upper(), part, con)
            log.info("%s: %d footprints kept", t["name"], counts[t["name"]])
        else:
            counts[t["name"]] = con.execute(
                f"SELECT count(*) FROM read_parquet('{part}')").fetchone()[0]
    expect = sum(counts.values())
    cols = "boundary_id, bf_source, confidence, area_in_meters, s2_id, country_iso, geohash, geometry, bbox"
    tmp = a.out.with_name(a.out.name + ".tmp")
    log.info("writing %s (%d footprints)", a.out, expect)
    con.execute(f"""
        COPY (
            SELECT {cols} FROM read_parquet('{cache / 'tiles'}/*.parquet')
            ORDER BY floor(((bbox.ymin + bbox.ymax) / 2) * {CLUSTER_PER_DEG}),
                     floor(((bbox.xmin + bbox.xmax) / 2) * {CLUSTER_PER_DEG})
        ) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 5000)
    """)
    got = con.execute(f"SELECT count(*) FROM read_parquet('{tmp}')").fetchone()[0]
    if got != expect or got == 0:
        log.error("wrote %d rows, expected %d; keeping %s for inspection", got, expect, tmp)
        return 1
    os.replace(tmp, a.out)
    Path(str(a.out) + ".json").write_text(json.dumps({
        "iso3": a.iso3.upper(), "source": "3D-GloBFP (Che et al. 2024, ESSD 16, 5357-5374)",
        "doi": "10.5281/zenodo.11397014", "licence": "CC BY 4.0", "footprint_year": 2020,
        "provinces": a.province, "boxes": boxes, "rows": int(got),
        "tiles": {k: int(v) for k, v in counts.items()}}, indent=1))
    log.info("FOOTPRINTS_OK %d footprints, %.2f GB", got, a.out.stat().st_size / 1e9)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

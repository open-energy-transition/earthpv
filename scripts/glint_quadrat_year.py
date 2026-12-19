"""Full-quadrat, every-scene Sentinel-2 cube for a year of glint analysis.

Pulls every Sentinel-2 L2A acquisition over a calibration quadrat (plus a buffer) for a
date range, one window per acquisition, all four 10 m bands (B02 B03 B04 B08), the two
SWIR bands and SCL (20 m, upsampled x2 nearest onto the 10 m grid), plus the per-scene
sun and view angles at the quadrat centre from the granule metadata. This is the input
for a per-PIXEL glint analysis over the whole quadrat (scripts/glint_quadrat_analyze.py)
and for the time-lapse video (scripts/glint_quadrat_video.py).

Unlike the per-target pulls in glint.py this reads the whole window once per scene, so
every pixel of the quadrat gets a full year of samples.

- One row per acquisition: tile copies and reprocessed duplicates of one pass are
  collapsed (same platform + same sensing minute), keeping the copy with the highest
  processing baseline, then the most valid pixels in the window.
- Cloudy scenes are kept in the table (the video wants them) but the band reads are
  skipped when the window is under `--min-clear` clear by SCL, to save bandwidth.
- Reflectance convention stored: raw DN (uint16) + the scene's BOA offset, so
  reflectance = (DN - offset) / 10000 for every baseline.

Usage:
  .pixi/envs/default/bin/python scripts/glint_quadrat_year.py \
      --quadrat lahore_calib_6p61km2 --start 2025-11-01 --end 2026-11-01 --tag y2026
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import glint  # noqa: E402
from earthpv.config import DATA_DIR  # noqa: E402

log = logging.getLogger("glint_quadrat_year")

LABELS = Path(__file__).resolve().parents[1] / "data" / "labels"
OUT_ROOT = DATA_DIR / "glint" / "quadrat_year"
EPSG = 32643
BANDS10 = ("B02", "B03", "B04", "B08")
BANDS20 = ("B11", "B12")
SCL_CLOUD = (3, 8, 9, 10)


def grid_for(quadrat: str, buffer_m: float) -> dict:
    b = gpd.read_file(LABELS / f"{quadrat}_boundary.geojson").to_crs(EPSG)
    x0, y0, x1, y1 = b.total_bounds
    # snap outward to 20 m so the 10 m and 20 m grids nest exactly (S2 tile origins are
    # multiples of 60 m in UTM)
    x0 = np.floor((x0 - buffer_m) / 20) * 20
    y0 = np.floor((y0 - buffer_m) / 20) * 20
    x1 = np.ceil((x1 + buffer_m) / 20) * 20
    y1 = np.ceil((y1 + buffer_m) / 20) * 20
    c = b.to_crs(4326).union_all().centroid
    return {"epsg": EPSG, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "width": int((x1 - x0) / 10), "height": int((y1 - y0) / 10),
            "lon": c.x, "lat": c.y}


def search(grid: dict, start: str, end: str) -> list:
    import pyproj

    tr = pyproj.Transformer.from_crs(EPSG, 4326, always_xy=True)
    lo0, la0 = tr.transform(grid["x0"], grid["y0"])
    lo1, la1 = tr.transform(grid["x1"], grid["y1"])
    cat = glint._pc_catalog()
    for attempt in range(5):
        try:
            s = cat.search(collections=["sentinel-2-l2a"], bbox=[lo0, la0, lo1, la1],
                           datetime=f"{start}/{end}")
            return list(s.items())
        except Exception as e:  # PC search has 5xx storms
            log.warning("search failed (%s), retry %d", e, attempt)
            time.sleep(20 * (attempt + 1))
    raise RuntimeError("STAC search kept failing")


def _read(item, key: str, grid: dict, res: int) -> np.ndarray:
    import rasterio
    from rasterio.windows import from_bounds

    href = glint._asset_href(item, key, "planetary-computer")
    # hung sockets with no timeout have stalled PC pulls before (earthpv-glint-validation)
    with rasterio.Env(**glint._GDAL_ENV, GDAL_HTTP_TIMEOUT="60", GDAL_HTTP_CONNECTTIMEOUT="20",
                      GDAL_HTTP_LOW_SPEED_TIME="30", GDAL_HTTP_LOW_SPEED_LIMIT="1000"):
        for attempt in range(4):
            try:
                with rasterio.open(href) as src:
                    if src.crs.to_epsg() != EPSG:
                        raise ValueError(f"{item.id} is not in EPSG:{EPSG}")
                    w = from_bounds(grid["x0"], grid["y0"], grid["x1"], grid["y1"],
                                    src.transform).round_offsets().round_lengths()
                    a = src.read(1, window=w, boundless=True, fill_value=0)
                exp = (int((grid["y1"] - grid["y0"]) / res), int((grid["x1"] - grid["x0"]) / res))
                if a.shape != exp:
                    raise ValueError(f"window shape {a.shape} != {exp}")
                return a
            except ValueError:
                raise
            except Exception as e:
                log.warning("%s %s read failed (%s), retry %d", item.id, key, e, attempt)
                time.sleep(5 * (attempt + 1))
                href = glint._asset_href(item, key, "planetary-computer")
    raise RuntimeError(f"{item.id} {key}: read failed")


def acquisition_key(item) -> tuple:
    p = item.properties
    # sensing minute of the datatake; tile copies share it
    return (p.get("platform"), item.datetime.strftime("%Y%m%dT%H%M"))


def boa_offset(item) -> float:
    pb = float(item.properties.get("s2:processing_baseline", "0") or 0)
    return 1000.0 if pb >= 4.0 else 0.0


def process(item, grid: dict, out_dir: Path, min_clear: float) -> dict:
    npz = out_dir / "scenes" / f"{item.id}.npz"
    row = {
        "item_id": item.id,
        "datetime": item.datetime.isoformat(),
        "platform": item.properties.get("platform"),
        "rel_orbit": item.properties.get("sat:relative_orbit"),
        "baseline": item.properties.get("s2:processing_baseline"),
        "tile_cloud": item.properties.get("eo:cloud_cover"),
        "boa_offset": boa_offset(item),
    }
    scl = _read(item, "SCL", grid, 20)
    valid = scl != 0
    row["valid_frac"] = float(valid.mean())
    cloud = np.isin(scl, SCL_CLOUD)
    row["cloud_frac"] = float(cloud[valid].mean()) if valid.any() else np.nan
    row["clear_frac"] = float((valid & ~cloud).mean())
    try:
        ta = glint._cached_tile_angles(item, "planetary-computer")
        a = ta.at(grid["lon"], grid["lat"])
        row.update(a or {})
        if ta.sensing_time is not None:
            row["sensing_time"] = ta.sensing_time.isoformat()
    except Exception as e:
        log.warning("%s angles failed: %s", item.id, e)
    row["has_bands"] = False
    if row["valid_frac"] >= 0.98 and row["clear_frac"] >= min_clear:
        arrs = {b: _read(item, b, grid, 10) for b in BANDS10}
        for b in BANDS20:
            arrs[b] = np.repeat(np.repeat(_read(item, b, grid, 20), 2, 0), 2, 1)
        arrs["SCL"] = np.repeat(np.repeat(scl, 2, 0), 2, 1)
        np.savez_compressed(npz, **arrs)
        row["has_bands"] = True
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quadrat", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--buffer-m", type=float, default=250.0)
    ap.add_argument("--min-clear", type=float, default=0.30)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("rasterio").setLevel(logging.ERROR)

    out_dir = OUT_ROOT / args.quadrat / args.tag
    (out_dir / "scenes").mkdir(parents=True, exist_ok=True)
    grid = grid_for(args.quadrat, args.buffer_m)
    (out_dir / "grid.json").write_text(json.dumps(grid, indent=1))
    items = search(grid, args.start, args.end)
    log.info("%d items for %s %s..%s (%dx%d px)", len(items), args.quadrat, args.start,
             args.end, grid["width"], grid["height"])

    # one item per acquisition: highest baseline, then the one tile copy we keep
    groups: dict[tuple, list] = {}
    for it in items:
        if (it.properties.get("proj:code") or f"EPSG:{it.properties.get('proj:epsg')}") != f"EPSG:{EPSG}":
            continue
        groups.setdefault(acquisition_key(it), []).append(it)
    chosen = [sorted(g, key=lambda it: (-float(it.properties.get("s2:processing_baseline", 0) or 0),
                                         float(it.properties.get("eo:cloud_cover", 100) or 100)))
              for g in groups.values()]
    log.info("%d acquisitions after collapsing tile copies / reprocessings", len(chosen))

    table = out_dir / "scenes.parquet"
    done = pd.read_parquet(table) if table.exists() else pd.DataFrame()
    done_ids = set(done["item_id"]) if len(done) else set()
    rows = [r for r in done.to_dict("records")] if len(done) else []

    def run(cands):
        # first candidate whose window is fully valid; fall back to the next tile copy
        last = None
        for it in cands:
            if it.id in done_ids:
                return None
            r = process(it, grid, out_dir, args.min_clear)
            last = r
            if r["valid_frac"] >= 0.98:
                return r
        return last

    todo = [c for c in chosen if not any(it.id in done_ids for it in c)]
    n = 0
    with ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(run, c): c[0].id for c in todo}
        for f in as_completed(futs):
            try:
                r = f.result()
            except Exception as e:
                log.error("%s failed: %s", futs[f], e)
                continue
            if r is None:
                continue
            rows.append(r)
            n += 1
            if n % 10 == 0:
                pd.DataFrame(rows).to_parquet(table)
                log.info("%d/%d scenes", n, len(todo))
    df = pd.DataFrame(rows).sort_values("datetime")
    df.to_parquet(table)
    log.info("done: %d scenes, %d with bands", len(df), int(df["has_bands"].sum()))


if __name__ == "__main__":
    main()

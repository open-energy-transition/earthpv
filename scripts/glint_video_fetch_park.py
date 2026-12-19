"""Fetch true-colour Sentinel-2 crops of one glint-survey installation for every scene in
its cached series, on one fixed 10 m grid, for `glint_video_park.py`.

Every scene is warped onto the same UTM grid (nearest neighbour, 10 m), so frames from
different relative orbits and MGRS tiles line up pixel for pixel. Reflectance is DN minus
the baseline >= 04.00 BOA offset, over 10,000 (Planetary Computer serves raw DNs).

Output: one `<yyyymmddHHMM>.npy` (float32, H x W x 3, B04/B03/B02 reflectance) per scene
in `--out`, plus `grid.json` with the grid and the installation outline in grid pixels.

Usage:
  .pixi/envs/default/bin/python scripts/glint_video_fetch_park.py --pid frp_05684
"""

from __future__ import annotations

import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
import typer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import glint  # noqa: E402

log = logging.getLogger("glint_video_fetch_park")
SURVEY = Path("data/glint/france_pose")
OUT = Path("/home/tobi/earthpv_data/linkedin_glint_2026-11-20/park_frames")
RGB = ("B04", "B03", "B02")


def main(pid: str = "frp_05684", crs: str = "EPSG:32631", pad_x_m: float = 620.0,
         pad_y_m: float = 300.0, out: Path = OUT, workers: int = 6):
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("earthpv.glint").setLevel(logging.ERROR)
    out.mkdir(parents=True, exist_ok=True)
    targets = gpd.read_parquet(SURVEY / "targets.parquet")
    geom = targets.loc[targets.pid == pid].to_crs(crs).geometry.iloc[0]
    minx, miny, maxx, maxy = geom.bounds
    x0, y1 = np.floor((minx - pad_x_m) / 10) * 10, np.ceil((maxy + pad_y_m) / 10) * 10
    x1, y0 = np.ceil((maxx + pad_x_m) / 10) * 10, np.floor((miny - pad_y_m) / 10) * 10
    width, height = int((x1 - x0) / 10), int((y1 - y0) / 10)
    transform = from_origin(x0, y1, 10, 10)

    series = glint.annotate_spikes(pd.read_parquet(SURVEY / "series" / f"{pid}.parquet"))
    times = pd.to_datetime(series["time"])
    lon, lat = targets.loc[targets.pid == pid, ["lon", "lat"]].iloc[0]
    items = glint._search_items("planetary-computer", lon, lat,
                                times.min() - pd.Timedelta(days=1),
                                times.max() + pd.Timedelta(days=1), max_cloud=100)
    log.info("%d scenes in the series, %d STAC items", len(series), len(items))

    def fetch(t):
        key = t.strftime("%Y%m%d%H%M")
        path = out / f"{key}.npy"
        if path.exists():
            return key, "cached"
        best = min(items, key=lambda it: abs((it.datetime - t.to_pydatetime()).total_seconds()))
        # STAC datetime is the datatake start, ~10 min before the granule's sensing time.
        if abs((best.datetime - t.to_pydatetime()).total_seconds()) > 1800:
            return key, "no item"
        bands = []
        for b in RGB:
            href = glint._asset_href(best, glint._band_asset_key(b, "planetary-computer"),
                                     "planetary-computer")
            with rasterio.Env(**glint._GDAL_ENV), rasterio.open(href) as src, \
                    WarpedVRT(src, crs=crs, transform=transform, width=width, height=height,
                              resampling=Resampling.nearest, nodata=0) as vrt:
                dn = vrt.read(1).astype("float32")
            bands.append(np.where(dn > 0, (dn - 1000.0) / 10000.0, np.nan))
        np.save(path, np.stack(bands, axis=-1))
        return key, best.id

    with ThreadPoolExecutor(workers) as ex:
        for key, status in ex.map(fetch, times):
            log.info("%s %s", key, status)

    # Outline in grid pixel coordinates (x right, y down), for drawing.
    def ring_px(ring):
        return [[(x - x0) / 10.0, (y1 - y) / 10.0] for x, y in ring.coords]
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    outline = [ring_px(p.exterior) for p in polys]
    series.assign(key=times.dt.strftime("%Y%m%d%H%M")).drop(columns=["pid"]).to_csv(
        out / "series_annotated.csv", index=False)
    (out / "grid.json").write_text(json.dumps(dict(
        pid=pid, crs=crs, x0=x0, y1=y1, width=width, height=height, outline=outline,
        lon=float(lon), lat=float(lat)), indent=1))
    log.info("grid %d x %d px -> %s", width, height, out)


if __name__ == "__main__":
    typer.run(main)

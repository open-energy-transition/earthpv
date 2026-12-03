#!/usr/bin/env python
"""Per-building roofclf features for every Yemeni cell (or a subset), computed exactly as
`roofclf.score_buildings_national` computes them, saved instead of only a probability, so a
model on within-cell normalised features can be fitted and deployed from one pass
(2026-11-27: all 810 cells, 4.54M buildings, in `data/roofclf_yemen_features/cells`).
Input to `roofclf_yemen_cellnorm.py` and `roofclf_yemen_national.py`.

    pixi run python scripts/roofclf_yemen_feature_dump.py data/roofclf_yemen_features/cells \
        [--cells-from-labels | --worker i/n]
"""
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box as shapely_box

sys.path.insert(0, "src")
from earthpv import overture  # noqa: E402
from earthpv import roofclf as rc  # noqa: E402
from earthpv.buildings import _iso3_for, fetch_vida_buildings  # noqa: E402
from earthpv.compose import CELL_DEG  # noqa: E402
from earthpv.config import Settings  # noqa: E402
from earthpv.density import _grid_origin  # noqa: E402
from earthpv.labels import resolve_aoi  # noqa: E402
from earthpv.local_source import composite_index  # noqa: E402

AOI = "yemen"
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
settings = Settings.load()
_, cfg = resolve_aoi(AOI, settings)
iso3 = _iso3_for(cfg)
comp_idx = composite_index("data/composites/yemen", layers=1)
manifest = rc.canonical_composite_manifest(comp_idx, _grid_origin(AOI, cfg, settings), CELL_DEG)
manifest[["cell", "lon0", "lat0"]].to_parquet(OUT / "_manifest.parquet")

cells = list(manifest.itertuples())
if "--cells-from-labels" in sys.argv:
    areas = pd.concat([gpd.read_file(p) for p in Path("data/labels/yemen").glob("*_calib_*_boundary.geojson")])
    u = areas.geometry.union_all()
    cells = [m for m in cells
             if shapely_box(m.lon0, m.lat0, m.lon0 + CELL_DEG, m.lat0 + CELL_DEG).intersects(u)]
elif "--worker" in sys.argv:
    i, n = map(int, sys.argv[sys.argv.index("--worker") + 1].split("/"))
    cells = cells[i::n]
print(f"{len(cells)} cells", flush=True)

con = overture.connect()
for k, m in enumerate(cells):
    out_path = OUT / f"{m.cell}.parquet"
    if out_path.exists():
        continue
    bbox = (m.lon0, m.lat0, m.lon0 + CELL_DEG, m.lat0 + CELL_DEG)
    bu = fetch_vida_buildings(bbox, iso3, min_area_m2=0.0, con=con)
    if not bu.empty:
        bu = bu[bu.geometry.representative_point().within(shapely_box(*bbox)).to_numpy()].reset_index(drop=True)
    if bu.empty:
        pd.DataFrame().to_parquet(out_path)
        continue
    res = comp_idx.read_window(bbox)
    if res is None:
        continue
    arr, transform, crs = res
    feat, _ = rc.epoch_feature_frame(bu, arr, transform, crs, 0, True, False)
    rp = bu.geometry.representative_point()
    df = pd.DataFrame({"cell": m.cell, "lon": rp.x.to_numpy(), "lat": rp.y.to_numpy()})
    for c in feat.columns:
        if c != "bf_confidence" and pd.api.types.is_numeric_dtype(feat[c]):
            df[c] = feat[c].to_numpy(dtype="float32")
    df.to_parquet(out_path)
    if k % 20 == 0:
        print(f"{k + 1}/{len(cells)} {m.cell} {len(df)} buildings", flush=True)
print("done", flush=True)

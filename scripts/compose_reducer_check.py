#!/usr/bin/env python
"""Does the segmentation model mind the new compose default? Median of 12 scenes against the
trimmed mean of 12 and of 36, on the same cells, through the same detector.

The trimmed mean and the larger scene count were measured for `roofclf` only (docs/
experiments.md, "The composite reducer is the biggest lever in this register"). From
2026-12-04 a fresh AOI composes with both (owner), and every published segmentation model was
trained on medians of twelve scenes, v28 included, which ships zero-shot in several countries.
This checks what that does to v28 before a country depends on it.

    sample   per AOI, the composited cells holding the most mapped arrays of 400 m2 and up
             (installation recall needs positives; unmapped objects are counted over the same
             cells, so the comparison is paired), written to <out>/cells_<aoi>.txt
    compose  per cell, two reads on the production composite's own grid, window and
             resampling: the 12 least-cloudy scenes, reduced both by median and by trimmed
             mean from the one stack, and the 36 least-cloudy, reduced by trimmed mean.
             Writes <out>/<variant>/data/composites/<aoi>/composites/<cell>/composite_0.tif
             and times each read in <out>/compose_log.csv. Resumable.
    infer    prints the `earthpv infer` commands: one per variant, run from the variant's
             directory so `infer` reads its composites, plus the production composites.
    curve    `sheet_scan.py curve` over the four rasters per AOI, paired McNemar against the
             12-scene median.

    pixi run python scripts/compose_reducer_check.py sample --aoi greece --aoi czechia --n 24
    pixi run python scripts/compose_reducer_check.py compose --aoi greece --aoi czechia
    pixi run python scripts/compose_reducer_check.py infer --aoi greece --aoi czechia
    pixi run python scripts/compose_reducer_check.py curve --aoi greece --aoi czechia

Result: results/compose_reducer_check/README.md.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

OUT = Path("/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/compose_check")
VARIANTS = ("median12", "trim12", "trim36")
V28 = REPO / "data/models/release/earthpv_segmentation_v28.ckpt"
BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]


def _prod_cells(aoi: str) -> dict[str, Path]:
    root = REPO / "data" / "composites" / aoi / "composites"
    return {p.parent.name: p for p in root.glob("*/composite_0.tif")}


def cmd_sample(a) -> None:
    import geopandas as gpd
    import rasterio
    from rasterio.warp import transform_bounds
    from shapely.geometry import box

    from earthpv.chips import _newest_overpass_path, _overpass_labels
    from earthpv.labels import geodesic_area_m2

    a.out.mkdir(parents=True, exist_ok=True)
    for aoi in a.aoi:
        cells = _prod_cells(aoi)
        boxes = []
        for name, p in cells.items():
            with rasterio.open(p) as src:
                boxes.append((name, box(*transform_bounds(src.crs, "EPSG:4326", *src.bounds))))
        grid = gpd.GeoDataFrame({"cell": [n for n, _ in boxes]},
                                geometry=[g for _, g in boxes], crs="EPSG:4326")
        osm = _overpass_labels(_newest_overpass_path(aoi, REPO / "data" / "labels"))
        osm = osm[[geodesic_area_m2(g) >= 400 for g in osm.geometry]]
        pts = gpd.GeoDataFrame(geometry=osm.geometry.representative_point(), crs=osm.crs)
        n = gpd.sjoin(pts, grid, predicate="within").groupby("cell").size()
        pick = n.sort_values(ascending=False).head(a.n)
        (a.out / f"cells_{aoi}.txt").write_text("\n".join(sorted(pick.index)) + "\n")
        print(f"{aoi}: {len(pick)} of {len(cells)} cells, {int(pick.sum())} mapped arrays "
              f">= 400 m2 (of {len(osm)} in the country)")


_STASH = threading.local()
_WANT: dict[tuple, tuple[str, ...]] = {}


def _patched_reduce(orig):
    """`imagery._reduce_stack` that, when the executing thread asks for more reducers, reduces
    one materialized stack with each and keeps the others aside."""
    def reduce(masked, reducer):
        want = getattr(_STASH, "also", ())
        if not want:
            return orig(masked, reducer)
        stack = masked.astype("float32").compute()
        _STASH.extra = {r: orig(stack, r) for r in want}
        return orig(stack, reducer)
    return reduce


def _patched_via(orig):
    """`imagery._annual_composite_via` returning the extra reductions as a fourth element.
    It runs in Planetary Computer's executor thread or in the caller's (the Earth Search
    fallback), so the request travels by bbox and the answer in the return value, which
    `annual_composite` passes through unchanged."""
    def via(provider, bbox, *args):
        _STASH.also = _WANT.get(tuple(bbox), ())
        _STASH.extra = None
        try:
            res = orig(provider, bbox, *args)
        finally:
            _STASH.also = ()
        if res is not None and _STASH.extra is not None:
            res = (*res, _STASH.extra)
        return res
    return via


def _write(path: Path, arr: np.ndarray, transform, crs, tags: dict) -> None:
    import rasterio

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tif.tmp")
    with rasterio.open(tmp, "w", driver="GTiff", width=arr.shape[2], height=arr.shape[1],
                       count=arr.shape[0], dtype="uint16", crs=crs, transform=transform,
                       compress="deflate", predictor=2) as dst:
        dst.write(arr)
        dst.descriptions = tuple(BANDS)
        dst.update_tags(**tags)
    tmp.rename(path)


def cmd_compose(a) -> None:
    import rasterio
    from odc.geo.geobox import GeoBox
    from rasterio.warp import transform_bounds

    from earthpv import imagery

    imagery._reduce_stack = _patched_reduce(imagery._reduce_stack)
    imagery._annual_composite_via = _patched_via(imagery._annual_composite_via)
    log_path = a.out / "compose_log.csv"
    new = not log_path.exists()
    lock = threading.Lock()
    jobs = []
    for aoi in a.aoi:
        prod = _prod_cells(aoi)
        for cell in (a.out / f"cells_{aoi}.txt").read_text().split():
            jobs.append((aoi, cell, prod[cell]))

    def one(job):
        aoi, cell, p = job
        outs = {v: a.out / v / "data/composites" / aoi / "composites" / cell / "composite_0.tif"
                for v in VARIANTS}
        if all(o.exists() for o in outs.values()):
            return
        with rasterio.open(p) as src:
            tags = src.tags()
            gbox = GeoBox((src.height, src.width), src.transform, src.crs)
            bbox = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        window = tuple(tags["earthpv_window"].split(":"))
        resampling = tags.get("earthpv_resampling", "nearest")
        rows = []
        for items, reducer, also, names in ((12, "median", ("trimmed",), ("median12", "trim12")),
                                           (36, "trimmed", (), ("trim36",))):
            if all(outs[n].exists() for n in names):
                continue
            _WANT[tuple(bbox)] = also
            t0 = time.time()
            try:
                res = imagery.annual_composite(bbox, date_range=window, max_items=items,
                                               geobox=gbox, resampling=resampling, reducer=reducer)
            except Exception as e:  # one cell's provider failure must not end the sample
                print(f"{aoi} {cell}: {items} scenes FAILED ({type(e).__name__}: {e}); skipped",
                      flush=True)
                return
            secs = time.time() - t0
            if res is None:
                print(f"{aoi} {cell}: no scenes for {items}", flush=True)
                return
            arr, transform, crs = res[:3]
            extra = res[3] if len(res) > 3 else {}
            if set(also) - set(extra):
                print(f"{aoi} {cell}: the extra reduction went missing", flush=True)
                return
            base = dict(earthpv_resampling=resampling, earthpv_window=":".join(window),
                        earthpv_max_items=str(items))
            _write(outs[names[0]], arr, transform, crs, dict(base, earthpv_reducer=reducer))
            for r, n in zip(also, names[1:]):
                med = extra[r].fillna(0).astype("uint16").compute()
                _write(outs[n], np.stack([med[b].values for b in BANDS]), transform, crs,
                       dict(base, earthpv_reducer=r))
            rows.append(dict(aoi=aoi, cell=cell, max_items=items, seconds=round(secs, 1),
                             empty_share=round(float((arr == 0).mean()), 4)))
        with lock:
            with open(log_path, "a", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                if new and fh.tell() == 0:
                    w.writeheader()
                w.writerows(rows)
        print(f"{aoi} {cell}: " + ", ".join(f"{r['max_items']} scenes {r['seconds']} s"
                                            for r in rows), flush=True)

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(one, jobs))


def cmd_infer(a) -> None:
    import os

    py = a.envs / "ml/bin/python"
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    # --cpu: no GPU lock and no CUDA (every variant on the same device, so the comparison holds;
    # used 2026-12-09 while a driver/library mismatch kept every new CUDA process from starting)
    lock = [] if a.cpu else ["flock", str(REPO / "data/.gpu.lock")]
    if a.cpu:
        env["CUDA_VISIBLE_DEVICES"] = ""
    for aoi in a.aoi:
        tiles = ",".join((a.out / f"cells_{aoi}.txt").read_text().split())
        for v in ("prod", *VARIANTS):
            cwd = REPO if v == "prod" else a.out / v
            cmd = [str(py), "-m", "earthpv.cli", "infer", "--aoi", aoi, "--checkpoint", str(V28),
                   "--out-dir", str(a.out / "prob" / v), "--tiles", tiles]
            print(f"cd {cwd} && " + " ".join(lock + cmd), flush=True)
            if a.run:
                subprocess.run(lock + cmd, cwd=cwd, check=True, env=env)


def cmd_curve(a) -> None:
    py = a.envs / "default/bin/python"
    for aoi in a.aoi:
        models = [f"cmp_{v}={a.out / 'prob' / v / aoi / 'prob'}" for v in ("median12", "trim12",
                                                                         "trim36", "prod")]
        cmd = [str(py), str(REPO / "scripts/sheet_scan.py"), "curve", "--aoi", aoi,
               "--cells-file", str(a.out / f"cells_{aoi}.txt")]
        for m in models:
            cmd += ["--model", m]
        cmd += ["--paired", "cmp_median12@0.3", "cmp_trim12@0.3", "cmp_trim36@0.3",
                "cmp_prod@0.3"]
        subprocess.run(cmd, check=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("sample", "compose", "infer", "curve"):
        s = sub.add_parser(name)
        s.add_argument("--aoi", action="append", required=True)
        s.add_argument("--out", type=Path, default=OUT)
        s.add_argument("--envs", type=Path, default=REPO / ".pixi/envs",
                       help="pixi envs directory (a worktree without .pixi: the main tree's)")
        if name == "sample":
            s.add_argument("--n", type=int, default=24)
        if name == "compose":
            s.add_argument("--workers", type=int, default=2)
        if name == "infer":
            s.add_argument("--run", action="store_true", help="run them (takes the GPU lock)")
            s.add_argument("--cpu", action="store_true", help="on the CPU, without the GPU lock")
    a = ap.parse_args()
    {"sample": cmd_sample, "compose": cmd_compose, "infer": cmd_infer, "curve": cmd_curve}[a.cmd](a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

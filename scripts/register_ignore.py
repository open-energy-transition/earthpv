"""Burn geolocated PV-register units into existing segmentation masks as ignore."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import rasterio
from rasterio.warp import transform_bounds

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from earthpv.chips import (  # noqa: E402
    burn_register_ignore, load_register_points, normalize_register_points,
)


def _absolute(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else REPO / path


def _index_path(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def apply_register_ignore(
    index_path: Path, out_dir: Path, points, register: Path, force: bool = False,
    normalized: bool = False,
) -> dict:
    if not normalized:
        points = normalize_register_points(points)
    index_path = Path(index_path)
    out_dir = Path(out_dir)
    output_index = out_dir / "index.parquet"
    if output_index.exists() and not force:
        return json.loads((out_dir / "register_ignore.json").read_text()) \
            if (out_dir / "register_ignore.json").exists() else {
                "index": str(output_index), "skipped": True
            }
    index = pd.read_parquet(index_path)
    train = index[index.split == "train"]
    if train.empty:
        raise ValueError(f"{index_path}: no training rows")
    (out_dir / "masks").mkdir(parents=True, exist_ok=True)
    mapping: dict[str, str] = {}
    changed = 0
    pixels = 0
    for source in train["mask"].drop_duplicates():
        src_path = _absolute(source)
        with rasterio.open(src_path) as src:
            mask = src.read(1)
            profile = src.profile
            bounds = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        nearby = points.cx[
            bounds[0] - 0.01:bounds[2] + 0.01,
            bounds[1] - 0.01:bounds[3] + 0.01,
        ]
        if nearby.empty:
            mapping[str(source)] = str(source)
            continue
        updated, n = burn_register_ignore(
            mask, nearby, src.transform, src.crs, normalized=True
        )
        if not n:
            mapping[str(source)] = str(source)
            continue
        digest = hashlib.sha1(str(src_path.resolve()).encode()).hexdigest()[:12]
        dst = out_dir / "masks" / f"{digest}.tif"
        tmp = dst.with_suffix(".tmp.tif")
        with rasterio.open(tmp, "w", **profile) as dst_file:
            dst_file.write(updated, 1)
        tmp.replace(dst)
        mapping[str(source)] = _index_path(dst)
        changed += 1
        pixels += n
    result = index.copy()
    selected = result.split == "train"
    result.loc[selected, "mask"] = result.loc[selected, "mask"].map(mapping)
    result.to_parquet(output_index)
    summary = {
        "source_index": str(index_path),
        "register": str(register),
        "register_units": int(len(points)),
        "training_rows": int(len(train)),
        "masks_changed": changed,
        "background_pixels_to_ignore": pixels,
        "index": str(output_index),
    }
    (out_dir / "register_ignore.json").write_text(json.dumps(summary, indent=2))
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("apply")
    p.add_argument("--aoi")
    p.add_argument("--chips", nargs="+")
    p.add_argument("--index", type=Path)
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--register", type=Path, required=True)
    p.add_argument("--cutoff")
    p.add_argument("--min-kwp", type=float, default=30.0)
    p.add_argument("--force", action="store_true")
    a = ap.parse_args()
    points = load_register_points(a.register, cutoff=a.cutoff, min_kwp=a.min_kwp)
    if a.index:
        if not a.out_dir:
            ap.error("--index requires --out-dir")
        jobs = [(a.index, a.out_dir)]
    else:
        if not a.aoi:
            ap.error("use --aoi/--chips or --index/--out-dir")
        names = a.chips or [a.aoi]
        jobs = [
            (
                REPO / "data" / "chips" / name / "index.parquet",
                REPO / "data" / "chips" / f"{name}_registerign",
            )
            for name in names
        ]
    for index, out_dir in jobs:
        summary = apply_register_ignore(index, out_dir, points, a.register, a.force, normalized=True)
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""Find composites with a band darkened by failed reads, without a second composite to compare.

`imagery._annual_composite_via` loads scenes with `odc.stac.load(..., fail_on_error=False)`,
which fills a band read that failed with the band's nodata value, 0. The stack is then masked
by the scene classification only, so a scene whose SCL loaded but whose B8A (say) did not adds
real zeros to B8A's median or trimmed mean. A few such scenes darken a band across the whole
cell without emptying it, and the band-dropout guard, which looks for a band EMPTY in the
finished composite, never fires. Found 2026-12-09 in `compose_reducer_check.py`'s composites:
Greek cell 0032_0054's 36-scene trimmed mean had B8A 64% below production and every other band
within 1%; four Czech cells' 12-scene stacks had B04 to B12 35-72% dark.

Spectra change smoothly from cell to cell, so a cell is compared with its neighbours. Per cell
and band of B04-B12, the per-pixel ratio to B03 over pixels valid in every band (a decimated
read), summarised by its 90th percentile; then against the median of the same statistic over
the cells within --radius rows and columns. A band below --drop (default 0.6) of its
neighbours' flags the cell. B02 and B03 have not been seen to fail, so they are the reference.
The 90th percentile, not the median: a failed read darkens every pixel of the cell, while a
coastal cell's sea darkens only its own pixels and leaves the land's ratios where they are
(Greece, 2026-12-09: the cell median flagged 184 of 1,394 production cells, 17% to 67% water,
whose land pixels were normal). A cell that is mostly sea still drops at the 90th percentile,
so every flagged cell gets a second look (`kind`): `sea` where 80% or more of its pixels read
as water (B08 below B04) and what land is left has a normal NIR to green ratio (median B08/B03
of 1.15 or more; Greek summer land with the baseline offset sits at 1.3 to 1.8), otherwise
`dark bands`. A darkened B08 can itself make land read as water, which is why the land ratio
decides. Greece, 2026-12-09: 38 flags, 11 `sea` (islands, 84% to 95% water), 27 `dark bands`
with land at B08/B03 0.95 to 1.05.

    pixi run python scripts/composite_band_audit.py --aoi greece --aoi florida
    # a composite outside the AOI's own tree, against the AOI's neighbours:
    pixi run python scripts/composite_band_audit.py --aoi greece \\
        --extra trim36=<dir holding <cell>/composite_0.tif>

Writes data/composite_band_audit/<aoi>.csv (one row per cell: band ratios to the
neighbours, flag) and prints the flagged cells and the share flagged. Per-cell statistics are
cached in <out>/cache/<name>_stats.csv, keyed on each file's size and mtime.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]
CELL_RE = re.compile(r"^(\d+)_(\d+)$")
DECIMATE = 4
STAT_Q = 90  # percentile of the per-pixel ratio to B03
TESTED = BANDS[2:]


def band_stats(path: str) -> list[float]:
    """Per band of B04-B12, the STAT_Q percentile of band / B03 over pixels valid in all."""
    import rasterio
    from rasterio.enums import Resampling

    with rasterio.open(path) as s:
        if s.count != len(BANDS):
            return [np.nan] * len(TESTED)
        a = s.read(out_shape=(s.count, max(1, s.height // DECIMATE), max(1, s.width // DECIMATE)),
                   resampling=Resampling.nearest).astype("float32")
    ok = (a > 0).all(axis=0)
    if ok.mean() < 0.05:
        return [np.nan] * len(TESTED)
    ref = a[1][ok]
    return [float(np.percentile(a[i][ok] / ref, STAT_Q)) for i in range(2, len(BANDS))]


def kind_of(path: str) -> tuple[str, float, float]:
    """`sea` or `dark bands` for a flagged cell, with its water share and land B08/B03."""
    import rasterio
    from rasterio.enums import Resampling

    with rasterio.open(path) as s:
        a = s.read(out_shape=(s.count, max(1, s.height // DECIMATE), max(1, s.width // DECIMATE)),
                   resampling=Resampling.nearest).astype("float32")
    x = a[:, (a > 0).all(axis=0)]
    land = x[6] >= x[2]
    water = float(1 - land.mean())
    ratio = float(np.median(x[6][land] / x[1][land])) if land.sum() > 50 else float("nan")
    sea = water >= 0.8 and ratio >= 1.15
    return ("sea" if sea else "dark bands"), round(water, 3), round(ratio, 3)


def table(paths: dict[str, str], workers: int, cache: Path) -> pd.DataFrame:
    cells = list(paths)
    keys = {c: f"{os.stat(paths[c]).st_size}:{int(os.stat(paths[c]).st_mtime)}" for c in cells}
    old = pd.read_csv(cache, index_col=0) if cache.exists() else pd.DataFrame()
    have = {c for c in cells if c in old.index and old.at[c, "key"] == keys[c]}
    todo = [c for c in cells if c not in have]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        new = list(ex.map(band_stats, [paths[c] for c in todo], chunksize=16))
    df = pd.concat([old.loc[sorted(have), TESTED] if have else pd.DataFrame(columns=TESTED),
                    pd.DataFrame(new, columns=TESTED, index=todo)]).loc[cells]
    cache.parent.mkdir(parents=True, exist_ok=True)
    df.assign(key=[keys[c] for c in cells]).to_csv(cache)
    rc = [CELL_RE.match(c) for c in cells]
    df["row"] = [int(m.group(1)) if m else -1 for m in rc]
    df["col"] = [int(m.group(2)) if m else -1 for m in rc]
    return df


def compare(target: pd.DataFrame, ref: pd.DataFrame, radius: int, drop: float,
            min_neighbours: int) -> pd.DataFrame:
    """Each target cell's B04-B12 statistics against the reference cells around it (not
    itself)."""
    lr = np.log(ref[TESTED].astype(float))
    out = []
    for cell, t in target.iterrows():
        near = ref[(ref.row - t.row).abs().le(radius) & (ref.col - t.col).abs().le(radius)
                   & (ref.index != cell)]
        near = near.dropna(subset=TESTED)
        rec = {"cell": cell, "neighbours": len(near)}
        if len(near) < min_neighbours or np.isnan(t[TESTED].astype(float)).any():
            rec["flag"] = "unjudged"
            out.append(rec)
            continue
        own = np.log(t[TESTED].astype(float))
        nb = lr.loc[near.index].median()
        rel = np.exp(own - nb)
        for b in TESTED:
            rec[f"rel_{b}"] = round(float(rel[b]), 3)
        low = [b for b in TESTED if rel[b] < drop]
        rec["flag"] = ",".join(low) if low else ""
        out.append(rec)
    return pd.DataFrame(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aoi", action="append", required=True)
    ap.add_argument("--extra", action="append", default=[],
                    help="name=<dir of <cell>/composite_0.tif>, audited against --aoi's cells "
                         "(one --aoi only)")
    ap.add_argument("--radius", type=int, default=2)
    ap.add_argument("--drop", type=float, default=0.6)
    ap.add_argument("--min-neighbours", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, default=REPO / "data/composite_band_audit")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.extra and len(a.aoi) != 1:
        sys.exit("--extra needs exactly one --aoi")
    for aoi in a.aoi:
        root = REPO / "data/composites" / aoi / "composites"
        paths = {p.parent.name: str(p) for p in sorted(root.glob("*/composite_0.tif"))}
        if not paths:
            print(f"{aoi}: no composites under {root}")
            continue
        ref = table(paths, a.workers, a.out / "cache" / f"{aoi}_stats.csv")
        targets = {"prod": ref}
        for spec in a.extra:
            name, d = spec.split("=", 1)
            ep = {p.parent.name: str(p) for p in sorted(Path(d).glob("*/composite_0.tif"))}
            targets[name] = table(ep, a.workers, a.out / "cache" / f"{aoi}_{name}_stats.csv")
        for name, t in targets.items():
            res = compare(t, ref, a.radius, a.drop, a.min_neighbours)
            src = paths if name == "prod" else {
                p.parent.name: str(p)
                for p in Path(dict(e.split("=", 1) for e in a.extra)[name]).glob("*/composite_0.tif")}
            hit = (res.flag != "") & (res.flag != "unjudged")
            res["kind"], res["water"], res["land_b08_b03"] = "", np.nan, np.nan
            for i in res.index[hit]:
                res.loc[i, ["kind", "water", "land_b08_b03"]] = kind_of(src[res.at[i, "cell"]])
            tag = aoi if name == "prod" else f"{aoi}_{name}"
            res.to_csv(a.out / f"{tag}.csv", index=False)
            judged = res[res.flag != "unjudged"]
            flagged = judged[judged.flag != ""]
            dark = flagged[flagged.kind == "dark bands"]
            print(f"{tag}: {len(dark)} of {len(judged)} judged cells with dark bands "
                  f"({100 * len(dark) / max(1, len(judged)):.1f}%), {len(flagged) - len(dark)} "
                  f"more flagged as sea, {len(res) - len(judged)} without enough neighbours")
            for _, r in flagged.iterrows():
                print(f"  {r.cell} [{r.kind}, water {r.water:.2f}, land {r.land_b08_b03:.2f}]: "
                      f"{r.flag}  "
                      + " ".join(f"{b}={r[f'rel_{b}']:.2f}" for b in r.flag.split(",")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

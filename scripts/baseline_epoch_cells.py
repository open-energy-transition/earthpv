"""Which compose cells hold the training and holdout chips: the cells an early-epoch layer needs.

Step 3 of the 2026-11-05 model plan feeds the segmentation model a before/after pair: today's
composite and the same season about six years earlier (`compose --index 3 --harmonize-offset`).
Composing an early layer for a whole country costs ~290 MB of download per cell, so this lists
only the cells the chips touch. A chip is 224 px (2.24 km) and `CompositeIndex.read_window`
mosaics across cells, so a chip near a cell edge needs its neighbours too: every cell its
footprint overlaps is listed, if that cell has a `composite_0.tif` to pin the layer to.

Cells are named on the composites directory's own grid, `density._grid_origin` (which
replicates compose bit for bit), so the names are the ones `compose --cells-file` generates.
`--composites punjab=pakistan` routes a chip set to another AOI's composites: Punjab's chips sit
on Pakistan's lattice, and the directory they were cut from is gone, so a before/after corpus
re-cuts both layers from Pakistan's cells. A chip set on another lattice or on MGRS tiles
(Gujarat, Germany) is left out rather than approximated.

    pixi run python scripts/baseline_epoch_cells.py --corpus combined_south_africa \\
        --aois south_africa france pakistan punjab --composites punjab=pakistan

Writes data/baseline_epoch/cells/<composites aoi>_<split>.txt (train, val; buffer chips go
with train), the union over every chip set routed to that directory.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
CELL_DEG = 0.1
HALF_M = 1120.0 + 200.0  # half a 224 px chip at 10 m, plus a margin for a re-cut's jitter
OUT = REPO / "data" / "baseline_epoch" / "cells"


def main() -> int:
    import sys

    sys.path.insert(0, str(REPO / "src"))
    from earthpv.config import Settings
    from earthpv.density import _grid_origin
    from earthpv.labels import resolve_aoi

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--corpus", default="combined_south_africa")
    ap.add_argument("--aois", nargs="+", required=True)
    ap.add_argument("--composites", nargs="*", default=[], help="chipset=composites_aoi")
    a = ap.parse_args()
    route = dict(x.split("=", 1) for x in a.composites)
    OUT.mkdir(parents=True, exist_ok=True)
    settings = Settings.load()
    corpus = pd.read_parquet(REPO / "data" / "chips" / a.corpus / "index.parquet")
    lists: dict[tuple[str, str], set[str]] = {}
    origins: dict[str, tuple[float, float]] = {}
    for aoi in a.aois:
        comp_aoi = route.get(aoi, aoi)
        if comp_aoi not in origins:
            _, cfg = resolve_aoi(comp_aoi, settings)
            origins[comp_aoi] = _grid_origin(comp_aoi, cfg, settings)
        ox, oy = origins[comp_aoi]
        own = pd.read_parquet(REPO / "data" / "chips" / aoi / "index.parquet")
        chips = pd.concat([corpus[corpus.aoi == aoi], own[own.split == "val"].assign(aoi=aoi)])
        chips = chips.drop_duplicates("chip_id")
        comp = REPO / "data" / "composites" / comp_aoi / "composites"
        dlat = HALF_M / 111_320.0
        dlon = HALF_M / (111_320.0 * np.cos(np.radians(chips.lat)))
        for split, sel in [("train", chips.split.isin(["train", "buffer"])),
                           ("val", chips.split == "val")]:
            c, dl = chips[sel], dlon[sel]
            names = set()
            for sx in (-1, 0, 1):
                for sy in (-1, 0, 1):
                    ix = np.floor((c.lon + sx * dl - ox) / CELL_DEG).astype(int)
                    iy = np.floor((c.lat + sy * dlat - oy) / CELL_DEG).astype(int)
                    names |= {f"{x:04d}_{y:04d}" for x, y in zip(ix, iy)}
            have = {n for n in names if (comp / n / "composite_0.tif").exists()}
            centre = {f"{x:04d}_{y:04d}" for x, y in zip(
                np.floor((c.lon - ox) / CELL_DEG).astype(int),
                np.floor((c.lat - oy) / CELL_DEG).astype(int))}
            lists.setdefault((comp_aoi, split), set()).update(have)
            print(f"{aoi} {split} -> {comp_aoi}: {len(c)} chips, {len(names)} cells, "
                  f"{len(have)} with a composite_0; chip centres in a cell without one: "
                  f"{len(centre - have)} (origin {ox:.4f}, {oy:.4f})")
    for (comp_aoi, split), names in lists.items():
        (OUT / f"{comp_aoi}_{split}.txt").write_text("\n".join(sorted(names)) + "\n")
        print(f"-> {OUT / f'{comp_aoi}_{split}.txt'}: {len(names)} cells")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

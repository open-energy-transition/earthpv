"""A country's OSM confuser classes as hard-negative training chips, before its localized training.

Wraps `earthpv.osm_negatives` (the Egypt pools and wastewater run of 2026-10-29, which cut
false-positive pixels on held-out chips by 40%) with the classes a whole-cell look found the
model confusing in Greece and Hungary (`osm_negatives.CONFUSERS`: water, greenhouses, farm
tanks and silos, barns and farmyards, quarries and bare rock, pools, wastewater plants):

  1. chip centres on those features inside the composited cells, away from mapped solar, each
     class a seeded random draw of at most `per_class` (the country's training rows times
     SHARE, split over the classes, at least MIN_PER_CLASS), written to
     data/<aoi>_training/<aoi>/hard_negatives_osm.parquet;
  2. the chips themselves, `earthpv hard-negative-chips`, into data/chips/<aoi>_hard_neg
     (split by the AOI's val_tiles like its own chips; `--chips-root` puts the set on another
     drive behind a symlink);
  3. scripts/mark_val_buffer.py over the set, as the chain does for the AOI's own chips.

The features come from the Geofabrik extract the country's labels were pulled from when it is
on disk (`--pbf`, else the newest <aoi>_*/<name>.osm.pbf under the geofabrik stores), else from
Overpass. Candidates are not used (a run before training has none), so a rerun after inference
draws the same chips. scripts/run_country_compute.sh runs this when `osm_hardneg` is on for the
country (configs/country_training.yaml) and merges the set at x1 beside the country's chips.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

SHARE = 0.25          # hard-negative chips per training row of the country (after its repeat)
MIN_PER_CLASS = 30
SEED = 20261203
GEOFABRIK = [os.environ.get("HOME_DATA", "/home/tobi/earthpv_data") + "/geofabrik",
             "/home/tobi/earthpv_data/geofabrik",
             "/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/geofabrik"]


def find_pbf(aoi: str) -> Path | None:
    hits = sorted({p for root in GEOFABRIK for p in glob.glob(f"{root}/{aoi}_*/*.osm.pbf")},
                  key=lambda p: Path(p).parent.name)
    return Path(hits[-1]) if hits else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--train-rows", type=int, required=True,
                    help="the country's training rows in the merged corpus (chips x repeat)")
    ap.add_argument("--classes", default=None, help="comma list (default: CONFUSERS)")
    ap.add_argument("--pbf", type=Path, default=None)
    ap.add_argument("--overpass", action="store_true", help="ignore any extract on disk")
    ap.add_argument("--chips-root", type=Path, default=None,
                    help="make data/chips/<aoi>_hard_neg a symlink into this directory")
    ap.add_argument("--share", type=float, default=SHARE)
    a = ap.parse_args()

    from earthpv.chips import build_hard_negative_chips
    from earthpv.osm_negatives import CONFUSERS, run_osm_hard_negatives

    classes = tuple(c.strip() for c in a.classes.split(",")) if a.classes else CONFUSERS
    per_class = max(MIN_PER_CLASS, round(a.share * a.train_rows / len(classes)))
    pbf = None if a.overpass else (a.pbf or find_pbf(a.aoi))
    out_dir = REPO / "data" / f"{a.aoi}_training"
    print(f"{a.aoi}: {classes}, at most {per_class} chips a class, features from "
          f"{pbf or 'Overpass'}", flush=True)
    os.chdir(REPO)  # osm_negatives and chips resolve data/ relative to the repo
    centers = run_osm_hard_negatives(
        aoi=a.aoi, classes=classes, pred_dir=out_dir / "no_candidates", out_dir=out_dir,
        limit_per_class=per_class, pbf=pbf, sample_seed=SEED)
    if not centers.exists():
        print("no OSM features of these classes in the composited cells; no chips")
        return 0
    chips = REPO / "data" / "chips" / f"{a.aoi}_hard_neg"
    if a.chips_root and not chips.exists():
        target = a.chips_root / f"{a.aoi}_hard_neg"
        target.mkdir(parents=True, exist_ok=True)
        chips.symlink_to(target)
    idx_path = build_hard_negative_chips(aoi=a.aoi, centers_path=centers,
                                         labels_dir=Path("data/labels"),
                                         out_dir=Path("data/chips"))
    # mark_val_buffer.py re-reads its first backup on every later run; the index was just
    # rewritten whole (train/val from val_tiles), so a stale backup must not shadow it.
    idx_path.with_name("index_prebuffer.parquet").unlink(missing_ok=True)
    subprocess.run([sys.executable, str(REPO / "scripts" / "mark_val_buffer.py"), "--aoi", a.aoi,
                    "--chips", f"{a.aoi}_hard_neg"], check=True)
    idx = pd.read_parquet(idx_path)
    summ = json.loads((centers.with_name("hard_negatives_osm_summary.json")).read_text())
    summ.update({
        "per_class_limit": per_class, "train_rows_of_country": a.train_rows, "seed": SEED,
        "chips": {k: int(v) for k, v in idx.split.value_counts().items()},
        "chips_by_class": {c: {k: int(v) for k, v in g.split.value_counts().items()}
                           for c, g in idx.groupby("osm_class")} if "osm_class" in idx else {},
        "chips_with_mapped_pv": int((idx.pv_pixels > 0).sum()),
    })
    (out_dir / "hardneg_summary.json").write_text(json.dumps(summ, indent=1, default=str))
    print(json.dumps({k: summ[k] for k in ("chips", "chips_by_class", "chips_with_mapped_pv")},
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

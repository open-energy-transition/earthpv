"""What one model finds over whole cells that another does not, sampled for a Sentinel-2 look.

A holdout of labelled chips sees neither false objects outside those chips nor real PV that
OSM lacks, so before a new model replaces another, look at what it adds (2026-12-03; the 30
objects the France recipe added in Greece were 1 PV and 29 fields, rock, farm roofs, canals,
ponds and a greenhouse, in Slovenia mostly rooftop PV, and no holdout count told them apart).

    compare  two models' probability rasters over the same cells, thresholded as postprocess
             does (uint8 / 255 >= threshold, 4-connected objects >= 4 px, as
             scripts/sheet_scan.py): per 1,000 km2, each model's objects touching no OSM solar
             ("unmapped"), A's unmapped objects touching no B pixel ("added") and B's touching
             no A pixel ("dropped"). Writes summary.json, added.parquet / dropped.parquet and a
             Sentinel-2-only page plus contact sheets of N random added objects (and dropped,
             with --both), in <out>/added_review/ and <out>/dropped_review/.
    chain    for scripts/run_country_compute.sh after `infer`: a seeded sample of the
             country's composited cells, the chosen model's rasters from the national run (or
             inferred), the other model inferred on the sample, then `compare` with A = chosen.
             Needs the GPU for the inference; the chain holds data/.gpu.lock around it.

    pixi run python scripts/added_detections.py compare --aoi greece \\
        --a new=data/x/greece/prob@0.6 --b local=data/y/greece/prob@0.6 \\
        --cells-file data/recipe_test/greece/cells/cells.txt --out data/x/cmp --both
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

MIN_PX = 4
N_SAMPLE, SEED, N_CELLS = 30, 20261203, 100
ML_PY = REPO / ".pixi/envs/ml/bin/python"

GUIDE = r"""      <p><b>Judge on these three Sentinel-2 panels alone.</b> They are free Copernicus data,
        the imagery the model read. A verdict taken from Google, Bing, Esri or Mapbox imagery
        cannot be used: their terms do not allow it.</p>
      <p>Each outline is __WHAT__. None touches solar mapped in OpenStreetMap. The question is
        how many of them are panels.</p>
      <ul>
        <li><b>PV</b>: an even dark blue-grey patch with straight edges, dark purple in the false
          colour, where vegetation is bright green; on open ground often rows and access roads.</li>
        <li><b>Not PV</b>: plainly something else at 10 m: a dark field, rock, water, a pond or
          canal, a greenhouse, a tank, a farmyard, a shadow.</li>
        <li><b>Unsure</b>: 10 m pixels cannot settle it, as on most roofs (a dark metal or tar
          roof and a roof full of panels look alike).</li>
        <li><b>Bright roof</b>: not PV, a white or light metal roof.</li>
      </ul>
      <p>Keys: <kbd>1</kbd> PV, <kbd>2</kbd> Not PV, <kbd>3</kbd> unsure, <kbd>4</kbd> bright
        roof, <kbd>&larr;</kbd> <kbd>&rarr;</kbd> step, <kbd>n</kbd> note. Export, then count it
        with <code>pixi run python -c "import sys; sys.path.insert(0, 'scripts');
        import s2_object_review as s; print(s.tally('&lt;the export&gt;'))"</code>.</p>"""


def _spec(s: str) -> tuple[str, Path, float]:
    name, rest = s.split("=", 1)
    path, thr = rest.rsplit("@", 1)
    return name, Path(path), float(thr)


def compare(aoi: str, a: tuple, b: tuple, cells: list[str], out: Path, n: int = N_SAMPLE,
            both: bool = False, labels: Path | None = None) -> dict:
    import geopandas as gpd
    import rasterio
    import rasterio.warp
    from rasterio import features as rio_features
    from scipy import ndimage
    from shapely.geometry import shape as shp_shape

    from earthpv.chips import _newest_overpass_path, _overpass_labels
    from s2_object_review import draw

    (an, ad, at), (bn, bd, bt) = a, b
    labels = labels or _newest_overpass_path(aoi, REPO / "data" / "labels")
    osm = _overpass_labels(labels)
    sindex = osm.sindex
    area_km2, missing = 0.0, []
    count = {k: 0 for k in ("a_unmapped", "b_unmapped", "added", "dropped")}
    objs = {"added": [], "dropped": []}
    for cell in cells:
        pa, pb = ad / f"{cell}.tif", bd / f"{cell}.tif"
        if not (pa.exists() and pb.exists()):
            missing.append(cell)
            continue
        with rasterio.open(pa) as ra, rasterio.open(pb) as rb:
            ua, ub = ra.read(1), rb.read(1)
            if ua.shape != ub.shape or ra.transform != rb.transform:
                raise SystemExit(f"{cell}: {an} and {bn} rasters are not on one grid")
            tr, crs, px_m2 = ra.transform, ra.crs, abs(ra.transform.a * ra.transform.e)
            bounds = rasterio.warp.transform_bounds(crs, "EPSG:4326", *ra.bounds)
        area_km2 += ua.size * px_m2 / 1e6
        on_a = ua.astype("float32") / 255.0 >= at
        on_b = ub.astype("float32") / 255.0 >= bt
        hits = osm.iloc[list(sindex.intersection(bounds))]
        known = np.zeros(ua.shape, bool)
        if len(hits):
            known = rio_features.rasterize(
                [(g, 1) for g in hits.geometry.to_crs(crs)], out_shape=ua.shape, transform=tr,
                all_touched=True).astype(bool)
        for side, own, other, pown, poth in (("a", on_a, on_b, ua, ub), ("b", on_b, on_a, ub, ua)):
            lab, nobj = ndimage.label(own)  # 4-connected, as rasterio.features.shapes
            if not nobj:
                continue
            k = np.arange(1, nobj + 1)
            size = np.bincount(lab.ravel(), minlength=nobj + 1)[k]
            on_osm = np.bincount(lab.ravel(), weights=known.ravel(), minlength=nobj + 1)[k] > 0
            touch = np.bincount(lab.ravel(), weights=other.ravel(), minlength=nobj + 1)[k] > 0
            unm = (size >= MIN_PX) & ~on_osm
            new = unm & ~touch
            count[f"{side}_unmapped"] += int(unm.sum())
            kind = "added" if side == "a" else "dropped"
            count[kind] += int(new.sum())
            if not new.any():
                continue
            ids = k[new]
            keep = np.isin(lab, ids)
            mx_own = ndimage.maximum(pown, lab, ids)
            mx_oth = ndimage.maximum(poth, lab, ids)
            geoms = {}
            for g, v in rio_features.shapes(lab.astype("int32"), mask=keep, transform=tr,
                                            connectivity=4):
                geoms.setdefault(int(v), []).append(shp_shape(g))
            for j, sz, m1, m2 in zip(ids, size[new], mx_own, mx_oth):
                from shapely.ops import unary_union

                objs[kind].append(dict(cell=cell, area_m2=float(sz * px_m2),
                                       p_own=float(m1) / 255.0, p_other=float(m2) / 255.0,
                                       crs=str(crs), geometry=unary_union(geoms[int(j)])))
    per = 1000.0 / max(area_km2, 1e-9)
    summ = {"aoi": aoi, "a": {"name": an, "dir": str(ad), "threshold": at},
            "b": {"name": bn, "dir": str(bd), "threshold": bt}, "labels": str(labels),
            "cells": len(cells) - len(missing), "missing_cells": missing,
            "area_km2": round(area_km2, 1), "min_px": MIN_PX,
            "per_1000km2": {k: round(v * per, 2) for k, v in count.items()}, "counts": count}
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    for kind in ("added", "dropped"):
        rows = objs[kind]
        if not rows:
            continue
        df = pd.DataFrame(rows)
        parts = [gpd.GeoDataFrame(g, geometry="geometry", crs=c).to_crs(4326)
                 for c, g in df.groupby("crs")]
        g = gpd.GeoDataFrame(pd.concat(parts).sort_index(), geometry="geometry", crs=4326)
        g = g.drop(columns="crs")
        g.to_parquet(out / f"{kind}.parquet")
        summ[f"{kind}_area_m2_median"] = round(float(g.area_m2.median()), 0)
        summ[f"{kind}_ge_1000m2_share"] = round(float((g.area_m2 >= 1000).mean()), 3)
        if kind == "dropped" and not both:
            continue
        pick = g.iloc[np.sort(rng.choice(len(g), size=min(n, len(g)), replace=False))].copy()
        pick["code"] = [f"{kind[0]}{i:02d}" for i in range(1, len(pick) + 1)]
        own, oth = (an, bn) if kind == "added" else (bn, an)
        pick["label"] = [f"{a:,.0f} m² · {own} p {p1:.2f} · {oth} p {p2:.2f}"
                         for a, p1, p2 in zip(pick.area_m2, pick.p_own, pick.p_other)]
        pick.to_parquet(out / f"{kind}_sample.parquet")
        what = (f"an object {own} finds over whole cells (threshold "
                f"{at if kind == 'added' else bt}) where {oth} finds nothing (threshold "
                f"{bt if kind == 'added' else at})")
        page = draw(aoi, pick, out / f"{kind}_review", f"Only {own}, not {oth}: {aoi}",
                    GUIDE.replace("__WHAT__", what),
                    store=f"{kind}_{aoi}_{own}_vs_{oth}_{SEED}",
                    export_name=f"{kind}_{aoi}_{own}_vs_{oth}.csv")
        summ[f"{kind}_review_page"] = str(page) if page else None
    (out / "summary.json").write_text(json.dumps(summ, indent=1))
    return summ


def cmd_compare(a) -> int:
    cells = a.cells_file.read_text().split()
    s = compare(a.aoi, _spec(a.a), _spec(a.b), cells, a.out, a.n, a.both, a.labels)
    print(json.dumps(s, indent=1))
    return 0


def cmd_chain(a) -> int:
    out = a.out or REPO / "data" / f"{a.aoi}_training" / "added"
    out.mkdir(parents=True, exist_ok=True)
    cf = out / "cells.txt"
    if not cf.exists():
        comp = REPO / "data" / "composites" / a.aoi / "composites"
        have = sorted({p.parent.name for p in comp.glob("*/composite_0.tif")})
        rng = np.random.default_rng(SEED)
        cf.write_text("\n".join(sorted(rng.choice(have, size=min(N_CELLS, len(have)),
                                                  replace=False).tolist())))
    cells = cf.read_text().split()

    def ensure(name: str, ckpt: str, national: Path | None) -> Path:
        if national is not None and all((national / f"{c}.tif").exists() for c in cells):
            return national
        d = out / name
        pdir = d / a.aoi / "prob"
        if not all((pdir / f"{c}.tif").exists() for c in cells):
            subprocess.run([str(ML_PY), "-m", "earthpv.cli", "infer", "--aoi", a.aoi,
                            "--checkpoint", ckpt, "--out-dir", str(d), "--tiles",
                            ",".join(cells)], cwd=REPO, check=True)
        return pdir

    national = REPO / "data" / "predictions" / a.aoi / "prob"
    ca = ensure("chosen", a.chosen, national)
    cb = ensure("other", a.other, None)
    s = compare(a.aoi, ("chosen", ca, a.chosen_thr), ("other", cb, a.other_thr), cells, out,
                a.n, both=True)
    s["chosen_checkpoint"], s["other_checkpoint"] = a.chosen, a.other
    (out / "summary.json").write_text(json.dumps(s, indent=1))
    for d in ("chosen", "other"):  # ~1 MB a cell; the summary and the samples are what is kept
        shutil.rmtree(out / d, ignore_errors=True)
    print(json.dumps(s["per_1000km2"]), s.get("added_review_page"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--aoi", required=True)
    c.add_argument("--a", required=True, help="name=probdir@threshold (the new model)")
    c.add_argument("--b", required=True, help="name=probdir@threshold (the one it replaces)")
    c.add_argument("--cells-file", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--n", type=int, default=N_SAMPLE)
    c.add_argument("--both", action="store_true", help="also a page of B's dropped objects")
    c.add_argument("--labels", type=Path, default=None)
    ch = sub.add_parser("chain")
    ch.add_argument("--aoi", required=True)
    ch.add_argument("--chosen", required=True)
    ch.add_argument("--chosen-thr", type=float, required=True)
    ch.add_argument("--other", required=True)
    ch.add_argument("--other-thr", type=float, required=True)
    ch.add_argument("--out", type=Path, default=None)
    ch.add_argument("--n", type=int, default=N_SAMPLE)
    a = ap.parse_args()
    return cmd_compare(a) if a.cmd == "compare" else cmd_chain(a)


if __name__ == "__main__":
    sys.exit(main())

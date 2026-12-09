"""Flag mapped solar whose glint reaches well beyond it (2026-12-04, owner request).

Panels of one pose reflect the sun into Sentinel-2 on the same dates. So on the dates a mapped
solar polygon glints, the pixels that light up with it, joined to it, trace the panels of that
pose; where they cover much more ground than the polygon and lie beyond it and every other
mapped solar, the installation is likely mapped smaller than it is: an extension built after
it was traced, a block never traced, a generator mapped where the plant is. Such a polygon is
**flagged**, a lead for a mapper to look at; nothing is changed, priced or published.

**A flag** needs all of (defaults in brackets):
- the polygon lit up on at least `--min-dates` usable scenes [2] (one date cannot be told
  from a one-off bright pixel; one-date cases are listed as `larger_one_date`, not flagged);
- its glint covers at least `--ratio` times the polygon's area [1.5]: "significantly larger"
  in area, so a polygon drawn a little offset from its panels, whose glint spills over one
  edge as much as it misses the other, does not count;
- the glint beyond `--edge-m` [20 m] of any mapped solar covers at least `--min-outside-m2`
  [2,000 m2, 20 pixels] and `--null-factor` [5] times what chance alone would light there
  (`glint_pixels.extent`'s `null_outside_m2`, from the same window on the dates it did not
  glint);
- the window was not cut short (a polygon wider than `--max-px` pixels is `truncated`).

The pixel test, the cloud gates and the null are in `earthpv.glint_pixels`. The check only sees
panels that face the polygon's way: an extension facing elsewhere stays dark and unflagged, and
a dark result says nothing. Greenhouses, metal roofs and water beside a plant can glint on the
same dates; a person decides.

**Two ways to choose targets and dates.**
- `--survey NAME`: the installations a glint pose survey read (`data/glint/NAME/`), whose
  spike dates its cached series already holds (`glint.annotate_spikes`). Only those dates and
  `--n-base` dates it stayed dark are read: a few scenes per installation. Targets need
  `--min-spikes` spikes [2]. `--reference` names the OSM pull the survey drew from, so that
  mapped neighbours count as mapped (default: the survey's own targets only).
- `--aoi AOI` (with `--polygons`, default `data/labels/<aoi>_overpass_solar.parquet`): every
  dissolved polygon of at least `--min-area-m2` [5,000 m2], with `--scenes` [16] acquisitions
  of the `--start`..`--end` year (default the last one) chosen as likeliest to glint for a
  common pose, plus `--n-base` [6] of the least likely as the baseline; `--scenes 0` reads
  every acquisition.

**It reads Sentinel-2 over the network**, about 5 to 20 MB per survey target and 20 to 60 MB
per AOI target, so it waits while a compose or another glint pull runs or under 5 GB free
(`glint_pixels.busy_reasons`; `--ignore-busy` overrides), checks at most `--max-targets` [100]
per run (largest first, or `--order random`), and keeps one JSON per target in
`data/glint/extent/<name>/targets/`, so a run resumes and adds to the last (`--force` redoes).
`report` (also run at the end of `run`) writes `summary.csv`, `flagged.geojson` (the polygons)
and `flagged_glint.geojson` (the unmapped glint) beside them.

    pixi run python scripts/glint_extent_check.py run --survey france_pose \\
        --reference data/labels/france_mapped_20261022.parquet --max-targets 50
    pixi run python scripts/glint_extent_check.py run --aoi yemen --max-targets 50
    pixi run python scripts/glint_extent_check.py report --name france_pose
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from earthpv import glint_pixels as gp  # noqa: E402
from earthpv.config import DATA_DIR  # noqa: E402

OUT_ROOT = DATA_DIR / "glint" / "extent"


# ------------------------------------------------------------------------ targets

def survey_targets(name: str, min_spikes: int, n_base: int):
    """The survey's installations with at least `min_spikes` spike dates, each with its
    spike days and `n_base` clear days it stayed dark, spread over its series."""
    import geopandas as gpd
    import pandas as pd

    from earthpv.glint import annotate_spikes

    d = DATA_DIR / "glint" / name
    t = gpd.read_parquet(d / "targets.parquet")
    s = pd.read_csv(d / "summary.csv")
    t = t.merge(s[["pid", "n_spikes", "validated"]], on="pid", how="inner")
    t = t[t.n_spikes >= min_spikes].copy()
    glint_days, base_days = [], []
    for pid in t.pid:
        f = d / "series" / f"{pid}.parquet"
        if not f.exists():
            glint_days.append([])
            base_days.append([])
            continue
        a = annotate_spikes(pd.read_parquet(f))
        day = pd.to_datetime(a["time"], utc=True).dt.strftime("%Y-%m-%d")
        spikes = sorted(set(day[a.spike.astype(bool)]))
        dark = sorted(set(day[a.clear.astype(bool) & ~a.spike.astype(bool)]) - set(spikes))
        if len(dark) > n_base:
            dark = [dark[int(round(k))] for k in np.linspace(0, len(dark) - 1, n_base)]
        glint_days.append(spikes)
        base_days.append(dark)
    t["glint_days"] = glint_days
    t["base_days"] = base_days
    t = t[t.glint_days.map(len) >= min_spikes]
    if "src_id" not in t.columns:
        t["src_id"] = ""
    return t[["pid", "src_id", "area_m2", "glint_days", "base_days", "geometry"]]


def aoi_targets(polygons: Path, min_area_m2: float):
    """Dissolved solar polygons of at least `min_area_m2`, and the whole file as the mapped
    reference."""
    import geopandas as gpd

    from earthpv.labels import dissolve_overlapping, geodesic_area_m2

    g = (gpd.read_parquet(polygons) if polygons.suffix == ".parquet"
         else gpd.read_file(polygons)).to_crs(4326)
    g = g[g.geometry.notna() & g.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    ref = g.geometry.reset_index(drop=True)
    if "area_m2" not in g.columns or (g["area_m2"] <= 0).all():
        g["area_m2"] = [geodesic_area_m2(x) for x in g.geometry]
    d = dissolve_overlapping(g)
    d = d[d.geom_type.isin(["Polygon", "MultiPolygon"]) & (d.area_m2 >= min_area_m2)].copy()
    d = d.reset_index(drop=True)
    d["pid"] = [f"t{i:05d}" for i in range(len(d))]
    d["src_id"] = d["id"].astype(str) if "id" in d.columns else ""
    d["glint_days"] = None
    d["base_days"] = None
    return d[["pid", "src_id", "area_m2", "glint_days", "base_days", "geometry"]], ref


# ---------------------------------------------------------------------- one target

def _grid_bbox_wgs84(grid: gp.Grid) -> tuple[float, float, float, float]:
    from pyproj import Transformer

    tr = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True)
    xs = [grid.x0, grid.x0 + grid.width * grid.res]
    ys = [grid.y1 - grid.height * grid.res, grid.y1]
    lo, la = tr.transform([xs[0], xs[1], xs[0], xs[1]], [ys[0], ys[0], ys[1], ys[1]])
    return min(lo), min(la), max(lo), max(la)


def flag_of(r: dict, a) -> str:
    """`larger`, `larger_one_date` or '' for one target's result (module doc)."""
    if r.get("status") != "lit" or r.get("truncated"):
        return ""
    area = float(r.get("area_m2") or 0)
    null = r.get("null_outside_m2")
    null = float(null) if null is not None and np.isfinite(null) else 0.0
    big = (r["glint_m2"] >= a.ratio * area
           and r["glint_outside_m2"] >= max(a.min_outside_m2, a.null_factor * null))
    if not big:
        return ""
    return "larger" if r["n_glint_dates"] >= a.min_dates else "larger_one_date"


def check_target(t, items, ref_tree, ref_geoms, a, window) -> dict:
    from shapely.geometry import box, mapping
    from shapely.ops import unary_union

    geom = t.geometry
    rep = geom.representative_point()
    grid = gp.grid_around(geom, margin_m=a.margin_m, rel_margin=0.5, max_px=a.max_px)
    acqs = gp.acquisitions(items, rep.x, rep.y)
    if t.glint_days is not None:
        want = set(t.glint_days) | set(t.base_days)
        sel = [ac for ac in acqs if ac.day in want]
        glint_days, base_days = set(t.glint_days), set(t.base_days)
    else:
        likely, base = gp.pick_scenes(acqs, rep.x, rep.y, a.scenes, a.n_base)
        sel = [acqs[i] for i in sorted(set(likely) | set(base))]
        glint_days, base_days = None, {acqs[i].day for i in base}
    gn = grid.native(geom)
    poly = grid.polygon_mask(gn)
    near = grid.burn([gn.buffer(a.edge_m)], all_touched=True)
    scenes = gp.read_scenes(sel, grid, poly, near, a.read_workers)
    idx = ref_tree.query(box(*_grid_bbox_wgs84(grid))) if ref_tree is not None else []
    refs = [grid.native(ref_geoms[i]) for i in idx]
    res = gp.extent(geom, grid, scenes, refs, glint_days, base_days, a.edge_m)
    outside = res.pop("outside")
    polys = gp.mask_polygons(outside, grid) if outside is not None and outside.any() else []
    res.update(pid=t.pid, src_id=str(t.src_id or ""), area_m2=round(float(t.area_m2), 1),
               lon=round(rep.x, 6), lat=round(rep.y, 6), window=list(window),
               n_selected=len(sel), mode="survey" if t.glint_days is not None else "ranked",
               geometry=mapping(geom),
               outside_geometry=mapping(unary_union(polys)) if polys else None)
    res["flag"] = flag_of(res, a)
    return res


# ---------------------------------------------------------------------------- run

def cmd_run(a) -> int:
    import geopandas as gpd
    import shapely

    name = a.name or a.survey or a.aoi
    out = OUT_ROOT / name / "targets"
    out.mkdir(parents=True, exist_ok=True)
    busy = gp.busy_reasons([out])
    if busy and not a.ignore_busy:
        print("the pull waits: " + "; ".join(busy) + " (`--ignore-busy` runs it anyway)")
        return 2
    if a.survey:
        t = survey_targets(a.survey, a.min_spikes, a.n_base)
        ref = (gpd.read_parquet(a.reference).to_crs(4326).geometry if a.reference
               else t.geometry)
        ref = ref[ref.notna() & ref.geom_type.isin(["Polygon", "MultiPolygon"])]
        ref = ref.reset_index(drop=True)
        days = sorted({d for x in t.glint_days for d in x} | {d for x in t.base_days for d in x})
        if not days:
            print("no survey target has spike dates")
            return 1
        from datetime import date, timedelta

        pad = timedelta(days=1)
        window = ((date.fromisoformat(days[0]) - pad).isoformat(),
                  (date.fromisoformat(days[-1]) + pad).isoformat())
    else:
        polygons = a.polygons or REPO / "data" / "labels" / f"{a.aoi}_overpass_solar.parquet"
        t, ref = aoi_targets(polygons, a.min_area_m2)
        start, end = gp.default_window()
        window = (a.start or start, a.end or end)
    # A target whose reads mostly failed (`incomplete`) is tried again.
    done = {f.stem for f in out.glob("*.json")
            if json.loads(f.read_text()).get("status") in gp.FINAL}
    todo = t if a.force else t[~t.pid.isin(done)]
    todo = (todo.sample(frac=1.0, random_state=a.seed) if a.order == "random"
            else todo.sort_values("area_m2", ascending=False))
    todo = todo.head(max(0, a.max_targets))
    print(f"{name}: {len(t)} targets, {len(done)} checked before, {len(todo)} now "
          f"(Sentinel-2 {window[0]} to {window[1]})", flush=True)
    if not todo.empty:
        tree = shapely.STRtree(ref.to_numpy()) if len(ref) else None
        ref_geoms = ref.to_numpy()
        items = gp.items_by_target(list(zip(todo.pid, todo.geometry)), window[0], window[1])

        def one(row):
            try:
                r = check_target(row, items[row.pid], tree, ref_geoms, a, window)
            except Exception as e:  # noqa: BLE001 -- one target must not stop the run
                print(f"  {row.pid}: not checked: {e}", flush=True)
                return row.pid, "error"
            f = out / f"{row.pid}.json"
            f.with_suffix(".tmp").write_text(json.dumps(r, default=float))
            f.with_suffix(".tmp").replace(f)
            return row.pid, r["flag"] or r["status"]

        got: dict[str, int] = {}
        with ThreadPoolExecutor(max(1, a.workers)) as ex:
            for n, (_pid, what) in enumerate(ex.map(one, todo.itertuples()), 1):
                got[what] = got.get(what, 0) + 1
                if n % 10 == 0 or n == len(todo):
                    print(f"  {n} of {len(todo)}: "
                          + ", ".join(f"{v} {k}" for k, v in sorted(got.items())), flush=True)
    a.name = name
    return cmd_report(a)


def cmd_report(a) -> int:
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import shape

    d = OUT_ROOT / a.name
    rows = [json.loads(f.read_text()) for f in sorted((d / "targets").glob("*.json"))]
    if not rows:
        print(f"nothing checked under {d}")
        return 1
    for r in rows:   # the thresholds of this report, not of the run that wrote the file
        r["flag"] = flag_of(r, a)
    s = pd.DataFrame(rows)
    s["ratio"] = (s.get("glint_m2", np.nan) / s["area_m2"]).round(2)
    cols = [c for c in ("pid", "src_id", "area_m2", "lon", "lat", "flag", "status",
                        "n_glint_dates", "glint_days", "glint_m2", "glint_outside_m2",
                        "null_outside_m2", "ratio", "lit_share_inside", "n_read", "n_usable",
                        "truncated", "mode", "window") if c in s.columns]
    s[cols].to_csv(d / "summary.csv", index=False)
    flagged = s[s.flag != ""]
    for f in ("flagged.geojson", "flagged_glint.geojson"):
        (d / f).unlink(missing_ok=True)
    if not flagged.empty:
        polys, glints = [], []
        for r in flagged.itertuples():
            props = {"pid": r.pid, "src_id": r.src_id, "flag": r.flag,
                     "area_m2": r.area_m2, "glint_m2": r.glint_m2,
                     "glint_outside_m2": r.glint_outside_m2, "ratio": r.ratio,
                     "glint_days": ",".join(r.glint_days or [])}
            if r.outside_geometry:
                glints.append({**props, "geometry": shape(r.outside_geometry)})
            polys.append({**props, "geometry": shape(r.geometry)})
        if glints:
            gpd.GeoDataFrame(glints, crs=4326).to_file(d / "flagged_glint.geojson",
                                                       driver="GeoJSON")
        gpd.GeoDataFrame(polys, crs=4326).to_file(d / "flagged.geojson", driver="GeoJSON")
    n = s.status.value_counts()
    print(f"{a.name}: {len(s)} checked ({', '.join(f'{v} {k}' for k, v in n.items())}); "
          f"{int((s.flag == 'larger').sum())} flagged, "
          f"{int((s.flag == 'larger_one_date').sum())} on one date only -> {d}/summary.csv")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--survey", help="a glint pose survey under data/glint/ (its spike dates)")
    src.add_argument("--aoi", help="an AOI: its OSM solar polygons, scenes ranked by pose")
    r.add_argument("--name", default=None, help="results under data/glint/extent/<name>/")
    r.add_argument("--polygons", type=Path, default=None,
                   help="--aoi: solar polygons (default data/labels/<aoi>_overpass_solar.parquet)")
    r.add_argument("--reference", type=Path, default=None,
                   help="--survey: the OSM pull it drew from, so mapped neighbours count")
    r.add_argument("--min-spikes", type=int, default=2)
    r.add_argument("--min-area-m2", type=float, default=5000.0)
    r.add_argument("--scenes", type=int, default=16)
    r.add_argument("--n-base", type=int, default=6)
    r.add_argument("--start", default=None)
    r.add_argument("--end", default=None)
    r.add_argument("--max-targets", type=int, default=100)
    r.add_argument("--order", choices=("largest", "random"), default="largest")
    r.add_argument("--seed", type=int, default=20261204)
    r.add_argument("--margin-m", type=float, default=200.0)
    r.add_argument("--max-px", type=int, default=500)
    r.add_argument("--edge-m", type=float, default=20.0,
                   help="glint this close to mapped solar counts as on it")
    r.add_argument("--workers", type=int, default=3, help="targets side by side")
    r.add_argument("--read-workers", type=int, default=3, help="scene reads per target")
    r.add_argument("--ignore-busy", action="store_true")
    r.add_argument("--force", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("--name", required=True)
    for q in (r, p):
        q.add_argument("--ratio", type=float, default=1.5)
        q.add_argument("--min-outside-m2", type=float, default=2000.0)
        q.add_argument("--null-factor", type=float, default=5.0)
        q.add_argument("--min-dates", type=int, default=2)
    a = ap.parse_args()
    return cmd_run(a) if a.cmd == "run" else cmd_report(a)


if __name__ == "__main__":
    raise SystemExit(main())

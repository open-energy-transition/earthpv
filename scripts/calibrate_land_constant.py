"""Measure the ground-mount land constant (kW per m2 of site) from capacity-tagged OSM plants.

`capacity_calibration.DEFAULT_KWP_PER_M2_LAND` (0.05) rests on two Pakistani plants. A country
with many mapped plants can measure its own: every `power=plant` outline whose
`plant:output:electricity` is tagged gives capacity per m2 of exactly the kind of outline the
atlas converts. Two constants come out, because Best converts two kinds of area:

  * **per m2 of mapped site outline**, which converts the hand-mapped layer (Verified);
  * **per m2 the model lights up** (probability >= the postprocess threshold, inside the
    outline and within `--bleed-m` of it), which converts a model outline, i.e. every unmapped
    park Best prices from the model.

    python scripts/calibrate_land_constant.py fetch --aoi india     # tags only, one query
    python scripts/calibrate_land_constant.py analyze --aoi india

Rules, each because the alternative biases the constant:
  * **Outermost tagged plants only.** A park outline tagged with its total and its sub-plants
    tagged with theirs would count the capacity twice; the atlas counts the outer outline.
  * **Built only.** Outlines of 50,000 m2 and up must pass the ground screen the atlas uses
    (imaged >= 0.9 and detected >= 0.5); a planned zone (Khavda's outlines) or a park under
    construction would read as a thinly packed site. Smaller outlines have no screen.
  * **Plausible only.** 0.005 to 0.25 kW/m2: below is a zone or a tag for one phase of many,
    above is denser than modules laid flat.
  * **Units as tagged.** "MWp"/"DC" marks DC and "ac" AC; a plain "MW" is reported apart, since
    Indian utility capacity is mostly quoted AC.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

UNIT_KW = {"w": 1e-3, "kw": 1.0, "mw": 1e3, "gw": 1e6}
_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*([kmg]?w)(p|e)?\s*(ac|dc|p)?", re.I)


def parse_capacity(s: str | None) -> tuple[float | None, str]:
    """kW and its basis ('dc', 'ac', 'plain', 'unitless') from an OSM capacity tag."""
    if not s or not isinstance(s, str):
        return None, ""
    t = s.strip().lower().replace("mwac", "mw ac").replace("mwdc", "mw dc")
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)  # "2,245 MW" is thousands, "1,5 MW" a decimal
    m = _NUM.search(t)
    if m:
        kw = float(m.group(1).replace(",", ".")) * UNIT_KW[m.group(2).lower()]
        tail = t[m.end(2):m.end(2) + 4]
        basis = "dc" if (m.group(3) or "").lower() == "p" or "dc" in tail or "p" == (m.group(4) or "") else (
            "ac" if "ac" in tail else "plain")
        return kw, basis
    try:
        return float(t.replace(",", ".")) * 1e3, "unitless"   # a bare number is read as MW
    except ValueError:
        return None, ""


def cmd_fetch(a) -> int:
    from earthpv.overpass import _run_query

    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi

    _, cfg = resolve_aoi(a.aoi, Settings.load())
    iso2 = (cfg.get("division") or {}).get("country")
    q = f"""[out:json][timeout:600];
area["ISO3166-1"="{iso2}"][admin_level=2]->.a;
( nwr["power"="plant"]["plant:output:electricity"](area.a);
  nwr["power"="generator"]["generator:source"="solar"]["generator:output:electricity"](area.a); );
out tags;"""
    els = _run_query(q, 600).get("elements", [])
    out = REPO / "results" / f"{a.aoi}_land_constant"
    out.mkdir(parents=True, exist_ok=True)
    (out / "capacity_tags_overpass.json").write_text(json.dumps(els))
    print(f"{len(els)} capacity-tagged elements in {iso2} -> {out / 'capacity_tags_overpass.json'}")
    return 0


def _lit_area(geom, prob_dir: Path, origin, threshold: float, bleed_m: float) -> tuple[float, float]:
    """Model-lit area (m2) inside the outline and within `bleed_m` of it, over every cell
    raster the outline touches, each cropped to its own cell so cells never double-count."""
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from shapely.ops import transform
    from pyproj import Transformer

    from earthpv.density import CELL_DEG, _canonical_window
    from rasterio.windows import transform as window_transform

    w, s, e, n = geom.buffer(bleed_m / 111_000 * 1.5).bounds
    ox, oy = origin
    inside = near = 0.0
    for i in range(int((w - ox) // CELL_DEG), int((e - ox) // CELL_DEG) + 1):
        for j in range(int((s - oy) // CELL_DEG), int((n - oy) // CELL_DEG) + 1):
            f = prob_dir / f"{i:04d}_{j:04d}.tif"
            if not f.exists():
                continue
            with rasterio.open(f) as src:
                win = _canonical_window(src, ox + i * CELL_DEG, oy + j * CELL_DEG)
                prob = src.read(1, window=win).astype("float32") / 255.0
                tf = window_transform(win, src.transform)
                tr = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
                g = transform(lambda x, y, z=None: tr.transform(x, y), geom)
                px = abs(tf.a * tf.e)
                lit = prob >= threshold
                for buf, acc in ((0.0, "inside"), (bleed_m, "near")):
                    gg = g.buffer(buf) if buf else g
                    m = geometry_mask([gg], out_shape=prob.shape, transform=tf, invert=True)
                    v = float((lit & m).sum()) * px
                    if acc == "inside":
                        inside += v
                    else:
                        near += v
    return inside, near


def cmd_analyze(a) -> int:
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import shapely

    from earthpv import capacity_calibration as cc
    from earthpv.config import Settings
    from earthpv.density import _grid_origin
    from earthpv.labels import geodesic_area_m2

    out = REPO / "results" / f"{a.aoi}_land_constant"
    els = json.loads((out / "capacity_tags_overpass.json").read_text())
    rows = []
    for el in els:
        t = el.get("tags", {})
        if t.get("power") != "plant" or t.get("plant:source") != "solar":
            continue
        if "thermal" in (t.get("plant:method", "") + t.get("generator:method", "")).lower():
            continue
        kw, basis = parse_capacity(t.get("plant:output:electricity"))
        if kw:
            rows.append({"id": f"osm-{el['type']}/{el['id']}", "kw": kw, "basis": basis,
                         "tag": t.get("plant:output:electricity"), "name": t.get("name"),
                         "operator": t.get("operator"), "start_date": t.get("start_date")})
    tags = pd.DataFrame(rows)
    lab = gpd.read_parquet(REPO / f"data/labels/{a.aoi}_overpass_solar.parquet")
    lab = lab[lab.geom_type.isin(["Polygon", "MultiPolygon"])]
    sites = lab.merge(tags, on="id", how="inner")
    sites["area_m2"] = [geodesic_area_m2(g) for g in sites.geometry]
    # Outermost tagged plants: drop one lying mostly (>= 90%) inside another tagged plant.
    g = shapely.make_valid(sites.geometry.to_numpy())
    tree = shapely.STRtree(g)
    inner = np.zeros(len(sites), bool)
    for i, j in zip(*tree.query(g, predicate="intersects")):
        if i != j and sites.area_m2.iat[j] > sites.area_m2.iat[i]:
            if shapely.area(shapely.intersection(g[i], g[j])) >= 0.9 * shapely.area(g[i]):
                inner[i] = True
    sites["nested"] = inner
    scr_p = REPO / f"results/{a.aoi}_osm_ground_screen/screen_full.csv"
    scr = pd.read_csv(scr_p).drop_duplicates("id").set_index("id") if scr_p.exists() else None
    if scr is not None:
        sites["imaged_frac"] = sites.id.map(scr.imaged_frac)
        sites["det_frac"] = sites.id.map(scr.det_frac)
    big = sites.area_m2 >= 50_000
    built = ~big | ((sites.imaged_frac >= 0.9) & (sites.det_frac >= 0.5))
    sites["built"] = built
    sites["kw_per_m2"] = sites.kw / sites.area_m2
    sites["plausible"] = sites.kw_per_m2.between(0.005, 0.25)

    s = Settings.load()
    origin = _grid_origin(a.aoi, s.aois[a.aoi], s)
    prob_dir = REPO / f"data/predictions/{a.aoi}/prob"
    use = sites[~sites.nested & sites.built & sites.plausible & big].copy()
    lit = [_lit_area(gm, prob_dir, origin, a.threshold, a.bleed_m) for gm in use.geometry]
    use["lit_inside_m2"] = [x[0] for x in lit]
    use["lit_near_m2"] = [x[1] for x in lit]
    sites = sites.merge(use[["id", "lit_inside_m2", "lit_near_m2"]], on="id", how="left")
    sites.drop(columns="geometry").to_csv(out / "sites.csv", index=False)

    def stats(d, area_col="area_m2"):
        if d.empty:
            return {"n": 0}
        r = d.kw / d[area_col]
        boot = np.random.default_rng(20261029)
        bw = [d.kw.iloc[ix].sum() / d[area_col].iloc[ix].sum()
              for ix in (boot.integers(0, len(d), len(d)) for _ in range(2000))]
        return {"n": int(len(d)), "mw": round(float(d.kw.sum() / 1e3), 1),
                "km2": round(float(d[area_col].sum() / 1e6), 2),
                "pooled_kw_per_m2": round(float(d.kw.sum() / d[area_col].sum()), 4),
                "pooled_ci90": [round(float(x), 4) for x in np.percentile(bw, [5, 95])],
                "median": round(float(r.median()), 4),
                "iqr": [round(float(r.quantile(0.25)), 4), round(float(r.quantile(0.75)), 4)]}

    core = sites[~sites.nested & sites.built & sites.plausible]
    summary = {
        "aoi": a.aoi, "tagged_plants": int(len(tags)), "with_outline": int(len(sites)),
        "outermost": int((~sites.nested).sum()), "built": int((~sites.nested & sites.built).sum()),
        "used": int(len(core)), "assumed_constant": cc.DEFAULT_KWP_PER_M2_LAND,
        "site_outline": stats(core),
        "site_outline_by_size": {lab_: stats(core[core.area_m2.between(lo, hi, inclusive="left")])
                                 for lab_, lo, hi in (("<0.05 km2", 0, 5e4), ("0.05-0.5 km2", 5e4, 5e5),
                                                      ("0.5-5 km2", 5e5, 5e6), (">5 km2", 5e6, 1e12))},
        "site_outline_by_basis": {b: stats(core[core.basis == b]) for b in ("dc", "ac", "plain", "unitless")},
        "model_lit_near": stats(use[use.lit_near_m2 > 0], "lit_near_m2"),
        "model_lit_inside": stats(use[use.lit_inside_m2 > 0], "lit_inside_m2"),
        "lit_near_over_outline": round(float(use.lit_near_m2.sum() / use.area_m2.sum()), 3),
        "threshold": a.threshold, "bleed_m": a.bleed_m,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fetch", "analyze"):
        p = sub.add_parser(name)
        p.add_argument("--aoi", required=True)
    an = sub.choices["analyze"]
    an.add_argument("--threshold", type=float, default=0.3, help="postprocess's threshold")
    an.add_argument("--bleed-m", type=float, default=100.0,
                    help="lit pixels this close to the outline count as the model's outline")
    a = ap.parse_args()
    return cmd_fetch(a) if a.cmd == "fetch" else cmd_analyze(a)


if __name__ == "__main__":
    raise SystemExit(main())

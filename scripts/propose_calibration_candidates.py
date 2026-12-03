#!/usr/bin/env python
"""Propose calibration-area candidates for a country by stratified random sampling.

Until now every candidate was picked by hand (Pakistan's Boxes 18 and 19), which is how the
two failure modes `docs/calibration-mapping-protocol.md` lists under "Quadrat selection"
kept happening: selection bias ("do not choose a box because you can see solar there" is a
rule a human has to keep obeying) and wasted mapping (six Pakistani boxes drawn or fully
swept before anyone found their imagery predated the composite). This does the protocol's
own recipe, in its order, with no human choice anywhere in it:

1. **Strata from the country's own density grid.** `data/predictions/<aoi>/density/
   grid.geoparquet` (`n_buildings`, `bldg_density_km2` per 0.1 deg cell) is cut into
   `--strata` bands holding equal shares of the country's BUILDINGS, so the bands follow
   the population the published estimate is applied to. Eight bands of one candidate,
   not four of two: a building-weighted draw lands near a band's dense end, and four bands
   left Egypt's sparsest pair at 235 and 326 bldg/km2 against a 5th percentile of 79.
2. **Cells drawn at random within each band**, weighted by building count, from a seed
   recorded on every candidate. Spread is enforced, not chosen: a new candidate keeps
   `--min-spacing-km` from every other one and from every registered quadrat, and prefers
   a province no candidate has used yet.
3. **The box is placed on the buildings, not on the cell centroid.** A cell centroid is a
   coarse pointer (Box 18's three quadrats measured 895/237/146 bldg/km2 against source
   cells of 549/250/150). Every `--side-m` window inside the cell is counted from VIDA
   footprints, and one whose OWN density is within 25% of the cell's is drawn at random.
   That is what makes the box represent its stratum, and the box's own density is what
   `density.CALIBRATED_BLDG_DENSITY_BY_AOI` will later be fitted from. Cells denser than
   600 bldg/km2 get 1 km boxes (the protocol's dense-urban size), the rest 2 km.
4. **The imagery gate, before anyone maps.** Esri World Imagery's own metadata service (the
   one iD reads for its "imagery date" panel) is asked for the capture date at the centre
   and the four corners; the OLDEST must be no more than `--max-imagery-lag-months` before
   the AOI's `compose_window` start in `configs/aoi.yaml`. A box that fails is recorded in
   `screened_out.csv` with the date and the next draw from the same band takes its place.

Output: `data/labels/<aoi>/candidate_quadrats/<stem>_candidate.geojson` (Pakistan:
`data/labels/candidate_quadrats/`), the layout `scripts/publish_calibration_areas.py` reads;
run `pixi run calib-publish` afterwards and every atlas shows them as hollow diamonds.
**Do not re-run with another seed to get nicer-looking boxes**: that reintroduces exactly
the hand-picking this replaces. Re-running with the same seed reproduces the same draw.

`scripts/heatmap_quadrat_candidates.py` is not this: it ranks boxes by OSM-mapped PV per
building, which is the selection bias the protocol warns about, and needs a PV pull.

**`--farmland`: farm calibration areas for the ground-PV detector (`groundclf`).**
The building strata above describe where ROOFS are, which is the wrong frame for small
ground arrays beside fields: in Yemen's 'Amran test ground only 6.6% of mapped array area
lies on a building footprint (2026-10-23). This mode runs the same recipe on farmland:

1. **Strata from cropland.** ESA WorldCover's cropland share of every density-grid cell
   (`worldcover.cell_cropland`, cached in `data/cells_cache/<aoi>_cropland.parquet`), cut
   into `--strata` bands holding equal shares of the country's cropland AREA. Cells under
   `--farm-min-crop` cropland hold no farm to sample. Only density-grid cells are drawn
   from, i.e. cells the country's compose imaged, because the detector cannot score
   anything else.
2. **Cells drawn cropland-weighted** within each band, same spacing and province spread.
3. **The box is placed on the farmland**: every `--farm-side-m` window (3 km by default:
   farm PV is sparse, 'Amran held about 2 arrays per km2) is counted from WorldCover at
   100 m, and one whose own cropland share is within 25% of the cell's is drawn at random.
4. **The same imagery gate.**

**`--wave 2`: more boxes in the same strata, once the first wave is mapped** (2026-12-03).
One box per band gives a level but no measure of its own spread, and in Yemen one sparse box
(Huth s1, 81 buildings) carried about 84% of the national design figure. A later wave keeps
the earlier waves' files, refuses if the grid's band edges have moved since (the waves must
pool into one stratified sample), keeps clear of every earlier box, draws from its own seed
(from the AOI name and the wave number) and names its boxes `<place>_s<k>w<n>`.
`--per-stratum` takes one count per band, so a wave can go where the variance is:
`--wave 2 --per-stratum 4,2,1,1,1,1,1,1`. The allocation is chosen before the draw, from
what the earlier wave measured, never after seeing where the boxes land.

**`--towns`: town boxes at random, for the level** (2026-10-31). A building drawn at random
from every building in the density grid, the 1 km box centred on it kept if it reaches the
`--pv-rich` town floor (800 bldg/km2), no overlap, the same imagery gate: towns in
proportion to their buildings, with no classifier score and no look for solar anywhere in
the draw. Written as `<place>_t<k>_calib_1km`; `calib-publish` ranks them first, in draw
order, so a partly mapped set is still a random sample.

**`--bright`: town boxes where roofs are brighter than in any calibration area**
(2026-11-05). Purposive, like `--false-alarm`: roofclf over-credits roofs that are bright in
NIR and SWIR, and most of the national exposure sits in bright towns no calibration area
covers. `scripts/roofclf_bright_screen.py` measures every in-domain building's NIR+SWIR with the
scoring's own feature code; this mode keeps the 1 km town windows whose median roof is brighter
than every calibration area's, ranks them by the classifier's score mass on roofs beyond the
calibration 99th percentile, and draws `--n-bright` (one per province first) through the same
imagery gate. Written as `<place>_br<k>_calib_1km`. Chosen on brightness, never on solar.

Farm boxes are written as `<place>_f<k>_farm_calib_<side>_candidate.geojson`, register with
`new_calibration_quadrat.py --farm`, and are invisible to the rooftop roofclf
(`roofclf.FARM_QUADRAT_INFIX`). Map ALL solar in a farm box, ground and rooftop, tracing
panels rather than enclosures.

    pixi run calib-candidates -- --aoi zambia --dry-run
    pixi run calib-candidates -- --bronze                  # every Bronze atlas
    pixi run calib-candidates -- --aoi india --replace     # redraw a country's candidates
    pixi run calib-candidates -- --aoi yemen --farmland    # farm boxes for groundclf
    pixi run calib-candidates -- --aoi yemen --false-alarm ghayl_bawazir_pv1 \\
        --score-dir data/roofclf_transfer/yemen_pk/prob    # where roofclf is wrong
    pixi run calib-candidates -- --aoi yemen --towns --dry-run   # towns at random, no PV signal
    pixi run calib-candidates -- --aoi yemen --wave 2 --per-stratum 4,2,1,1,1,1,1,1
    pixi run calib-candidates -- --aoi pakistan --bright --window-start 2025-11-01 --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import zlib
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from new_calibration_quadrat import GEOD, geodesic_square  # noqa: E402

from earthpv.config import Settings  # noqa: E402

LABELS = Path("data/labels")
FLAT_AOI = "pakistan"               # see atlas.calib_boundary_path
PAGES = Path("docs/assets/interactive")
ESRI_METADATA = ("https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/"
                 "MapServer/4/query")
ESRI_ZOOM = 18                       # the level a mapper traces panels at
MIN_BOX_BUILDINGS = 25               # below this there is nothing to calibrate against
OWN_DENSITY_TOL = 1.25               # a box's own density within x/÷ this of its cell's
MAX_ATTEMPTS = 120                   # draws per band before it is reported short
# Above this a 2 km box holds over 2,400 buildings, a long sweep; such cells get the
# protocol's dense-urban 1 km box instead (--dense-side-m).
DENSE_BLDG_KM2 = 600.0
SELECTION = "stratified random by building density"
# --priority: the purposive "start here" boxes. Selected on buildings alone, never on solar.
PRIORITY_SELECTION = "purposive: dense cells, most large-roof area"
LARGE_ROOF_M2 = 1000.0               # a footprint this big is commercial or industrial
PRIORITY_STRATA = 2                  # the densest 2 of --strata bands: a quarter of buildings
PRIORITY_CELLS = 40                  # cells scanned per ranking (roof cover, mean footprint)
CAND_SPACING_KM = 5.0                # from an existing candidate; quadrats keep --min-spacing-km
# --pv-rich: purposive boxes where a roofclf scoring puts the most likely-PV household roofs.
# Selected ON a PV signal, unlike every other mode: they add positives to the ranking fit.
PV_RICH_SELECTION = "purposive: most roofs a PV classifier scores as likely"
PV_RICH_MAX_ROOF_M2 = 400.0          # household roofs: the population roofclf prices below the floor
PV_RICH_TOP_SHARE = 0.05             # "likely" = the national top 5% of those roofs' scores
PV_RICH_CELLS = 60                   # cells scanned, by likely-PV roof count
# Towns only. Pakistan's model scored Yemen's rural stone and mud houses at p > 0.9: of the
# 24 best windows drawn without a floor (2026-10-28), the eleven below 820 bldg/km2 showed no
# panel on their nine top-scored roofs at Esri z18, and every window with panels was a town.
PV_RICH_MIN_DENSITY = 800.0          # the window's own VIDA buildings per km2
# A reviewer's verdict on a drawn window (`pv_rich_review.csv` beside the candidates): a
# window within this distance of a `no_pv` row is never drawn again. Town-sized, because the
# cause is the town's roofs: Ghayl Bawazir's shells came back 3 km from the first two windows.
PV_RICH_REVIEW_KM = 5.0
# --false-alarm: the other side of the level. A window the review marked `no_pv`, where the
# classifier's high scores sit on roofs without solar (roofless shells, stone hamlets). The
# atlas tells it from a PV-rich box by "saw no solar", never by "PV classifier".
FALSE_ALARM_SELECTION = "purposive: high classifier scores where a reviewer saw no solar"
# --towns: town boxes drawn at random, for the level. PV-rich and false-alarm boxes are chosen
# on a classifier's scores, so their share of roofs with solar runs high or low by design, and
# Yemen's four PV-rich towns priced each other at a ratio a town without solar breaks
# (Ghayl Bawazir, 2026-10-31). These see no score and no imagery of solar: a building drawn at
# random from the whole grid, kept if the box around it reaches the --pv-rich town floor.
TOWN_SELECTION = "random town boxes by building"
TOWN_MAX_DRAWS = 600                 # buildings drawn before the mode reports itself short
# --bright: purposive town boxes where roofs are brighter in NIR/SWIR (mean of B08, B8A, B11,
# B12) than in any calibration area. roofclf over-credits such roofs (leave-one-quadrat-out the
# brightest 5% of calibration roofs are priced at 2.6x their mapped PV area below 400 m2 and
# 5.1x above, 2026-11-05), and 83% of national roofs beyond the calibration p99 stand in
# neighbourhoods brighter than nearly every calibration neighbourhood, so the calibration set
# cannot see the landscape where most of that exposure is. Ranked on the national screen
# (`scripts/roofclf_bright_screen.py`): selected on roof brightness and the classifier's score
# mass on those roofs, never on solar seen.
BRIGHT_SELECTION = "purposive: roofs brighter in NIR/SWIR than in any calibration area"
BRIGHT_SCREEN = Path("data/roofclf_bright_screen")
# --farmland: boxes for the ground-PV detector, stratified by cropland instead of buildings.
FARM_SELECTION = "stratified random by cropland area"
OWN_CROP_TOL = 1.25                  # a box's own cropland share within x/÷ this of its cell's
MIN_WINDOW_COVER = 0.8               # of the cell's best-covered window: no half-sea boxes
# Locations someone looked at and rejected (`new_calibration_quadrat.py --reject`).
REJECT_REGISTER = Path("results/calibration_rejected_regions.csv")


def grid_path(aoi: str) -> Path:
    """The AOI's density grid: `data/predictions/<aoi>/` first, else the one other
    `data/predictions_*/<aoi>/` run that has one (Nigeria's lives under
    `predictions_v5_nigeria/`). Several candidates is an error, not a guess."""
    main = Path(f"data/predictions/{aoi}/density/grid.geoparquet")
    if main.exists():
        return main
    found = sorted(Path("data").glob(f"predictions_*/{aoi}/density/grid.geoparquet"))
    if len(found) == 1:
        return found[0]
    raise SystemExit(f"{aoi}: no unique density grid ({[str(p) for p in found] or 'none'}); "
                     "pass --grid")


def bronze_aois() -> list[str]:
    """AOIs whose published atlas carries the Bronze calibration badge."""
    out = []
    for p in sorted(PAGES.glob("*evidence_atlas.html")):
        m = re.match(r"(.+?)_(?:pv_)?evidence_atlas\.html$", p.name)
        if m and 'class="vscore-tier">Bronze<' in p.read_text():
            out.append(m.group(1))
    return out


def stratum_counts(args) -> list[int]:
    """`--per-stratum`: one count for every band, or a comma list with one per band,
    sparsest first (`4,2,1,1,1,1,1,1`)."""
    vals = [int(x) for x in str(args.per_stratum).split(",")]
    if len(vals) == 1:
        vals = vals * args.strata
    if len(vals) != args.strata or min(vals) < 0:
        raise SystemExit(f"--per-stratum {args.per_stratum}: give one count, or {args.strata} "
                         "(one per stratum), none negative")
    return vals


def wave_of(props: dict) -> int:
    """The draw a sampled candidate came from: `wave <n>` in its selection, else 1."""
    m = re.search(r"\bwave (\d+)\b", str(props.get("selection", "")))
    return int(m.group(1)) if m else 1


def strata_edges(cells: pd.DataFrame, k: int, value: str = "bldg_density_km2",
                 weight: str = "n_buildings") -> np.ndarray:
    """`value` edges cutting the cells into `k` bands of equal `weight` share (building
    density by building count by default; cropland share by cropland area for farms)."""
    c = cells.sort_values(value)
    share = c[weight].cumsum() / c[weight].sum()
    inner = [float(c[value][share >= i / k].iloc[0]) for i in range(1, k)]
    return np.array([0.0, *inner, float("inf")])


def cropland_table(aoi: str, grid: pd.DataFrame) -> pd.DataFrame:
    """WorldCover cropland share per density-grid cell, cached per AOI. Recomputed when the
    grid has cells the cache lacks (a widened compose), never silently partial."""
    from earthpv.worldcover import cell_cropland

    cache = Path("data/cells_cache") / f"{aoi}_cropland.parquet"
    if cache.exists():
        got = pd.read_parquet(cache)
        if set(grid["cell"]) <= set(got["cell"]):
            return got
    print(f"  {aoi}: cropland share of {len(grid)} cells from ESA WorldCover (one read per tile)")
    got = cell_cropland(grid[["cell", "lon0", "lat0"]])
    cache.parent.mkdir(parents=True, exist_ok=True)
    got.to_parquet(cache)
    return got


SLUG_LETTERS = str.maketrans({"ı": "i", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d",
                              "Đ": "D", "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE"})


def slug(text: str) -> str:
    """A stem-safe place name, without the admin-type words ("Province de Nador" -> nador)."""
    # Letters NFKD does not decompose would vanish (Turkish dotless i made "Ayvalık" ayvalk).
    t = str(text).translate(SLUG_LETTERS)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")
    admin = r"(province|prefecture|governorate|district|municipality|city|markz|wilaya)"
    s = re.sub(rf"^{admin}(_(de|du|of|d))?_", "", s)
    s = re.sub(rf"_{admin}$", "", s)
    return s or "area"


def esri_capture(lon: float, lat: float, retries: int = 3) -> dict | None:
    """Esri World Imagery metadata at a point, for the layer serving `ESRI_ZOOM`."""
    q = urllib.parse.urlencode({
        "returnGeometry": "false", "geometry": f"{lon},{lat}", "inSR": 4326,
        "geometryType": "esriGeometryPoint", "f": "json",
        "outFields": "SRC_DATE2,SRC_RES,NICE_NAME,MinMapLevel,MaxMapLevel"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(f"{ESRI_METADATA}?{q}", timeout=30) as r:
                feats = json.load(r).get("features", [])
            for f in feats:
                a = f["attributes"]
                if a.get("MinMapLevel", 99) <= ESRI_ZOOM <= a.get("MaxMapLevel", -1) and a.get("SRC_DATE2"):
                    return {"date": datetime.fromtimestamp(a["SRC_DATE2"] / 1000, timezone.utc).date(),
                            "res_m": a.get("SRC_RES"), "name": a.get("NICE_NAME") or ""}
            return None
        except Exception:  # noqa: BLE001 -- network hiccup; retried, then reported as unknown
            time.sleep(2 * (attempt + 1))
    return None


def imagery_gate(poly, earliest: date) -> tuple[bool, dict]:
    """The oldest Esri capture date over the box's centre and corners, against `earliest`."""
    w, s, e, n = poly.bounds
    pts = [((w + e) / 2, (s + n) / 2), (w, s), (w, n), (e, s), (e, n)]
    caps = [esri_capture(x, y) for x, y in pts]
    if any(c is None for c in caps):
        return False, {"reason": "no Esri imagery date at zoom 18 for part of the box"}
    old = min(caps, key=lambda c: c["date"])
    info = {"imagery_date": old["date"].isoformat(), "imagery_res_m": round(float(old["res_m"]), 2),
            "imagery_layer": f"Esri World Imagery ({old['name']})" if old["name"] else "Esri World Imagery"}
    if old["date"] < earliest:
        info["reason"] = f"Esri imagery from {old['date']} predates {earliest}"
        return False, info
    return True, info


def window_densities(lon: np.ndarray, lat: np.ndarray, cell: pd.Series, side_m: float,
                     weights: tuple = ()):
    """(centre lon, centre lat, n buildings, *sum of each of `weights`) for every `side_m`
    window inside the cell, on a quarter-side step, counted with a summed-area table over
    a 100 m raster."""
    lat_c = cell.lat0 + 0.05
    m_lat = 111_132.954 - 559.822 * math.cos(2 * math.radians(lat_c))
    m_lon = 111_412.84 * math.cos(math.radians(lat_c))
    res_y, res_x = 100.0 / m_lat, 100.0 / m_lon
    nx, ny = int(math.ceil(0.1 / res_x)), int(math.ceil(0.1 / res_y))
    rng = [[cell.lon0, cell.lon0 + nx * res_x], [cell.lat0, cell.lat0 + ny * res_y]]
    sats = []
    for w in (None, *weights):
        hist, _, _ = np.histogram2d(lon, lat, bins=[nx, ny], range=rng, weights=w)
        sat = np.zeros((nx + 1, ny + 1))
        sat[1:, 1:] = hist.cumsum(0).cumsum(1)
        sats.append(sat)
    wx, wy = int(round(side_m / 100)), int(round(side_m / 100))
    step = max(1, wx // 4)
    out = []
    for i in range(0, nx - wx + 1, step):
        for j in range(0, ny - wy + 1, step):
            sums = [s[i + wx, j + wy] - s[i, j + wy] - s[i + wx, j] + s[i, j] for s in sats]
            out.append((cell.lon0 + (i + wx / 2) * res_x, cell.lat0 + (j + wy / 2) * res_y, *sums))
    return np.array(out)


# geoBoundaries' Namibian ADM2 names do not match their outlines (Rosh Pinah falls in
# "Omuthiyagwipundi", Oshakati in "Otjinene"; checked 2026-10-29), so a box there is named
# after its region alone. Its ADM1 regions are correct.
NO_DISTRICT_NAMES = {"namibia"}


class Admin:
    """District / region names from the density stage's own admin parquet files."""

    def __init__(self, aoi: str):
        import geopandas as gpd

        self.layers = []
        for kind in ("districts", "regions"):
            p = LABELS / f"{aoi}_{kind}.parquet"
            ok = p.exists() and not (kind == "districts" and aoi in NO_DISTRICT_NAMES)
            self.layers.append(gpd.read_parquet(p).to_crs(4326) if ok else None)

    def lookup(self, lon: float, lat: float) -> tuple[str | None, str | None]:
        """(district, region) containing the point, else the nearest within ~5 km: the
        simplified admin outlines miss the coast (94 South African cells hold 768k
        buildings with their centre outside every province)."""
        import warnings

        from shapely.geometry import Point

        pt, out = Point(lon, lat), []
        for g in self.layers:
            if g is None:
                out.append(None)
                continue
            hit = g[g.contains(pt)]
            if hit.empty:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")   # degrees, deliberately: a rough 5 km
                    d = g.distance(pt)
                hit = g.loc[[d.idxmin()]] if d.min() < 0.05 else hit
            # Whitespace collapsed: one Vietnamese province name carries a trailing tab.
            out.append(" ".join(str(hit.iloc[0]["name"]).split()) if len(hit) else None)
        return out[0], out[1]


def rejected_rows() -> list[dict]:
    """The rejection register `new_calibration_quadrat.py --reject` writes (every AOI)."""
    if not REJECT_REGISTER.exists():
        return []
    with REJECT_REGISTER.open(newline="") as fh:
        return [r for r in csv.DictReader(fh) if r.get("name")]


def existing_boxes(home: Path) -> list:
    """Every registered quadrat of this AOI, plus every rejected location: the overlap/
    spacing reference. A rejected box is kept `--min-spacing-km` away like a registered one,
    so a redraw moves to another area instead of landing beside it (or, for the
    deterministic `--priority` draw, on it again). The register has no AOI column; another
    country's rejections are simply too far away to matter."""
    from earthpv.roofclf import load_boundary

    boxes = [load_boundary(p) for p in sorted(home.glob("*_calib_*_boundary.geojson"))]
    return boxes + [geodesic_square(float(r["center_lat"]), float(r["center_lon"]),
                                    math.sqrt(float(r["size_km2"])) * 1000.0)
                    for r in rejected_rows()]


def gate_setup(aoi: str, args) -> tuple[dict, str, str | None, date, date]:
    """(AOI config, ISO3, country name, composite window start, oldest acceptable imagery).

    Pakistan predates `division.iso3` and `compose_window`: the ISO2 map in
    `buildings._iso3_for` covers the first, `--window-start` the second (its composites carry
    no window tag, see the flag's help)."""
    from earthpv.buildings import _iso3_for

    cfg = Settings.load().aois.get(aoi) or {}
    iso3, country = _iso3_for(cfg), (cfg.get("division") or {}).get("name")
    start = (cfg.get("compose_window") or [args.window_start])[0]
    if not iso3 or not start:
        raise SystemExit(f"{aoi}: configs/aoi.yaml needs division.iso3 and compose_window "
                         "(or pass --window-start)")
    win0 = date.fromisoformat(start)
    months = win0.year * 12 + win0.month - 1 - args.max_imagery_lag_months
    return cfg, iso3, country, win0, date(months // 12, months % 12 + 1, 1)


def propose(aoi: str, args) -> list[dict]:
    import duckdb
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points

    cfg, iso3, country, win0, earliest = gate_setup(aoi, args)

    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    wave, counts = args.wave, stratum_counts(args)
    sampled = {p: json.loads(p.read_text())["features"][0]["properties"]
               for p in sorted(out_dir.glob("*_candidate.geojson"))}
    sampled = {p: q for p, q in sampled.items() if SELECTION in q.get("selection", "")}
    auto = [p for p, q in sampled.items() if wave_of(q) == wave]
    if auto and not args.replace:
        print(f"{aoi}: {len(auto)} sampled candidates of wave {wave} already exist in {out_dir}; "
              "pass --replace to redraw them" + ("" if wave > 1 else ", or --wave 2 to add more"))
        return []

    grid = pd.read_parquet(args.grid or grid_path(aoi),
                           columns=["cell", "lon0", "lat0", "n_buildings", "bldg_density_km2"])
    grid = grid[grid["n_buildings"] >= MIN_BOX_BUILDINGS].reset_index(drop=True)
    edges = strata_edges(grid, args.strata)
    grid["stratum"] = np.searchsorted(edges, grid["bldg_density_km2"], side="right") - 1
    labels = [f"density stratum {k + 1} of {args.strata}: "
              + (f"{edges[k]:,.0f}-{edges[k + 1]:,.0f}" if math.isfinite(edges[k + 1])
                 else f">{edges[k]:,.0f}") + " bldg/km2 (cell)" for k in range(args.strata)]
    if wave > 1:
        # A later wave adds boxes to the SAME strata, or the waves do not pool into one
        # stratified sample. A grid rebuilt since (a widened compose) moves the edges.
        earlier = {q["stratum"] for p, q in sampled.items() if wave_of(q) < wave}
        if not earlier:
            raise SystemExit(f"{aoi}: --wave {wave} needs an earlier wave's sampled candidates "
                             f"in {out_dir}, whose strata it extends")
        if moved := sorted(earlier - set(labels)):
            raise SystemExit(f"{aoi}: the density grid's strata have moved since the earlier "
                             f"wave ({moved[0]!r} is no longer a band); pass --grid with the "
                             "grid that wave was drawn from")
    seed = args.seed if args.seed is not None else zlib.crc32(
        (aoi if wave == 1 else f"{aoi} wave {wave}").encode()) % 100_000
    rng = np.random.default_rng(seed)
    admin = Admin(aoi)
    taken = existing_boxes(home)
    # Other candidates (start-here boxes, hand-picked ones, an earlier wave's boxes) are never
    # overlapped: two boxes sharing ground would count the same installations twice once both
    # are mapped.
    from earthpv.roofclf import load_boundary

    others = [load_boundary(p) for p in sorted(out_dir.glob("*_candidate.geojson")) if p not in auto]
    # Stems in use: a later wave's box in the same district must not take an earlier one's name.
    in_use = ({p.name[: -len("_candidate.geojson")] for p in out_dir.glob("*_candidate.geojson")
               if p not in auto}
              | {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")})
    used_regions: set = set()
    picked, screened = [], []
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")  # India: 105k row groups per scan

    for k in range(args.strata):
        band = grid[grid["stratum"] == k]
        label = labels[k]
        got = 0
        for attempt in range(MAX_ATTEMPTS):
            if got == counts[k] or band.empty:
                break
            cell = band.iloc[rng.choice(len(band), p=band["n_buildings"] / band["n_buildings"].sum())]
            # Cheap rejections first, from the cell centre: a province already used is skipped
            # while there is room to spread (past half the attempts a band takes what it can
            # get rather than coming back short), a cell no window of which can keep the
            # spacing is skipped, and a cell whose centre imagery already fails the gate never
            # costs a footprint query.
            ccx, ccy = cell.lon0 + 0.05, cell.lat0 + 0.05
            _, region0 = admin.lookup(ccx, ccy)
            if region0 and region0 in used_regions and attempt < MAX_ATTEMPTS // 2:
                continue
            if any(GEOD.inv(ccx, ccy, b.centroid.x, b.centroid.y)[2] / 1000 < args.min_spacing_km - 8
                   for b in taken):
                continue
            cap = esri_capture(ccx, ccy)
            if cap is None or cap["date"] < earliest:
                screened.append({"aoi": aoi, "stratum": k + 1, "cell": cell.cell, "lat": round(ccy, 6),
                                 "lon": round(ccx, 6), "reason": "cell centre: " + (
                                     f"Esri imagery from {cap['date']} predates {earliest}" if cap
                                     else "no Esri imagery date at zoom 18"),
                                 "imagery_date": cap["date"].isoformat() if cap else "",
                                 "date_screened": date.today().isoformat()})
                continue
            side = args.dense_side_m if cell.bldg_density_km2 >= DENSE_BLDG_KM2 else args.side_m
            bbox = (cell.lon0, cell.lat0, cell.lon0 + 0.1, cell.lat0 + 0.1)
            pts = fetch_vida_building_points(bbox, iso3, con=con)
            if pts.empty:
                continue
            wins = window_densities(pts["lon"].to_numpy(), pts["lat"].to_numpy(), cell, side)
            if not len(wins):
                continue
            area_km2 = side * side / 1e6
            dens = wins[:, 2] / area_km2
            ok = (wins[:, 2] >= MIN_BOX_BUILDINGS) & (np.abs(np.log(np.maximum(dens, 1e-9) / cell.bldg_density_km2))
                                                      <= math.log(OWN_DENSITY_TOL))
            idx = np.flatnonzero(ok)
            if not len(idx):
                continue
            cx, cy, _ = wins[rng.choice(idx)]
            poly = geodesic_square(float(cy), float(cx), side)
            near = [GEOD.inv(cx, cy, b.centroid.x, b.centroid.y)[2] / 1000 for b in taken]
            if (any(d < args.min_spacing_km for d in near)
                    or any(b.intersects(poly) for b in taken + others)):
                continue
            district, region = admin.lookup(cx, cy)
            passed, img = imagery_gate(poly, earliest)
            if not passed:
                screened.append({"aoi": aoi, "stratum": k + 1, "cell": cell.cell, "lat": round(cy, 6),
                                 "lon": round(cx, 6), "reason": img["reason"],
                                 "imagery_date": img.get("imagery_date", ""),
                                 "date_screened": date.today().isoformat()})
                continue
            w, s, e, n = poly.bounds
            sel = pts[(pts.lon >= w) & (pts.lon <= e) & (pts.lat >= s) & (pts.lat <= n)]
            geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
            tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
            base = f"{slug(district or region or aoi)}_s{k + 1}" + (f"w{wave}" if wave > 1 else "")
            stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                        if f"{base}{x}_calib_{tag}" not in {c['stem'] for c in picked} | in_use)
            props = {
                "quadrat_id": stem,
                "stratum": label,
                **({"wave": wave} if wave > 1 else {}),
                "location": ", ".join(x for x in (district, region, country) if x),
                "province": region,
                "size_km2": round(geo_km2, 4),
                "center": f"[{cx:.6f} {cy:.6f}]",
                "shape": "square (geodesic)",
                "side_m": float(side),
                "source_grid_cell": cell.cell,
                "source_grid_density_bldg_km2": round(float(cell.bldg_density_km2), 2),
                "source_grid_n_buildings": int(cell.n_buildings),
                "own_n_buildings": int(len(sel)),
                "own_density_bldg_km2": round(len(sel) / geo_km2, 2),
                **img,
                "imagery_checked": True,
                "selection": f"{SELECTION}, " + (f"wave {wave}, " if wave > 1 else "") + f"seed {seed}",
                "note": ("Drawn by scripts/propose_calibration_candidates.py"
                         + (f" in wave {wave}, which adds boxes to the strata of the earlier "
                            "wave(s) and keeps clear of their boxes" if wave > 1 else "")
                         + f": a building-weighted "
                         f"random cell from {label}, then a {side / 1000:g} km window inside it "
                         f"whose own density ({len(sel) / geo_km2:,.0f} bldg/km2, VIDA) is within "
                         f"25% of the cell's ({cell.bldg_density_km2:,.0f}). Esri imagery here "
                         f"dates from {img['imagery_date']} (oldest of centre and corners), "
                         f"no older than {earliest} for a composite starting {win0}. Not "
                         "checked on the ground: confirm it is mappable before you start, and "
                         "do not move it toward visible solar."),
            }
            picked.append({"stem": stem, "k": k + 1, "props": props, "geometry": mapping(poly)})
            taken.append(poly)
            if region:
                used_regions.add(region)
            got += 1
        if got < counts[k]:
            print(f"  {aoi}: stratum {k + 1} short, {got} of {counts[k]} after {MAX_ATTEMPTS} draws")

    print(f"{aoi}: {len(picked)} candidates, {len(screened)} draws screened out on imagery "
          f"(seed {seed}, imagery no older than {earliest})")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<42} s{c['k']}  cell {p['source_grid_density_bldg_km2']:>8,.1f}"
              f"  box {p['own_density_bldg_km2']:>8,.1f} bldg/km2  {p['own_n_buildings']:>6} bldg"
              f"  Esri {p['imagery_date']} {p['imagery_res_m']} m  {p['location']}")
    if args.dry_run:
        return picked

    out_dir.mkdir(parents=True, exist_ok=True)
    for p in auto:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def propose_priority(aoi: str, args) -> list[dict]:
    """The `--n-priority` boxes a mapper should start with: dense, with the most roof in
    large buildings, where rooftop PV is most likely and a first area pays off fastest.

    Purposive, unlike `propose`, and recorded as such on every box: a sample of the
    country's densest, most industrial districts runs at a higher PV base rate than the
    country, which is what the per-density-stratum coverage ratio and `rate_ratio` exist to
    absorb (Pakistan's first quadrats were chosen the same way). What keeps it honest is
    what it is chosen ON: building footprints only. No solar layer, OSM or model, is read,
    so a box is never placed where solar is already visible. Deterministic: the best box
    by the rule, no seed.

    1. **Pool**: cells in the densest `PRIORITY_STRATA` of the `--strata` equal-building
       bands, i.e. where the densest quarter of the country's buildings sit.
    2. **Cells scanned**: the `PRIORITY_CELLS` with the most roof area per km2 (density and
       big roofs both raise it) and the `PRIORITY_CELLS` with the largest mean footprint
       (industrial estates), after a cheap imagery check at the cell centre.
    3. **Box**: every `--dense-side-m` window of the cell (1 km, whatever the density: a
       first area should be one a newcomer can finish), scored by the roof area in
       buildings of at least `LARGE_ROOF_M2`; a window must itself be as dense as the
       pool's lower edge.
    4. **Pick** the best-scoring windows across cells, `--min-spacing-km` apart from each
       other and from registered quadrats, `CAND_SPACING_KM` from (and never overlapping)
       the sampled candidates, through the same Esri imagery gate as `propose`.
    """
    import duckdb
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary

    cfg, iso3, country, win0, earliest = gate_setup(aoi, args)

    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    files = sorted(out_dir.glob("*_candidate.geojson"))
    sel_of = {p: json.loads(p.read_text())["features"][0]["properties"].get("selection", "")
              for p in files}
    mine = [p for p in files if sel_of[p].startswith(PRIORITY_SELECTION)]
    if mine and not args.replace:
        print(f"{aoi}: {len(mine)} priority candidates already exist in {out_dir}; "
              "pass --replace to redraw them")
        return []
    # A start-here box that has since been registered is done work: it keeps its file and its
    # place in the --n-priority count, and --replace redraws only the open ones.
    registered = {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")}
    done = [p for p in mine if p.name[: -len("_candidate.geojson")] in registered]
    mine = [p for p in mine if p not in done]
    want = args.n_priority - len(done)
    if want <= 0:
        print(f"{aoi}: all {args.n_priority} priority boxes are registered; nothing to draw")
        return []
    others = [load_boundary(p) for p in files if p not in mine]

    grid = pd.read_parquet(args.grid or grid_path(aoi), columns=[
        "cell", "lon0", "lat0", "n_buildings", "bldg_density_km2", "roof_area_m2", "cell_area_km2"])
    grid = grid[grid["n_buildings"] >= MIN_BOX_BUILDINGS].reset_index(drop=True)
    edges = strata_edges(grid, args.strata)
    floor = float(edges[args.strata - PRIORITY_STRATA])
    pool = grid[grid["bldg_density_km2"] >= floor].copy()
    pool["roof_cover"] = pool["roof_area_m2"] / (pool["cell_area_km2"] * 1e6)
    pool["mean_roof_m2"] = pool["roof_area_m2"] / pool["n_buildings"]
    # Footprint datasets trace plastic greenhouses as buildings and can merge a historic
    # centre's blocks into one, so such a district scores as the best "large roof" land there
    # is (Spain: Campo de Dalias, central Madrid). The caller names them after looking.
    for w, so, e, n in args.exclude_box or []:
        pool = pool[~((pool["lon0"] < e) & (pool["lon0"] + 0.1 > w)
                      & (pool["lat0"] < n) & (pool["lat0"] + 0.1 > so))]
    scan = pd.concat([pool.nlargest(PRIORITY_CELLS, "roof_cover"),
                      pool.nlargest(PRIORITY_CELLS, "mean_roof_m2")]).drop_duplicates("cell")
    criterion = (f"densest {PRIORITY_STRATA} of {args.strata} density bands (cells from "
                 f"{floor:,.0f} bldg/km2), most roof area in buildings of "
                 f"{LARGE_ROOF_M2:,.0f} m2 or more")
    if args.exclude_box:
        criterion += (f", leaving out {len(args.exclude_box)} districts where footprints do "
                      "not read as roofs (seen on imagery)")

    admin = Admin(aoi)
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")  # India: 105k row groups per scan
    screened, windows = [], []
    for cell in scan.itertuples():
        ccx, ccy = cell.lon0 + 0.05, cell.lat0 + 0.05
        cap = esri_capture(ccx, ccy)
        if cap is None or cap["date"] < earliest:
            screened.append({"aoi": aoi, "stratum": "priority", "cell": cell.cell, "lat": round(ccy, 6),
                             "lon": round(ccx, 6), "reason": "cell centre: " + (
                                 f"Esri imagery from {cap['date']} predates {earliest}" if cap
                                 else "no Esri imagery date at zoom 18"),
                             "imagery_date": cap["date"].isoformat() if cap else "",
                             "date_screened": date.today().isoformat()})
            continue
        # Always the dense-urban size: a first area should be one a newcomer can finish.
        side = args.dense_side_m
        pts = fetch_vida_building_points((cell.lon0, cell.lat0, cell.lon0 + 0.1, cell.lat0 + 0.1),
                                         iso3, con=con, with_area=True)
        if pts.empty:
            continue
        area = pts["area_m2"].to_numpy(dtype=float)
        big = area >= LARGE_ROOF_M2
        wins = window_densities(pts["lon"].to_numpy(), pts["lat"].to_numpy(), cell, side,
                                weights=(big.astype(float), np.where(big, area, 0.0), area))
        if not len(wins):
            continue
        ok = (wins[:, 2] >= MIN_BOX_BUILDINGS) & (wins[:, 2] / (side * side / 1e6) >= floor)
        if not ok.any():
            continue
        i = np.flatnonzero(ok)[np.argmax(wins[ok, 4])]
        windows.append((wins[i], cell, side))
    windows.sort(key=lambda w: (-w[0][4], -w[0][2]))

    taken = existing_boxes(home)
    picked = []
    for (cx, cy, _, _, large_area, _), cell, side in windows:
        if len(picked) == want or large_area <= 0:
            break
        poly = geodesic_square(float(cy), float(cx), side)
        too_close = [(b, args.min_spacing_km) for b in taken] + [(b, CAND_SPACING_KM) for b in others]
        if any(b.intersects(poly) or GEOD.inv(cx, cy, b.centroid.x, b.centroid.y)[2] / 1000 < km
               for b, km in too_close):
            continue
        passed, img = imagery_gate(poly, earliest)
        if not passed:
            screened.append({"aoi": aoi, "stratum": "priority", "cell": cell.cell, "lat": round(cy, 6),
                             "lon": round(cx, 6), "reason": img["reason"],
                             "imagery_date": img.get("imagery_date", ""),
                             "date_screened": date.today().isoformat()})
            continue
        district, region = admin.lookup(cx, cy)
        inside = fetch_vida_building_points(poly.bounds, iso3, con=con, with_area=True)
        big = inside[inside["area_m2"] >= LARGE_ROOF_M2]
        geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
        tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
        base = f"{slug(district or region or aoi)}_priority"
        # A rejected name stays taken: calib-publish hides every candidate carrying one.
        used = ({c["stem"] for c in picked} | {p.name[: -len("_candidate.geojson")] for p in files
                                               if p not in mine}
                | {f"{r['name']}_calib_{tag}" for r in rejected_rows()})
        stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                    if f"{base}{x}_calib_{tag}" not in used)
        dens = len(inside) / geo_km2
        props = {
            "quadrat_id": stem,
            "criterion": criterion,
            "location": ", ".join(x for x in (district, region, country) if x),
            "province": region,
            "size_km2": round(geo_km2, 4),
            "center": f"[{cx:.6f} {cy:.6f}]",
            "shape": "square (geodesic)",
            "side_m": float(side),
            "source_grid_cell": cell.cell,
            "source_grid_density_bldg_km2": round(float(cell.bldg_density_km2), 2),
            "source_grid_n_buildings": int(cell.n_buildings),
            "own_n_buildings": int(len(inside)),
            "own_density_bldg_km2": round(dens, 2),
            "own_large_buildings": int(len(big)),
            "own_large_roof_m2": round(float(big["area_m2"].sum())),
            "own_roof_cover": round(float(inside["area_m2"].sum()) / (geo_km2 * 1e6), 3),
            **img,
            "imagery_checked": True,
            "selection": PRIORITY_SELECTION,
            "note": (f"Chosen by scripts/propose_calibration_candidates.py --priority as a place "
                     f"to start: among the cells holding {country or aoi}'s densest quarter of "
                     f"buildings (from {floor:,.0f} bldg/km2), the {side / 1000:g} km window with "
                     f"the most roof area in buildings of {LARGE_ROOF_M2:,.0f} m2 or more "
                     f"({len(big):,} such buildings, {big['area_m2'].sum() / 1e4:,.1f} ha of roof; "
                     f"{len(inside):,} buildings in all, {dens:,.0f} per km2, VIDA). Large and "
                     f"dense roofs are where rooftop solar is most likely; the box was chosen on "
                     f"buildings only, never on solar seen there. Esri imagery here dates from "
                     f"{img['imagery_date']} (oldest of centre and corners), no older than "
                     f"{earliest} for a composite starting {win0}. Not checked on the ground: "
                     "confirm it is mappable before you start, and do not move it toward "
                     "visible solar."),
        }
        picked.append({"stem": stem, "props": props, "geometry": mapping(poly)})
        taken.append(poly)

    print(f"{aoi}: {len(picked)} priority candidates from {len(windows)} scanned cells, "
          f"{len(screened)} screened out on imagery (pool from {floor:,.0f} bldg/km2)")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<44} box {p['own_density_bldg_km2']:>7,.0f} bldg/km2"
              f"  {p['own_large_buildings']:>4} large, {p['own_large_roof_m2'] / 1e4:>6,.1f} ha"
              f"  cover {p['own_roof_cover']:.2f}  Esri {p['imagery_date']}  {p['location']}")
    if len(picked) < want:
        print(f"  {aoi}: short, {len(picked)} of {want}")
    if args.dry_run:
        return picked

    out_dir.mkdir(parents=True, exist_ok=True)
    for p in mine:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def propose_pv_rich(aoi: str, args) -> list[dict]:
    """`--n-priority` boxes where rooftop PV is most likely, by a roofclf scoring's own
    per-building scores (`--score-dir`, one `roofclf-score-national` parquet per cell).

    For a country whose roofclf fit is short of rooftop positives (Yemen, 2026-10-28: four
    building boxes held PV, 132 roofs), not for the level. Purposive ON a PV signal, which
    `propose_priority` deliberately avoids: a mapper who completes one of these adds
    positives to the ranking fit, while the box's own coverage ratio runs high by
    construction. Whether a registered PV-rich box also enters the coverage ratio is an owner
    decision; the sampled boxes are what make the level design-unbiased. Score the country
    with a model that has not seen its labels (Pakistan's, for Yemen), so a box is not placed
    by the very labels it will be tested against. Deterministic: no seed.

    1. **Likely**: a household roof (< `PV_RICH_MAX_ROOF_M2`) scoring in the national top
       `PV_RICH_TOP_SHARE` of household roofs.
    2. **Cells**: the `PV_RICH_CELLS` with the most likely roofs, after a cheap imagery
       check at the centre.
    3. **Box**: the `--dense-side-m` window of each cell (1 km) with the most likely roofs.
    4. **Pick** the best windows across cells with at least `PV_RICH_MIN_DENSITY`
       buildings per km2 of their own, `--pv-rich-spacing-km` apart from each other, from
       registered quadrats and from candidates, at most `--per-province` per province,
       through the same Esri imagery gate.
    5. **Review**: `<candidates>/pv_rich_review.csv` (name, lat, lon, verdict, reason,
       date_reviewed) holds a reviewer's look at each drawn window's top-scored roofs.
       `no_pv` keeps the draw `PV_RICH_REVIEW_KM` away; any verdict travels onto the
       candidate as `pv_review`, and a window nobody looked at says so. Draw with
       `--dry-run`, review what it prints, then write with `--pv-rich-confirmed-only`,
       which keeps only windows marked `panels`.
    """
    import duckdb
    import geopandas as gpd
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary

    if not args.score_dir or not args.score_dir.is_dir():
        raise SystemExit("--pv-rich needs --score-dir: a roofclf-score-national prob/ directory")
    cfg, iso3, country, win0, earliest = gate_setup(aoi, args)

    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    files = sorted(out_dir.glob("*_candidate.geojson"))
    sel_of = {p: json.loads(p.read_text())["features"][0]["properties"].get("selection", "")
              for p in files}
    registered = {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")}
    mine = [p for p in files if sel_of[p].startswith(PV_RICH_SELECTION)
            and p.name[: -len("_candidate.geojson")] not in registered]
    done = [p for p in files if sel_of[p].startswith(PV_RICH_SELECTION) and p not in mine]
    if mine and not args.replace:
        print(f"{aoi}: {len(mine)} PV-rich candidates already exist in {out_dir}; "
              "pass --replace to redraw them")
        return []
    want = args.n_priority - len(done)
    if want <= 0:
        print(f"{aoi}: all {args.n_priority} PV-rich boxes are registered; nothing to draw")
        return []
    others = [load_boundary(p) for p in files if p not in mine]
    review_path = out_dir / "pv_rich_review.csv"
    review = pd.read_csv(review_path) if review_path.exists() else pd.DataFrame(
        columns=["name", "lat", "lon", "verdict", "reason", "date_reviewed"])

    def reviewed(cx: float, cy: float, km: float, verdict: str | None = None):
        r = review if verdict is None else review[review["verdict"] == verdict]
        if r.empty:
            return None
        d = GEOD.inv(np.full(len(r), cx), np.full(len(r), cy), r["lon"].to_numpy(float),
                     r["lat"].to_numpy(float))[2] / 1000
        return r.iloc[int(np.argmin(d))] if d.min() < km else None

    import pyarrow.parquet as pq

    # A cell with no buildings is written as an empty parquet without columns (two of Yemen's).
    paths = [p for p in sorted(args.score_dir.glob("*.parquet")) if pq.read_metadata(p).num_rows]
    if not paths:
        raise SystemExit(f"{args.score_dir}: no scored cells")
    scores = pd.concat([pd.read_parquet(p, columns=["roof_area_m2", "p_roofclf"]).assign(cell=p.stem)
                        for p in paths], ignore_index=True)
    house = scores[scores["roof_area_m2"] < PV_RICH_MAX_ROOF_M2]
    cut = float(house["p_roofclf"].quantile(1 - PV_RICH_TOP_SHARE))
    per_cell = (house["p_roofclf"] >= cut).groupby(house["cell"]).sum().rename("likely")
    grid = pd.read_parquet(args.grid or grid_path(aoi), columns=[
        "cell", "lon0", "lat0", "n_buildings", "bldg_density_km2"])
    grid = grid.merge(per_cell, left_on="cell", right_index=True)
    scan = grid.nlargest(PV_RICH_CELLS, "likely")
    source = str(args.score_dir)
    criterion = (f"most household roofs (< {PV_RICH_MAX_ROOF_M2:,.0f} m2) in the national top "
                 f"{PV_RICH_TOP_SHARE:.0%} of roofclf scores (p >= {cut:.3f}), {source}, in "
                 f"windows of {args.pv_rich_min_density:,.0f} bldg/km2 or more")

    admin = Admin(aoi)
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")
    screened, windows = [], []
    side = args.dense_side_m
    for cell in scan.itertuples():
        ccx, ccy = cell.lon0 + 0.05, cell.lat0 + 0.05
        cap = esri_capture(ccx, ccy)
        if cap is None or cap["date"] < earliest:
            screened.append({"aoi": aoi, "stratum": "pv-rich", "cell": cell.cell, "lat": round(ccy, 6),
                             "lon": round(ccx, 6), "reason": "cell centre: " + (
                                 f"Esri imagery from {cap['date']} predates {earliest}" if cap
                                 else "no Esri imagery date at zoom 18"),
                             "imagery_date": cap["date"].isoformat() if cap else "",
                             "date_screened": date.today().isoformat()})
            continue
        b = gpd.read_parquet(args.score_dir / f"{cell.cell}.parquet",
                             columns=["geometry", "roof_area_m2", "p_roofclf"])
        pt = b.geometry.representative_point()
        likely = ((b["roof_area_m2"] < PV_RICH_MAX_ROOF_M2) & (b["p_roofclf"] >= cut)).to_numpy(float)
        wins = window_densities(pt.x.to_numpy(), pt.y.to_numpy(), cell, side, weights=(likely,))
        if not len(wins):
            continue
        ok = ((wins[:, 2] >= MIN_BOX_BUILDINGS)
              & (wins[:, 2] / (side * side / 1e6) >= args.pv_rich_min_density))
        if not ok.any():
            continue
        # Every window of the cell, best first: the spacing rule below may reject the best
        # ones (Sana'a's best sits on Al Wehdah) where a window two kilometres off is fine.
        for i in np.flatnonzero(ok)[np.argsort(-wins[ok, 3])][:200]:
            windows.append((wins[i], cell))
    windows.sort(key=lambda w: (-w[0][3], -w[0][2]))

    taken = existing_boxes(home)
    picked, per_region = [], {}
    for (cx, cy, n_win, n_likely), cell in windows:
        if len(picked) == want or n_likely <= 0:
            break
        poly = geodesic_square(float(cy), float(cx), side)
        near = taken + others + [shape_of(c) for c in picked]
        if any(b.intersects(poly) or GEOD.inv(cx, cy, b.centroid.x, b.centroid.y)[2] / 1000
               < args.pv_rich_spacing_km for b in near):
            continue
        if reviewed(cx, cy, PV_RICH_REVIEW_KM, "no_pv") is not None:
            continue
        if args.pv_rich_confirmed_only and reviewed(cx, cy, 0.5, "panels") is None:
            continue
        district, region = admin.lookup(cx, cy)
        if per_region.get(region, 0) >= args.per_province:
            continue
        passed, img = imagery_gate(poly, earliest)
        if not passed:
            screened.append({"aoi": aoi, "stratum": "pv-rich", "cell": cell.cell, "lat": round(cy, 6),
                             "lon": round(cx, 6), "reason": img["reason"],
                             "imagery_date": img.get("imagery_date", ""),
                             "date_screened": date.today().isoformat()})
            continue
        inside = fetch_vida_building_points(poly.bounds, iso3, con=con, with_area=True)
        geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
        tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
        used = ({c["stem"] for c in picked} | {p.name[: -len("_candidate.geojson")] for p in files
                                               if p not in mine} | registered
                | {f"{r['name']}_calib_{tag}" for r in rejected_rows()})
        k = len(picked) + len(done) + 1
        base = f"{slug(district or region or aoi)}_pv{k}"
        stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                    if f"{base}{x}_calib_{tag}" not in used)
        dens = len(inside) / geo_km2
        rv = reviewed(cx, cy, 0.5)
        props = {
            "quadrat_id": stem,
            "criterion": criterion,
            "location": ", ".join(x for x in (district, region, country) if x),
            "province": region,
            "size_km2": round(geo_km2, 4),
            "center": f"[{cx:.6f} {cy:.6f}]",
            "shape": "square (geodesic)",
            "side_m": float(side),
            "source_grid_cell": cell.cell,
            "source_grid_density_bldg_km2": round(float(cell.bldg_density_km2), 2),
            "source_grid_n_buildings": int(cell.n_buildings),
            "own_n_buildings": int(len(inside)),
            "own_density_bldg_km2": round(dens, 2),
            "own_likely_pv_roofs": int(round(n_likely)),
            "score_threshold": round(cut, 4),
            "score_source": source,
            "pv_review": (f"{rv['verdict']}: {rv['reason']} ({rv['date_reviewed']})"
                          if rv is not None else "not reviewed"),
            **img,
            "imagery_checked": True,
            "selection": PV_RICH_SELECTION,
            "note": (f"Chosen by scripts/propose_calibration_candidates.py --pv-rich to add "
                     f"rooftop positives to the roofclf fit: the {side / 1000:g} km window "
                     f"with the most household roofs (under {PV_RICH_MAX_ROOF_M2:,.0f} m2) "
                     f"scoring in the national top {PV_RICH_TOP_SHARE:.0%} "
                     f"({int(round(n_likely)):,} of {len(inside):,} buildings, {dens:,.0f} "
                     f"per km2, VIDA). Chosen ON a PV score, so it is where solar is likely: "
                     f"map every installation, ground and rooftop, and record roofs without "
                     f"solar as carefully as roofs with it. Esri imagery here dates from "
                     f"{img['imagery_date']} (oldest of centre and corners), no older than "
                     f"{earliest} for a composite starting {win0}."),
        }
        picked.append({"stem": stem, "props": props, "geometry": mapping(poly)})
        per_region[region] = per_region.get(region, 0) + 1

    print(f"{aoi}: {len(picked)} PV-rich candidates from {len(scan)} scanned cells, "
          f"{len(screened)} screened out on imagery (likely = p >= {cut:.3f})")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<36} {p['own_likely_pv_roofs']:>4} likely of {p['own_n_buildings']:>5,}"
              f"  {p['own_density_bldg_km2']:>6,.0f} bldg/km2  Esri {p['imagery_date']}  {p['location']}"
              f"  [{p['pv_review'].split(':')[0]}]")
    if len(picked) < want:
        print(f"  {aoi}: short, {len(picked)} of {want}")
    if args.dry_run:
        return picked

    out_dir.mkdir(parents=True, exist_ok=True)
    for p in mine:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def propose_false_alarm(aoi: str, args) -> list[dict]:
    """One purposive box at the window `pv_rich_review.csv` names (`--false-alarm <name>`),
    which the review must mark `no_pv`: a town where a roofclf scoring puts many household
    roofs in its national top `PV_RICH_TOP_SHARE` and a reviewer saw no panel on the
    top-scored ones.

    The other side of `propose_pv_rich`. The level, scores summed per PV roof, is what a
    left-out area gets wrong (Yemen, 2026-10-30: 0.07 to 3.56 per PV roof against Pakistan's
    1.115), and the failure behind the high end is scores on PV-free roofs, which no PV-rich
    box measures. Mapped complete, this box's share of roofs with solar runs LOW by design,
    as a PV-rich box's runs high; whether either enters the coverage ratio is an owner
    decision, and the sampled boxes remain the design-unbiased set. The window is the
    review's own (the draw's 1 km window centre), at `--dense-side-m`, through the same
    imagery gate; `--score-dir` (the scoring the review looked at) adds its likely-roof count.
    """
    import duckdb
    import geopandas as gpd
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary

    _, iso3, country, win0, earliest = gate_setup(aoi, args)
    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    review_path = out_dir / "pv_rich_review.csv"
    review = pd.read_csv(review_path) if review_path.exists() else pd.DataFrame()
    hit = review[review["name"] == args.false_alarm] if len(review) else review
    if hit.empty:
        raise SystemExit(f"{aoi}: no window {args.false_alarm!r} in {review_path}")
    rv = hit.iloc[0]
    if rv["verdict"] != "no_pv":
        raise SystemExit(f"{aoi}: {args.false_alarm} is marked {rv['verdict']!r}, not 'no_pv'")
    cx, cy, side = float(rv["lon"]), float(rv["lat"]), args.dense_side_m
    poly = geodesic_square(cy, cx, side)

    files = sorted(out_dir.glob("*_candidate.geojson"))
    sel_of = {p: json.loads(p.read_text())["features"][0]["properties"].get("selection", "")
              for p in files}
    registered = {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")}
    same = [p for p in files if sel_of[p].startswith(FALSE_ALARM_SELECTION)
            and load_boundary(p).intersects(poly)]
    if same and not args.replace:
        print(f"{aoi}: {same[0].name} already covers {args.false_alarm}; pass --replace to redraw it")
        return []
    near = existing_boxes(home) + [load_boundary(p) for p in files if p not in same]
    if any(b.intersects(poly) for b in near):
        raise SystemExit(f"{aoi}: the {args.false_alarm} window overlaps a registered area or candidate")
    passed, img = imagery_gate(poly, earliest)
    if not passed:
        raise SystemExit(f"{aoi}: {args.false_alarm} fails the imagery gate: {img['reason']}")

    district, region = Admin(aoi).lookup(cx, cy)
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")
    inside = fetch_vida_building_points(poly.bounds, iso3, con=con, with_area=True)
    geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
    dens = len(inside) / geo_km2
    grid = pd.read_parquet(args.grid or grid_path(aoi), columns=[
        "cell", "lon0", "lat0", "n_buildings", "bldg_density_km2"])
    in_cell = grid[(grid["lon0"] <= cx) & (cx < grid["lon0"] + 0.1)
                   & (grid["lat0"] <= cy) & (cy < grid["lat0"] + 0.1)]
    if in_cell.empty:
        raise SystemExit(f"{aoi}: {args.false_alarm} lies outside the density grid")
    cell = in_cell.iloc[0]

    scored = {}
    if args.score_dir:
        import pyarrow.parquet as pq

        paths = [p for p in sorted(args.score_dir.glob("*.parquet")) if pq.read_metadata(p).num_rows]
        house = pd.concat([pd.read_parquet(p, columns=["roof_area_m2", "p_roofclf"]) for p in paths],
                          ignore_index=True)
        house = house[house["roof_area_m2"] < PV_RICH_MAX_ROOF_M2]
        cut = float(house["p_roofclf"].quantile(1 - PV_RICH_TOP_SHARE))
        w, s, e, n = poly.bounds
        touch = grid[(grid["lon0"] < e) & (grid["lon0"] + 0.1 > w)
                     & (grid["lat0"] < n) & (grid["lat0"] + 0.1 > s)]
        b = pd.concat([gpd.read_parquet(args.score_dir / f"{c}.parquet",
                                        columns=["geometry", "roof_area_m2", "p_roofclf"])
                       for c in touch["cell"] if (args.score_dir / f"{c}.parquet").exists()],
                      ignore_index=True)
        b = b[b.geometry.representative_point().within(poly)]
        n_likely = int(((b["roof_area_m2"] < PV_RICH_MAX_ROOF_M2) & (b["p_roofclf"] >= cut)).sum())
        scored = {"own_likely_pv_roofs": n_likely, "score_threshold": round(cut, 4),
                  "score_source": str(args.score_dir)}

    tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
    used = ({p.name[: -len("_candidate.geojson")] for p in files if p not in same} | registered
            | {f"{r['name']}_calib_{tag}" for r in rejected_rows()})
    k = 1 + sum(1 for p in files if sel_of[p].startswith(FALSE_ALARM_SELECTION) and p not in same)
    base = f"{slug(district or region or aoi)}_fa{k}"
    stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                if f"{base}{x}_calib_{tag}" not in used)
    likely = (f"{scored['own_likely_pv_roofs']:,} of its {len(inside):,} buildings are household "
              f"roofs in the national top {PV_RICH_TOP_SHARE:.0%} of the classifier's scores; "
              if scored else "")
    props = {
        "quadrat_id": stem,
        "criterion": (f"a window pv_rich_review.csv ({args.false_alarm}) marks no_pv: household "
                      f"roofs in the national top {PV_RICH_TOP_SHARE:.0%} of roofclf scores, no "
                      f"panel seen on the top-scored ones"),
        "location": ", ".join(x for x in (district, region, country) if x),
        "province": region,
        "size_km2": round(geo_km2, 4),
        "center": f"[{cx:.6f} {cy:.6f}]",
        "shape": "square (geodesic)",
        "side_m": float(side),
        "source_grid_cell": cell["cell"],
        "source_grid_density_bldg_km2": round(float(cell["bldg_density_km2"]), 2),
        "source_grid_n_buildings": int(cell["n_buildings"]),
        "own_n_buildings": int(len(inside)),
        "own_density_bldg_km2": round(dens, 2),
        **scored,
        "pv_review": f"{rv['verdict']}: {rv['reason']} ({rv['date_reviewed']})",
        **img,
        "imagery_checked": True,
        "selection": FALSE_ALARM_SELECTION,
        "note": (f"Chosen by scripts/propose_calibration_candidates.py --false-alarm "
                 f"{args.false_alarm} to measure the rooftop classifier's false alarms: "
                 f"{likely}a reviewer saw no panel on the top-scored roofs on Esri imagery "
                 f"({rv['reason']}). Chosen where the classifier is wrong, so its share of roofs "
                 f"with solar runs low by design. Map every installation, ground and rooftop; "
                 f"finding no solar at all is a result, so say the box was checked in full. "
                 f"Esri imagery here dates from {img['imagery_date']} (oldest of centre and "
                 f"corners), no older than {earliest} for a composite starting {win0}."),
    }
    print(f"{aoi}: {stem}  {len(inside):,} buildings, {dens:,.0f} bldg/km2"
          + (f", {scored['own_likely_pv_roofs']:,} likely" if scored else "")
          + f"  Esri {img['imagery_date']}  {props['location']}")
    if args.dry_run:
        return [{"stem": stem, "props": props}]
    for p in same:
        p.unlink()
    doc = {"type": "FeatureCollection", "name": f"{stem}_candidate",
           "features": [{"type": "Feature", "properties": props, "geometry": mapping(poly)}]}
    (out_dir / f"{stem}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    print(f"  wrote {out_dir / f'{stem}_candidate.geojson'}")
    return [{"stem": stem, "props": props}]


def propose_towns(aoi: str, args) -> list[dict]:
    """`--n-towns` town boxes drawn at random, with no PV signal anywhere in the draw.

    What a town-level ratio needs: the PV-rich boxes were chosen on a classifier's scores
    and kept where panels showed, the false-alarm box where none did, so neither says what a
    town picked blind holds. Every building has the same chance:

    1. **A building at random**: a density-grid cell drawn by its building count, then one of
       its VIDA buildings uniformly, from a seed recorded on every candidate.
    2. **The box around it**: the `--dense-side-m` square (1 km) centred on that building,
       kept if it holds at least `--pv-rich-min-density` buildings per km2, the same town
       floor `--pv-rich` uses. Otherwise the building is not in a town and the next is drawn,
       so towns are sampled in proportion to their buildings.
    3. **No overlap** with a registered area, a candidate or another draw, and
       `--town-spacing-km` between centres; then the same Esri imagery gate, with failures
       in `screened_out.csv`.

    A town without solar is as likely as one with it, which is the point. Registered town
    boxes count toward `--n-towns`, so a redraw (`--replace`) tops up the rest.
    """
    import duckdb
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary

    _, iso3, country, win0, earliest = gate_setup(aoi, args)
    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    files = sorted(out_dir.glob("*_candidate.geojson"))
    sel_of = {p: json.loads(p.read_text())["features"][0]["properties"].get("selection", "")
              for p in files}
    registered = {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")}
    mine = [p for p in files if sel_of[p].startswith(TOWN_SELECTION)
            and p.name[: -len("_candidate.geojson")] not in registered]
    done = [p for p in files if sel_of[p].startswith(TOWN_SELECTION) and p not in mine]
    if mine and not args.replace:
        print(f"{aoi}: {len(mine)} town candidates already exist in {out_dir}; "
              "pass --replace to redraw them")
        return []
    want = args.n_towns - len(done)
    if want <= 0:
        print(f"{aoi}: all {args.n_towns} town boxes are registered; nothing to draw")
        return []

    grid = pd.read_parquet(args.grid or grid_path(aoi),
                           columns=["cell", "lon0", "lat0", "n_buildings", "bldg_density_km2"])
    grid = grid[grid["n_buildings"] >= MIN_BOX_BUILDINGS].reset_index(drop=True)
    seed = args.seed if args.seed is not None else zlib.crc32(f"{aoi}:towns".encode()) % 100_000
    rng = np.random.default_rng(seed)
    side, floor = args.dense_side_m, args.pv_rich_min_density
    need = floor * side * side / 1e6
    admin = Admin(aoi)
    near = existing_boxes(home) + [load_boundary(p) for p in files if p not in mine]
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")
    cells: dict[str, pd.DataFrame] = {}
    picked, screened, n_rural, n_near = [], [], 0, 0
    w_cell = grid["n_buildings"] / grid["n_buildings"].sum()
    for _ in range(TOWN_MAX_DRAWS):
        if len(picked) == want:
            break
        cell = grid.iloc[rng.choice(len(grid), p=w_cell)]
        if cell.cell not in cells:
            cells[cell.cell] = fetch_vida_building_points(
                (cell.lon0, cell.lat0, cell.lon0 + 0.1, cell.lat0 + 0.1), iso3, con=con)
        pts = cells[cell.cell]
        if pts.empty:
            continue
        b = pts.iloc[rng.integers(len(pts))]
        cx, cy = float(b["lon"]), float(b["lat"])
        poly = geodesic_square(cy, cx, side)
        w, s, e, n = poly.bounds
        inside = ((pts.lon >= w) & (pts.lon <= e) & (pts.lat >= s) & (pts.lat <= n)).sum()
        crosses = not (cell.lon0 <= w and e <= cell.lon0 + 0.1 and cell.lat0 <= s and n <= cell.lat0 + 0.1)
        if inside < need and crosses:
            inside = len(fetch_vida_building_points(poly.bounds, iso3, con=con))
        if inside < need:
            n_rural += 1
            continue
        boxes = near + [shape_of(c) for c in picked]
        if any(bx.intersects(poly) or GEOD.inv(cx, cy, bx.centroid.x, bx.centroid.y)[2] / 1000
               < args.town_spacing_km for bx in boxes):
            n_near += 1
            continue
        passed, img = imagery_gate(poly, earliest)
        if not passed:
            screened.append({"aoi": aoi, "stratum": "towns", "cell": cell.cell, "lat": round(cy, 6),
                             "lon": round(cx, 6), "reason": img["reason"],
                             "imagery_date": img.get("imagery_date", ""),
                             "date_screened": date.today().isoformat()})
            continue
        own = fetch_vida_building_points(poly.bounds, iso3, con=con)
        geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
        district, region = admin.lookup(cx, cy)
        tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
        used = ({c["stem"] for c in picked} | {p.name[: -len("_candidate.geojson")] for p in files
                                               if p not in mine} | registered
                | {f"{r['name']}_calib_{tag}" for r in rejected_rows()})
        k = len(picked) + len(done) + 1
        base = f"{slug(district or region or aoi)}_t{k}"
        stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                    if f"{base}{x}_calib_{tag}" not in used)
        dens = len(own) / geo_km2
        props = {
            "quadrat_id": stem,
            "stratum": f"town stratum: {side / 1000:g} km boxes of {floor:,.0f} bldg/km2 or more",
            "location": ", ".join(x for x in (district, region, country) if x),
            "province": region,
            "size_km2": round(geo_km2, 4),
            "center": f"[{cx:.6f} {cy:.6f}]",
            "shape": "square (geodesic)",
            "side_m": float(side),
            "source_grid_cell": cell.cell,
            "source_grid_density_bldg_km2": round(float(cell.bldg_density_km2), 2),
            "source_grid_n_buildings": int(cell.n_buildings),
            "own_n_buildings": int(len(own)),
            "own_density_bldg_km2": round(dens, 2),
            **img,
            "imagery_checked": True,
            "selection": f"{TOWN_SELECTION}, seed {seed}",
            "note": (f"Drawn by scripts/propose_calibration_candidates.py --towns: a building "
                     f"drawn at random from every building in the density grid, and the "
                     f"{side / 1000:g} km box centred on it, kept because it holds "
                     f"{len(own):,} buildings ({dens:,.0f} per km2, VIDA; a town is "
                     f"{floor:,.0f} or more). No classifier score and no look for solar went "
                     f"into the draw, so a town without solar is as likely as one with it: "
                     f"map every installation, ground and rooftop, and if there is none, say "
                     f"the box was checked in full. Esri imagery here dates from "
                     f"{img['imagery_date']} (oldest of centre and corners), no older than "
                     f"{earliest} for a composite starting {win0}. Do not move it toward "
                     f"visible solar."),
        }
        picked.append({"stem": stem, "props": props, "geometry": mapping(poly)})

    print(f"{aoi}: {len(picked)} town candidates (seed {seed}); {n_rural} draws outside towns, "
          f"{n_near} too near another box, {len(screened)} screened out on imagery")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<36} {p['own_n_buildings']:>6,} bldg  {p['own_density_bldg_km2']:>6,.0f}"
              f" bldg/km2  cell {p['source_grid_cell']}  Esri {p['imagery_date']}  {p['location']}")
    if len(picked) < want:
        print(f"  {aoi}: short, {len(picked)} of {want} after {TOWN_MAX_DRAWS} draws")
    if args.dry_run:
        return picked

    out_dir.mkdir(parents=True, exist_ok=True)
    for p in mine:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def propose_bright(aoi: str, args) -> list[dict]:
    """`--n-bright` purposive town boxes in landscapes brighter than every calibration area.

    1. **The screen** (`scripts/roofclf_bright_screen.py`, run first): every building the
       national scoring scored in the density-calibrated domain, with its NIR+SWIR from the
       same composite and feature code, aggregated into 0.01 deg windows on a 0.005 deg stride.
    2. **Eligible**: a window whose median roof is brighter than the median roof of every
       calibration area (`reference.json`'s `quadrat_median_max`) and which holds at least
       `--pv-rich-min-density` buildings per km2 (a town).
    3. **Ranked** by the classifier's score mass (p x roof area) on roofs beyond the
       calibration areas' 99th NIR+SWIR percentile: where the over-credit, if real, is
       largest. One box per province while one is left, `--bright-spacing-km` apart.
    4. **The box** is the `--dense-side-m` geodesic square on the window centre, with no
       overlap and the same Esri imagery gate (failures in `screened_out.csv`).

    Mapped complete, a box like this measures the coverage ratio on bright roofs where the
    calibration set has none. Selected on brightness, its share of roofs with solar is not a
    sample of anything, so whether it enters the coverage ratio is an owner decision.
    """
    import duckdb
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary

    sd = BRIGHT_SCREEN / aoi
    if not (sd / "windows.parquet").exists():
        raise SystemExit(f"{aoi}: no screen in {sd}; run scripts/roofclf_bright_screen.py first")
    ref = json.loads((sd / "reference.json").read_text())
    _, iso3, country, win0, earliest = gate_setup(aoi, args)
    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    files = sorted(out_dir.glob("*_candidate.geojson"))
    sel_of = {p: json.loads(p.read_text())["features"][0]["properties"].get("selection", "")
              for p in files}
    registered = {p.name[: -len("_boundary.geojson")] for p in home.glob("*_calib_*_boundary.geojson")}
    mine = [p for p in files if sel_of[p].startswith(BRIGHT_SELECTION)
            and p.name[: -len("_candidate.geojson")] not in registered]
    done = [p for p in files if sel_of[p].startswith(BRIGHT_SELECTION) and p not in mine]
    if mine and not args.replace:
        print(f"{aoi}: {len(mine)} bright-roof candidates already exist in {out_dir}; "
              "pass --replace to redraw them")
        return []
    want = args.n_bright - len(done)
    if want <= 0:
        print(f"{aoi}: all {args.n_bright} bright-roof boxes are registered; nothing to draw")
        return []

    W = pd.read_parquet(sd / "windows.parquet")
    side, floor = args.dense_side_m, args.pv_rich_min_density
    elig = W[W["brighter_than_every_area"] & (W["density_km2"] >= floor)]
    elig = elig.sort_values("mass_bright", ascending=False).reset_index(drop=True)
    print(f"{aoi}: {len(elig):,} of {len(W):,} windows are towns ({floor:,.0f}+ bldg/km2) whose median "
          f"roof is brighter than every calibration area's ({ref['quadrat_median_max']:.4f}, "
          f"{ref['quadrat_median_argmax']}); they hold {elig['mass_bright'].sum() / W['mass_bright'].sum():.0%} "
          f"of the score mass beyond the calibration p99 ({ref['cal_p99']:.4f}), windows overlapping")
    grid = pd.read_parquet(args.grid or grid_path(aoi),
                           columns=["cell", "lon0", "lat0", "n_buildings", "bldg_density_km2"])
    admin = Admin(aoi)
    near = existing_boxes(home) + [load_boundary(p) for p in files if p not in mine]
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")
    picked, screened, provinces = [], [], set()
    for prov_pass in (True, False):          # one per province first, then any
        for w in elig.itertuples():
            if len(picked) == want:
                break
            cx, cy = float(w.lon0 + 0.005), float(w.lat0 + 0.005)
            poly = geodesic_square(cy, cx, side)
            boxes = near + [shape_of(c) for c in picked]
            if any(bx.intersects(poly) for bx in boxes) or any(
                    GEOD.inv(cx, cy, shape_of(c).centroid.x, shape_of(c).centroid.y)[2] / 1000
                    < args.bright_spacing_km for c in picked):
                continue
            district, region = admin.lookup(cx, cy)
            if prov_pass and region in provinces:
                continue
            passed, img = imagery_gate(poly, earliest)
            if not passed:
                screened.append({"aoi": aoi, "stratum": "bright", "cell": "", "lat": round(cy, 6),
                                 "lon": round(cx, 6), "reason": img["reason"],
                                 "imagery_date": img.get("imagery_date", ""),
                                 "date_screened": date.today().isoformat()})
                continue
            own = fetch_vida_building_points(poly.bounds, iso3, con=con)
            geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
            cell = grid[(grid["lon0"] <= cx) & (cx < grid["lon0"] + 0.1)
                        & (grid["lat0"] <= cy) & (cy < grid["lat0"] + 0.1)].iloc[0]
            tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
            used = ({c["stem"] for c in picked} | {p.name[: -len("_candidate.geojson")] for p in files
                                                   if p not in mine} | registered
                    | {f"{r['name']}_calib_{tag}" for r in rejected_rows()})
            k = len(picked) + len(done) + 1
            base = f"{slug(district or region or aoi)}_br{k}"
            stem = next(f"{base}{x}_calib_{tag}" for x in ("", *"bcdefgh")
                        if f"{base}{x}_calib_{tag}" not in used)
            dens = len(own) / geo_km2
            props = {
                "quadrat_id": stem,
                "criterion": (f"median roof NIR+SWIR {w.ns_median:.3f} against the brightest calibration "
                              f"area's {ref['quadrat_median_max']:.3f}; {w.share_bright:.0%} of roofs beyond "
                              f"the calibration p99 ({ref['cal_p99']:.3f})"),
                "location": ", ".join(x for x in (district, region, country) if x),
                "province": region,
                "size_km2": round(geo_km2, 4),
                "center": f"[{cx:.6f} {cy:.6f}]",
                "shape": "square (geodesic)",
                "side_m": float(side),
                "source_grid_cell": cell.cell,
                "source_grid_density_bldg_km2": round(float(cell.bldg_density_km2), 2),
                "source_grid_n_buildings": int(cell.n_buildings),
                "own_n_buildings": int(len(own)),
                "own_density_bldg_km2": round(dens, 2),
                "screen_median_nirswir": round(float(w.ns_median), 4),
                "screen_share_beyond_cal_p99": round(float(w.share_bright), 4),
                "screen_bright_score_mass_m2": round(float(w.mass_bright), 1),
                **img,
                "imagery_checked": True,
                "selection": BRIGHT_SELECTION,
                "note": (f"Chosen by scripts/propose_calibration_candidates.py --bright to measure the "
                         f"rooftop classifier on roofs that read bright in near and shortwave infrared "
                         f"(white, metal and sheet roofs, bare concrete and mud), which it over-credits and which no "
                         f"calibration area holds in numbers: {w.share_bright:.0%} of this window's roofs "
                         f"are brighter than 99% of calibration roofs. Chosen on roof brightness, not on "
                         f"solar, so its share of roofs with solar is whatever it is: map every "
                         f"installation, ground and rooftop, and if there is none, say the box was "
                         f"checked in full. Esri imagery here dates from {img['imagery_date']} (oldest "
                         f"of centre and corners), no older than {earliest} for a composite starting "
                         f"{win0}."),
            }
            picked.append({"stem": stem, "props": props, "geometry": mapping(poly)})
            provinces.add(region)
    print(f"{aoi}: {len(picked)} bright-roof candidates; {len(screened)} screened out on imagery")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<36} {p['own_n_buildings']:>6,} bldg  {p['own_density_bldg_km2']:>6,.0f} bldg/km2  "
              f"median NIR+SWIR {p['screen_median_nirswir']:.3f}  beyond p99 {p['screen_share_beyond_cal_p99']:.0%}  "
              f"Esri {p['imagery_date']}  {p['location']}  {p['center']}")
    if args.dry_run:
        return picked
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in mine:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def shape_of(candidate: dict):
    from shapely.geometry import shape

    return shape(candidate["geometry"])


def propose_farmland(aoi: str, args) -> list[dict]:
    """Farm calibration areas for `groundclf`: `propose`'s recipe on cropland.

    Strata are bands of equal cropland AREA by cell cropland share; a cell is drawn
    cropland-weighted; the box is a `--farm-side-m` window whose own cropland share (ESA
    WorldCover at 100 m) is within `OWN_CROP_TOL` of the cell's. Chosen on land cover
    only, never on a solar layer, so a box is never placed where PV is already visible.
    """
    import duckdb
    from shapely.geometry import mapping

    from earthpv.buildings import fetch_vida_building_points
    from earthpv.roofclf import load_boundary
    from earthpv.worldcover import landcover_points

    cfg, iso3, country, win0, earliest = gate_setup(aoi, args)

    home = LABELS if aoi == FLAT_AOI else LABELS / aoi
    out_dir = home / "candidate_quadrats"
    files = sorted(out_dir.glob("*_candidate.geojson"))
    mine = [p for p in files
            if FARM_SELECTION in json.loads(p.read_text())["features"][0]["properties"].get("selection", "")]
    if mine and not args.replace:
        print(f"{aoi}: {len(mine)} farm candidates already exist in {out_dir}; "
              "pass --replace to redraw them")
        return []
    others = [load_boundary(p) for p in files if p not in mine]

    grid = pd.read_parquet(args.grid or grid_path(aoi), columns=["cell", "lon0", "lat0", "n_buildings"])
    grid = grid.merge(cropland_table(aoi, grid), on="cell", how="left").fillna({"crop_frac": 0.0, "crop_km2": 0.0})
    grid = grid[grid["crop_frac"] >= args.farm_min_crop].reset_index(drop=True)
    if grid.empty:
        print(f"{aoi}: no imaged cell has {args.farm_min_crop:.0%} cropland or more")
        return []
    edges = strata_edges(grid, args.strata, value="crop_frac", weight="crop_km2")
    grid["stratum"] = np.searchsorted(edges, grid["crop_frac"], side="right") - 1
    # A seed of its own: the building draw's seed would otherwise walk the same random
    # sequence over a differently-sorted cell list, which is not a bias but is a needless
    # coupling between two draws that should be independent.
    seed = args.seed if args.seed is not None else zlib.crc32(f"{aoi}:farmland".encode()) % 100_000
    rng = np.random.default_rng(seed)
    counts = stratum_counts(args)
    admin = Admin(aoi)
    taken = existing_boxes(home)
    used_regions: set = set()
    picked, screened = [], []
    con = duckdb.connect()
    con.execute("SET parquet_metadata_cache=true;")
    side = args.farm_side_m

    for k in range(args.strata):
        band = grid[grid["stratum"] == k]
        lo, hi = edges[k], edges[k + 1]
        label = (f"cropland stratum {k + 1} of {args.strata}: "
                 + (f"{lo:.1%}-{hi:.1%}" if math.isfinite(hi) else f">{lo:.1%}") + " cropland (cell)")
        got = 0
        for attempt in range(MAX_ATTEMPTS):
            if got == counts[k] or band.empty:
                break
            cell = band.iloc[rng.choice(len(band), p=band["crop_km2"] / band["crop_km2"].sum())]
            ccx, ccy = cell.lon0 + 0.05, cell.lat0 + 0.05
            _, region0 = admin.lookup(ccx, ccy)
            if region0 and region0 in used_regions and attempt < MAX_ATTEMPTS // 2:
                continue
            if any(GEOD.inv(ccx, ccy, b.centroid.x, b.centroid.y)[2] / 1000 < args.min_spacing_km - 8
                   for b in taken):
                continue
            cap = esri_capture(ccx, ccy)
            if cap is None or cap["date"] < earliest:
                screened.append({"aoi": aoi, "stratum": f"farm {k + 1}", "cell": cell.cell,
                                 "lat": round(ccy, 6), "lon": round(ccx, 6), "reason": "cell centre: " + (
                                     f"Esri imagery from {cap['date']} predates {earliest}" if cap
                                     else "no Esri imagery date at zoom 18"),
                                 "imagery_date": cap["date"].isoformat() if cap else "",
                                 "date_screened": date.today().isoformat()})
                continue
            lon, lat, crop = landcover_points((cell.lon0, cell.lat0, cell.lon0 + 0.1, cell.lat0 + 0.1))
            if not crop.any():
                continue
            wins = window_densities(lon, lat, cell, side, weights=(crop.astype(float),))
            if not len(wins):
                continue
            n_px, n_crop = wins[:, 2], wins[:, 3]
            share = n_crop / np.maximum(n_px, 1)
            ok = ((n_px >= MIN_WINDOW_COVER * n_px.max()) & (share > 0)
                  & (np.abs(np.log(np.maximum(share, 1e-9) / cell.crop_frac)) <= math.log(OWN_CROP_TOL)))
            idx = np.flatnonzero(ok)
            if not len(idx):
                continue
            j = rng.choice(idx)
            cx, cy, own_share = wins[j, 0], wins[j, 1], float(share[j])
            poly = geodesic_square(float(cy), float(cx), side)
            near = [GEOD.inv(cx, cy, b.centroid.x, b.centroid.y)[2] / 1000 for b in taken]
            if (any(d < args.min_spacing_km for d in near)
                    or any(b.intersects(poly) for b in taken + others)):
                continue
            passed, img = imagery_gate(poly, earliest)
            if not passed:
                screened.append({"aoi": aoi, "stratum": f"farm {k + 1}", "cell": cell.cell,
                                 "lat": round(cy, 6), "lon": round(cx, 6), "reason": img["reason"],
                                 "imagery_date": img.get("imagery_date", ""),
                                 "date_screened": date.today().isoformat()})
                continue
            district, region = admin.lookup(cx, cy)
            geo_km2 = abs(GEOD.geometry_area_perimeter(poly)[0]) / 1e6
            n_bldg = len(fetch_vida_building_points(poly.bounds, iso3, con=con))
            tag = f"{int(side // 1000)}km" if side % 1000 == 0 else f"{side:g}m"
            base = f"{slug(district or region or aoi)}_f{k + 1}"
            used = {c["stem"] for c in picked} | {p.name[: -len("_candidate.geojson")] for p in files
                                                  if p not in mine}
            stem = next(f"{base}{x}_farm_calib_{tag}" for x in ("", *"bcdefgh")
                        if f"{base}{x}_farm_calib_{tag}" not in used)
            props = {
                "quadrat_id": stem,
                "stratum": label,
                "location": ", ".join(x for x in (district, region, country) if x),
                "province": region,
                "size_km2": round(geo_km2, 4),
                "center": f"[{cx:.6f} {cy:.6f}]",
                "shape": "square (geodesic)",
                "side_m": float(side),
                "source_grid_cell": cell.cell,
                "source_grid_crop_frac": round(float(cell.crop_frac), 4),
                "own_crop_frac": round(own_share, 4),
                "own_n_buildings": int(n_bldg),
                "own_density_bldg_km2": round(n_bldg / geo_km2, 2),
                **img,
                "imagery_checked": True,
                "selection": f"{FARM_SELECTION}, seed {seed}",
                "detector": "groundclf",
                "note": (f"Farm calibration area for the ground-PV detector, drawn by "
                         f"scripts/propose_calibration_candidates.py --farmland: a cropland-weighted "
                         f"random cell from {label}, then a {side / 1000:g} km window inside it whose "
                         f"own cropland share ({own_share:.1%}, ESA WorldCover) is within 25% of the "
                         f"cell's ({cell.crop_frac:.1%}). Map ALL solar inside, ground and rooftop, "
                         f"tracing the panels rather than the fence. Esri imagery here dates from "
                         f"{img['imagery_date']} (oldest of centre and corners), no older than "
                         f"{earliest} for a composite starting {win0}. Register with "
                         "new_calibration_quadrat.py --farm. Not checked on the ground: confirm it "
                         "is mappable before you start, and do not move it toward visible solar."),
            }
            picked.append({"stem": stem, "k": k + 1, "props": props, "geometry": mapping(poly)})
            taken.append(poly)
            if region:
                used_regions.add(region)
            got += 1
        if got < counts[k]:
            print(f"  {aoi}: farm stratum {k + 1} short, {got} of {counts[k]} after {MAX_ATTEMPTS} draws")

    print(f"{aoi}: {len(picked)} farm candidates, {len(screened)} draws screened out on imagery "
          f"(seed {seed}, imagery no older than {earliest})")
    for c in picked:
        p = c["props"]
        print(f"  {c['stem']:<44} f{c['k']}  cell {p['source_grid_crop_frac']:>6.1%}"
              f"  box {p['own_crop_frac']:>6.1%} cropland  {p['own_n_buildings']:>6} bldg"
              f"  Esri {p['imagery_date']} {p['imagery_res_m']} m  {p['location']}")
    if args.dry_run:
        return picked

    out_dir.mkdir(parents=True, exist_ok=True)
    for p in mine:
        p.unlink()
    for c in picked:
        doc = {"type": "FeatureCollection", "name": f"{c['stem']}_candidate",
               "features": [{"type": "Feature", "properties": c["props"], "geometry": c["geometry"]}]}
        (out_dir / f"{c['stem']}_candidate.geojson").write_text(json.dumps(doc, indent=2) + "\n")
    if screened:
        log = out_dir / "screened_out.csv"
        new = not log.exists()
        with log.open("a", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(screened[0]))
            if new:
                wr.writeheader()
            wr.writerows(screened)
    print(f"  wrote {len(picked)} files to {out_dir}")
    return picked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--aoi", nargs="+", help="AOI(s) as in configs/aoi.yaml")
    who.add_argument("--bronze", action="store_true", help="every AOI whose atlas is Bronze")
    ap.add_argument("--strata", type=int, default=8, help="density bands of equal building share")
    ap.add_argument("--per-stratum", default="1",
                    help="boxes per band: one count, or one per band, sparsest first "
                         "(4,2,1,1,1,1,1,1)")
    ap.add_argument("--wave", type=int, default=1,
                    help="sampled boxes: 2 or more ADDS a wave to the earlier waves' strata "
                         "(same edges, kept clear of their boxes, its own seed, stems "
                         "<place>_s<k>w<n>) instead of redrawing them; --replace then "
                         "redraws only that wave")
    ap.add_argument("--side-m", type=float, default=2000.0)
    ap.add_argument("--dense-side-m", type=float, default=1000.0,
                    help=f"box side in cells denser than {DENSE_BLDG_KM2:g} bldg/km2")
    ap.add_argument("--min-spacing-km", type=float, default=20.0)
    ap.add_argument("--max-imagery-lag-months", type=int, default=12,
                    help="oldest acceptable Esri capture, in months before the compose window start")
    ap.add_argument("--seed", type=int, default=None, help="default: derived from the AOI name")
    ap.add_argument("--grid", type=Path, default=None, help="density grid, for a single --aoi")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--priority", action="store_true",
                      help="draw the purposive start-here boxes (dense, large roofs) instead")
    mode.add_argument("--farmland", action="store_true",
                      help="draw farm calibration areas for the ground-PV detector, stratified "
                           "by cropland instead of buildings")
    mode.add_argument("--pv-rich", action="store_true",
                      help="draw purposive boxes where a roofclf scoring (--score-dir) puts the "
                           "most likely-PV household roofs: rooftop positives for the fit")
    mode.add_argument("--false-alarm", metavar="NAME", default=None,
                      help="write one purposive box at the window pv_rich_review.csv names and "
                           "marks no_pv: where the classifier's high scores show no solar")
    mode.add_argument("--bright", action="store_true",
                      help="purposive town boxes where roofs are brighter in NIR/SWIR than in any "
                           "calibration area (needs scripts/roofclf_bright_screen.py's screen)")
    mode.add_argument("--towns", action="store_true",
                      help="draw town boxes at random (a random building's 1 km box, kept at the "
                           "--pv-rich town floor), with no PV signal: the level for towns")
    ap.add_argument("--exclude-box", action="append", default=[], metavar="W,S,E,N",
                    type=lambda v: tuple(float(x) for x in v.split(",")),
                    help="--priority: skip cells touching this box (repeatable), e.g. a "
                         "greenhouse district or a centre whose blocks read as large roofs")
    ap.add_argument("--n-priority", type=int, default=2,
                    help="start-here (or, with --pv-rich, PV-rich) boxes per AOI")
    ap.add_argument("--score-dir", type=Path, default=None,
                    help="--pv-rich (or --false-alarm, for its likely-roof count): a "
                         "roofclf-score-national prob/ directory, from a model that has not "
                         "seen this AOI's labels")
    ap.add_argument("--n-towns", type=int, default=6,
                    help="--towns: town boxes per AOI, registered ones included")
    ap.add_argument("--n-bright", type=int, default=2,
                    help="--bright: boxes per AOI, registered ones included")
    ap.add_argument("--bright-spacing-km", type=float, default=20.0,
                    help="--bright: between box centres, so each box is another town")
    ap.add_argument("--town-spacing-km", type=float, default=2.0,
                    help="--towns: between box centres, and from registered areas and candidates")
    ap.add_argument("--pv-rich-spacing-km", type=float, default=4.0,
                    help="--pv-rich: from each other, registered quadrats and candidates")
    ap.add_argument("--per-province", type=int, default=2,
                    help="--pv-rich: at most this many boxes per province")
    ap.add_argument("--pv-rich-min-density", type=float, default=PV_RICH_MIN_DENSITY,
                    help="--pv-rich and --towns: a window's own buildings per km2 (towns only)")
    ap.add_argument("--pv-rich-confirmed-only", action="store_true",
                    help="--pv-rich: only windows pv_rich_review.csv marks 'panels'")
    ap.add_argument("--farm-side-m", type=float, default=3000.0,
                    help="--farmland box side (farm PV is sparse: about 2 arrays per km2 in 'Amran)")
    ap.add_argument("--farm-min-crop", type=float, default=0.01,
                    help="--farmland: skip cells with less cropland than this share")
    ap.add_argument("--window-start", default=None,
                    help="for an AOI with no compose_window in configs/aoi.yaml: the "
                         "start of the composite window the imagery gate measures against. "
                         "Pakistan's composites were built 2026-07-04 with compose's default then, "
                         "2025-11-01, and carry no window tag, so this is the recorded default, "
                         "not a value read from the files")
    ap.add_argument("--replace", action="store_true",
                    help="redraw an AOI's sampled (or, with --priority / --farmland / --pv-rich "
                         "/ --towns, those) candidates")
    ap.add_argument("--dry-run", action="store_true", help="draw and report, write nothing")
    args = ap.parse_args()
    os.chdir(ROOT)
    aois = bronze_aois() if args.bronze else args.aoi
    if args.grid and len(aois) != 1:
        raise SystemExit("--grid applies to a single --aoi")
    for aoi in aois:
        (propose_priority if args.priority else propose_farmland if args.farmland
         else propose_pv_rich if args.pv_rich else propose_false_alarm if args.false_alarm
         else propose_towns if args.towns else propose_bright if args.bright else propose)(aoi, args)
    if not args.dry_run:
        print("next: pixi run calib-publish")
    return 0


if __name__ == "__main__":
    sys.exit(main())

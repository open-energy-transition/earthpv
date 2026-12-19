#!/usr/bin/env python
"""Review pages for roofclf's human checks, one roof at a time on Esri and Mapbox imagery.

`pixi run roofclf-review` (2026-11-19) works like the solar farm and large installation
reviews (`blob-review`, `large-review`): `draw` makes a country's page, a reviewer judges each
roof with keys 1-4 and exports, `apply` records the export, and `status` lists every page and
refreshes `data/roofclf_review/index.html`, the page of pages. It is a standing step after
every national scoring pass (`earthpv roofclf-score-national`), for every country with a
roofclf half: scoring well on the curated calibration areas is no evidence roofclf works on
the rest of the country (docs/methods/roofclf-national-validation.md).

- `draw` (the random cells, open question 3): `--n-cells` (20) cells drawn uniformly from the
  cells where the national scoring flagged a roof, by default only those inside the density
  domain the atlas prices (`--all-cells` takes every scored cell), through
  `tile_roofclf_detections_geojson.py --random-cells --in-domain` into
  `results/<aoi>_roofclf_random_<seed>/` (seed: today's date unless `--seed`), with blank rows
  for its cells in the country's validation log. The page shows a random `--per-cell` (20) of
  each cell's flagged roofs, interleaved so that stopping after k rounds leaves k judged roofs
  in every cell. Scores stay off the page (`review_key_open_after_review.csv` holds them). A
  batch already drawn is reused (`--redraw` draws its roofs again, not its cells), and one
  drawn from another scoring than the current one is refused: pass a fresh `--seed`. Without
  `--batch` or `--seed`, a country's batch is `BATCH_OF`'s (Pakistan: seed 20261107, the
  batch behind its published scoring, drawn from every scored cell before draws kept to the
  domain) or its newest.
- `apply` (alias `log`): fills the batch's rows of the validation log
  (`results/roofclf_random_validation_log.csv` for Pakistan,
  `results/<aoi>_roofclf_random_validation_log.csv` elsewhere, the files the atlas quality
  checklist reads) and writes `review_result.json`: precision of the flagged roofs, each cell
  weighted by its flagged count, over all judged cells and over those inside the domain.
- `level`: the blind score-level review (`roofclf_level_review.py draw`, open question 1); its
  export goes to `roofclf_level_review.py analyze --verdicts <export>`.
- `status`: every page, what `apply` has recorded, and the page of pages.

Each roof shows six panels: the roof and its 20 m yard (the parcel label roofclf is trained on),
the roof close up, and 300 m around it, on Esri World Imagery (with its capture date) and on
Mapbox Satellite (Mapbox publishes no capture date). The browser fetches both when the roof is
shown and nothing of either is stored (2026-11-19: Esri's terms allow no saving of its imagery,
so the Esri panels saved by earlier pages are deleted when a page is built again). The two are
separate captures, so a small array blurred or missing on one is often plain on the other. Both
panels of a pair show exactly the same ground (`view`; the Esri tiles stop at the deepest level
Esri holds at the roof, from its metadata, cached in the page's `esri_meta.json`), with the
outline and the dashed 20 m ring drawn over them; key `o` hides the lines (a line can hide a
small array).

Each needs a key: an ArcGIS API key (Location services > Basemaps, from ArcGIS Location
Platform) in `~/.config/earthpv/arcgis_api_key` (or `ARCGIS_API_KEY`), and a public Mapbox `pk.`
token in `~/.config/earthpv/mapbox_token` (or `MAPBOX_ACCESS_TOKEN`), each written into the
pages. Without one the page asks each reviewer for theirs and keeps it in their browser;
`--no-esri-key` and `--no-mapbox-token` leave them out of pages meant for other people. A roof
costs three Static Images requests and a few dozen Esri tiles to show, as many to preload.

    pixi run roofclf-review draw --aoi pakistan
    pixi run roofclf-review level --aoi pakistan
    pixi run roofclf-review apply --aoi pakistan --reviewer "<name>" --verdicts <the export>
    pixi run roofclf-review status
    pixi run roofclf-review draw --aoi <aoi> --calib-dir <its roof-classifier fit>   # elsewhere

Pages land in `data/roofclf_review/` (-> /home), one folder per page. Rendering again keeps
each page's codes and the key its progress is saved under, so verdicts already given in the
browser stay attached.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

PACKAGES = ROOT / "data" / "roofclf_review"
PANEL = 480
TILE = 512             # Mapbox GL's tile: zoom z draws the world TILE * 2**z pixels wide
MAX_ZOOM = 22.0        # the Static Images API's
CLOSE_MIN_M = 60.0     # the roof-and-yard panels show at least this much ground
TIGHT_MIN_M = 24.0     # the close-up shows at least this much
CONTEXT_M = 300.0
WORKERS = 6
R_EARTH = 6378137.0
MAX_IMAGERY_LAG_MONTHS = 12   # the level review's own gate (`roofclf_level_review.py draw`)
MAPBOX_TOKEN_FILE = Path.home() / ".config" / "earthpv" / "mapbox_token"
# The batch behind each country's published scoring, taken when neither --batch nor --seed
# is given. Pakistan's was drawn for the 41-area refit from every scored cell (12 of its 20
# cells lie inside the domain), before draws kept to the domain.
BATCH_OF = {"pakistan": "results/pakistan_roofclf_q41_validation"}
# Composite window starts of AOIs whose configs/aoi.yaml names no compose_window.
WINDOW_START = {"pakistan": "2025-11-01"}
# The page's verdicts and what each check counts them as. Bright roof is Not PV, kept apart
# so the bright-roof over-credit can be studied (owner, 2026-11-10).
LEVEL_OF = {"pv": "yes", "no_pv": "no", "bright_roof": "no", "unsure": "unclear"}
CELL_OF = {"pv": "real", "no_pv": "false_positive", "bright_roof": "false_positive",
           "unsure": "unclear"}
LOG_FIELDS = ["date", "reviewer", "cell", "seed", "threshold", "n_real", "n_false_positive",
              "n_unclear", "notes"]


def rel(p: Path) -> str:
    p = Path(p)
    try:
        return str(p.resolve().relative_to(ROOT)) if p.is_absolute() else str(p)
    except ValueError:
        return str(p)


# --------------------------------------------------------------------------- a country's files


def calib_dir_of(aoi: str) -> Path:
    """The roof-classifier fit behind a country's scoring (`--calib-dir` overrides)."""
    return ROOT / ("data/roofclf" if aoi == "pakistan" else f"data/roofclf_{aoi}")


def labels_dir_of(aoi: str) -> Path:
    """Where a country's calibration areas live (Pakistan's stay flat in data/labels/)."""
    return ROOT / ("data/labels" if aoi == "pakistan" else f"data/labels/{aoi}")


def scoring_dir_of(aoi: str) -> Path:
    return ROOT / "data" / "roofclf_national_with_sppi" / aoi / "prob"


def log_of(aoi: str) -> Path:
    """The country's random-cell log, the file the atlas quality checklist reads."""
    from earthpv.quality import ROOFCLF_LOG

    return ROOT / ROOFCLF_LOG.get(aoi, Path("results") / f"{aoi}_roofclf_random_validation_log.csv")


def window_start_of(aoi: str) -> str | None:
    import yaml

    if aoi in WINDOW_START:
        return WINDOW_START[aoi]
    cfg = (yaml.safe_load((ROOT / "configs" / "aoi.yaml").read_text())["aois"] or {}).get(aoi) or {}
    win = cfg.get("compose_window")
    return str(win[0]) if win else None


def country_name(aoi: str) -> str:
    """As `release_leads.country_name` gives it (the AOI key `turkiye` is not English)."""
    return {"turkiye": "Turkey"}.get(aoi, aoi.replace("_", " ").title())


def scoring_fingerprint(roofclf_dir: Path) -> str | None:
    p = Path(roofclf_dir) / "_model.json"
    return json.loads(p.read_text()).get("fingerprint") if p.exists() else None


def mapbox_token(a) -> str | None:
    """A public Mapbox token to write into the page, or None (the page then asks)."""
    if getattr(a, "no_mapbox_token", False):
        return None
    tok = os.environ.get("MAPBOX_ACCESS_TOKEN", "").strip()
    if not tok and MAPBOX_TOKEN_FILE.exists():
        tok = MAPBOX_TOKEN_FILE.read_text().strip()
    if not tok:
        print(f"no Mapbox token ({MAPBOX_TOKEN_FILE} or MAPBOX_ACCESS_TOKEN): the page will ask "
              "each reviewer for one")
        return None
    if not tok.startswith("pk."):
        raise SystemExit(f"the Mapbox token in {MAPBOX_TOKEN_FILE} is not a public token (pk.): "
                         "a secret token must never be written into a page")
    return tok


def esri_key(skip: bool = False) -> str | None:
    """The ArcGIS API key to write into the page, or None (the page then asks)."""
    from build_review_page import esri_key as key

    return key(skip)


# --------------------------------------------------------------------------- imagery


def merc(lon: float, lat: float) -> tuple[float, float]:
    """Web Mercator by hand: pyproj transformers are not safe to share between threads."""
    lat = max(min(lat, 85.0), -85.0)
    return (R_EARTH * math.radians(lon),
            R_EARTH * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def view(lon: float, lat: float, side_m: float) -> tuple[float, tuple]:
    """The Mapbox zoom for a PANEL-pixel square about `side_m` metres of ground across at
    lon/lat, and the Web Mercator box that square shows. The zoom is rounded to the two
    decimals Mapbox keeps and the box follows from the rounded zoom, so the Esri panel asks
    for exactly the ground the Mapbox panel shows and one drawn outline fits both."""
    z = math.log2(2 * math.pi * R_EARTH * PANEL * math.cos(math.radians(lat)) / (TILE * side_m))
    z = round(min(z, MAX_ZOOM), 2)
    half = PANEL / 2 * 2 * math.pi * R_EARTH / (TILE * 2 ** z)
    x, y = merc(lon, lat)
    return z, (x - half, y - half, x + half, y + half)


def to_px(coords, box) -> list[tuple[float, float]]:
    s = PANEL / (box[2] - box[0])
    out = []
    for lon, lat in coords:
        x, y = merc(lon, lat)
        out.append(((x - box[0]) * s, (box[3] - y) * s))
    return out


def rings_of(geom):
    for part in getattr(geom, "geoms", [geom]):
        if part.geom_type == "Polygon":
            yield from [part.exterior, *part.interiors]
        else:
            yield part


def ground_extent(geom) -> float:
    """The larger side of `geom`'s lon/lat bounds, in metres."""
    w, s, e, n = geom.bounds
    lat = (s + n) / 2
    return max((e - w) * 111_320.0 * math.cos(math.radians(lat)), (n - s) * 110_540.0)


SCALES = ("yard", "close", "context")
CAPTION = {"yard": "roof and its 20 m yard, {side:,.0f} m across",
           "close": "roof close up, {side:,.0f} m across",
           "context": "{side:,.0f} m around"}


def views(roof, ring) -> tuple[float, float, dict]:
    """Centre and, per scale, (ground side in m, Mapbox zoom, Web Mercator box)."""
    w, s, e, n = roof.bounds
    lon, lat = (w + e) / 2, (s + n) / 2
    roof_m = ground_extent(roof)
    yard_m = ground_extent(ring) if ring is not None else roof_m + 40.0
    sides = {"yard": max(CLOSE_MIN_M, 1.2 * yard_m), "close": max(TIGHT_MIN_M, 1.8 * roof_m),
             "context": max(CONTEXT_M, 2.5 * yard_m)}
    return lon, lat, {k: (side, *view(lon, lat, side)) for k, side in sides.items()}


def svg_path(coords, box) -> str:
    pts = to_px(coords, box)
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def overlays(roof, ring, box, scale: str) -> list[list[str]]:
    """What the page draws over a panel: `[class, svg path]` in its 480 x 480 frame."""
    if scale == "close":   # corner marks only: the close-up is for the roof's own surface
        w, s, e, n = roof.bounds
        (x0, y1), (x1, y0) = to_px([(w, s), (e, n)], box)
        x0, y0, x1, y1, arm = x0 - 8, y0 - 8, x1 + 8, y1 + 8, 12
        return [["corner", f"M{cx + sx * arm:.1f} {cy:.1f} L{cx:.1f} {cy:.1f} "
                           f"L{cx:.1f} {cy + sy * arm:.1f}"]
                for cx, cy, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1),
                                       (x1, y1, -1, -1))]
    out = [["outline", svg_path(r.coords, box)] for r in rings_of(roof)]
    if ring is not None:
        out += [["ring", svg_path(r.coords, box)] for r in rings_of(ring)]
    return out


def esri_levels(rows: list[dict], out: Path, force: bool) -> dict[str, dict]:
    """Each roof's Esri capture date and deepest tile level (metadata only, cached in the
    page's esri_meta.json), and the Esri panels earlier pages saved in `crops/` deleted: Esri's
    terms allow no saving of its imagery (2026-11-19). The page fetches the tiles itself."""
    from build_review_page import esri_meta

    points = {}
    for r in rows:
        w, s, e, n = r["roof"].bounds
        points[r["code"]] = ((w + e) / 2, (s + n) / 2)
    meta = esri_meta(points, out / "esri_meta.json", workers=WORKERS, force=force)
    crops = out / "crops"
    if crops.is_dir():
        saved = sorted(crops.glob("*.jpg"))
        for f in saved:
            f.unlink()
        if not any(crops.iterdir()):
            crops.rmdir()
        if saved:
            print(f"  {len(saved)} saved Esri panels of the earlier page deleted")
    return meta


def earliest_date(window_start: str) -> date:
    w = date.fromisoformat(window_start)
    m = w.year * 12 + w.month - 1 - MAX_IMAGERY_LAG_MONTHS
    return date(m // 12, m % 12 + 1, 1)


def page_items(rows: list[dict], meta: dict[str, dict], earliest: date | None) -> list[dict]:
    items = []
    for r in rows:
        lon, lat, vs = views(r["roof"], r["ring"])
        m = meta.get(r["code"]) or {}
        d = r.get("imagery_date") or m.get("date") or ""
        old = earliest is not None and d and date.fromisoformat(d) < earliest
        label = f"Esri captured {d or 'on an unknown date'}; Mapbox publishes no date"
        if old:
            label += (" · the Esri capture is older than the composite: no panels there is "
                      "unsure, unless Mapbox shows the roof clearly")
        panels = []
        for source in ("Esri", "Mapbox"):
            for scale, (side, z, box) in vs.items():
                cap = CAPTION[scale].format(side=side)
                if source == "Esri" and scale == "yard" and d:
                    cap += f", captured {d}"
                p = {"cap": html.escape(f"{source}: {cap}"),
                     "draw": overlays(r["roof"], r["ring"], box, scale)}
                if source == "Esri":
                    p["esri"] = [round(lon, 7), round(lat, 7), z, m.get("max_level")]
                else:
                    p["mapbox"] = [round(lon, 7), round(lat, 7), z]
                panels.append(p)
        w, s, e, n = r["roof"].bounds
        items.append({"code": r["code"], "date": d, "date_label": label, "panels": panels,
                      "lon": round(lon, 7), "lat": round(lat, 7),
                      "bbox": [round(w - 0.0006, 6), round(s - 0.0006, 6),
                               round(e + 0.0006, 6), round(n + 0.0006, 6)]})
    return items


GUIDE = r"""      <ul>
        <li><b>PV</b>: solar panels on the roof inside the yellow outline, or a small array on
          the ground inside the dashed 20 m ring that belongs to this building (a yard or
          courtyard array). Rows of dark blue-grey rectangles, often in a tidy block, sometimes
          on a frame that casts a shadow. One small panel counts, on either imagery.</li>
        <li><b>Not PV</b>: no panels on this roof or in its yard, and the imagery is sharp and
          recent enough to show them. A solar water heater (a round tank with a short sloping
          collector) is <b>not</b> PV; nor are skylights, dark tanks, tin sheets, tarps or
          laundry. Panels on a neighbour's roof do not count.</li>
        <li><b>Unsure</b>: you cannot tell: blurred, clouded, shadowed, the outline sits on
          something that is not a roof, or neither capture is recent enough to show panels.
          Unsure answers are left out of the estimate, never counted as no.</li>
        <li><b>Bright roof</b>: not PV, and the roof is very bright (white or light metal, a
          reflective coating). It counts as Not PV; the label keeps these apart because the
          classifier over-credits bright roofs.</li>
      </ul>
      <p>Top row Esri, bottom row Mapbox, the same ground in each column: the roof and its
        yard, the roof close up (corner marks only), 300 m around. They are separate captures:
        panels missing from one may be plain on the other. Esri's date is under the panels;
        Mapbox publishes none. Newer imagery is often a link away (Google, Bing). Keys:
        <kbd>1</kbd> PV, <kbd>2</kbd> Not PV, <kbd>3</kbd> unsure, <kbd>4</kbd> bright roof,
        <kbd>o</kbd> hide or show the lines, <kbd>&larr;</kbd> <kbd>&rarr;</kbd> step,
        <kbd>n</kbd> note.</p>
__ORDER__"""

ORDER_LEVEL = r"""      <p>No score is shown, on purpose. Go in order: the order is random, so stopping early
        still leaves a random part of every score band, and the estimate exists once each band
        has three answers (about roof 60 for small roofs, 260 for large ones). Export whenever
        you stop, then run<br><code>pixi run python scripts/roofclf_level_review.py analyze
        --aoi __AOI__ --verdicts &lt;the export&gt;</code></p>"""

ORDER_CELLS = r"""      <p>Every roof here was flagged by the classifier, drawn at random from __NCELLS__ random
        cells. No score is shown, on purpose. Go in order: the roofs are interleaved cell by
        cell, so stopping after any round leaves the same number judged in every cell. Export
        whenever you stop, then run<br><code>pixi run roofclf-review apply --aoi __AOI__
        __BATCHARG__--reviewer "&lt;name&gt;" --verdicts &lt;the export&gt;</code></p>"""


def write(out: Path, name: str, items: list[dict], guide: str, title: str, store: str,
          export_name: str, token: str | None, esri_key: str | None) -> Path:
    from build_review_page import write_page

    (out / "page.json").write_text(json.dumps({"roofs": len(items)}) + "\n")
    return write_page(out / "index.html", name, items, guide=guide, title=title, store=store,
                      export_name=export_name, back="../index.html", bright_roof=True,
                      mapbox_token=token, esri_key=esri_key)


# --------------------------------------------------------------------------- level review


def cmd_level(a) -> int:
    from shapely.geometry import shape

    src = a.review_dir or ROOT / "results" / f"{a.aoi}_roofclf_level_review"
    design = json.loads((src / "design.json").read_text())
    gj = json.loads((src / "review.geojson").read_text())
    roofs, rings = {}, {}
    for f in gj["features"]:
        p = f["properties"]
        sid = int(p["sample_id"])
        (roofs if p["earthpv"] == "review_roof" else rings)[sid] = shape(f["geometry"])
    sheet = pd.read_csv(src / "review_sheet.csv", dtype={"imagery_date": str})
    rows = [{"code": f"{sid:03d}", "roof": roofs[sid], "ring": rings.get(sid),
             "imagery_date": d if isinstance(d, str) else ""}
            for sid, d in zip(sheet["sample_id"], sheet["imagery_date"])]
    out = PACKAGES / f"{a.aoi}_level_{design['seed']}"
    print(f"{len(rows)} roofs from {src} -> {out}")
    token = mapbox_token(a)
    out.mkdir(parents=True, exist_ok=True)
    meta = esri_levels(rows, out, a.force)
    items = page_items(rows, meta, earliest_date(design["imagery_gate"]["window_start"]))
    guide = GUIDE.replace("__ORDER__", ORDER_LEVEL).replace("__AOI__", a.aoi)
    page = write(out, f"{country_name(a.aoi)}, drawn {design['generated_utc'][:10]}", items,
                 guide, "roofclf score-level review", f"roofclf_level:{a.aoi}:{design['seed']}",
                 f"{a.aoi}_level_review_verdicts.csv", token, esri_key(a.no_esri_key))
    (out / "SOURCE").write_text(f"{rel(src)}\n")
    print(f"{len(items)} roofs on {page}")
    write_hub()
    return 0


# --------------------------------------------------------------------------- random cells


def default_batch(aoi: str) -> Path | None:
    """A country's batch when none is named: `BATCH_OF`'s, else the newest drawn."""
    if aoi in BATCH_OF:
        return ROOT / BATCH_OF[aoi]
    drawn = sorted(ROOT.glob(f"results/{aoi}_roofclf_random_*/review_design.json"),
                   key=lambda p: p.stat().st_mtime)
    return drawn[-1].parent if drawn else None


def batch_of(a, fresh: bool) -> tuple[Path, int | None]:
    """The batch folder `draw` or `apply` works on, and the seed a fresh draw takes."""
    if a.batch:
        return a.batch, a.seed
    if a.seed is not None:
        return ROOT / "results" / f"{a.aoi}_roofclf_random_{a.seed}", a.seed
    if (b := default_batch(a.aoi)) is not None:
        return b, None
    if not fresh:
        raise SystemExit(f"{a.aoi} has no random-cell batch: `draw` one first")
    seed = int(date.today().strftime("%Y%m%d"))
    return ROOT / "results" / f"{a.aoi}_roofclf_random_{seed}", seed


def batch_tiles(batch: Path):
    """Every flagged roof of a random-cell batch, and the batch's seed, threshold, scoring."""
    import geopandas as gpd

    parts, meta = [], None
    for f in sorted(batch.glob("*_tiles_*.geojson")):
        d = json.loads(f.read_text())
        m = d.get("earthpv") or {}
        if m.get("selection") != "random":
            continue
        meta = meta or m
        if not d["features"]:
            continue
        g = gpd.GeoDataFrame.from_features(d["features"], crs="EPSG:4326")
        g["source"] = f.name
        parts.append(g)
    if not parts:
        raise SystemExit(f"{batch}: no random-cell tiles (`*_tiles_*.geojson`, selection random)")
    return pd.concat(parts, ignore_index=True), meta


def draw_cells(a, batch: Path, seed: int) -> None:
    """The tiles of a fresh batch (`tile_roofclf_detections_geojson.py --random-cells`) and
    blank rows for its cells in the country's validation log."""
    from earthpv.roofclf import check_scoring_matches_calibration

    scoring = a.roofclf_dir or scoring_dir_of(a.aoi)
    calib = a.calib_dir or calib_dir_of(a.aoi)
    if not scoring.exists():
        raise SystemExit(f"{scoring} not found: run `earthpv roofclf-score-national --aoi "
                         f"{a.aoi}` first, or pass --roofclf-dir")
    if not (calib / "summary.json").exists():
        raise SystemExit(f"{calib / 'summary.json'} not found: pass --calib-dir, the "
                         "roof-classifier fit the national scoring used")
    check_scoring_matches_calibration(scoring, calib)
    threshold = float(json.loads((calib / "summary.json").read_text())["deployment_threshold"])
    cmd = [sys.executable, str(ROOT / "scripts" / "tile_roofclf_detections_geojson.py"),
           "--aoi", a.aoi, "--random-cells", str(a.n_cells), "--seed", str(seed),
           "--roofclf-dir", str(scoring), "--threshold", str(threshold),
           "--labels-dir", str(labels_dir_of(a.aoi)), "--out-dir", str(batch)]
    if not a.all_cells:
        cmd.append("--in-domain")
        dens = calib / "national_cell_density.parquet"
        if dens.exists():
            cmd += ["--cell-density", str(dens)]
    print("drawing the cells:", " ".join(cmd[1:]), flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT)
    tiles, _ = batch_tiles(batch)
    log = a.log or log_of(a.aoi)
    rows = []
    if log.exists():
        with log.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
    held = {(r["cell"], str(r["seed"])) for r in rows}
    note = f"scoring {rel(scoring)}; tiles and review sample in {rel(batch)}/"
    new = [{"date": date.today().isoformat(), "reviewer": "", "cell": c, "seed": str(seed),
            "threshold": f"{threshold:.4f}", "n_real": "", "n_false_positive": "",
            "n_unclear": "", "notes": note}
           for c in sorted(tiles["cell"].unique()) if (c, str(seed)) not in held]
    fresh_file = not log.exists()
    with log.open("a", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
        if fresh_file:
            wr.writeheader()
        wr.writerows(new)
    print(f"{len(new)} blank rows for seed {seed} added to {rel(log)}")


def cmd_draw(a) -> int:
    from propose_calibration_candidates import esri_capture

    batch, seed = batch_of(a, fresh=True)
    if not any(batch.glob("*_tiles_*.geojson")):
        if seed is None:
            raise SystemExit(f"{batch} holds no tiles: pass --seed to draw a batch there")
        draw_cells(a, batch, seed)
    tiles, meta = batch_tiles(batch)
    seed = int(meta["seed"])
    scoring = Path(meta.get("roofclf_dir") or scoring_dir_of(a.aoi))
    scoring = scoring if scoring.is_absolute() else ROOT / scoring
    design_path = batch / "review_design.json"
    design = json.loads(design_path.read_text()) if design_path.exists() else {}
    drawn_fp = design.get("scoring_fingerprint")
    now_fp = scoring_fingerprint(scoring)
    if drawn_fp and now_fp and drawn_fp != now_fp and not a.allow_old_scoring:
        raise SystemExit(f"{rel(batch)} was drawn from scoring {drawn_fp}, but {rel(scoring)} is "
                         f"now {now_fp}: draw a new batch with a fresh --seed (or "
                         "--allow-old-scoring to page the old one)")
    sample_path = batch / "review_sample.csv"
    if tiles.duplicated(["source", "candidate_id"]).any():
        raise SystemExit(f"{batch}: (tile, candidate_id) is not unique")
    if sample_path.exists() and not a.redraw:
        sample = pd.read_csv(sample_path, dtype={"code": str, "cell": str, "imagery_date": str})
        print(f"reusing {rel(sample_path)} ({len(sample)} roofs); --redraw draws them again")
    else:
        rng = np.random.default_rng(seed)
        picks = []
        cells = sorted(tiles["cell"].unique())
        cell_order = {c: k for k, c in enumerate(rng.permutation(cells))}
        for cell in cells:
            idx = tiles.index[tiles["cell"] == cell].to_numpy()
            take = rng.permutation(idx)[: a.per_cell if a.per_cell > 0 else len(idx)]
            picks += [(rank, cell_order[cell], i) for rank, i in enumerate(take)]
        picks.sort()
        sel = tiles.loc[[i for _, _, i in picks]].reset_index(drop=True)
        sel["round"] = [rank + 1 for rank, _, _ in picks]
        cent = sel.geometry.representative_point()
        print(f"{len(sel)} of {len(tiles)} flagged roofs drawn (up to {a.per_cell} per cell, "
              f"seed {seed}); reading their Esri capture dates")
        with ThreadPoolExecutor(WORKERS) as pool:
            caps = list(pool.map(lambda p: esri_capture(p.x, p.y), cent))
        n_flagged = tiles.groupby("cell").size()
        sample = pd.DataFrame({
            "code": [f"{k:03d}" for k in range(1, len(sel) + 1)], "round": sel["round"],
            "cell": sel["cell"], "candidate_id": sel["candidate_id"].astype(int),
            "source": sel["source"], "lon": cent.x.round(7), "lat": cent.y.round(7),
            "roof_area_m2": sel["roof_area_m2"], "imagery_date": [
                c["date"].isoformat() if c else "" for c in caps],
            "cell_n_flagged": sel["cell"].map(n_flagged).astype(int)})
        sample.to_csv(sample_path, index=False)
        # Scores for after the review, apart from what the page reads.
        sel[["cell", "candidate_id", "p_roofclf", "sppi", "osm_matched"]].assign(
            code=sample["code"]).to_csv(batch / "review_key_open_after_review.csv", index=False)
        design = {
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "aoi": a.aoi, "batch_seed": seed, "threshold": meta.get("threshold"),
            "roofclf_dir": meta.get("roofclf_dir"), "scoring_fingerprint": now_fp,
            "domain_bldg_km2": meta.get("domain_bldg_km2"),
            "log": rel(a.log or log_of(a.aoi)), "per_cell": a.per_cell,
            "window_start": a.window_start or window_start_of(a.aoi),
            "n_cells": int(tiles["cell"].nunique()), "n_flagged": int(len(tiles)),
            "n_sampled": int(len(sample)),
            "design": "simple random sample of flagged roofs within each cell, interleaved by "
                      "round; a cell's precision is its judged share, the batch's the cells' "
                      "shares weighted by their flagged counts",
            "verdicts": CELL_OF}
        design_path.write_text(json.dumps(design, indent=1) + "\n")
        print(f"wrote {rel(sample_path)}")
    window = a.window_start or design.get("window_start") or window_start_of(a.aoi)
    key = tiles.set_index(["source", "candidate_id"]).geometry
    roofs = [key.loc[(s, int(i))] for s, i in zip(sample["source"], sample["candidate_id"])]
    rings = yard_rings(roofs)
    rows = [{"code": c, "roof": g, "ring": r, "imagery_date": d if isinstance(d, str) else ""}
            for c, g, r, d in zip(sample["code"], roofs, rings, sample["imagery_date"])]
    out = PACKAGES / f"{a.aoi}_cells_{seed}"
    token = mapbox_token(a)
    out.mkdir(parents=True, exist_ok=True)
    meta = esri_levels(rows, out, a.force)
    items = page_items(rows, meta, earliest_date(window) if window else None)
    home = default_batch(a.aoi)
    batch_arg = "" if home is not None and home.resolve() == batch.resolve() \
        else f"--batch {rel(batch)} "
    guide = (GUIDE.replace("__ORDER__", ORDER_CELLS).replace("__AOI__", a.aoi)
             .replace("__NCELLS__", str(tiles["cell"].nunique()))
             .replace("__BATCHARG__", batch_arg))
    page = write(out, f"{country_name(a.aoi)}, batch seed {seed}", items, guide,
                 "roofclf random-cell review", f"roofclf_cells:{a.aoi}:{seed}",
                 f"{a.aoi}_cells_{seed}_verdicts.csv", token, esri_key(a.no_esri_key))
    (out / "SOURCE").write_text(f"{rel(batch)}\n")
    print(f"{len(items)} roofs on {page}")
    write_hub()
    return 0


def yard_rings(geoms):
    """Each footprint's 20 m ring (the parcel label's `YARD_RING_M`), in its own UTM zone."""
    import geopandas as gpd

    from earthpv.roofclf import YARD_RING_M

    gs = gpd.GeoSeries(list(geoms), crs=4326)
    out = [None] * len(gs)
    zone = ((gs.centroid.x + 180) // 6).astype(int) + 1
    for z in zone.unique():
        idx = np.flatnonzero(zone == z)
        epsg = (32600 if gs.iloc[idx[0]].centroid.y >= 0 else 32700) + int(z)
        ring = gs.iloc[idx].to_crs(epsg).buffer(YARD_RING_M).exterior.to_crs(4326)
        for i, r in zip(idx, ring):
            out[i] = r
    return out


def read_export(path: Path) -> pd.DataFrame:
    v = pd.read_csv(path, dtype=str).fillna("")
    if not {"code", "verdict"} <= set(v.columns):
        raise SystemExit(f"{path}: not a review page export (needs code and verdict columns)")
    bad = sorted(set(v["verdict"]) - set(CELL_OF) - {""})
    if bad:
        raise SystemExit(f"{path}: unknown verdicts {bad}")
    return v[v["verdict"] != ""]


def weighted_precision(per: pd.DataFrame) -> float:
    return float((per["n_flagged"] * per["precision"]).sum() / per["n_flagged"].sum())


def cmd_apply(a) -> int:
    from earthpv.density import calibrated_density_range

    batch, _ = batch_of(a, fresh=False)
    design = json.loads((batch / "review_design.json").read_text())
    log_path = a.log or (ROOT / design["log"] if design.get("log") else log_of(a.aoi))
    sample = pd.read_csv(batch / "review_sample.csv", dtype={"cell": str, "code": str})
    sample["code"] = sample["code"].str.zfill(3)
    v = read_export(a.verdicts)
    v["code"] = v["code"].str.zfill(3)
    unknown = sorted(set(v["code"]) - set(sample["code"]))
    if unknown:
        raise SystemExit(f"verdicts for codes not in this batch's sample: {unknown[:10]}")
    s = sample.merge(v[["code", "verdict", "note"]], on="code", how="left")
    s["kind"] = s["verdict"].map(CELL_OF)
    grid = pd.read_parquet(a.grid, columns=["cell", "bldg_density_km2"])
    dens = grid.set_index("cell")["bldg_density_km2"]
    lo, hi = calibrated_density_range(a.aoi)
    per = []
    for cell, g in s.groupby("cell"):
        k = g["kind"].value_counts()
        real, fp, unclear = int(k.get("real", 0)), int(k.get("false_positive", 0)), int(k.get("unclear", 0))
        d = float(dens.get(cell, np.nan))
        per.append({"cell": cell, "n_flagged": int(g["cell_n_flagged"].iloc[0]),
                    "n_sampled": len(g), "n_judged": real + fp + unclear, "n_real": real,
                    "n_false_positive": fp, "n_unclear": unclear,
                    "n_bright_roof": int((g["verdict"] == "bright_roof").sum()),
                    "precision": real / (real + fp) if real + fp else np.nan,
                    "bldg_density_km2": round(d, 1),
                    "in_domain": bool(lo <= d <= hi) if np.isfinite(d) else False})
    per = pd.DataFrame(per)
    judged = per[per["n_real"] + per["n_false_positive"] > 0]

    # The log: one row per cell of this batch, filled where the cell has a verdict.
    with log_path.open() as fh:
        log = list(csv.DictReader(fh))
        fields = list(log[0].keys())
    today = a.date or date.today().isoformat()
    written, refused = 0, []
    for r in log:
        if str(r["seed"]) != str(design["batch_seed"]):
            continue
        p = per[per["cell"] == r["cell"]]
        if p.empty or p["n_judged"].iloc[0] == 0:
            continue
        p = p.iloc[0]
        if any(r[c] for c in ("n_real", "n_false_positive", "n_unclear")) and not a.force:
            refused.append(r["cell"])
            continue
        note = (f"review page {today}: {p.n_judged} of {p.n_flagged} flagged roofs judged, "
                f"random within the cell ({p.n_sampled} drawn); {p.n_bright_roof} bright roofs "
                f"among the false positives; {'in' if p.in_domain else 'outside'} the density "
                f"domain ({p.bldg_density_km2:g} bldg/km2)")
        r.update({"date": today, "reviewer": a.reviewer, "n_real": str(p.n_real),
                  "n_false_positive": str(p.n_false_positive), "n_unclear": str(p.n_unclear),
                  "notes": (r["notes"] + "; " if r["notes"] else "") + note})
        written += 1
    if refused:
        raise SystemExit(f"cells {refused} already hold counts in {log_path}; --force overwrites")
    missing = sorted(set(judged["cell"]) - {r["cell"] for r in log
                                            if str(r["seed"]) == str(design["batch_seed"])})
    if missing:
        raise SystemExit(f"cells {missing} of seed {design['batch_seed']} have no row in {log_path}")
    with log_path.open("w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=fields)
        wr.writeheader()
        wr.writerows(log)

    result = {"batch": rel(batch), "reviewer": a.reviewer, "date": today,
              "threshold": design["threshold"], "roofclf_dir": design["roofclf_dir"],
              "density_domain_bldg_km2": [lo, hi], "cells": per.to_dict("records")}
    rng = np.random.default_rng(int(design["batch_seed"]))
    for name, part in (("all_cells", judged), ("in_domain", judged[judged["in_domain"]])):
        if part.empty:
            continue
        boots = []
        rows = {c: s[(s["cell"] == c) & s["kind"].isin(["real", "false_positive"])]["kind"]
                .eq("real").to_numpy() for c in part["cell"]}
        for _ in range(2000):
            cs = part.iloc[rng.integers(0, len(part), len(part))]
            prec = [rows[c][rng.integers(0, len(rows[c]), len(rows[c]))].mean() for c in cs["cell"]]
            boots.append(float((cs["n_flagged"].to_numpy() * np.array(prec)).sum()
                               / cs["n_flagged"].sum()))
        result[name] = {"n_cells": int(len(part)),
                        "n_decided": int((part["n_real"] + part["n_false_positive"]).sum()),
                        "precision": round(weighted_precision(part), 4),
                        "precision_ci90": [round(float(x), 4) for x in np.percentile(boots, [5, 95])],
                        "weights": "each cell by its flagged-roof count; 90% interval resamples "
                                   "cells, then roofs within each"}
    (batch / "review_result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    pd.set_option("display.width", 200)
    print(per.drop(columns=["n_sampled"]).to_string(index=False))
    for name in ("all_cells", "in_domain"):
        if name in result:
            r = result[name]
            print(f"{name}: precision {r['precision']:.3f} (90% {r['precision_ci90'][0]:.3f}-"
                  f"{r['precision_ci90'][1]:.3f}) over {r['n_cells']} cells, "
                  f"{r['n_decided']} decided roofs")
    print(f"wrote {written} rows of {rel(log_path)} and {rel(batch / 'review_result.json')}. The "
          "quadrats' out-of-fold precision at the threshold is 0.50 by construction.")
    write_hub()
    print("Next: re-run scripts/patch_atlas_leads.py on the country's atlas, which recomputes "
          "its quality checklist from the log.")
    return 0


# --------------------------------------------------------------------------- status and hub


def pages() -> list[dict]:
    """Every page under PACKAGES with what `apply` has recorded for it."""
    out = []
    for idx in sorted(PACKAGES.glob("*/index.html")):
        d = idx.parent
        kind = "level" if "_level_" in d.name else "cells"
        aoi = d.name.split(f"_{kind}_")[0]
        src = (d / "SOURCE").read_text().strip() if (d / "SOURCE").exists() else ""
        srcp = Path(src) if Path(src).is_absolute() else ROOT / src
        info = d / "page.json"
        n = (json.loads(info.read_text())["roofs"] if info.exists()
             else len(list((d / "crops").glob("*_yard.jpg"))) or len(list((d / "crops").glob("*.jpg"))))
        row = {"aoi": aoi, "kind": kind, "dir": d.name, "source": src, "roofs": n,
               "judged": None, "precision": None, "ci": None, "domain": None}
        res = srcp / ("review_result.json" if kind == "cells" else "result.json")
        if kind == "cells" and res.exists():
            r = json.loads(res.read_text())
            row["judged"] = sum(int(c["n_judged"]) for c in r.get("cells", []))
            best = r.get("in_domain") or r.get("all_cells")
            if best:
                row["precision"], row["ci"] = best["precision"], best["precision_ci90"]
                row["domain"] = "in_domain" in r
        out.append(row)
    return out


def cmd_status(a) -> int:
    rows = pages()
    print(f"{'country':12s} {'review':7s} {'roofs':>6s} {'applied':>8s}  precision (90%)   page")
    for r in rows:
        prec = (f"{r['precision']:.2f} ({r['ci'][0]:.2f}-{r['ci'][1]:.2f})"
                + (" in domain" if r["domain"] else "")) if r["precision"] is not None else "-"
        print(f"{r['aoi']:12s} {r['kind']:7s} {r['roofs']:6d} "
              f"{(r['judged'] if r['judged'] is not None else '-')!s:>8s}  {prec:17s} {r['dir']}")
    print(f"-> {write_hub()}")
    return 0


HUB = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Small roof review</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { color-scheme: light dark; --ink: light-dark(#1d2330, #e6e9ef);
  --muted: light-dark(#5d6677, #98a2b3); --line: light-dark(#d9dde5, #2a3140);
  --accent: light-dark(#2563eb, #6ea8ff); --bg: light-dark(#f6f7f9, #0f131a); }
body { margin: 0 auto; max-width: 900px; padding: 24px 16px; background: var(--bg);
  color: var(--ink); font: 15px/1.5 system-ui, sans-serif; }
h1 { font-size: 22px; margin: 0 0 8px; }
p { color: var(--muted); }
a { color: var(--accent); }
table { width: 100%; border-collapse: collapse; margin: 16px 0; }
th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: right;
  font-variant-numeric: tabular-nums; }
th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) { text-align: left; }
th { font-size: 13px; color: var(--muted); font-weight: 600; }
code { font-size: 13px; }
</style></head><body>
<h1>Small roof review</h1>
<p>Roofs the small-roof classifier (roofclf) flagged as carrying PV, one look each, on Esri and
Mapbox imagery side by side. The random-cell review measures how often a flagged roof really
carries PV, on cells nobody picked; the score-level review tests whether the scores add up to
the real number of PV roofs. No score is shown on either page. Progress stays in the browser;
export whenever you stop. Esri and Mapbox panels load live and are never saved: Esri needs an
ArcGIS API key, Mapbox an access token, and the page asks for whichever was not built in. The
<a href="../oversize_review/index.html">solar farm
review</a> and the <a href="../large_review/index.html">large installation review</a> are the
pages for the model's large outlines.</p>
<table><thead><tr><th>Country</th><th>Review</th><th>Roofs</th><th>Judged (applied)</th>
<th>Real PV among flagged (90%)</th></tr></thead><tbody>
__ROWS__
</tbody></table>
<p>Counts are what <code>apply</code> has recorded. Progress since then is in each page, until
you export it and run<br>
<code>pixi run roofclf-review apply --aoi &lt;country&gt; --reviewer "&lt;name&gt;" --verdicts
&lt;the export&gt;</code><br>
which fills the country's random-cell log, the record the atlas's quality checklist reads.
The score-level export goes to <code>scripts/roofclf_level_review.py analyze</code>.</p>
</body></html>
"""
KIND_LABEL = {"cells": "random cells", "level": "score level"}


def write_hub() -> Path:
    rows = []
    for r in pages():
        prec = "&ndash;"
        if r["precision"] is not None:
            prec = (f"{r['precision']:.0%} ({r['ci'][0]:.0%}&ndash;{r['ci'][1]:.0%})"
                    + (", in domain" if r["domain"] else ""))
        judged = "&ndash;" if r["judged"] is None else f"{r['judged']:,}"
        rows.append(f'<tr><td><a href="{r["dir"]}/index.html">{country_name(r["aoi"])}</a></td>'
                    f'<td>{KIND_LABEL[r["kind"]]}</td><td>{r["roofs"]:,}</td><td>{judged}</td>'
                    f'<td>{prec}</td></tr>')
    PACKAGES.mkdir(parents=True, exist_ok=True)
    out = PACKAGES / "index.html"
    out.write_text(HUB.replace("__ROWS__", "\n".join(rows)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    dr = sub.add_parser("draw", aliases=["cells"],
                        help="a country's random-cell page (draws the batch if it has none)")
    lv = sub.add_parser("level", help="the blind score-level review's page")
    ap_ = sub.add_parser("apply", aliases=["log"], help="record a random-cell page's export")
    sub.add_parser("status", help="every page and what is recorded; refreshes the index page")
    for p in (dr, lv, ap_):
        p.add_argument("--aoi", default="pakistan")
    for p in (dr, ap_):
        p.add_argument("--batch", type=Path, default=None,
                       help="a random-cell batch folder (default: the country's, see BATCH_OF)")
        p.add_argument("--seed", type=int, default=None,
                       help="the batch results/<aoi>_roofclf_random_<seed>/ (draw: a new one)")
        p.add_argument("--log", type=Path, default=None,
                       help="the validation log (default: the country's)")
    for p in (dr, lv):
        p.add_argument("--force", action="store_true",
                       help="ask Esri's metadata (capture date, deepest level) again")
        p.add_argument("--no-mapbox-token", action="store_true",
                       help=f"leave the token ({MAPBOX_TOKEN_FILE}) out of the page; it asks")
        p.add_argument("--no-esri-key", action="store_true",
                       help="leave the ArcGIS API key out of the page; it asks")
    dr.add_argument("--n-cells", type=int, default=20, help="cells in a new batch")
    dr.add_argument("--all-cells", action="store_true",
                    help="a new batch draws from every scored cell, not only the density domain")
    dr.add_argument("--per-cell", type=int, default=20, help="roofs per cell on the page (0: all)")
    dr.add_argument("--roofclf-dir", type=Path, default=None,
                    help="the national scoring (default data/roofclf_national_with_sppi/<aoi>/prob)")
    dr.add_argument("--calib-dir", type=Path, default=None,
                    help="its roof-classifier fit, for the threshold (default data/roofclf for "
                         "Pakistan, data/roofclf_<aoi> elsewhere)")
    dr.add_argument("--window-start", default=None,
                    help="composite window start; older Esri captures are marked on the page "
                         "(default: configs/aoi.yaml's compose_window)")
    dr.add_argument("--redraw", action="store_true", help="draw the batch's roofs again")
    dr.add_argument("--allow-old-scoring", action="store_true",
                    help="page a batch drawn from another scoring than the current one")
    lv.add_argument("--review-dir", type=Path, default=None,
                    help="default results/<aoi>_roofclf_level_review/")
    ap_.add_argument("--verdicts", type=Path, required=True, help="the page's export")
    ap_.add_argument("--reviewer", required=True)
    ap_.add_argument("--date", default=None, help="review date (default today)")
    ap_.add_argument("--grid", type=Path, default=None,
                     help="density grid for each cell's density "
                          "(default data/predictions/<aoi>/density/grid.geoparquet)")
    ap_.add_argument("--force", action="store_true", help="overwrite counts already logged")
    a = ap.parse_args()
    if a.cmd in ("draw", "cells"):
        return cmd_draw(a)
    if a.cmd == "level":
        return cmd_level(a)
    if a.cmd == "status":
        return cmd_status(a)
    a.grid = a.grid or ROOT / "data" / "predictions" / a.aoi / "density" / "grid.geoparquet"
    return cmd_apply(a)


if __name__ == "__main__":
    sys.exit(main())

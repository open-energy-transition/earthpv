"""One self-contained HTML page for judging a blind review folder by hand.

The blind reviews (`olmoearth_vs_seg_review.py`, `olmoearth_vs_segmentation_country.py
--review`, `aef_vs_seg_review.py`) write contact sheets of six panels and an empty
`blind/verdicts.csv`. This cuts the sheets back into panels and writes `blind/review.html`:
one panel at a time, PV / not PV / unsure (keys 1, 2, 3), a note, links that open the spot
in current satellite imagery, and an export of `verdicts.csv` in exactly the format the
joins read (`code,imagery_date,verdict,note`). Progress is kept in the browser between
sessions, and an exported CSV can be imported again to carry on elsewhere.

The page stays blind: from the key it takes only each panel's location, never which
instrument or set it came from.

    pixi run python scripts/build_review_page.py results/olmoearth_vs_seg_review_south_africa
"""

from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from PIL import Image

PANEL = 480
PAD_DEG = 0.001  # ~100 m around the outline for the editor links
KEY = "blind_key_DO_NOT_OPEN_BEFORE_VERDICTS.geojson"

# Esri World Imagery is shown live, never saved (2026-11-19): Esri's Master Agreement 3.2(c)
# allows no scraping, downloading or storing of its Data, and its services need a licence (an
# API key). The browser fetches the tiles of ArcGIS Location Platform's authenticated World
# Imagery service with a key from `ARCGIS_API_KEY` or ESRI_KEY_FILE (privilege: Location
# services > Basemaps, nothing else, since the page carries it), or the reviewer pastes one.
ESRI_TILES = "https://ibasemaps-api.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tile"
ESRI_CREDIT = "Esri, Vantor, Earthstar Geographics, and the GIS User Community"
ESRI_KEY_FILE = Path.home() / ".config" / "earthpv" / "arcgis_api_key"
ESRI_MAX_LEVEL = 17   # the deepest tile level asked for where the metadata gave none
R_EARTH = 6378137.0
TILE = 512            # Mapbox GL's tile: zoom z draws the world TILE * 2**z pixels wide
COPERNICUS = "Sentinel-2 panels: contains modified Copernicus Sentinel data"

# The links under each item, [label, URL template]: {lat} {lon} {w} {s} {e} {n} {code} are
# filled in by the page. LINKS_DEFAULT opens commercial imagery (Google, Bing, Esri) and suits
# reviews whose verdicts never leave the project's own research. LINKS_FREE opens only free
# data, for a page whose verdicts must rest on Sentinel-2 alone (`scripts/oversize_review.py`,
# owner 2026-11-20): Sentinel-2 at any date in the Copernicus Browser, the OpenStreetMap map,
# and JOSM to map what is there, whose imagery is licensed for mapping into OpenStreetMap.
LINKS_DEFAULT = [
    ["Google satellite", "https://www.google.com/maps/@{lat},{lon},180m/data=!3m1!1e3"],
    ["Bing aerial", "https://www.bing.com/maps?cp={lat}~{lon}&lvl=19&style=a"],
    ["Esri Wayback", "https://livingatlas.arcgis.com/wayback/#mapCenter={lon}%2C{lat}%2C18"],
    ["OpenStreetMap", "https://www.openstreetmap.org/#map=19/{lat}/{lon}"],
    ["JOSM", "http://127.0.0.1:8111/load_and_zoom?left={w}&right={e}&top={n}&bottom={s}"],
]
LINKS_FREE = [
    ["Sentinel-2 in the Copernicus Browser",
     "https://browser.dataspace.copernicus.eu/?zoom=15&lat={lat}&lng={lon}"],
    ["OpenStreetMap", "https://www.openstreetmap.org/#map=17/{lat}/{lon}"],
]


def josm_link(hashtags: list[str], comment: str) -> list[str]:
    """A [label, URL template] that loads the OpenStreetMap data around an item into a new
    JOSM layer, ready to map in, with the changeset's comment and hashtags filled in."""
    from urllib.parse import quote

    tags = " ".join(hashtags)
    return ["Map it in JOSM",
            "http://127.0.0.1:8111/load_and_zoom?left={w}&right={e}&top={n}&bottom={s}"
            "&new_layer=true&layer_name=" + quote("OSM data {code}", safe="{}")
            + "&changeset_comment=" + quote(f"{comment} {tags}")
            + "&changeset_hashtags=" + quote(";".join(hashtags))]


def esri_key(skip: bool = False) -> str | None:
    """The ArcGIS API key to write into a page, or None (the page then asks the reviewer)."""
    import os

    if skip:
        return None
    key = os.environ.get("ARCGIS_API_KEY", "").strip()
    if not key and ESRI_KEY_FILE.exists():
        key = ESRI_KEY_FILE.read_text().strip()
    if not key:
        print(f"no ArcGIS API key ({ESRI_KEY_FILE} or ARCGIS_API_KEY): the page will ask each "
              "reviewer for one before it shows Esri imagery")
    return key or None


def esri_meta(points: dict[str, tuple[float, float]], cache: Path, workers: int = 8,
              force: bool = False) -> dict[str, dict]:
    """Code -> Esri capture `date` (ISO, or "") and `max_level` (the deepest tile level Esri
    holds there, or None) at each point, from World Imagery's metadata, cached in `cache`
    (JSON) so a page built again asks only for new points. Metadata only: no imagery."""
    from concurrent.futures import ThreadPoolExecutor

    from propose_calibration_candidates import esri_point

    have = json.loads(cache.read_text()) if cache.exists() else {}
    # A point without a level (a date carried over from an older page, or nothing found) is
    # asked again; `force` asks every point again.
    todo = [c for c in points if force or (have.get(c) or {}).get("max_level") is None]
    if todo:
        with ThreadPoolExecutor(workers) as pool:
            got = list(pool.map(lambda c: esri_point(*points[c]), todo))
        for c, g in zip(todo, got):
            if g is not None:  # a failed query is asked again next time
                have[c] = {"date": g["date"].isoformat() if g["date"] else "",
                           "max_level": g["max_level"]}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(have))
    return have


def merc(lon: float, lat: float) -> tuple[float, float]:
    import math

    lat = max(min(lat, 85.0), -85.0)
    return (R_EARTH * math.radians(lon),
            R_EARTH * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def web_view(lon: float, lat: float, side_m: float, max_zoom: float = 22.0):
    """The Mapbox zoom (two decimals) for a PANEL-pixel square about `side_m` metres across at
    lon/lat, and the Web Mercator box that square shows: what an `esri` or `mapbox` panel of
    [lon, lat, zoom] draws, so its `draw` paths can be placed with `svg_path`."""
    import math

    z = math.log2(2 * math.pi * R_EARTH * PANEL * math.cos(math.radians(lat)) / (TILE * side_m))
    z = round(min(z, max_zoom), 2)
    half = PANEL / 2 * 2 * math.pi * R_EARTH / (TILE * 2 ** z)
    x, y = merc(lon, lat)
    return z, (x - half, y - half, x + half, y + half)


def svg_path(coords, box) -> str:
    """A ring's lon/lat `coords` as an SVG path in the PANEL x PANEL frame showing `box`."""
    s = PANEL / (box[2] - box[0])
    pts = [((x - box[0]) * s, (box[3] - y) * s) for x, y in (merc(lo, la) for lo, la in coords)]
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def panels(blind: Path, n: int) -> list[Image.Image]:
    sheets = sorted(blind.glob("sheet_*.png"))
    out = []
    for i in range(n):
        s = Image.open(sheets[i // 6])
        j = i % 6
        out.append(s.crop(((j % 3) * PANEL, (j // 3) * PANEL,
                           (j % 3 + 1) * PANEL, (j // 3 + 1) * PANEL)).convert("RGB"))
    return out


def _jpeg(im: Image.Image) -> str:
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def locations(review: Path) -> dict[str, dict]:
    """Code -> point and padded bounds, and nothing else from the key."""
    path = review / KEY
    if not path.exists():
        return {}
    k = gpd.read_file(path).to_crs(4326)
    out = {}
    for code, g in zip(k["code"], k.geometry):
        p = g.representative_point()
        w, s, e, n = g.bounds
        out[code] = {"lon": round(p.x, 6), "lat": round(p.y, 6),
                     "bbox": [round(w - PAD_DEG, 6), round(s - PAD_DEG, 6),
                              round(e + PAD_DEG, 6), round(n + PAD_DEG, 6)]}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("review_dir", type=Path)
    args = ap.parse_args()
    blind = args.review_dir / "blind"
    v = pd.read_csv(blind / "verdicts.csv", dtype=str).fillna("")
    locs = locations(args.review_dir)
    items = [{"code": c, "date": d, "img": _jpeg(im), **locs.get(c, {})}
             for c, d, im in zip(v.code, v.imagery_date, panels(blind, len(v)))]
    out = write_page(blind / "review.html", args.review_dir.name, items)
    print(f"{len(items)} panels -> {out} ({out.stat().st_size / 1e6:.1f} MB)")


# The page's verdicts in key order (keys 1, 2, 3, ...): export value, button label, tooltip.
VERDICTS = [("pv", "PV", "Solar panels in the outline"),
            ("no_pv", "Not PV", "Something else"),
            ("unsure", "Unsure", "These panels cannot settle it")]
# Not PV, and the outline sits on a very bright roof: a false alarm kept apart so it can be
# studied (owner, 2026-11-10). Joins that know only the three above must not be offered it.
BRIGHT_ROOF = ("bright_roof", "Bright roof",
               "Not PV: a very bright roof (white or light metal, a reflective coating)")


def write_page(out: Path, name: str, items: list[dict], guide: str | None = None,
               title: str = "Blind PV review", store: str | None = None,
               export_name: str = "verdicts.csv", back: str | None = None,
               bright_roof: bool = False, mapbox_token: str | None = None,
               esri_key: str | None = None, credits: list[str] | None = None,
               links: list[list[str]] | None = None) -> Path:
    """Write the review page for `items`, for any review, not only the blind folders.

    Each item needs `code` and `img` (a data URI, or a path relative to `out` so the images
    stay on disk beside the page), and may carry `date`, `date_label` (the caption under the
    image; default "Esri imagery <date>"), `lon`/`lat`/`bbox` for the imagery links. `guide`
    replaces the "How to judge" text (HTML); the default is the blind reviews' own. The
    export is `code,imagery_date,verdict,note` with verdicts `pv`, `no_pv`, `unsure`, saved
    as `export_name`; `bright_roof=True` adds a fourth, `bright_roof` (key 4: not PV, on a
    very bright roof), which only a join that maps it may be given. Progress is saved in the
    browser under `store` (default `name`), which must change whenever the same codes come
    to mean other outlines. `back` links a page of pages. (`scripts/oversize_review.py
    package` uses this for unmapped parks, 2026-10-29.)

    An item may instead carry `panels`, a list of square images shown side by side, three to
    a row, or two when there are four (`scripts/roofclf_review_page.py`, 2026-11-19). Each
    panel has `cap` (caption text) and one of `src` (an image path or URI), `mapbox: [lon,
    lat, zoom]`, which the browser fetches from Mapbox's Static Images API (satellite, 480 x
    480 at 2x, Mapbox's logo and attribution on the image), or `esri: [lon, lat, zoom,
    max_level]`, which the browser assembles from Esri World Imagery's tiles over exactly the
    ground a Mapbox panel of that zoom shows, never deeper than `max_level` (`esri_meta`), with
    Esri's attribution on it. Neither is ever stored. `draw` lists `[class, svg path]` pairs in
    a 480 x 480 frame (`web_view`, `svg_path`), drawn over the image: `outline`, `ring`
    (dashed) or `corner`; key `o` hides them. Mapbox needs an access token: `mapbox_token` (a
    public `pk.` token) is written into the page; Esri needs an ArcGIS API key, `esri_key`
    (see ESRI_TILES). Without one the page asks the reviewer for theirs and keeps it in the
    browser. `credits` adds lines to the imagery credits under the panels (the page adds Esri's
    and Mapbox's itself). `links` replaces the links under each item (LINKS_DEFAULT; a page
    whose verdicts must rest on free imagery alone passes LINKS_FREE). An item's own `links`
    ([label, URL] pairs) follow them, e.g. Sentinel-2 on the day its glint panel shows."""
    if mapbox_token and not mapbox_token.startswith("pk."):
        raise ValueError("only a public Mapbox token (pk.) may be written into a page")
    import html as _html

    used = {k for it in items for p in it.get("panels", []) for k in ("esri", "mapbox") if k in p}
    lines = list(credits or [])
    if "esri" in used:
        lines.append(f"Esri panels: Powered by Esri; {ESRI_CREDIT}")
    if "mapbox" in used:
        lines.append("Mapbox panels: &copy; Mapbox &copy; OpenStreetMap, on each image")
    credit_html = " &middot; ".join(c if "&" in c else _html.escape(c) for c in lines)
    home = f'<a class="btn" href="{back}">All countries</a>' if back else ""
    verdicts = VERDICTS + ([BRIGHT_ROOF] if bright_roof else [])
    buttons = "\n".join(f'      <button data-v="{v}" title="{tip}"><kbd>{k}</kbd>{label}</button>'
                        for k, (v, label, tip) in enumerate(verdicts, 1))
    page = (TEMPLATE.replace("__NAME__", name)
            .replace("__TITLE__", title)
            .replace("__STORE__", store or name)
            .replace("__EXPORT__", export_name)
            .replace("__BACK__", home)
            .replace("__NVERDICTS__", str(len(verdicts)))
            .replace("__BUTTONS__", buttons)
            .replace("__LABELS__", json.dumps({v: label for v, label, _ in verdicts}))
            .replace("__GUIDE__", GUIDE if guide is None else guide)
            .replace("__MAPBOX__", json.dumps(mapbox_token or ""))
            .replace("__ESRI__", json.dumps(esri_key or ""))
            .replace("__ESRI_TILES__", json.dumps(ESRI_TILES))
            .replace("__ESRI_CREDIT__", json.dumps(ESRI_CREDIT))
            .replace("__ESRI_MAXL__", str(ESRI_MAX_LEVEL))
            .replace("__CREDITS__", credit_html)
            .replace("__LINKS__", json.dumps(LINKS_DEFAULT if links is None else links))
            .replace("__BODYCLASS__", "panels-mode" if any("panels" in it for it in items) else "")
            .replace("__ITEMS__", json.dumps(items).replace("</", "<\\/")))
    out.write_text(page)
    return out


GUIDE = r"""      <ul>
        <li><b>PV</b>: solar panels sit inside or touching the yellow outline. The outline may be
          larger or smaller than the array; it still counts.</li>
        <li><b>Not PV</b>: the outline covers something else (roofs, greenhouses, sheds, water,
          bare ground, shadow) and the imagery is recent enough to show panels if they were there.</li>
        <li><b>Unsure</b>: you cannot tell, for example the imagery is too blurred, a tile is
          missing, or the capture is from before 2025 and shows no panels (the detectors read
          2025-2026 imagery, so the array may be newer than the photo).</li>
      </ul>
      <p>The date on each panel is the Esri capture there. Newer imagery is often a click away:
        Google and Bing in the links. Keys: <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> judge and move on,
        <kbd>&larr;</kbd> <kbd>&rarr;</kbd> step, <kbd>n</kbd> note, <kbd>Esc</kbd> leave the note.</p>
      <p>When done, export and save the file as <code>blind/verdicts.csv</code> in this folder
        (or pass it with <code>--verdicts</code>). Progress also stays in this browser.</p>"""


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  --bg: #f6f7f9; --panel: #ffffff; --ink: #1d2330; --muted: #5d6677; --line: #d9dde5;
  --pv: #1f8a5b; --no: #c0392b; --unsure: #b7791f; --todo: #c9ced8; --accent: #2563eb;
  --bright: #6b52b8;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0f131a; --panel: #171c25; --ink: #e6e9ef; --muted: #98a2b3; --line: #2a3140;
    --pv: #34c27f; --no: #ef6b5b; --unsure: #e2a83c; --todo: #3a4252; --accent: #6ea8ff;
    --bright: #9b84e8;
  }
}
:root[data-theme="dark"] {
  --bg: #0f131a; --panel: #171c25; --ink: #e6e9ef; --muted: #98a2b3; --line: #2a3140;
  --pv: #34c27f; --no: #ef6b5b; --unsure: #e2a83c; --todo: #3a4252; --accent: #6ea8ff;
  --bright: #9b84e8;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink);
  font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
header { position: sticky; top: 0; z-index: 2; background: var(--panel);
  border-bottom: 1px solid var(--line); padding: 10px 16px; display: flex; flex-wrap: wrap;
  gap: 8px 16px; align-items: center; }
header h1 { font-size: 16px; margin: 0; }
header .name { color: var(--muted); font-size: 13px; }
.progress { flex: 1 1 200px; display: flex; align-items: center; gap: 8px; min-width: 180px; }
.bar { flex: 1; height: 8px; background: var(--todo); border-radius: 4px; overflow: hidden; }
.bar > div { height: 100%; background: var(--accent); width: 0; }
button, .btn { font: inherit; border: 1px solid var(--line); background: var(--panel);
  color: var(--ink); border-radius: 6px; padding: 6px 12px; cursor: pointer; }
button:hover, .btn:hover { border-color: var(--accent); }
main { max-width: 1180px; margin: 0 auto; padding: 16px; display: grid;
  grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; }
@media (max-width: 860px) { main { grid-template-columns: 1fr; } }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px; }
.viewer > img { width: 100%; max-width: 720px; aspect-ratio: 1; display: block; margin: 0 auto;
  border-radius: 6px; image-rendering: auto; background: #222; }
.viewer > img[hidden], .panels[hidden] { display: none; }
body.panels-mode main { max-width: 1720px; grid-template-columns: minmax(0, 1fr) 300px; }
@media (max-width: 860px) { body.panels-mode main { grid-template-columns: 1fr; } }
.panels { display: grid; gap: 8px; justify-content: center;
  grid-template-columns: repeat(3, minmax(0, max(240px, calc((100vh - 300px) / 2)))); }
.panels.four { grid-template-columns: repeat(2, minmax(0, max(240px, calc((100vh - 300px) / 2)))); }
@media (max-width: 860px) { .panels, .panels.four { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.panel { margin: 0; }
.panel .tiles { position: absolute; inset: 0; overflow: hidden; }
.panel .tiles > img { position: absolute; display: block; max-width: none; }
.panel .credit { position: absolute; right: 0; bottom: 0; max-width: 100%; padding: 2px 6px;
  font-size: 10px; line-height: 1.25; color: #eee; background: rgba(0, 0, 0, .55);
  border-top-left-radius: 4px; }
.panel.failed .frame > .tiles, .panel.failed .frame > .credit { visibility: hidden; }
.credits { margin: 8px 0 0; font-size: 11px; color: var(--muted); }
.credits:empty { display: none; }
.panel .frame { position: relative; aspect-ratio: 1; background: #222; border-radius: 6px;
  overflow: hidden; }
.panel .frame > img, .panel .frame > svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.panel svg path { fill: none; vector-effect: non-scaling-stroke; }
.panel svg .outline { stroke: #ffd600; stroke-width: 2; }
.panel svg .ring { stroke: #fff; stroke-width: 1.5; stroke-dasharray: 6 4; }
.panel svg .corner { stroke: #ffd600; stroke-width: 2.5; }
.nolines .panel svg { display: none; }
.panel figcaption { font-size: 12px; color: var(--muted); margin-top: 3px; line-height: 1.3; }
.panel .fail { display: none; }
.panel.failed .frame > img, .panel.failed .frame > svg { visibility: hidden; }
.panel.failed .fail, .panel .token { position: absolute; inset: 0; display: flex;
  flex-direction: column; justify-content: center; gap: 8px; padding: 14px; color: #ddd;
  font-size: 13px; text-align: center; }
.panel .token input { font: inherit; padding: 6px; border-radius: 6px; border: 1px solid #555;
  background: #111; color: #eee; }
.meta { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px;
  margin: 10px 0 0; color: var(--muted); font-size: 14px; }
.meta b { color: var(--ink); font-size: 18px; }
.verdicts { display: grid; grid-template-columns: repeat(__NVERDICTS__, 1fr); gap: 8px; margin-top: 12px; }
@media (max-width: 480px) { .verdicts { grid-template-columns: repeat(2, 1fr); } }
.verdicts button { padding: 12px 6px; font-weight: 600; }
.verdicts button kbd { font: 12px ui-monospace, monospace; color: var(--muted); margin-right: 4px; }
.verdicts button.on[data-v="pv"] { background: var(--pv); border-color: var(--pv); color: #fff; }
.verdicts button.on[data-v="no_pv"] { background: var(--no); border-color: var(--no); color: #fff; }
.verdicts button.on[data-v="unsure"] { background: var(--unsure); border-color: var(--unsure); color: #fff; }
.verdicts button.on[data-v="bright_roof"] { background: var(--bright); border-color: var(--bright); color: #fff; }
.verdicts button.on kbd { color: #fff; }
textarea { width: 100%; margin-top: 10px; min-height: 56px; font: inherit; color: var(--ink);
  background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 8px; }
.nav { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.links { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; font-size: 13px; }
.links a { color: var(--accent); text-decoration: none; border: 1px solid var(--line);
  border-radius: 999px; padding: 3px 10px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(52px, 1fr)); gap: 6px;
  max-height: 260px; overflow-y: auto; position: relative; padding-right: 4px;
  scrollbar-color: var(--todo) transparent; }
.btn { text-decoration: none; }
.chip { font: 12px ui-monospace, monospace; padding: 6px 0; text-align: center;
  border-radius: 6px; border: 2px solid transparent; background: var(--todo); color: var(--ink); cursor: pointer; }
.chip.pv { background: var(--pv); color: #fff; }
.chip.no_pv { background: var(--no); color: #fff; }
.chip.unsure { background: var(--unsure); color: #fff; }
.chip.bright_roof { background: var(--bright); color: #fff; }
.chip.cur { border-color: var(--accent); }
.side h2 { font-size: 14px; margin: 0 0 8px; }
.side p, .side li { font-size: 13px; color: var(--muted); }
.side ul { padding-left: 18px; margin: 6px 0; }
.counts { display: flex; gap: 10px; font-size: 13px; margin: 8px 0; flex-wrap: wrap; }
.toast { position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%); background: var(--ink);
  color: var(--bg); padding: 8px 14px; border-radius: 6px; opacity: 0; transition: opacity .2s; }
.toast.show { opacity: 1; }
input[type=file] { display: none; }
</style>
</head>
<body class="__BODYCLASS__">
<header>
  <h1>__TITLE__ <span class="name">__NAME__</span></h1>
  <div class="progress"><div class="bar"><div id="bar"></div></div><span id="prog"></span></div>
  __BACK__
  <button id="export" title="Download __EXPORT__">Export __EXPORT__</button>
  <label class="btn" title="Load a verdicts.csv exported earlier">Import<input id="import" type="file" accept=".csv"></label>
  <button id="theme" title="Toggle light or dark">Theme</button>
</header>
<main>
  <section class="card viewer">
    <img id="img" alt="">
    <div id="panels" class="panels" hidden></div>
    <p class="credits">__CREDITS__</p>
    <div class="meta"><b id="code"></b><span id="date"></span></div>
    <div class="verdicts">
__BUTTONS__
    </div>
    <textarea id="note" placeholder="Note (optional): what you see, e.g. 'greenhouses', 'panels on the roof beside it'"></textarea>
    <div class="nav">
      <button id="prev">&larr; Previous</button>
      <button id="next">Next &rarr;</button>
      <button id="nextTodo">Next unjudged</button>
      <button id="clear">Clear verdict</button>
    </div>
    <div class="links" id="links"></div>
  </section>
  <aside class="side">
    <div class="card">
      <h2>Panels</h2>
      <div class="counts" id="counts"></div>
      <div class="grid" id="grid"></div>
    </div>
    <div class="card" style="margin-top:16px">
      <h2>How to judge</h2>
__GUIDE__
    </div>
  </aside>
</main>
<div class="toast" id="toast"></div>
<script id="items" type="application/json">__ITEMS__</script>
<script>
(function () {
  const ITEMS = JSON.parse(document.getElementById("items").textContent);
  const STORE = "pvreview:__STORE__";
  const LABEL = __LABELS__, KEYS = Object.keys(LABEL);  // key 1 is KEYS[0], and so on
  const MAPBOX = __MAPBOX__, MAPBOX_STORE = "pvreview:mapbox_token";
  const ESRI = __ESRI__, ESRI_STORE = "pvreview:esri_key";
  const ESRI_TILES = __ESRI_TILES__, ESRI_CREDIT = __ESRI_CREDIT__, ESRI_MAXL = __ESRI_MAXL__;
  function stored(k) { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } }
  function mapboxToken() { return MAPBOX || stored(MAPBOX_STORE); }
  function esriKey() { return ESRI || stored(ESRI_STORE); }
  let state = {};
  try { state = JSON.parse(localStorage.getItem(STORE) || "{}") || {}; } catch (e) { state = {}; }
  let cur = 0;
  const $ = (id) => document.getElementById(id);

  function save() { try { localStorage.setItem(STORE, JSON.stringify(state)); } catch (e) {} }
  function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 1600); }

  const LINKS = __LINKS__;  // [label, URL template], filled in per item
  function links(it) {
    if (it.lat === undefined) return "";
    const [w, s, e, n] = it.bbox;
    const at = {lat: it.lat, lon: it.lon, w, s, e, n, code: encodeURIComponent(it.code)};
    return LINKS.concat(it.links || []).map(([t, u]) => `<a href="${u.replace(/\{(\w+)\}/g, (m, k) => k in at ? at[k] : m)}"`
      + ` target="_blank" rel="noopener">${t}</a>`).join("");
  }

  // Panels: images side by side with the outline drawn over them. Mapbox and Esri ones are
  // fetched live by this browser, never stored.
  function panelSrc(p) {
    if (p.src) return p.src;
    if (!p.mapbox) return "";
    const t = mapboxToken();
    if (!t) return "";
    const [lon, lat, z] = p.mapbox;
    return `https://api.mapbox.com/styles/v1/mapbox/satellite-v9/static/${lon},${lat},${z}/480x480@2x`
      + `?access_token=${encodeURIComponent(t)}`;
  }
  // Esri World Imagery over the ground a Mapbox panel of [lon, lat, zoom] shows: Esri's
  // 256-pixel tiles at level zoom + 1 draw the world as wide as Mapbox's 512-pixel ones at
  // zoom, so the same 480 x 480 frame and drawn outline fit both. The level stops at the
  // deepest one Esri holds there (the panel's fourth number) and the tiles are scaled up past it.
  function esriTiles(p) {
    const key = esriKey();
    if (!key) return null;
    const [lon, lat, z, top] = p.esri;
    const want = z + 1, L = Math.max(0, Math.min(Math.ceil(want - 1e-6), top || ESRI_MAXL));
    const scale = Math.pow(2, want - L), n = Math.pow(2, L), half = 240 / scale;
    const s = Math.sin(Math.max(-85, Math.min(85, lat)) * Math.PI / 180);
    const cx = (lon + 180) / 360 * n * 256;
    const cy = (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n * 256;
    const pct = (v) => (v / 4.8).toFixed(4) + "%";  // frame units (480) to per cent
    const size = `calc(${pct(256 * scale)} + 0.6px)`;  // a hair of overlap hides the seams
    const out = [];
    for (let ty = Math.floor((cy - half) / 256); ty <= Math.floor((cy + half) / 256); ty++) {
      if (ty < 0 || ty >= n) continue;
      for (let tx = Math.floor((cx - half) / 256); tx <= Math.floor((cx + half) / 256); tx++) {
        out.push({
          url: `${ESRI_TILES}/${L}/${ty}/${((tx % n) + n) % n}?token=${encodeURIComponent(key)}`,
          style: `left:${pct((tx * 256 - cx + half) * scale)};top:${pct((ty * 256 - cy + half) * scale)};`
            + `width:${size};height:${size}` });
      }
    }
    return out;
  }
  window.pvTileFail = (im) => {  // every tile of a panel failed: say so
    const box = im.parentNode, n = (+box.dataset.err || 0) + 1;
    box.dataset.err = n;
    if (n >= box.children.length) box.closest("figure").classList.add("failed");
  };
  const ASK = {
    mapbox: ["Mapbox imagery needs an access token: a public token (pk.&hellip;) from a free "
      + "Mapbox account. It stays in this browser.", "pk.&hellip;", "Show Mapbox",
      "Mapbox needs a token (first Mapbox panel)"],
    esri: ["Esri imagery needs an ArcGIS API key with the Basemaps privilege, from an ArcGIS "
      + "Location Platform account (a key from ArcGIS Online is not allowed here). It stays in "
      + "this browser.", "ArcGIS API key", "Show Esri", "Esri needs a key (first Esri panel)"],
  };
  function panelsHTML(it) {
    const asked = {};  // one key form per source and item, not one per panel
    return it.panels.map((p) => {
      const kind = p.esri ? "esri" : p.mapbox ? "mapbox" : "";
      const lines = (p.draw || []).map(([k, d]) => `<path class="${k}" d="${d}"/>`).join("");
      const svg = `<svg viewBox="0 0 480 480" aria-hidden="true">${lines}</svg>`;
      let body = null;
      if (kind === "esri") {
        const tiles = esriTiles(p);
        if (tiles) body = `<div class="tiles">` + tiles.map((t) => `<img src="${t.url}" `
            + `style="${t.style}" alt="" onerror="pvTileFail(this)">`).join("") + `</div>${svg}`
          + `<span class="credit">Powered by Esri | ${ESRI_CREDIT}</span>`
          + `<span class="fail">Esri sent no imagery here: is the key right?</span>`;
      } else {
        const s = panelSrc(p);
        if (s) body = `<img src="${s}" alt="" onerror="this.closest('figure').classList.add('failed')">`
          + svg + `<span class="fail">${kind ? "Mapbox sent no image here: is the token right?" : "No image"}</span>`;
      }
      if (body === null) {
        const [text, hint, label, short] = ASK[kind];
        body = asked[kind] ? `<span class="token">${short}</span>`
          : `<form class="token" data-kind="${kind}"><span>${text}</span>
             <input name="t" placeholder="${hint}" autocomplete="off" spellcheck="false">
             <button>${label}</button></form>`;
        asked[kind] = true;
      }
      return `<figure class="panel"><div class="frame">${body}</div><figcaption>${p.cap || ""}</figcaption></figure>`;
    }).join("");
  }
  $("panels").addEventListener("submit", (e) => {
    e.preventDefault();
    const kind = e.target.dataset.kind, t = (new FormData(e.target).get("t") || "").trim();
    if (!t) return;
    if (kind === "mapbox" && !t.startsWith("pk.")) { toast("A public Mapbox token starts with pk."); return; }
    try { localStorage.setItem(kind === "esri" ? ESRI_STORE : MAPBOX_STORE, t); } catch (err) {}
    render();
  });
  function preload(it) {
    if (it.panels) it.panels.forEach((p) => {
      if (p.esri) (esriTiles(p) || []).forEach((t) => { new Image().src = t.url; });
      else { const s = panelSrc(p); if (s) new Image().src = s; }
    });
    else new Image().src = it.img;
  }

  function render() {
    const it = ITEMS[cur], v = state[it.code] || {};
    if (it.panels) {
      $("img").hidden = true; $("img").removeAttribute("src");
      $("panels").hidden = false; $("panels").innerHTML = panelsHTML(it);
      $("panels").classList.toggle("four", it.panels.length === 4);
    } else {
      $("panels").hidden = true;
      $("img").hidden = false; $("img").src = it.img; $("img").alt = "Panel " + it.code;
    }
    $("code").textContent = `${it.code}  (${cur + 1} of ${ITEMS.length})`;
    $("date").textContent = it.date_label || ("Esri imagery " + (it.date || "unknown"));
    document.querySelectorAll(".verdicts button").forEach((b) =>
      b.classList.toggle("on", b.dataset.v === v.verdict));
    $("note").value = v.note || "";
    $("links").innerHTML = links(it);
    const done = ITEMS.filter((x) => state[x.code] && state[x.code].verdict).length;
    $("prog").textContent = `${done} / ${ITEMS.length} judged`;
    $("bar").style.width = (100 * done / ITEMS.length) + "%";
    const c = Object.fromEntries(KEYS.map((k) => [k, 0]));
    ITEMS.forEach((x) => { const s = state[x.code]; if (s && c[s.verdict] !== undefined) c[s.verdict]++; });
    $("counts").innerHTML = Object.entries(c).map(([k, n]) => `<span>${LABEL[k]}: <b>${n}</b></span>`).join("");
    paint();
    // The next few images, so a key press shows the next outline at once.
    for (let k = 1; k <= 3; k++) preload(ITEMS[(cur + k) % ITEMS.length]);
  }

  // Built once: a country can queue thousands of outlines.
  $("grid").innerHTML = ITEMS.map((x, i) =>
    `<div class="chip" data-i="${i}" title="${x.code}">${x.code}</div>`).join("");
  function paint() {
    const g = $("grid"), chips = g.children;
    ITEMS.forEach((x, i) => {
      const s = state[x.code] || {};
      chips[i].className = `chip ${s.verdict || ""} ${i === cur ? "cur" : ""}`;
    });
    const c = chips[cur];
    if (c.offsetTop < g.scrollTop || c.offsetTop + c.offsetHeight > g.scrollTop + g.clientHeight)
      g.scrollTop = c.offsetTop - g.clientHeight / 2;
  }

  function go(i) { cur = (i + ITEMS.length) % ITEMS.length; render(); }
  function nextTodo() {
    for (let k = 1; k <= ITEMS.length; k++) {
      const i = (cur + k) % ITEMS.length;
      if (!(state[ITEMS[i].code] && state[ITEMS[i].code].verdict)) return go(i);
    }
    toast("Every panel is judged. Export when ready.");
  }
  function judge(v) {
    const code = ITEMS[cur].code;
    state[code] = Object.assign({}, state[code], { verdict: v });
    save(); render(); nextTodo();
  }

  document.querySelectorAll(".verdicts button").forEach((b) =>
    b.addEventListener("click", () => judge(b.dataset.v)));
  $("note").addEventListener("input", (e) => {
    const code = ITEMS[cur].code;
    state[code] = Object.assign({}, state[code], { note: e.target.value }); save();
  });
  $("prev").onclick = () => go(cur - 1);
  $("next").onclick = () => go(cur + 1);
  $("nextTodo").onclick = nextTodo;
  $("clear").onclick = () => { const s = state[ITEMS[cur].code]; if (s) { delete s.verdict; save(); render(); } };
  $("grid").addEventListener("click", (e) => { const c = e.target.closest(".chip"); if (c) go(+c.dataset.i); });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest && e.target.closest("textarea, input")) {
      if (e.key === "Escape") e.target.blur();
      return;
    }
    if (/^[1-9]$/.test(e.key)) { if (KEYS[+e.key - 1]) judge(KEYS[+e.key - 1]); }
    else if (e.key === "ArrowLeft" || e.key === "k") go(cur - 1);
    else if (e.key === "ArrowRight" || e.key === "j") go(cur + 1);
    else if (e.key === "n") { e.preventDefault(); $("note").focus(); }
    else if (e.key === "o") document.body.classList.toggle("nolines");
  });

  const q = (s) => /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  $("export").onclick = () => {
    const rows = ["code,imagery_date,verdict,note"].concat(ITEMS.map((x) => {
      const s = state[x.code] || {};
      return [x.code, x.date || "", s.verdict || "", (s.note || "").replace(/\r?\n/g, " ")].map(q).join(",");
    }));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([rows.join("\n") + "\n"], { type: "text/csv" }));
    a.download = "__EXPORT__"; a.click();
    const open = ITEMS.filter((x) => !(state[x.code] && state[x.code].verdict)).length;
    toast(open ? `Exported; ${open} panels still unjudged` : "Exported all verdicts");
  };

  function parseCSV(text) {
    const rows = []; let row = [], f = "", inq = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inq) { if (ch === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else inq = false; } else f += ch; }
      else if (ch === '"') inq = true;
      else if (ch === ",") { row.push(f); f = ""; }
      else if (ch === "\n" || ch === "\r") { if (ch === "\r" && text[i + 1] === "\n") i++; row.push(f); rows.push(row); row = []; f = ""; }
      else f += ch;
    }
    if (f || row.length) { row.push(f); rows.push(row); }
    return rows;
  }
  $("import").addEventListener("change", (e) => {
    const file = e.target.files[0]; if (!file) return;
    file.text().then((t) => {
      const rows = parseCSV(t), h = rows.shift() || [];
      const ci = h.indexOf("code"), vi = h.indexOf("verdict"), ni = h.indexOf("note");
      if (ci < 0 || vi < 0) { toast("Not a verdicts.csv: needs code and verdict columns"); return; }
      let n = 0;
      rows.forEach((r) => {
        const code = r[ci], v = r[vi];
        if (!ITEMS.some((x) => x.code === code)) return;
        if (v && !LABEL[v]) return;
        state[code] = { verdict: v || undefined, note: ni >= 0 ? (r[ni] || "") : "" }; n++;
      });
      save(); render(); toast(`Imported ${n} rows`);
    });
    e.target.value = "";
  });

  $("theme").onclick = () => {
    const r = document.documentElement, dark = r.dataset.theme
      ? r.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    r.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("pvreview:theme", r.dataset.theme); } catch (e) {}
  };
  try { const t = localStorage.getItem("pvreview:theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}

  render();
  if (state[ITEMS[0].code] && state[ITEMS[0].code].verdict) nextTodo();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()

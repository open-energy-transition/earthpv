"""The combined atlas's page: one map of every member country on the global grid.

A deliberately small page beside the country atlases, which stay the place for a country's
evidence: the map (Best, Verified, or what Best adds beyond Verified, per global cell, with
each member's share on hover), the joint totals with their 90% intervals, and per member its
published page's figures beside the combined ones, with the reason they differ. Styles come
from the evidence atlas template's own CSS block, sliced rather than copied, so the two stay
one design.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

import geopandas as gpd

TEMPLATE = Path(__file__).parent / "templates" / "pv_evidence_atlas.html"
MAPLIBRE_CSS = (
    '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.0/dist/maplibre-gl.css"\n'
    '      integrity="sha384-uTttxo/aOKbdE5RlD/SPzSDoDmNvGlUYPjONi2MN/b7c9HPSvW07OIuyP7uL6jxK" '
    'crossorigin="anonymous">')
MAPLIBRE_JS = (
    '<script src="https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.0/dist/maplibre-gl.js"\n'
    '        integrity="sha384-5+cfbwT0iiub6VsQAdn6yz16nr6sDiQoHx6tm4O8OVYXHYOxcffFmCJBL0dgdvGp" '
    'crossorigin="anonymous"></script>')
BORDER_SIMPLIFY_DEG = 0.01


def _shared_css() -> str:
    src = TEMPLATE.read_text()
    i, j = src.index("<style>"), src.index("</style>")
    return src[i:j] + "</style>"


def _rings(geom) -> list:
    """Outer rings of a border, simplified. Islands that collapse below a valid ring are
    dropped: one ring under four positions makes MapLibre drop the whole country."""
    from shapely.geometry.polygon import orient

    geom = geom.simplify(BORDER_SIMPLIFY_DEG, preserve_topology=True)
    polys = sorted(getattr(geom, "geoms", [geom]), key=lambda g: -g.area)
    out = []
    for p in polys:
        if p.geom_type != "Polygon" or p.area < 1e-5:
            continue
        # Counter-clockwise exteriors (RFC 7946), each drawn as its own polygon.
        ring = [[round(x, 3), round(y, 3)] for x, y in orient(p, 1.0).exterior.coords]
        if len({tuple(c) for c in ring}) >= 3:
            out.append(ring)
    return out


def _label(aoi: str, spec: dict | None) -> str:
    return (spec or {}).get("label") or aoi.replace("_", " ").title()


def write_page(out_dir: Path, config: dict | None = None) -> Path:
    from earthpv.combine import country_border

    out_dir = Path(out_dir)
    summary = json.loads((out_dir / "totals.json").read_text())
    grid = gpd.read_parquet(out_dir / "cells.geoparquet")
    members = list(summary["members"])
    specs = (config or {}).get("members") or {}
    labels = {a: _label(a, specs.get(a)) for a in members}

    # Below 400 m2 is measured in some members only (`small_*`); the page's like-for-like
    # layer takes it out, so a country that measures it does not look denser for that alone.
    grid["mwp_small"] = sum(grid[c] for c in ("small_central", "small_ground")
                            if c in grid.columns)
    cols = ["lon0", "lat0", "mwp_best", "mwp_verified", "mwp_small",
            *[f"mwp_best_{a}" for a in members], *[f"mwp_verified_{a}" for a in members]]
    cells = [[round(float(v), 3) if k not in ("lon0", "lat0") else round(float(v), 1)
              for k, v in zip(cols, row)] for row in grid[cols].itertuples(index=False)]
    countries = []
    for a in members:
        m = summary["members"][a]
        pub = m.get("published") or {}
        g = m["global"]
        countries.append({
            "aoi": a, "label": labels[a],
            "global": {k: g[k] for k in ("mwp_verified", "mwp_best", "mwp_verified_ci",
                                         "mwp_best_ci")},
            "control": m.get("control"),
            "published": {k: pub.get(k) for k in ("mwp_verified", "mwp_best",
                                                  "mwp_verified_ci", "mwp_best_ci",
                                                  "imagery_date_range", "imagery_dates")},
            "note": (specs.get(a) or {}).get("note"),
            "caveat": (specs.get(a) or {}).get("caveat"),
            "small_rooftop": (pub.get("small_rooftop_status") or {}),
            "small_ground": (pub.get("small_ground_status") or {}),
            "rings": _rings(country_border(a)),
        })
    b = grid.total_bounds
    data = {
        "title": summary.get("title", summary["name"]),
        "made": summary.get("made"),
        "totals": summary["totals"],
        "cell_cols": cols, "cells": cells, "countries": countries,
        "bounds": [round(float(b[0]), 2), round(float(b[1]), 2),
                   round(float(b[2]), 2), round(float(b[3]), 2)],
    }
    title = html.escape(data["title"])
    page = (PAGE.replace("__TITLE__", title)
            .replace("__CSS__", _shared_css())
            .replace("__MAPLIBRE_CSS__", MAPLIBRE_CSS)
            .replace("__MAPLIBRE_JS__", MAPLIBRE_JS)
            .replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")))
    out = out_dir / f"{summary['name']}_pv_atlas.html"
    out.write_text(page)
    return out


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
__MAPLIBRE_CSS__
__CSS__
<style>
  /* Only what the combined page adds to the atlas's own CSS. */
  #map { height: clamp(380px, 62vh, 720px); background: var(--map-bg); border-radius: 10px; }
  .ctab { width: 100%; border-collapse: collapse; font-size: 13px; }
  .ctab th, .ctab td { padding: 6px 8px; border-bottom: 1px solid var(--hair); text-align: right;
    font-variant-numeric: tabular-nums; }
  .ctab th:first-child, .ctab td:first-child { text-align: left; }
  .ctab th { color: var(--muted); font-weight: 500; font-size: 12px; }
  .ctab .ci { color: var(--muted); font-size: 11px; display: block; white-space: nowrap; }
  .ctab td:first-child { min-width: 150px; max-width: 230px; }
  .ctab td:first-child .ci { white-space: normal; }
  .ctab td:not(:first-child) { white-space: nowrap; }
  .ctab td:nth-last-child(2) { white-space: normal; min-width: 130px; }
  .ctab .delta { color: var(--ink-2); }
  .tip { position: absolute; pointer-events: none; z-index: 5; background: var(--panel-2);
    color: var(--ink); border: 1px solid var(--hair); border-radius: 8px; padding: 8px 10px;
    font-size: 12px; line-height: 1.45; box-shadow: var(--shadow); max-width: 260px; }
  .tip b { font-variant-numeric: tabular-nums; }
  .notes { color: var(--ink-2); font-size: 14px; max-width: 78ch; }
  .notes li { margin: 6px 0; }
  .lg { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px;
    color: var(--muted); margin-top: 10px; }
  .lg .ramp { height: 10px; width: 220px; border-radius: 3px; }
  .lg .sw-line { width: 18px; height: 2px; background: var(--ink); display: inline-block;
    box-shadow: 0 0 0 1px var(--map-bg); }
  .totals-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 12px; margin: 14px 0 4px; }
  .tot { background: var(--panel); border: 1px solid var(--card-ring); border-radius: 12px;
    padding: 12px 14px; }
  .tot .v { font-size: 28px; font-weight: 650; font-variant-numeric: tabular-nums; }
  .tot .v small { font-size: 13px; color: var(--muted); margin-left: 4px; font-weight: 500; }
  .tot .l { color: var(--ink-2); font-size: 13px; }
  .tot .c { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <p class="eyebrow">Combined atlas &middot; preview</p>
    <h1 id="h1">__TITLE__</h1>
    <p class="notes" id="lede"></p>
  </header>

  <div class="totals-row" id="totals"></div>

  <section class="sec">
    <section class="card map-card">
      <div class="map-head">
        <div class="map-title" id="mapTitle">PV capacity per 0.1&deg; cell</div>
        <div class="map-sub">global 0.1&deg; grid &middot; MWp per cell &middot; log scale</div>
      </div>
      <div class="toolbar">
        <label class="tb-group"><span class="tb-label">Show</span>
          <select id="layerSel" class="select" aria-label="Quantity shown on the map">
            <option value="best">Best</option>
            <option value="like">Best without arrays below 400 m&sup2; (like for like)</option>
            <option value="verified">Verified</option>
            <option value="added">Added beyond Verified</option>
          </select></label>
      </div>
      <div style="position:relative;">
        <div id="map" role="region" aria-label="Map of PV capacity per 0.1-degree cell"></div>
        <div class="tip" id="tip" hidden></div>
      </div>
      <div class="lg"><span id="lgLo"></span><span class="ramp" id="ramp"></span><span id="lgHi"></span>
        <span>MWp per cell</span><span class="sw-line"></span><span>country border</span></div>
      <p class="notes" id="mapNote" style="font-size:13px;margin:8px 0 0;"></p>
    </section>
  </section>

  <section class="sec">
    <section class="card">
      <div class="map-title" style="margin-bottom:8px;">Members</div>
      <div style="overflow-x:auto;"><table class="ctab" id="ctab">
        <thead><tr><th>Country</th><th>Verified, own page</th><th>Verified, combined</th>
          <th>Best, own page</th><th>Best, combined</th><th>Below 400 m&sup2;, rooftop</th>
          <th>Imagery</th></tr></thead>
        <tbody></tbody></table></div>
    </section>
  </section>

  <section class="sec">
    <section class="card">
      <div class="map-title" style="margin-bottom:6px;">How the countries are combined</div>
      <ul class="notes">
        <li><b>One grid.</b> Every country is rebuilt on the global 0.1&deg; grid, whose cells
          start at whole tenths of a degree. A country whose own grid is offset from it (Germany's
          by about 0.03&deg; each way) has its detections, buildings and mapped installations
          re-binned by position, so no cell is split by area.</li>
        <li><b>Each installation once.</b> A country's own page keeps every cell touching its
          border whole, so it also counts detections just across the border. Here detections
          and mapped installations count only inside their own country's border. That is why
          a country's combined figure can sit slightly below its own page.</li>
        <li><b>One interval.</b> The 90% intervals come from summing the countries' draws: the
          constants that turn panel area into capacity are shared, so they move together; each
          country's own calibration is independent of the others'.</li>
        <li><b>Not one method.</b> Each country keeps its own model, calibration and imagery
          date. Where a country does not measure rooftop arrays below 400 m&sup2;, its figure
          leaves them out, so totals across countries add different things. The table says
          which.</li>
      </ul>
    </section>
  </section>
  <p class="notes" id="made" style="font-size:12px;"></p>
</div>
__MAPLIBRE_JS__
<script id="pv-combined" type="application/json">__DATA__</script>
<script>
(() => {
  const D = JSON.parse(document.getElementById("pv-combined").textContent);
  const fmt = (v) => v == null ? "–" : Math.round(v).toLocaleString("en-US");
  const fmtCi = (ci) => ci ? `90% ${fmt(ci[0])}–${fmt(ci[1])}` : "";
  const C = Object.fromEntries(D.cell_cols.map((c, i) => [c, i]));
  const dark = () => document.documentElement.dataset.theme === "dark" ||
    (document.documentElement.dataset.theme !== "light" &&
     window.matchMedia("(prefers-color-scheme: dark)").matches);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

  const listOf = (xs) => xs.length > 1 ? xs.slice(0, -1).join(", ") + " and " + xs.at(-1) : xs[0];
  const list = listOf(D.countries.map((c) => c.label));
  document.getElementById("lede").textContent =
    `Solar PV capacity for ${list}, from each country's own evidence atlas, on one grid. ` +
    "Best is the highest defensible figure; Verified is what is mapped by hand plus the " +
    "strictest detections.";
  const T = D.totals;
  document.getElementById("totals").innerHTML = [
    ["Best", T.mwp_best, T.mwp_best_ci],
    ["Verified", T.mwp_verified, T.mwp_verified_ci],
  ].map(([l, v, ci]) => `<div class="tot"><div class="v">${fmt(v)}<small>MWp</small></div>` +
    `<div class="l">${l}, all members</div><div class="c">${fmtCi(ci)}</div></div>`).join("") +
    `<div class="tot"><div class="v">${D.countries.length}</div><div class="l">countries</div>` +
    `<div class="c">${T.n_cells.toLocaleString("en-US")} cells, ${T.n_cells_shared} shared by two</div></div>`;

  const tb = document.querySelector("#ctab tbody");
  for (const c of D.countries) {
    const p = c.published, g = c.global;
    const cell = (v, ci, ref) => {
      const d = ref != null && v != null ? v - ref : null;
      const ds = d != null && Math.abs(d) >= 0.05 ? ` <span class="delta">(${d > 0 ? "+" : "−"}${Math.abs(d).toFixed(1)})</span>` : "";
      return `<td>${fmt(v)}${ds}<span class="ci">${fmtCi(ci)}</span></td>`;
    };
    const sr = c.small_rooftop || {};
    const small = c.note || (sr.measured === false ? "not measured" :
      (sr.measured ? "measured" : "–"));
    const im = p.imagery_dates || {};
    const month = (d) => new Date(d + "T00:00:00Z").toLocaleString("en-GB",
      {month: "short", year: "numeric", timeZone: "UTC"});
    const imagery = im.median ? `median ${month(im.median)}` : (p.imagery_date_range || "–");
    const tr = document.createElement("tr");
    const cav = c.caveat ? `<span class="ci" style="text-align:left">${c.caveat}</span>` : "";
    tr.innerHTML = `<td>${c.label}${cav}</td>${cell(p.mwp_verified, p.mwp_verified_ci)}` +
      `${cell(g.mwp_verified, g.mwp_verified_ci, p.mwp_verified)}` +
      `${cell(p.mwp_best, p.mwp_best_ci)}${cell(g.mwp_best, g.mwp_best_ci, p.mwp_best)}` +
      `<td>${small}</td><td>${imagery}</td>`;
    tb.appendChild(tr);
  }
  document.getElementById("made").textContent =
    `Built ${D.made}. Members: ${D.countries.map((c) => c.aoi).join(", ")}.`;

  // ---- map ----------------------------------------------------------------------------
  const RAMP_DARK = ["#3a2a12", "#6b4512", "#a8620f", "#e08a1a", "#ffc04d", "#fff2c2"];
  const RAMP_LIGHT = ["#f3e2bf", "#e9bd74", "#d9902f", "#b5610f", "#7f3d06", "#3f1c02"];
  const ramp = () => dark() ? RAMP_DARK : RAMP_LIGHT;
  const value = (c, layer) => layer === "best" ? c[C.mwp_best] :
    layer === "like" ? Math.max(c[C.mwp_best] - c[C.mwp_small], c[C.mwp_verified]) :
    layer === "verified" ? c[C.mwp_verified] : Math.max(c[C.mwp_best] - c[C.mwp_verified], 0);
  // Members that do not measure rooftop arrays below 400 m2: said on the map, never drawn as 0.
  const unmeasured = D.countries.filter((c) => !c.note && (c.small_rooftop || {}).measured === false);
  const measuring = D.countries.filter((c) => !unmeasured.includes(c));
  const say = (cs) => listOf(cs.map((c) => c.label));
  function mapNote(layer) {
    const el = document.getElementById("mapNote");
    if (!unmeasured.length || !measuring.length || layer === "verified") { el.textContent = ""; return; }
    el.textContent = layer === "like"
      ? `Rooftop arrays below 400 m² are left out everywhere, so the countries compare like for like.`
      : `${say(measuring)} include${measuring.length === 1 ? "s" : ""} rooftop arrays below 400 m²; ` +
        `${say(unmeasured)} do${unmeasured.length === 1 ? "es" : ""} not measure them yet, so ` +
        `${unmeasured.length === 1 ? "its" : "their"} cells leave them out rather than showing zero. ` +
        `"Like for like" compares the rest.`;
  }
  mapNote("best");
  function features(layer) {
    return {type: "FeatureCollection", features: D.cells.map((c, i) => {
      const x = c[C.lon0], y = c[C.lat0], v = value(c, layer);
      return {type: "Feature", id: i, properties: {v, lv: v > 0 ? Math.log10(v) : null},
        geometry: {type: "Polygon", coordinates: [[[x, y], [x + 0.1, y], [x + 0.1, y + 0.1],
          [x, y + 0.1], [x, y]]]}};
    })};
  }
  function stops(layer) {
    const vs = D.cells.map((c) => value(c, layer)).filter((v) => v > 0).sort((a, b) => a - b);
    const lo = Math.log10(vs[Math.floor(vs.length * 0.02)] || 0.01);
    const hi = Math.log10(vs[Math.floor(vs.length * 0.995)] || 1);
    return [lo, hi];
  }
  function paint(layer) {
    const [lo, hi] = stops(layer), r = ramp();
    const expr = ["interpolate", ["linear"], ["get", "lv"]];
    r.forEach((c, i) => expr.push(lo + (hi - lo) * i / (r.length - 1), c));
    document.getElementById("ramp").style.background = `linear-gradient(90deg, ${r.join(",")})`;
    document.getElementById("lgLo").textContent = fmtSmall(10 ** lo);
    document.getElementById("lgHi").textContent = fmtSmall(10 ** hi);
    return ["case", ["==", ["get", "lv"], null], "rgba(0,0,0,0)", expr];
  }
  const fmtSmall = (v) => v >= 10 ? Math.round(v).toLocaleString("en-US") : v >= 1 ? v.toFixed(1) : v.toFixed(2);
  const borders = {type: "FeatureCollection", features: D.countries.flatMap((c) =>
    c.rings.map((r) => ({type: "Feature", properties: {aoi: c.aoi},
      geometry: {type: "Polygon", coordinates: [r]}})))};

  if (typeof maplibregl === "undefined") {
    document.getElementById("map").innerHTML =
      '<p class="notes" style="padding:16px">The map library could not load (offline?). ' +
      "The totals and the table above are complete without it.</p>";
    return;
  }
  const map = new maplibregl.Map({
    container: "map", attributionControl: {compact: true},
    style: {version: 8, sources: {}, layers: [
      {id: "bg", type: "background", paint: {"background-color": css("--map-bg")}}]},
    bounds: [[D.bounds[0], D.bounds[1]], [D.bounds[2], D.bounds[3]]],
    fitBoundsOptions: {padding: 20}, dragRotate: false,
  });
  map.addControl(new maplibregl.NavigationControl({showCompass: false}));
  // `#layer=like` (best, like, verified, added) opens the map on that quantity.
  const sel = document.getElementById("layerSel");
  const fromHash = (location.hash.match(/layer=(\w+)/) || [])[1];
  if (fromHash && [...sel.options].some((o) => o.value === fromHash)) sel.value = fromHash;
  let layer = sel.value;
  mapNote(layer);
  map.on("load", () => {
    map.addSource("land", {type: "geojson", data: borders});
    map.addLayer({id: "land", type: "fill", source: "land", paint: {"fill-color": css("--land")}});
    map.addSource("cells", {type: "geojson", data: features(layer)});
    map.addLayer({id: "cells", type: "fill", source: "cells",
      paint: {"fill-color": paint(layer), "fill-opacity": 0.95}});
    // A dark casing under a light line: amber vanished over bright cells.
    map.addLayer({id: "border-casing", type: "line", source: "land",
      paint: {"line-color": css("--map-bg"), "line-width": 3.2, "line-opacity": 0.85}});
    map.addLayer({id: "border", type: "line", source: "land",
      paint: {"line-color": css("--ink"), "line-width": 1.2, "line-opacity": 0.9}});
    // Ready once the cells are actually drawn, not when the layers are merely added.
    map.once("idle", () => { document.documentElement.dataset.atlasReady = "1"; });
  });
  document.getElementById("layerSel").addEventListener("change", (e) => {
    layer = e.target.value;
    mapNote(layer);
    map.getSource("cells").setData(features(layer));
    map.setPaintProperty("cells", "fill-color", paint(layer));
  });
  const tip = document.getElementById("tip");
  map.on("mousemove", "cells", (e) => {
    const f = e.features[0]; if (!f) return;
    const c = D.cells[f.id];
    const name = (() => {
      const x = Math.round(c[C.lon0] * 10), y = Math.round(c[C.lat0] * 10);
      return `${x >= 0 ? "E" : "W"}${String(Math.abs(x)).padStart(4, "0")}${y >= 0 ? "N" : "S"}${String(Math.abs(y)).padStart(3, "0")}`;
    })();
    let rows = D.countries.map((k) => {
      const b = c[C["mwp_best_" + k.aoi]], v = c[C["mwp_verified_" + k.aoi]];
      const miss = unmeasured.includes(k) ? " <span style=\"color:var(--muted)\">(below 400 m² not measured)</span>" : "";
      return (b || v) ? `${k.label}: Best <b>${fmtSmall(b)}</b>, Verified <b>${fmtSmall(v)}</b>${miss}` : "";
    }).filter(Boolean).join("<br>");
    tip.innerHTML = `<div style="color:var(--muted)">cell ${name}</div>` +
      `Best <b>${fmtSmall(c[C.mwp_best])}</b> · Verified <b>${fmtSmall(c[C.mwp_verified])}</b> MWp` +
      (rows ? `<div style="margin-top:4px">${rows}</div>` : "");
    tip.hidden = false;
    tip.style.left = Math.min(e.point.x + 14, map.getContainer().clientWidth - 270) + "px";
    tip.style.top = (e.point.y + 14) + "px";
  });
  map.on("mouseleave", "cells", () => { tip.hidden = true; });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!map.getLayer("cells")) return;
    map.setPaintProperty("bg", "background-color", css("--map-bg"));
    map.setPaintProperty("land", "fill-color", css("--land"));
    map.setPaintProperty("border-casing", "line-color", css("--map-bg"));
    map.setPaintProperty("border", "line-color", css("--ink"));
    map.setPaintProperty("cells", "fill-color", paint(layer));
  });
})();
</script>
</body>
</html>
"""

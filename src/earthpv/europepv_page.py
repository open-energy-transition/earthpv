"""EuropePV's page: the shared evidence-atlas template, filled with the European layout.

The page is the country template (`templates/pv_evidence_atlas.html`) with Europe's data and a
set of named text patches, each asserted to match its anchor an exact number of times, so a
template change that moves an anchor fails the build instead of shipping a page that silently
lost a patch. The template file itself is not changed. On top of the country page it has:

- a section "Sizes across Europe": where each country's capacity sits by installation size,
  and the median installation size per country (`SIZES_HTML`, `SIZES_JS`);
- a map layer of the median installation size per 0.1 degree cell;
- the 31 countries in place of provinces (chart, table, map outlines, references);
- Europe-wide figures beside the atlas: published EU and Europe totals, and per-country
  datasets summed over the atlas's own countries (configs/external/europe_reference_capacity.yaml).

Below 400 m2 rooftop PV is measured only where a register prices it: Germany, Switzerland and
the United Kingdom by the roofband halves their own pages carry, and the countries under
`below400:` in configs/europepv.yaml by EuropePV's own register-priced half (release 1 of
docs/issues/europepv-below-400-release-plan.md; roofband or roofclf placement, whichever the
register test picked). State-3 `level_only` entries are gross register totals shown beside
Best, never added to it. Their source unit, size/placement class and lack of cell geography stay
explicit; no overlap or AC/DC conversion is invented.

Inputs: scripts/europepv_layout.py's outputs (`layout`), the published member pages
(configs/europepv.yaml `published_pages`) and scripts/europepv_atlite.py's summary (the
generation tile). The 0.1 degree data files and the atlite layout are copied beside the page
and linked from its downloads; with `data_release_url` the links point at a GitHub release
holding those files instead (about 50 MB, too much to commit beside the page on every build).
"""
from __future__ import annotations

import datetime as dt
import html as htmlmod
import json
import logging
import math
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

log = logging.getLogger(__name__)

TEMPLATE = Path(__file__).parent / "templates" / "pv_evidence_atlas.html"
REFERENCES = Path("configs/external/europe_reference_capacity.yaml")
DOCS = "https://open-energy-transition.github.io/earthpv"
# The EU members (EU-27 less Cyprus and Malta, which have no atlas).
EU27 = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU",
        "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}
# Capitals, for the map's labels (name, lon, lat).
CAPITALS = {
    "AT": ("Vienna", 16.373, 48.208), "BA": ("Sarajevo", 18.413, 43.856),
    "BE": ("Brussels", 4.352, 50.847), "BG": ("Sofia", 23.322, 42.698),
    "CH": ("Bern", 7.447, 46.948), "CZ": ("Prague", 14.438, 50.076),
    "DE": ("Berlin", 13.405, 52.520), "DK": ("Copenhagen", 12.568, 55.676),
    "EE": ("Tallinn", 24.754, 59.437), "ES": ("Madrid", -3.704, 40.417),
    "FI": ("Helsinki", 24.938, 60.170), "FR": ("Paris", 2.352, 48.857),
    "GB": ("London", -0.128, 51.507), "GR": ("Athens", 23.728, 37.984),
    "HR": ("Zagreb", 15.982, 45.815), "HU": ("Budapest", 19.040, 47.498),
    "IE": ("Dublin", -6.260, 53.350), "IT": ("Rome", 12.496, 41.903),
    "LT": ("Vilnius", 25.280, 54.687), "LU": ("Luxembourg", 6.130, 49.612),
    "LV": ("Riga", 24.106, 56.950), "MK": ("Skopje", 21.432, 41.998),
    "NL": ("Amsterdam", 4.904, 52.368), "NO": ("Oslo", 10.752, 59.914),
    "PL": ("Warsaw", 21.012, 52.230), "PT": ("Lisbon", -9.139, 38.722),
    "RO": ("Bucharest", 26.103, 44.427), "RS": ("Belgrade", 20.457, 44.787),
    "SE": ("Stockholm", 18.069, 59.329), "SI": ("Ljubljana", 14.506, 46.057),
    "SK": ("Bratislava", 17.107, 48.149),
}
# Mainland Europe up to the south of Scandinavia (Oslo, Stockholm and Helsinki at the top
# edge), so the continent fills the map panel on opening (owner, 2026-12-17); north of 61 deg,
# the Canary Islands, Madeira and the Azores are on the map but not framed.
MAP_VIEW = [-10.6, 34.7, 30.5, 61.0]
# Size classes of the "Sizes across Europe" section: the page's own size bins from 400 m2 up,
# joined in two (400-1k, 1k-5k, 5k-20k and 20k-100k; >=100k).
SIZE_CLASSES = [("400–100,000 m²", (2, 3, 4, 5)), ("≥100,000 m²", (6,))]
# The median installation per cell needs at least this many located installations.
MIN_N_CELL_MEDIAN = 3
# The below-400 methods of docs/issues/europepv-below-400-release-plan.md, as the page names them.
FAMILY_LABEL = {"M1": "roofband", "M2": "roofclf placement"}


def _state2_note(r: dict) -> str:
    """A state 2 register's line: which gate it missed."""
    q = r.get("truth_over_pred_by_size_quintile") or []
    off = [v for v in q if not 0.75 <= v <= 1.33]
    return (", state 2 (beats roofband, but "
            + (f"a settlement-size quintile holds {min(off, key=lambda v: abs(np.log(v))):.2f} "
               "of what it is given" if off else "its median error misses the gate")
            + ")")


def _overlap_note(ov: dict) -> str:
    """An every-size register's line: what was taken off its level."""
    parts = []
    if ov.get("roof_detected_mwp") is not None:
        parts.append(f"{_fmt(ov['roof_detected_mwp'] + ov.get('roof_mapped_ge72kwp_mwp', 0))} "
                     "MWp of rooftop arrays from 400 m²")
    ground = ov.get("ground_beyond_mapped_mwp")
    if ground:
        parts.append(f"{_fmt(ground)} MWp of ground PV beyond the mapped parks")
    note = (f"; every size, so the {_and(parts)} already in this atlas "
            f"{'is' if len(parts) == 1 else 'are'} taken off its {_fmt(ov['register_mwp'])} MW "
            "first")
    if ground is not None and not ground:
        note += " (it credits no ground PV there beyond the mapped parks)"
    return note
CELL_COLS = ["lon0", "lat0", "mwp_verified", "mwp_best", "osm_mwp", "osm_n", "small_central",
             "mwp_large", "in_domain", "n_pv_buildings", "osm_mwp_unmatched", "best_floor_lift",
             "model_covered", "small_ground", "csp_mwp", "ci", "b4m", "med_kwp", "n_ge400"]


def _esc(s) -> str:
    return htmlmod.escape(str(s), quote=True)


def _fmt(x: float) -> str:
    return f"{x:,.0f}"


def _mw_unit(basis: str | None) -> str:
    return {"DC": "MWp", "AC": "MWac"}.get(basis, "MW (basis unstated)")


def _level_scope(status: dict, names: dict, iso: str) -> str | None:
    """Geographic scope for a regional register; non-geographic scopes keep the country name."""
    st = status[iso]
    if st.get("below400_scope_kind") == "region" and st.get("below400_scope_label"):
        return f"{st['below400_scope_label']} ({names[iso]})"
    return None


def _and(names: list[str]) -> str:
    if not names:
        return ""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _month(s: str) -> str:
    d = dt.date.fromisoformat(s[:10])
    return d.strftime("%B %Y")


def page_data(path: Path) -> tuple[dict, str]:
    """A published atlas's data block and its title (the page's `data-aoi`)."""
    html = path.read_text()
    m = re.search(r'<script id="pv" type="application/json">(.*?)</script>', html, re.S)
    t = re.search(r'data-aoi="([^"]*)"', html)
    if not m or not t:
        raise ValueError(f"{path}: no atlas data block")
    return json.loads(m.group(1)), htmlmod.unescape(t.group(1))


# ── text patches ────────────────────────────────────────────────────────────────────────

def apply_patches(text: str, patches: list[tuple]) -> str:
    """Apply (name, old, new[, count]) in order; each `old` must occur exactly `count` times
    (default 1) in the text as it stands, or the build fails naming the patch."""
    for p in patches:
        name, old, new = p[:3]
        count = p[3] if len(p) > 3 else 1
        n = text.count(old)
        if n != count:
            raise ValueError(f"patch {name!r}: anchor found {n} times, expected {count}")
        text = text.replace(old, new)
    return text


def apply_regex(text: str, name: str, pattern: str, new: str, count: int) -> str:
    n = len(re.findall(pattern, text))
    if n != count:
        raise ValueError(f"patch {name!r}: pattern found {n} times, expected {count}")
    return re.sub(pattern, new, text)


SIZE_TABLE_HTML = """        <div class="card rank">
          <h3>Full size-bin figures</h3>
          <details class="tablewrap">
            <summary>All bins</summary>
            <div style="overflow-x:auto;"><table id="btable">
              <thead><tr><th>Size bin</th><th>Rooftop MWp</th><th>Ground MWp</th>
                <th>Rooftop n</th><th>Ground n</th></tr></thead>
              <tbody></tbody>
            </table></div>
            <div class="hero-desc" id="btableNote" hidden style="margin-top:8px;min-height:0;font-size:12px;"></div>
          </details>
        </div>"""

SIZE_ASIDE_TEMPLATE = """    // Each claim only where this page's own bins bear it out (Yemen's largest bin is empty).
    const u = sizeUnsplit(), last = DATA.bins[DATA.bins.length - 1];
    const smallSum = k => DATA.bins.filter(b => binBelow400(b.label)).reduce((a, b) => a + b[k], 0);
    const claims = [];
    if (HAS_SMALL_ROOF && smallSum("roof_mwp") + u.roof > smallSum("ground_mwp") + u.ground)
      claims.push(["Rooftop", "dominates the small end"]);
    if (last && last.ground_mwp > last.roof_mwp)
      claims.push(["ground-mount", "dominates the largest bin (utility-scale plants)"]);
    document.getElementById("sizeAside").innerHTML = "Total capacity, split by placement across "
      + "every size bin. "
      + (claims.length ? claims.map(([w, t], i) => `<b>${i ? w : w[0].toUpperCase() + w.slice(1)}</b> ${t}`)
        .join("; ") + ". " : "")
      + (HAS_SMALL_ROOF ? "" : "The rooftop figure leaves out rooftop PV below 400 m², which is not "
        + "measured here.")
      + (ROOF_FLOOR > 0 ? `The rooftop figure leaves out rooftop PV on ${roofFloorText()}, which is `
        + "not measured here." : "");"""

SIZE_DESC_TEMPLATE = """  function sizeDescHtml(){
    const u = sizeUnsplit();
    let h = "The same total photovoltaic capacity detectable with Sentinel-2, re-cut by installation "
      + "size instead of geography. ";
    h += HAS_SMALL_ROOF
      ? "Rooftop runs across every bin, while ground-mount sits almost entirely at &ge;400 m². "
        + (ROOF_FLOOR > 0 ? `<b>Rooftop PV on ${roofFloorText()} is not measured</b>: the rooftop `
          + "estimate leaves those roofs out, so the rooftop part of every bin reaching below "
          + `${fmt(ROOF_FLOOR)} m² is a floor, not an estimate. ` : "")
      : "<b>Rooftop PV below 400 m² is not measured in this atlas</b>: the rooftop classifier "
        + "that estimates it has not been calibrated for this country, so below 400 m² the "
        + "rooftop bars hold only installations mapped in OpenStreetMap and the few small arrays "
        + "the segmentation model outlines. Household rooftop PV is missing from them: read "
        + "them as a floor, not an estimate. ";
    // Farm ground PV is named only where it is relevant (GROUND_RELEVANT).
    if (HAS_GROUND) h += "Small ground arrays beside fields come from the farm ground-PV detector. ";
    else if (GROUND_NM) h += `<b>Farm ground PV below 400 m² is not measured${HAS_SMALL_ROOF ? "" : " either"}</b>: `
        + "the detector for small arrays beside fields has not been run for this country. ";
    if (u.roof > 0 || u.ground > 0)
      h += `The first column, ${SIZE_UNSPLIT}, holds capacity below 400 m² that is estimated as `
        + "a total rather than per installation, so it cannot be split between the two bins. ";
    return h + "The detectors split the total by placement <i>and</i> size, not size alone.";
  }"""

SIZE_DESC_EUROPE = """  function sizeDescHtml(){
    return "<i>Segmentation</i> outlines solar arrays in Sentinel-2 imagery, alongside "
      + "installations mapped by hand in OpenStreetMap. Below 400 m², two register-based "
      + "statistical methods estimate rooftop PV: <i>roofband</i> distributes totals by building "
      + "roof area, while <i>roofclf placement</i> weights roofs by the probability that "
      + "Pakistan's Sentinel-2 classifier assigns to PV. Where neither method is calibrated, "
      + "only mapped and detected installations are counted, so the bars are a floor, not a "
      + "complete estimate.";
  }"""


def europe_patches(eu: dict) -> list[tuple]:
    """Every patch the country template needs to become Europe's page."""
    nb4 = len(eu["b4m_names"])
    n = eu["n_countries"]
    b4 = _and(eu["b4m_names"])
    how = eu["b4m_how"]
    level_names = eu.get("b4l_names") or []
    level = _and(level_names)
    nl = len(level_names)
    rest_cells = n - nb4
    rest_estimates = n - nb4 - nl
    scope_note = (f"Cell-allocated rooftop PV below 400 m² in {b4} ({how})." if b4 else "")
    if level:
        scope_note += (f" Gross register totals in {level} are shown separately in their own "
                       "units and class, not added to Best or cells.")
    scope_note += f" No small-PV register estimate in the other {rest_estimates} countries."
    kpi_note = (f"cell-allocated below 400 m² in {b4}" if b4 else "")
    if level:
        kpi_note += f"; separate gross register totals in {level}"
    kpi_note += f"; no estimate in the other {rest_estimates}"
    return [
        # ── hero and KPI tiles
        ("hero label", '<div class="hero-label">Nationwide<span',
         f'<div class="hero-label">Europe, {n} countries<span'),
        ("hero scope", 'el.textContent = (smallGround ? "rooftops " : "") + ">400 m² only";',
         f'el.textContent = ">400 m² only in {rest_cells} of {n} countries";'),
        ("hero scope title",
         '      : "Installations of about 400 m² and up, the smallest the satellite model can outline, "\n'
         '        + "plus any mapped by hand in OpenStreetMap. Smaller installations, most household "\n'
         '        + "rooftops among them, are not measured here, so the total is a floor.";',
         f'      : "Installations of about 400 m² and up, the smallest the satellite model can outline, "\n'
         f'        + "plus any mapped by hand in OpenStreetMap. {scope_note}";'),
        ("kDomain tile",
         '    kd.textContent = "not measured";\n    kd.classList.add("nm");\n'
         '    document.getElementById("kDomainK").innerHTML =\n'
         '      "rooftop PV below 400&nbsp;m&sup2;: no calibrated estimate in any 0.1&deg; cell yet";',
         f'    kd.innerHTML = "{nb4 + nl}<small>/ {n}</small>";\n'
         f'    document.getElementById("kDomainK").innerHTML =\n'
         f'      "countries with a cell estimate or separate register total: {kpi_note}";'),
        # ── countries in place of provinces
        ("countries ranked", "Provinces, ranked by capacity", "Countries, ranked by capacity"),
        ("country table small th", '<th id="thSmall">Small rooftop PV, checked cells</th>',
         '<th id="thSmall">Small PV, register scope (see method)</th>'),
        ("country chart subtitle",
         "Province totals sum the 0.1° cells whose centre falls inside each province.",
         "A cell on a border is split between its countries by where their installations are. "
         "Gross register totals are shown separately, not added to Best, the map or cell exports."),
        ("country table body",
         "    if (!HAS_SMALL_ROOF) document.getElementById(\"thSmall\").style.display = \"none\";\n",
         ""),
        ("country table small cell",
         '      + (HAS_SMALL_ROOF ? `<td>${fmt(p.small_central)}</td>` : "")\n',
         '      + (p.b4m ? `<td>${fmt(p.small_central)}</td>`\n'
         '        : p.b4l ? `<td>${fmt(p.register_level_mw)} ${p.register_unit} '
         '<span class="nm" title="${esc(p.register_level_class)}">${p.register_label}</span></td>`\n'
         '        : `<td class="nm">not measured</td>`)\n'),
        ("country csv header",
         '      csv: () => [["province", "mwp_best", "osm_mwp", "mwp_large", "small_central", "small_ground", "mwp_verified"],',
         '      csv: () => [["province", "mwp_best", "register_level_mw", "register_capacity_basis", '
         '"register_scope_label", "osm_mwp", "mwp_large", "small_central", "small_ground", "mwp_verified"],'),
        ("country csv best",
         '        provinceRows().map(p => [p.name, p.mwp_best, p.osm_mwp, p.mwp_large,',
         '        provinceRows().map(p => [p.name, p.mwp_best, p.register_level_mw ?? "", '
         'p.register_capacity_basis ?? "", p.register_scope_label ?? "", p.osm_mwp, p.mwp_large,'),
        ("country csv small", "          HAS_SMALL_ROOF ? p.small_central : \"\",",
         "          p.b4m ? p.small_central : \"\","),
        ("show all countries", "`Show all ${DATA.provinces.length} provinces`",
         "`Show all ${DATA.provinces.length} countries`"),
        ("show all countries refs", "`Show all ${rows.length} provinces`",
         "`Show all ${rows.length} countries`"),
        ("ref order words", "+ `provinces in <b>${orderWords(rho)}</b>",
         "+ `countries in <b>${orderWords(rho)}</b>"),
        ("country borders overlay", 'label: "Province boundaries"', 'label: "Country borders"'),
        ("unimaged key", "of the country's ${fmt(T.n_cells_country)} cells, ",
         f"of the {n} countries' ${{fmt(T.n_cells_country)}} cells, "),
        # ── references: Europe-wide totals, atlas rows for like-for-like scopes
        ("national total", '<div class="map-title">National total</div>',
         '<div class="map-title">Europe-wide totals</div>'),
        ("national aria", "this atlas's national PV capacity beside", "this atlas's PV capacity beside"),
        ("national title", "`${AOI}: national PV capacity beside", "`${AOI}: PV capacity beside"),
        ("refs with totals", "const REFS = Array.isArray(T.references) ? T.references : [];",
         "const REFS_ALL = Array.isArray(T.references) ? T.references : [];\n"
         "  // Europe: a per-country dataset that covers too few of the countries to sum (`mw`\n"
         "  // null) is in the by-country picker only.\n"
         "  const REFS = REFS_ALL.filter(r => r.mw != null);"),
        ("region refs", "const REGION_REFS = REFS.filter(", "const REGION_REFS = REFS_ALL.filter("),
        ("ref rows",
         "    REFS.forEach(r => rows.push({label: `${r.name}, ${monthLabel(r.as_of)}`, group: \"official\",\n"
         "      mwp: r.mw, unit: \"MW\", ci: r.range,\n"
         "      detail: `${REF_KIND[r.kind]}, ${r.publisher}` + (r.range ? \", with its stated range\" : \"\")}));",
         "    REFS.forEach(r => {\n"
         "      rows.push({label: `${r.total_label || r.name}, ${monthLabel(r.as_of)}`, group: \"official\",\n"
         "        mwp: r.mw, unit: \"MW\", ci: r.range,\n"
         "        detail: `${REF_KIND[r.kind]}, ${r.publisher}` + (r.range ? \", with its stated range\" : \"\")\n"
         "          + (r.current ? `, ${r.current}` : \"\") + (r.scope_short ? `\\n${r.scope_short}` : \"\")});\n"
         "      // This atlas over the same countries as the figures that follow.\n"
         "      (EU.atlas_rows || []).filter(a => a.after === r.id).forEach(a => rows.push({label: a.label,\n"
         "        group: \"atlas\", mwp: a.mwp, unit: \"MWp\", ci: a.ci, detail: a.detail}));\n"
         "    });"),
        ("ref csv atlas rows",
         '    if (IC) rows.push(["Panels imported from China", IC.ceiling ? "customs record, ceiling" : "customs record",',
         '    (EU.atlas_rows || []).forEach(a => rows.push([a.label, "this atlas", "", asOf, a.mwp,\n'
         '      ...(a.ci || ["", ""]), a.detail, ""]));\n'
         '    if (IC) rows.push(["Panels imported from China", IC.ceiling ? "customs record, ceiling" : "customs record",'),
        ("ref lede",
         '        ? "For comparison: " + REFS.map(r => `${esc(r.name)}, <b>${fmt(r.mw)} MW</b> `\n'
         '          + `(${esc(monthLabel(r.as_of))})`).join("; ") + ". "',
         '        ? EU.ref_lede'),
        ("downloads title", "Download the raw data and new OpenStreetMap hints behind this atlas",
         "Download the data behind this atlas"),
        ("footer season", "Sentinel-2 L2A dry-season composites", "Sentinel-2 L2A composites"),
        ("ref notes", '    document.getElementById("refNotes").innerHTML = items.join("");',
         '    items.push(...(EU.ref_notes || []));\n'
         '    document.getElementById("refNotes").innerHTML = items.join("");'),
        # ── the map: a median-size layer, the country and its rooftop method in each tip
        ("eu consts", "  const T = DATA.totals;\n",
         "  const T = DATA.totals;\n"
         "  // EuropePV: the countries (`ci` indexes them), the median installation per cell.\n"
         "  const EU = T.europe || {};\n"
         "  const CI_IDX = COL(\"ci\"), B4M_IDX = COL(\"b4m\"), MED_IDX = COL(\"med_kwp\"), NGE_IDX = COL(\"n_ge400\");\n"),
        ("small layer label", ': "Satellite rooftop, < 400 m²",',
         f': "Small-PV register estimates ({nb4} cell countries; {nl} separate classes not mapped)",'),
        ("small layer desc",
         ': "Sentinel-2 roofclf density estimate for rooftop arrays below the 400 m² segmentation floor"',
         f': "Rooftop PV below the 400 m² segmentation floor, {how}, in {b4}; '
         + (f'gross register totals in {level} are separate and not in Best or cells; '
            if level else "")
         + f'no estimate in the other {rest_estimates} countries"'),
        ("median layer def",
         "    // Where rooftop solar could still go, so no total includes it.",
         "    // EuropePV: the median located installation from 400 m2 up, by count, in kWp.\n"
         "    {id: \"median\", prop: \"m\", label: \"Median installation size, ≥ 400 m²\", unit: \"kWp\",\n"
         "     title: \"median installation size\", zero: `fewer than "
         f"{MIN_N_CELL_MEDIAN} located installations of 400 m² and up`,\n"
         "     desc: \"Half the installations of 400 m² and up located in the cell (mapped in OpenStreetMap "
         "or outlined by the model) are smaller than this, in kWp of module capacity\"},\n"
         "    // Where rooftop solar could still go, so no total includes it."),
        ("median layer value", "    g: c => Math.max(c[BEST_IDX] - c[OSM_IDX], 0),\n",
         "    g: c => Math.max(c[BEST_IDX] - c[OSM_IDX], 0),\n"
         "    m: c => MED_IDX >= 0 ? (c[MED_IDX] || 0) : 0,\n"),
        ("median legend unit", "const unit = `${def.unit || \"MWp\"} per cell`;",
         "const unit = def.id === \"median\" ? \"kWp\" : `${def.unit || \"MWp\"} per cell`;"),
        ("median png unit", "const unit = `${def.unit || \"MWp\"} per 0.1° cell`;",
         "const unit = def.id === \"median\" ? \"kWp, the median installation in each 0.1° cell\" : `${def.unit || \"MWp\"} per 0.1° cell`;"),
        ("tip country",
         "    let h = `<div class=\"th\">CELL ${clat}°N ${clon}°E · ${fmt(km2)} km²</div>`;\n",
         "    let h = `<div class=\"th\">CELL ${clat}°N ${clon}°E · ${fmt(km2)} km²</div>`;\n"
         "    const ctry = CI_IDX >= 0 ? (EU.countries || [])[c[CI_IDX]] : null;\n"
         "    if (ctry) h += row(\"country\", esc(ctry.name));\n"),
        ("tip small",
         "    h += row(ROOF_FLOOR_UNIFORM ? `satellite rooftop ${fmt(ROOF_FLOOR)}–400 m²` : \"satellite rooftop &lt;400 m²\",\n"
         "      HAS_SMALL_ROOF ? `${fmt5(smallTotal)} MWp` : \"not measured\");",
         "    h += (B4M_IDX >= 0 && c[B4M_IDX])\n"
         "      ? row(`rooftop &lt;400 m², ${(ctry && ctry.b4) || \"register-priced\"}`, `${fmt5(smallTotal)} MWp`)\n"
         "      : ctry && ctry.b4l\n"
         "      ? row(\"small PV\" + (ctry.register_scope_label ? `, ${ctry.register_scope_label}` : \"\") + \", gross register total\", `${fmt(ctry.register_level_mw)} ${ctry.register_unit}; not in Best; no cell estimate`)\n"
         "      : row(\"rooftop &lt;400 m²\", \"not measured\");"),
        ("tip median", "    if (c[COVERED_IDX] === 0) h += row(\"coverage\", \"OSM-mapped only, not imaged\");",
         "    if (MED_IDX >= 0 && c[MED_IDX] > 0) h += row(\"median installation &ge;400 m²\",\n"
         "      `${fmt(c[MED_IDX])} kWp, of ${fmt(c[NGE_IDX])} located`);\n"
         "    if (c[COVERED_IDX] === 0) h += row(\"coverage\", \"OSM-mapped only, not imaged\");"),
        # ── the size chart and its notes
        ("size note",
         '      + "up. Rooftop installations below 400 m² are not measured in this atlas yet: areas "\n'
         '      + "mapped panel by panel are what such an estimate is fitted on.");',
         f'      + "up. Small PV estimates: {scope_note}");'),
        ("size desc methods", SIZE_DESC_TEMPLATE, SIZE_DESC_EUROPE),
        ("nm small", '"Rooftop PV below 400 m² needs the rooftop classifier, which has not been calibrated for this country yet"',
         f'"Small PV estimates: {scope_note}"'),
        ("nm ground", '"The farm ground-PV detector has not been run for this country yet"',
         '"The farm ground-PV detector has not been run for any of these countries yet"'),
        ("size tile small", '(HAS_SMALL_ROOF ? "" : nmTile("small_all", "Rooftop &lt;400 m², MWp"))',
         f'(HAS_SMALL_ROOF ? "" : nmTile("small_all", "No small-PV register estimate in {rest_estimates} of the {n} countries; gross register totals are separate"))'),
        ("size tile floor absorption",
         '      + (GROUND_NM ? nmTile("small_ground", "Farm ground &lt;400 m², MWp") : "");',
         '      + (GROUND_NM ? nmTile("small_ground", "Farm ground &lt;400 m², MWp") : "")\n'
         '      + ((T.size_floor_absorption_mwp || 0) > 0 ? `<div class="tile"><div class="v">'
         '−${fmt(T.size_floor_absorption_mwp)}</div><div class="k">Floor absorption, MWp; '
         'component split unreconciled</div></div>` : "");'),
        ("size table", SIZE_TABLE_HTML, ""),
        ("size table call", "    drawSizeTable();\n", ""),
        ("size aside element",
         '          <div class="hero-desc" id="sizeAside" style="margin-top:0;"></div>\n', ""),
        ("size aside", SIZE_ASIDE_TEMPLATE, ""),
        # ── how the estimate is built, the footer
        ("method roofband",
         "    if (hasRoofclf && ROOF_AREA) steps.push(step(\"accent\",",
         "    steps.push(step(\"accent\", EU.method_roofband_html));\n"
         "    if (hasRoofclf && ROOF_AREA) steps.push(step(\"accent\","),
        ("method join",
         "      + `<ol class=\"m-steps\">${steps.join(\"\")}</ol>`\n",
         "      + `<ol class=\"m-steps\">${steps.join(\"\")}</ol>`\n"
         "      + (EU.method_join_html || \"\")\n"),
        ("footer roofband",
         "      (T.small_ground_status || {}).measured ? `farm ground-PV detector` : \"\"].filter(Boolean).join(\" + \")",
         f"      (T.small_ground_status || {{}}).measured ? `farm ground-PV detector` : \"\",\n"
         f"      `small PV estimates ({nb4} cell-allocated countries + {nl} gross register totals shown separately)`].filter(Boolean).join(\" + \")"),
        ("map help median", '        <p id="potentialNote" hidden></p>',
         "        <p><b>Median installation size.</b> \"Show\" &rarr; \"Median installation size\" "
         "colours each cell by its median installation of 400 m&sup2; and up, in kWp: half of the "
         "installations located there (mapped in OpenStreetMap or outlined by the model) are "
         f"smaller. Cells with fewer than {MIN_N_CELL_MEDIAN} such installations stay blank.</p>\n"
         '        <p id="potentialNote" hidden></p>'),
        # ── the new section, after the capacity section
        ("sizes section",
         "  </section>\n\n  <!-- Capacity and Uncertainty are off the page until",
         "  </section>\n\n" + SIZES_HTML + "\n  <!-- Capacity and Uncertainty are off the page until"),
        ("sizes js", "  for (const c of CHARTS) ro.observe(c.mount);",
         SIZES_JS + "\n  for (const c of CHARTS) ro.observe(c.mount);"),
        # ── no OSM lifecycle layer: Europe's map draws neither planned parks nor parks under
        # construction (owner, 2026-12-17).
        *LIFECYCLE_PATCHES,
    ]


# Also applied to the published page on its own (patch_published), which is not rebuilt.
LIFECYCLE_PATCHES = [
    ("no lifecycle layer",
     "      loadAreas();\n      loadLifecycle();\n",
     "      loadAreas();\n"
     "      // No OSM lifecycle layer: Europe's map draws neither planned parks nor parks under\n"
     "      // construction (owner, 2026-12-17). The country atlases still draw both.\n"),
]


def write_installations(src: Path, dst: Path, members: dict[str, str]) -> list[str]:
    """The release's located-installations file, without any `publish_cells_only` member.

    Such a country publishes its 0.1 degree cell capacity and nothing that locates an
    installation (Ukraine, owner 2026-12-17). The layout keeps every installation locally,
    for the size statistics; only the published copy drops them. `members` is iso -> aoi.
    Returns the ISO codes withheld.
    """
    from earthpv import atlas_config

    withheld = sorted(i for i, a in members.items() if atlas_config.publishes_cells_only(a))
    inst = pd.read_parquet(src)
    unknown = sorted(set(inst["country"]) - set(members))
    if unknown:   # a row that cannot be matched to a member cannot be cleared for release
        raise RuntimeError(f"{src}: installations of no listed member: {unknown}")
    inst[~inst["country"].isin(withheld)].to_parquet(dst, index=False)
    leaked = set(pd.read_parquet(dst, columns=["country"])["country"]) & set(withheld)
    if leaked:
        raise RuntimeError(f"{dst}: holds installations of cells-only countries {sorted(leaked)}")
    return withheld


# ── Europe's one lead file (owner, 2026-12-17) ─────────────────────────────────────────────

LEADS_MANIFEST = Path("configs/atlas_leads.json")
LEADS_FILE = "europe_pv_leads.geojson"


def _member_lead_files(entry: dict) -> list[tuple[str, dict]]:
    """A member's files as its own atlas links them (atlas_leads.json): the confirmed file,
    the lead file and a non-empty blob file, each (lead_kind, its manifest entry)."""
    out = []
    if (entry.get("confirmed") or {}).get("url"):
        out.append(("confirmed", entry["confirmed"]))
    if entry.get("url"):
        out.append(("lead", entry))
    if (entry.get("blobs") or {}).get("url") and entry["blobs"].get("n"):
        out.append(("blob", entry["blobs"]))
    return out


def _lead_id(aoi: str, props: dict) -> str:
    if props.get("candidate_id"):
        return props["candidate_id"]
    if props.get("lead_id"):                     # France's audited release
        return props["lead_id"]
    if props.get("candidate_index") is not None:  # Sweden's confirmed points
        return f"{aoi}-pv-{int(props['candidate_index']):06d}"
    raise ValueError(f"{aoi}: a lead without candidate_id, lead_id or candidate_index")


def europe_leads(members: list[tuple[str, str, str]], leads_dirs: list[Path], out_path: Path,
                 url: str, manifest: Path = LEADS_MANIFEST) -> dict:
    """Every member's mapping leads in one GeoJSON, and the page's `totals.leads` entry.

    `members` is (iso, name, aoi) in page order. Each country's files are the ones its own
    atlas links (`configs/atlas_leads.json`), looked up by name in `leads_dirs` (the first
    holding it) and checked against the manifest's size, so a member's leads are never
    silently missing or stale. Every feature keeps its own properties and gains `lead_id`,
    `lead_kind` (confirmed, lead or blob), `country`, `iso`, `country_rank` (its place in
    its country's file, from 1) and `osm_as_of` (the date its country's leads were checked
    against OpenStreetMap). Order: the confirmed outlines largest first, then each country's
    unchecked leads in its own order (most promising first), then the unchecked outlines
    above 100,000 m2 largest first.
    """
    leads = json.loads(manifest.read_text())["aois"]
    counts = {"confirmed": 0, "lead": 0, "blob": 0}
    per_country, held, crs = {}, {"confirmed": [], "blob": []}, None

    def read(aoi, ent):
        path = next((d / ent["file"] for d in leads_dirs if (d / ent["file"]).exists()), None)
        if path is None:
            raise FileNotFoundError(f"{aoi}: {ent['file']} is in none of {leads_dirs}")
        if ent.get("size_bytes") and path.stat().st_size != ent["size_bytes"]:
            raise ValueError(f"{path}: {path.stat().st_size} bytes, the published file "
                             f"{ent['size_bytes']}: not the file the atlas links")
        return json.loads(path.read_text())

    def tagged(f, kind, iso, name, aoi, rank, as_of):
        props = f["properties"]
        f["properties"] = {"lead_id": _lead_id(aoi, props), "lead_kind": kind,
                           "country": name, "iso": iso, "country_rank": rank,
                           "osm_as_of": as_of, **props}
        return f

    # The unchecked leads are streamed to a scratch file country by country; the confirmed
    # outlines (first) and the blobs (last) are held, to be sorted across countries.
    body = out_path.with_suffix(".body")
    with body.open("w") as out:
        first = True
        for iso, name, aoi in members:
            entry = leads.get(aoi)
            if not entry:
                # A member that publishes no lead files (Ukraine, owner 2026-12-17:
                # `publish_cells_only` in configs/atlas/ukraine.yaml) has none to join.
                # It still appears in per_country with zero counts: the campaign banner
                # (scripts/build_atlas_pages.py region_campaign) requires every member in
                # by_country, and skips zero-lead countries in its list.
                per_country[aoi] = {"iso": iso, "osm_as_of": None, "no_leads_published": True}
                continue
            as_of = entry.get("osm_as_of")
            files = _member_lead_files(entry)
            if not files:
                raise ValueError(f"{aoi}: its manifest entry links no lead file")
            per_country[aoi] = {"iso": iso, "osm_as_of": as_of}
            for kind, ent in files:
                fc = read(aoi, ent)
                crs = crs or fc.get("crs")
                feats = [tagged(f, kind, iso, name, aoi, k, as_of)
                         for k, f in enumerate(fc["features"], 1)]
                per_country[aoi][kind] = len(feats)
                counts[kind] += len(feats)
                if kind in held:
                    held[kind] += feats
                    continue
                for f in feats:
                    out.write(("" if first else ",\n")
                              + json.dumps(f, separators=(",", ":"), ensure_ascii=False))
                    first = False
    if first:
        raise ValueError("no unchecked lead in any member")

    def largest_first(feats):
        return sorted(feats, key=lambda f: -(f["properties"].get("area_m2") or 0))

    made = dt.date.today().isoformat()
    dates = sorted(v["osm_as_of"] for v in per_country.values() if v.get("osm_as_of"))
    meta = {"made": made, "n": sum(counts.values()), "n_by_kind": counts,
            "osm_as_of": [dates[0], dates[-1]] if dates else None,
            "countries": per_country,
            "note": "EarthPV detections, not OpenStreetMap data: check each one on recent "
                    "imagery and map what you see there; never upload this file."}
    head = {"type": "FeatureCollection", "name": out_path.stem}
    if crs:
        head["crs"] = crs
    head["earthpv"] = meta
    tmp = out_path.with_suffix(".tmp")
    with tmp.open("w") as out, body.open() as streamed:
        out.write(json.dumps(head, ensure_ascii=False)[:-1] + ', "features": [\n')
        for f in largest_first(held["confirmed"]):
            out.write(json.dumps(f, separators=(",", ":"), ensure_ascii=False) + ",\n")
        shutil.copyfileobj(streamed, out)
        for f in largest_first(held["blob"]):
            out.write(",\n" + json.dumps(f, separators=(",", ":"), ensure_ascii=False))
        out.write("\n]}\n")
    body.unlink()
    tmp.rename(out_path)
    log.info("Europe's lead file: %s, %d leads (%d confirmed, %d unchecked, %d blobs) from %d "
             "countries, %.1f MB", out_path, meta["n"], counts["confirmed"], counts["lead"],
             counts["blob"], len(per_country), out_path.stat().st_size / 1e6)
    return _leads_entry(meta, out_path, url)


def _leads_entry(meta: dict, path: Path, url: str) -> dict:
    """The page's `totals.leads` entry for the lead file at `path`, from its header `meta`.
    `by_country` (iso -> its counts by kind and the date its leads were checked against
    OpenStreetMap, in page order) feeds the region banner's list of the countries with leads
    to check (scripts/build_atlas_pages.py `region_campaign`)."""
    countries = meta["countries"]
    by_country = {v["iso"]: {k: v.get(k, 0) for k in ("confirmed", "lead", "blob")}
                  | {"osm_as_of": v.get("osm_as_of")} for v in countries.values()}
    return {
        "file": path.name, "url": url, "n": meta["n"],
        "size_bytes": path.stat().st_size, "made": meta["made"], "n_by_kind": meta["n_by_kind"],
        "n_countries": len(countries), "osm_as_of_range": meta["osm_as_of"],
        "by_country": by_country,
        "note": _leads_note(meta, len(countries)),
    }


def leads_entry_from_file(path: Path, url: str) -> dict:
    """The `totals.leads` entry of a lead file `europe_leads` made earlier (the one on the data
    release), read from its header line instead of joining the members' files again: a
    member's files may have changed since, and the page must describe the file it links."""
    with path.open() as f:
        head = f.readline().rstrip("\n")
    tail = ', "features": ['
    if not head.endswith(tail):
        raise ValueError(f"{path}: its first line is not europe_leads' header")
    meta = json.loads(head[:-len(tail)] + "}")["earthpv"]
    return _leads_entry(meta, path, url)


def relink_leads(page: Path, leads: dict) -> None:
    """The published page with only its `totals.leads` replaced (patch_published also moves
    the map view and drops the lifecycle layer, which a patched page no longer holds)."""
    text = page.read_text()
    m = re.search(r'(<script id="pv" type="application/json">)(.*?)(</script>)', text, re.S)
    raw = m.group(2)

    def dump(d):
        return json.dumps(d, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")

    data = json.loads(raw)
    if dump(data) != raw:
        raise ValueError(f"{page}: its data block does not round-trip; not patched")
    data["totals"]["leads"] = leads
    page.write_text(text[:m.start(2)] + dump(data) + text[m.end(2):])


def _leads_note(meta: dict, n_countries: int) -> str:
    """The leads card's text (the template's renderLeads reads `note` in place of its own)."""
    c = meta["n_by_kind"]
    d0, d1 = meta["osm_as_of"] or (None, None)
    when = (f", each country on its own date (from {_month(d0)} to {_month(d1)}, in "
            f"<code>osm_as_of</code>)" if d0 else "")
    return (f"Every mapping lead of the {n_countries} country atlases in one file, "
            f"{_fmt(meta['n'])} in all: places where a country's segmentation model outlined a "
            f"solar array in Sentinel-2 imagery that OpenStreetMap did not have{when}. "
            f"<code>lead_kind</code> sorts them. Start with the {_fmt(c['confirmed'])} "
            f"<code>confirmed</code> outlines, largest first: a person has judged each one solar "
            f"on a country's review pages, so each is a real installation waiting to be traced. "
            f"The {_fmt(c['lead'])} unchecked <code>lead</code> outlines follow country by "
            f"country, most promising first, and the {_fmt(c['blob'])} unchecked "
            f"<code>blob</code> outlines above 100,000 m² close the file, largest first. "
            f"Unchecked outlines are drawn from 10 m pixels: check each one against recent "
            f"high-resolution imagery and trace what you see there, never the outline. "
            f"<code>country</code> and <code>country_rank</code> place each lead in its "
            f"country's own files, which its atlas links in smaller pieces.")


def patch_published(page: Path, leads: dict | None) -> None:
    """The published page, not rebuilt: the map view (MAP_VIEW), no lifecycle layer
    (LIFECYCLE_PATCHES) and, with `leads`, the lead card (`totals.leads`)."""
    text = page.read_text()
    m = re.search(r'(<script id="pv" type="application/json">)(.*?)(</script>)', text, re.S)
    raw = m.group(2)

    def dump(d):
        return json.dumps(d, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")

    data = json.loads(raw)
    if dump(data) != raw:
        raise ValueError(f"{page}: its data block does not round-trip; not patched")
    data["bounds"] = MAP_VIEW
    if leads:
        data["totals"]["leads"] = leads
    text = text[:m.start(2)] + dump(data) + text[m.end(2):]
    page.write_text(apply_patches(text, LIFECYCLE_PATCHES))


def province_word_patches(text: str) -> str:
    """Province -> country in every visible string and the chart fields named for readers
    (a tip labels each channel by its field name). Identifiers (`DATA.provinces`,
    `provinceRows`, the "provinces" chart key) keep their names."""
    text = apply_patches(text, [
        ("full figures", "<summary>Full province figures</summary>", "<summary>Full country figures</summary>"),
        ("all figures", "<summary>All province figures</summary>", "<summary>All country figures</summary>"),
        ("by province title", '<div class="map-title" id="refRegionTitle">By province</div>',
         '<div class="map-title" id="refRegionTitle">By country</div>'),
    ])
    text = apply_regex(text, "Province field", r"\bProvince\b", "Country", 13)
    text = apply_regex(text, "province words", r"\bprovince\b", "country", 15)
    return text


# ── the section: installation sizes, country by country ─────────────────────────────────

SIZES_HTML = """  <style>
    #cstable .nm, #qtable .nm, #ptable .nm { font-style: italic; color: var(--muted); }
    #qtable a { color: var(--ink); text-decoration-color: var(--accent); text-underline-offset: 2px; }
  </style>
  <section class="sec" id="countrysizes">
    <div class="sec-head">
      <div>
        <div class="sec-label">Sizes across Europe</div>
        <div class="sec-title"><a class="title-link" href="#countrysizes">How big the installations are, country by country</a></div>
      </div>
    </div>
    <div class="pair">
      <div class="card chart-card">
        <div class="fig-head">
          <div>
            <div class="map-title">Where each country's capacity sits, by installation size</div>
            <div class="map-sub">share of each country's Best, by installation size &middot;
              below 400 m&sup2; solid where priced against a register, hatched where only mapped
              installations are counted (not measured); gross register totals are separate and
              not allocated to these bars &middot; hover a bar</div>
          </div>
          <div class="dlbar" data-fig="country-size-shares"></div>
        </div>
        <div class="chart-legend" id="csLegend"></div>
        <div id="csShareMount" class="plot-host"></div>
      </div>
      <div class="card chart-card">
        <div class="fig-head">
          <div>
            <div class="map-title">Median installation size, by country</div>
            <div class="map-sub">installations of 400 m&sup2; and up &middot; kWp, log scale
              &middot; same order as the shares &middot; hover a row</div>
          </div>
          <div class="dlbar" data-fig="country-median-size"></div>
        </div>
        <div class="chart-legend" id="cmLegend"></div>
        <div id="csMedianMount" class="plot-host"></div>
      </div>
    </div>
    <div class="card rank" style="margin-top: var(--sp-4);">
      <details class="tablewrap">
        <summary>All countries' size figures (size classes as shares of all its capacity)</summary>
        <div style="overflow-x:auto;"><table id="cstable">
          <thead><tr><th>Country</th><th>Best, MWp</th><th>&lt;400 m&sup2;, share of all</th>
            <th>400&ndash;100k m&sup2;</th><th>&ge;100k m&sup2;</th>
            <th>Median by capacity, kWp</th><th>Middle half, kWp</th>
            <th>Median installation, kWp</th><th>Located, &ge;400 m&sup2;</th></tr></thead>
          <tbody></tbody>
        </table></div>
      </details>
    </div>
  </section>
"""

SIZES_JS = r"""
  // ── EuropePV: installation sizes, country by country ──────────────────────────────
  // Two charts in one row order (by the median installation by capacity, largest first,
  // Europe on top), so a country read on the left is found on the right. The shares are of
  // each country's capacity on this atlas, below 400 m2 first: solid where a register prices
  // it, hatched where it is not measured and holds only mapped installations and the few
  // small arrays the model outlines (a floor: more is missing there, by an unknown amount).
  // Its share is also written beside the bars where a register prices it; where it is not
  // measured the column stays empty and the hatch and its legend say so (owner, 2026-12-18).
  // Size classes are one hue, light to dark by size (three steps, validated with the dataviz
  // validator, ordinal, on both surfaces), chosen per mode, never flipped; the hatch is the
  // lightest step over the panel.
  if (Array.isArray(EU.sizes) && EU.sizes.length) {
    const CS_CLASSES = EU.size_classes;
    const CS_PRICED = "below 400 m², priced against a register";
    const CS_MAPPED = "below 400 m², mapped only: not measured";
    const CS_KEYS = [CS_PRICED, CS_MAPPED, ...CS_CLASSES];
    const CS_RAMP = {light: ["#f98942", "#b85a0c", "#6b2f01"],
                     dark: ["#843d04", "#d0702f", "#fdc2a2"]};
    const csRamp = () => isDark() ? CS_RAMP.dark : CS_RAMP.light;
    const pct = v => v == null ? "–" : v > 0 && v < 0.005 ? "<1%" : `${Math.round(100 * v)}%`;
    const csHatchCss = c => `repeating-linear-gradient(-45deg, ${c} 0 2px, transparent 2px 5px)`;
    const kwpText = v => v == null ? "–" : v >= 10000 ? `${fmt(v / 1000)} MWp`
      : v >= 1000 ? `${(v / 1000).toFixed(1)} MWp` : `${fmt(v)} kWp`;
    const csRows = () => EU.sizes;   // already ordered by the builder
    const csName = r => r.name + (r.from_bins ? "*" : "")
      + (r.component_reconciliation ? " (split unreconciled)" : "");
    const lt400Text = r => r.lt400.measured === true ? `${pct(r.lt400.share)} of all`
      : r.lt400.measured === "level only"
      ? `${fmt(r.lt400.register_level_mw)} ${r.lt400.register_unit}; not in Best`
      : `${r.lt400.n_measured} countries${r.lt400.n_level_only ? ` + ${r.lt400.n_level_only} separate totals` : ""}`;
    function csLabelMargin(width){
      const maxChars = width < 460 ? 13 : 24;
      return [maxChars, Math.round(Math.min(maxChars, Math.max(...csRows().map(r => csName(r).length))) * 7.2 + 14)];
    }
    function csShareChart(width, interactive){
      const P = palette(), R = csRamp();
      const rows = csRows();
      const [maxChars, left] = csLabelMargin(width);
      const of = (r, v) => r.all_mwp > 0 ? v / r.all_mwp : 0;
      const long = rows.flatMap(r => [
        {Country: csName(r), key: CS_PRICED, mwp: r.lt400.mwp || 0, r},
        {Country: csName(r), key: CS_MAPPED, mwp: r.lt400.mapped_mwp || 0, r},
        ...CS_CLASSES.map((c, k) => ({Country: csName(r), key: c, mwp: r.cls[k], r})),
      ].map(d => ({...d, share: of(r, d.mwp)})).filter(d => d.mwp > 0));
      const right = 92;
      const hid = `csh${++chartSeq}`;
      const tipText = d => `${d.r.name}\n`
        + (d.key === CS_PRICED
          ? `below 400 m²: ${pct(d.share)} of its capacity, priced against `
            + (d.r.europe ? `registers in ${d.r.lt400.n_measured} countries` : "a register")
            + (d.r.europe && d.r.lt400.n_level_only
               ? `; ${d.r.lt400.n_level_only} gross register totals are separate and not in Best` : "")
          : d.key === CS_MAPPED
          ? `below 400 m²: ${pct(d.share)} of its capacity, mapped installations only`
            + (d.r.europe ? ` in the other ${EU.countries.length - d.r.lt400.n_measured - (d.r.lt400.n_level_only || 0)} countries` : "")
            + `\nnot measured: more is missing here, by an unknown amount`
          : `${d.key}: ${pct(d.share)} of its capacity`)
        + (d.r.component_reconciliation ? `\n${d.r.component_reconciliation}` : "")
        + `\n${fmt5(d.mwp)} MWp of ${fmt5(d.r.all_mwp)} MWp`;
      return Plot.plot({
        width, height: rows.length * 22 + 30, marginLeft: left, marginRight: right,
        marginTop: 24, marginBottom: 6, style: plotStyle(P),
        ariaLabel: "Share of each country's PV capacity by installation size class, below 400 m² "
          + "where a register prices it and as mapped installations only where it is not measured",
        x: {domain: [0, 1], axis: null},
        y: {domain: rows.map(csName), label: null, tickSize: 0, padding: 0.24,
          tickFormat: d => trunc(d, maxChars)},
        color: {domain: CS_KEYS, range: [R[0], `url(#${hid})`, R[1], R[2]]},
        marks: [
          hatchDefs(hid, P.panel, R[0], -45, 5),
          Plot.barX(long, {x: "share", y: "Country", fill: "key", order: CS_KEYS,
            insetLeft: 1, insetRight: 1, rx: 2,
            title: interactive ? tipText : undefined, tip: interactive}),
          Plot.ruleX([0.5], {stroke: P.ink, strokeOpacity: 0.45, strokeDasharray: "3,3"}),
          Plot.text([0, 0.5], {x: d => d, frameAnchor: "top", dy: -14, text: d => pct(d),
            fill: P.muted, textAnchor: d => d === 0 ? "start" : "middle"}),
          Plot.text(["below 400 m²"], {x: () => 1, frameAnchor: "top", dy: -14, dx: 10,
            textAnchor: "start", fill: P.muted}),
          Plot.text(rows.filter(r => r.lt400.measured), {x: () => 1, y: csName, text: lt400Text,
            dx: 10, textAnchor: "start",
            fill: r => r.lt400.measured === true ? P.ink2 : P.muted,
            fontStyle: r => r.lt400.measured === true ? "normal" : "italic"}),
        ],
      });
    }
    function csMedianChart(width, interactive){
      const P = palette(), R = csRamp();
      const rows = csRows();
      const [maxChars, left] = csLabelMargin(width);
      const ticks = [100, 1000, 10000, 100000];
      const tickText = v => v >= 1000 ? `${fmt(v / 1000)} MWp` : `${fmt(v)} kWp`;
      const withCnt = rows.filter(r => r.cnt && r.cnt[1] > 0);
      const tipText = r => `${r.name}${r.from_bins ? " (from size-bin totals: no located installations)" : ""}`
        + `\nmedian by capacity: ${kwpText(r.cap[1])}`
        + `\nmiddle half of the capacity: ${kwpText(r.cap[0])} to ${kwpText(r.cap[2])}`
        + (r.cnt && r.cnt[1] > 0 ? `\nmedian installation: ${kwpText(r.cnt[1])}, of ${fmt(r.n)} located` : "")
        + (r.component_reconciliation ? `\n${r.component_reconciliation}` : "")
        + `\nall from 400 m² up`;
      return Plot.plot({
        width, height: rows.length * 22 + 52, marginLeft: left, marginRight: 22,
        marginTop: 24, marginBottom: 28, style: plotStyle(P),
        ariaLabel: "Median PV installation size by country, from 400 m² up, kWp on a log scale",
        x: {type: "log", domain: [40, 300000], axis: null},
        y: {domain: rows.map(csName), label: null, tickSize: 0, padding: 0.24,
          tickFormat: d => trunc(d, maxChars)},
        marks: [
          Plot.ruleX(ticks, {stroke: P.muted, strokeOpacity: 0.35}),
          // Plot's log axis blanks most of its own labels, so the ticks are text marks.
          Plot.text(ticks, {x: d => d, frameAnchor: "bottom", dy: 16, text: tickText, fill: P.muted}),
          Plot.ruleY(rows, {y: csName, x1: r => r.cap[0], x2: r => r.cap[2], stroke: R[1],
            strokeOpacity: 0.55, strokeWidth: 8, strokeLinecap: "round"}),
          Plot.dot(withCnt, {y: csName, x: r => r.cnt[1], symbol: "diamond", r: 4.5,
            stroke: P.ink, strokeWidth: 1.5, fill: P.panel}),
          Plot.dot(rows, {y: csName, x: r => r.cap[1], r: 4.5, fill: P.ink, stroke: P.panel,
            strokeWidth: 2}),
          Plot.text(rows.filter(r => r.europe), {y: csName, x: r => r.cap[2], text: r => kwpText(r.cap[1]),
            dx: 12, textAnchor: "start", fill: P.ink, fontWeight: 600}),
          interactive ? Plot.tip(rows, Plot.pointerY({y: csName, x: r => r.cap[1], title: tipText})) : null,
        ],
      });
    }
    const sw = c => `<span class="comp-swatch" style="background:${c}"></span>`;
    function csLegends(){
      const R = csRamp();
      document.getElementById("csLegend").innerHTML =
        `<div class="lk">${sw(R[0])}${esc(CS_PRICED)}</div>`
        + `<div class="lk"><span class="comp-swatch" style="background:${csHatchCss(R[0])};`
        + `box-shadow: inset 0 0 0 1px ${R[0]}"></span>${esc(CS_MAPPED)}</div>`
        + CS_CLASSES.map((c, k) => `<div class="lk">${sw(R[k + 1])}${esc(c)}</div>`).join("");
      const ink = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim() || "currentColor";
      document.getElementById("cmLegend").innerHTML =
        `<div class="lk"><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="${ink}"/></svg>`
        + `median by capacity: half the capacity is in smaller installations</div>`
        + `<div class="lk">${sw(R[1])}middle half of the capacity</div>`
        + `<div class="lk"><svg width="14" height="14" aria-hidden="true"><path d="M7 1.5 12.5 7 7 12.5 1.5 7Z" `
        + `fill="none" stroke="${ink}" stroke-width="1.5"/></svg>median installation: half the installations are smaller</div>`;
    }
    function csTable(){
      document.querySelector("#cstable tbody").innerHTML = csRows().map(r => {
        const s = k => r.all_mwp > 0 ? pct(r.cls[k] / r.all_mwp) : "–";
        const lt = r.lt400.measured === true ? pct(r.lt400.share)
          : r.lt400.measured === "level only"
          ? `<span class="nm">${fmt(r.lt400.register_level_mw)} ${r.lt400.register_unit}; gross total, not in Best</span>`
          : r.lt400.measured === "partly"
          ? `${pct(r.lt400.share)} priced, in ${r.lt400.n_measured} countries${r.lt400.n_level_only ? ` + ${r.lt400.n_level_only} separate totals` : ""}`
          : `<span class="nm">not measured</span>`
            + (r.lt400.mapped_mwp > 0 ? ` (${pct(r.lt400.mapped_share)} mapped)` : "");
        return `<tr><td>${esc(csName(r))}</td><td>${fmt(r.best)}</td><td>${lt}</td>`
          + `<td>${s(0)}</td><td>${s(1)}</td><td>${fmt(r.cap[1])}</td>`
          + `<td>${fmt(r.cap[0])}–${fmt(r.cap[2])}</td>`
          + `<td>${r.cnt && r.cnt[1] > 0 ? fmt(r.cnt[1]) : "–"}</td><td>${fmt(r.n)}</td></tr>`;
      }).join("");
    }
    csLegends();
    csTable();
    registerPlot("country-size-shares", "csShareMount", needsPlot(csShareChart), {
      title: () => `${AOI}: where each country's PV capacity sits, by installation size`,
      subtitle: () => `Share of each country's Best in three size classes. Below 400 m² it is `
        + `priced against a register where solid; hatched, not measured: only mapped installations, `
        + `more is missing there. Gross register totals are separate and not in these bars. ${totalLine()}.`
        + (EU.sizes.some(r => r.component_reconciliation)
           ? " Rows marked split unreconciled need their floor absorption read separately." : ""),
      csv: () => {
        const sh = (r, v) => r.all_mwp > 0 ? +(v / r.all_mwp).toFixed(4) : "";
        return [["country", "mwp_best", "mwp_all_sizes", "below400_measured",
          "register_level_dc_mwp", "register_level_ac_mw", "register_level_unstated_mw",
          "register_scope_label", "floor_absorption_mwp", "component_reconciliation",
          "mwp below 400 m2 priced", "mwp below 400 m2 mapped only", ...CS_CLASSES.map(c => `mwp ${c}`),
          "share below 400 m2 priced", "share below 400 m2 mapped only",
          ...CS_CLASSES.map(c => `share ${c}`)],
        csRows().map(r => [r.name, r.best, r.all_mwp, String(r.lt400.measured),
          r.lt400.register_dc_mwp ?? "", r.lt400.register_ac_mw ?? "",
          r.lt400.register_unstated_mw ?? "", r.register_scope_label ?? "",
          r.floor_absorption_mwp ?? 0, r.component_reconciliation ?? "",
          r.lt400.mwp || 0, r.lt400.mapped_mwp || 0, ...r.cls,
          sh(r, r.lt400.mwp || 0), sh(r, r.lt400.mapped_mwp || 0), ...r.cls.map(v => sh(r, v))])];
      },
    });
    registerPlot("country-median-size", "csMedianMount", needsPlot(csMedianChart), {
      title: () => `${AOI}: median PV installation size, by country`,
      subtitle: () => `Installations of 400 m² and up, kWp. Dot: median by capacity, with the middle half of `
        + `the capacity; diamond: median located installation.`,
      csv: () => [["country", "cap_p25_kwp", "cap_median_kwp", "cap_p75_kwp", "count_p25_kwp",
        "count_median_kwp", "count_p75_kwp", "n_located_ge400", "from_size_bins",
        "all_sizes_cap_median_kwp"],
        csRows().map(r => [r.name, ...r.cap.map(v => Math.round(v)),
          ...(r.cnt ? r.cnt.map(v => v == null ? "" : Math.round(v)) : ["", "", ""]), r.n,
          r.from_bins ? 1 : 0, r.all ? Math.round(r.all[1]) : ""])],
    });
    // The legends carry this mode's ramp: redraw them when the mode changes.
    new MutationObserver(csLegends).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme", "class"]});
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", csLegends);
  }
"""


# ── data ────────────────────────────────────────────────────────────────────────────────

def _unimaged_runs(borders: dict, imaged: set[tuple[int, int]]) -> list[list]:
    """Lattice cells whose centre is inside a member's border and that no composite imaged,
    as runs [lon0, lat0, n] along each row, as the country pages draw them."""
    import shapely

    out: set[tuple[int, int]] = set()
    for geom in borders.values():
        x0, y0, x1, y1 = geom.bounds
        ix = np.arange(math.floor(x0 / 0.1 + 1e-9), math.floor(x1 / 0.1 + 1e-9) + 1)
        iy = np.arange(math.floor(y0 / 0.1 + 1e-9), math.floor(y1 / 0.1 + 1e-9) + 1)
        gx, gy = np.meshgrid(ix, iy)
        gx, gy = gx.ravel(), gy.ravel()
        shapely.prepare(geom)
        inside = shapely.contains_xy(geom, gx * 0.1 + 0.05, gy * 0.1 + 0.05)
        out.update(zip(gx[inside].tolist(), gy[inside].tolist()))
    cells = sorted((y, x) for x, y in out if (x, y) not in imaged)
    runs: list[list] = []
    for y, x in cells:
        if runs and runs[-1][1] == y and runs[-1][0] + runs[-1][2] == x:
            runs[-1][2] += 1
        else:
            runs.append([x, y, 1])
    return [[round(x * 0.1, 1), round(y * 0.1, 1), n] for x, y, n in runs]


def _references(refs: dict, names: dict, national: dict) -> tuple[list[dict], list[dict]]:
    """The page's references: per-country datasets summed over this atlas's countries (with
    their country figures, for the by-country picker), then the published EU and Europe
    totals. And the atlas rows that put this atlas beside each scope."""
    isos = set(names)
    out = []
    per = {p["id"]: p for p in refs["per_country"]}
    tot = {t["id"]: t for t in refs["totals"]}

    def country_ref(pid, name, total=True, total_label=None):
        p = per[pid]
        vals = {iso: float(v) for iso, v in p["mw"].items() if iso in isos and v is not None}
        missing = sorted(names[i] for i in isos - set(vals))
        scope = (f"Summed over {len(vals)} of this atlas's {len(isos)} countries"
                 + (f" (no figure for {_and(missing)})" if missing else "") + ". ")
        return {"id": pid, "name": name, "total_label": total_label, "title": p["title"],
                "publisher": p["publisher"],
                "kind": p["kind"], "as_of": p["as_of"], "url": p["url"],
                "mw": round(sum(vals.values()), 1) if total else None,
                "current": None if p.get("current") in (None, "unstated") else p["current"],
                "scope": scope + p.get("scope", ""), "scope_short": scope.strip(),
                "regions": {names[i]: round(v, 1) for i, v in vals.items()},
                "regions_scope": p.get("current_note", "")}

    out.append(country_ref("ember_2025", "Ember", total_label="Ember, this atlas's countries"))
    out.append(country_ref("irenastat_2025", "IRENA", total_label="IRENA, this atlas's countries"))
    out.append(country_ref("eurostat_2024", "Eurostat", total_label="Eurostat, this atlas's countries"))
    pv = country_ref("pvps_2025", "IEA PVPS", total=False)
    pv["regions_scope"] = ("IEA PVPS gives module (DC) capacity, rounded, for its member "
                           "countries only. " + pv["regions_scope"])
    out.append(pv)
    out.append({"id": "national", "name": "National figures",
                "title": "Each country's own register or statistics office", "publisher":
                "national registers and statistics offices", "kind": "statistics",
                "as_of": max(v["as_of"] for v in national.values()), "url": "", "mw": None,
                "scope": "", "regions": {names[i]: v["mw"] for i, v in national.items()},
                "regions_scope": "Each country's figure is the first one its own atlas shows, "
                "as of the date there; the dates differ by up to a year and a half."})
    short = {"spe_eu27_2025": "SolarPower Europe, EU-27", "ember_eu27_2025": "Ember, EU-27",
             "irena_eu_2025": "IRENA, European Union", "eurostat_eu27_2024": "Eurostat, EU-27",
             "irena_europe_2025": "IRENA, Europe", "ember_europe_2025": "Ember, Europe",
             "pvps_europe_2025": "IEA PVPS, Europe"}
    scope_short = {
        "spe_eu27_2025": "EU-27, with Cyprus and Malta; module (DC) capacity",
        "ember_eu27_2025": "EU-27, with Cyprus and Malta; includes solar thermal plants",
        "irena_eu_2025": "EU-27, with Cyprus, Malta and France's overseas regions",
        "eurostat_eu27_2024": "EU-27, with Cyprus and Malta, end of 2024",
        "irena_europe_2025": "IRENA's Europe: with Ukraine, Belarus, Moldova, Albania, "
                             "Montenegro, Kosovo; without Turkey and Russia",
        "ember_europe_2025": "Ember's Europe: with Turkey, Russia, Belarus, Moldova, Ukraine; "
                             "includes solar thermal plants",
        "pvps_europe_2025": "IEA's Europe: with Turkey; module (DC) capacity",
    }
    for tid, name in short.items():
        t = tot[tid]
        out.append({"id": tid, "name": name, "title": t["title"], "publisher": t["publisher"],
                    "kind": t["kind"], "as_of": t["as_of"], "url": t["url"], "mw": float(t["mw"]),
                    "current": None if t.get("current") in (None, "unstated") else t["current"],
                    "scope": t["scope"], "scope_short": scope_short[tid]})
    return out


def build(layout: Path, out_dir: Path, config: Path = Path("configs/europepv.yaml"),
          weather_year: str = "2024", references: Path = REFERENCES,
          data_release_url: str | None = None) -> Path:
    from earthpv import atlas, atlas_config, combine, turns

    cfg = yaml.safe_load(config.read_text())
    summary = json.loads((layout / "summary.json").read_text())
    refs = yaml.safe_load(references.read_text())
    status = {iso: st for iso, st in summary["countries"].items() if st.get("aoi")}
    pages = {}
    for iso, st in status.items():
        pages[iso] = page_data(Path(cfg["published_pages"].format(aoi=st["aoi"])))
    names = {iso: pages[iso][1] for iso in status}
    order = sorted(status, key=lambda i: names[i])
    index = {iso: k for k, iso in enumerate(order)}
    n_c = len(order)
    b4m = [i for i in order if status[i].get("below400_measured")]
    b4l = [i for i in order if status[i].get("small_pv_level_only")]
    b4m_names = [names[i] for i in b4m]
    b4l_names = [_level_scope(status, names, i) or names[i] for i in b4l]
    b4m_regs = [status[i].get("below400_register") or "its register" for i in b4m]
    # The registers by their own names, as the country pages call them.
    reg_names = {"MaStR": "MaStR", "Pronovo": "Pronovo", "MCS": "MCS"}
    b4m_regs = [reg_names.get(r, r) for r in b4m_regs]
    # How each measured country prices it: roofband everywhere a page carries a half; for
    # EuropePV's own halves, the method the register test picked (roofband or roofclf
    # placement).
    b4_method = {i: status[i].get("below400_method") or "roofband" for i in b4m + b4l}
    by_method: dict[str, list[str]] = {}
    for i in b4m:
        by_method.setdefault(b4_method[i], []).append(names[i])
    b4m_how = ("each priced against its own register: "
               + "; ".join(f"by {m} in {_and(v)}" for m, v in sorted(
                   by_method.items(), key=lambda kv: -len(kv[1])))
               if len(by_method) > 1 else
               f"by {next(iter(by_method), 'roofband')}, priced against {_and(b4m_regs)}")
    eu_added = [i for i in b4m if status[i].get("below400_source") == "europepv"]
    page_half = [i for i in b4m if i not in eu_added]

    # ── cells
    cells = pd.read_parquet(layout / "europepv_cells_0p1.geoparquet").drop(columns="geometry")
    cells["ci"] = cells["country"].map(index).astype(int)
    cells["b4m"] = cells["below400_measured"].astype(int)
    cells["in_domain"] = 0
    ok = cells["n_located_ge400"] >= MIN_N_CELL_MEDIAN
    cells["med_kwp"] = np.where(ok, cells["median_kwp_ge400"].fillna(0).round(0), 0)
    cells["n_ge400"] = cells["n_located_ge400"].astype(int)
    cells["model_covered"] = cells["model_covered"].astype(int)
    for c in ("osm_n", "n_pv_buildings"):
        cells[c] = cells[c].round(1)
    rows = cells[CELL_COLS].copy()
    for c in ("mwp_verified", "mwp_best", "osm_mwp", "small_central", "mwp_large",
              "osm_mwp_unmatched", "best_floor_lift", "small_ground", "csp_mwp"):
        rows[c] = rows[c].round(3)
    cell_list = [[(int(v) if isinstance(v, (np.integer,)) or (isinstance(v, float) and v.is_integer()) else v)
                  for v in r] for r in rows.itertuples(index=False, name=None)]

    # ── countries (provinces on the country template)
    byc = pd.read_parquet(layout / "europepv_cells_0p1_by_country.parquet")
    agg = byc.groupby("country")[["mwp_best", "mwp_verified", "osm_mwp", "mwp_large",
                                  "small_central", "csp_mwp", "n_pv_buildings"]].sum()
    borders = {}
    provinces = []
    for iso in order:
        borders[iso] = combine.country_border(status[iso]["aoi"])
        a = agg.loc[iso]
        basis = status[iso].get("below400_capacity_basis")
        scope = _level_scope(status, names, iso)
        provinces.append({
            "name": names[iso], "iso": iso, "mwp_verified": round(float(a["mwp_verified"]), 1),
            "mwp_best": round(float(a["mwp_best"]), 1),
            "register_level_mw": status[iso].get("below400_gross_level_mw"),
            "register_capacity_basis": basis,
            "register_unit": _mw_unit(basis) if iso in b4l else None,
            "register_level_class": status[iso].get("below400_class"),
            "register_scope_label": scope,
            "register_label": (f"{scope} register total; not in Best" if scope
                               else "register total; not in Best"),
            "osm_mwp": round(float(a["osm_mwp"]), 1),
            "mwp_large": round(float(a["mwp_large"]), 1),
            "small_central": round(float(a["small_central"]), 1), "small_ground": 0.0,
            "csp_mwp": round(float(a["csp_mwp"]), 1), "nb": int(a["n_pv_buildings"]),
            "b4m": iso in b4m, "b4l": iso in b4l,
            "rings": atlas._rings(borders[iso], tolerance=0.03, min_part_km2=150.0),
        })
        if abs(a["mwp_best"] - status[iso]["layout_mwp_best"]) > 0.2:
            raise RuntimeError(f"{iso}: country sum {a['mwp_best']:.1f} != layout "
                               f"{status[iso]['layout_mwp_best']:.1f}")
    provinces.sort(key=lambda p: -p["mwp_best"])
    imaged = set(zip(np.floor(cells.loc[cells["imaged_frac"] > 0, "lon0"] / 0.1 + 1e-6).astype(int),
                     np.floor(cells.loc[cells["imaged_frac"] > 0, "lat0"] / 0.1 + 1e-6).astype(int)))
    unimaged = _unimaged_runs(borders, imaged)
    n_unimaged = sum(r[2] for r in unimaged)

    # ── totals from the cells (the in-border figures; each page's beyond-border
    #    detections are left out)
    tot = summary["totals"]
    best = float(cells["mwp_best"].sum())
    verified = float(cells["mwp_verified"].sum())
    if abs(best - tot["best_mw"]) > 0.5 or abs(verified - tot["verified_mw"]) > 0.5:
        raise RuntimeError(f"cells {best:.1f}/{verified:.1f} != layout {tot['best_mw']}/{tot['verified_mw']}")
    inst = pd.read_parquet(layout / "europepv_installations.parquet")
    osm = inst[inst["source"] == "osm"]
    es = summary["europe_sizes"]
    bins = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items()} for b in es["bins"]]
    unb = es["unbinned"]
    mwp_roof = sum(b["roof_mwp"] for b in bins) + unb["roof"]
    mwp_ground = sum(b["ground_mwp"] for b in bins) + unb["ground"]
    size_differences = {}
    for iso in order:
        r = summary["sizes"][iso]
        size_total = (sum(b["roof_mwp"] + b["ground_mwp"] for b in r["bins"])
                      + sum(r["unbinned"].values())
                      - float(r.get("size_floor_absorption_mwp") or 0.0))
        difference = size_total - status[iso]["layout_mwp_best"]
        tolerance = max(1.0, 0.02 * status[iso]["layout_mwp_best"])
        if abs(difference) > tolerance:
            raise RuntimeError(f"{iso}: size bins total {size_total:.1f} against Best "
                               f"{status[iso]['layout_mwp_best']:.1f} (difference "
                               f"{difference:.1f}, tolerance {tolerance:.1f})")
        size_differences[iso] = difference
    max_size_iso = max(size_differences, key=lambda i: abs(size_differences[i]))
    size_reconciliation = {
        "country": names[max_size_iso], "difference_mwp": round(size_differences[max_size_iso], 1),
        "floor_absorption_mwp": round(float(es.get("floor_absorption_mwp") or 0.0), 3),
        "unreconciled": [names[i] for i in order
                         if summary["sizes"][i].get("component_reconciliation")],
        "rule": "atlas's documented maximum(1 MWp, 2%) residual per country; no hidden residual",
    }
    T0 = {iso: pages[iso][0]["totals"] for iso in order}
    csp_plants = [p for iso in order for p in ((T0[iso].get("csp_status") or {}).get("plants") or [])]

    # ── generation: atlite on the layout, this weather year
    gen_path = layout / "atlite" / weather_year / "summary.json"
    generation = None
    if gen_path.exists():
        g = json.loads(gen_path.read_text())
        per = [v["kwh_per_kwp"] for v in g["countries"].values() if v["mw"] > 1]
        gwh = g["twh"] * 1000.0
        ci = tot["mwp_best_ci"]
        generation = {
            "gwh": round(gwh, 1), "kwh_per_kwp": round(g["kwh_per_kwp"]),
            "kwh_range": [round(min(per)), round(max(per))],
            "n_probes": int(pd.read_parquet(layout / "europepv_cutout_cells.geoparquet",
                                            columns=["best_mw"]).shape[0]),
            "gwh_ci": [round(gwh * ci[0] / best, 1), round(gwh * ci[1] / best, 1)],
            "source": (f"atlite on PyPSA-Eur's 0.3° cutout, ERA5 and SARAH-3 weather of "
                       f"{weather_year}, crystalline panels at {cfg['pv']['orientation']['slope']}° "
                       f"facing south, no system losses, so it leans high; the {_fmt(g['mw'])} MWp "
                       f"of PV inside the cutout (solar thermal plants and "
                       f"{_fmt(tot['outside_cutout_mw'])} MWp on the Canary Islands, Madeira "
                       f"and the Azores are left out)"),
        }

    # ── references and the import record
    national = {}
    for iso in order:
        r0 = (T0[iso].get("references") or [None])[0]
        if r0:
            national[iso] = {"mw": round(float(r0["mw"]), 1), "as_of": str(r0["as_of"])}
    ref_list = _references(refs, names, national)
    draws = {iso: np.load(layout / "members" / status[iso]["aoi"] / "draws.npz")
             for iso in order if (layout / "members" / status[iso]["aoi"] / "draws.npz").exists()}
    eu_iso = [i for i in order if i in EU27]
    eu_best = float(agg.loc[eu_iso, "mwp_best"].sum())
    eu_ci = None
    if all(i in draws for i in eu_iso):
        # The point estimate is border-clipped; scale each member's draws onto that same
        # population instead of mixing in its beyond-border detections.
        d = sum(draws[i]["mwp_best"] * (status[i]["layout_mwp_best"] / status[i]["run_mwp_best"]
                                       if status[i]["run_mwp_best"] else 1.0)
                for i in eu_iso)
        eu_ci = [round(float(np.percentile(d, 5)), 1), round(float(np.percentile(d, 95)), 1)]
    missing_eu = sorted(EU27 - set(eu_iso))
    atlas_rows = [{
        "after": "eurostat_2024",
        "label": f"This atlas: Best, its {len(eu_iso)} EU members",
        "mwp": round(eu_best, 1), "ci": eu_ci,
        "detail": (f"The EU-27 less {_and(missing_eu)}, which have no atlas; 90% credible interval"),
    }]
    ics = [T0[i]["import_ceiling"] for i in order if T0[i].get("import_ceiling")]
    no_ic = [names[i] for i in order if not T0[i].get("import_ceiling")]
    import_ceiling = {
        "mwp": round(sum(float(c["mwp"]) for c in ics), 1),
        "from": min(c["from"] for c in ics), "to": max(c["to"] for c in ics), "ceiling": False,
        "why_not": ("Chinese customs record each shipment's declared destination, and much of "
                    "Europe's supply lands in a few ports (the Netherlands alone "
                    f"{_fmt(float(T0['NL']['import_ceiling']['mwp']))} MWp) and moves on; Europe "
                    "also buys panels from South-East Asia and India and makes some itself"
                    + (f"; {_and(no_ic)} has no record here" if no_ic else "")),
        "url": ics[0].get("url"),
    }
    same = [r for r in ref_list if r.get("total_label") and r["mw"] is not None]
    ref_lede = ("For comparison, the same countries add up to "
                + "; ".join(f"<b>{_fmt(r['mw'])} MW</b> in {r['name']} ({_month(r['as_of'])})"
                            for r in same)
                + ". The EU and Europe totals below cover other sets of countries, named in "
                "each figure's note. ")
    ref_notes = [
        "<li><b>Same countries, same date.</b> The first figures are each dataset's own "
        "country figures summed over this atlas's countries, so they compare with this atlas "
        "directly; the EU and Europe totals that follow cover other sets of countries, named "
        "in each note. Most count AC (inverter) capacity, as declared, which for large plants "
        "is often below the module (DC) capacity this atlas measures; SolarPower Europe and "
        "IEA PVPS count DC.</li>",
        "<li><b>Not independent of each other.</b> Ember takes its 2025 capacity from IRENA's "
        "March 2026 statistics, and IEA PVPS's EU-27 figure equals SolarPower Europe's "
        f"({_fmt(406000)} MW), so it is not shown twice.</li>",
    ]

    # ── sizes, country by country
    def below400_mwp(r):
        # Below 400 m2 on the atlas: the two small bins and what is priced without a size.
        return (sum(b["roof_mwp"] + b["ground_mwp"] for b in r["bins"][:2])
                + sum(r["unbinned"].values()))

    def size_row(r, name, iso=None, europe=False):
        bins_ = r["bins"]
        cls_mwp = [sum(bins_[j]["roof_mwp"] + bins_[j]["ground_mwp"] for j in js)
                   for _, js in SIZE_CLASSES]
        cls = [round(v, 1) for v in cls_mwp]
        ge = round(sum(cls_mwp), 1)
        lt = below400_mwp(r)
        tot = lt + sum(cls_mwp)
        if europe:
            # Priced where a register prices it; gross level-only totals stay separate by unit.
            priced = sum(below400_mwp(summary["sizes"][i]) for i in order if i in b4m)
            lt400 = {"measured": "partly", "n_measured": len(b4m), "n_level_only": len(b4l),
                     "mwp": round(priced, 1),
                     "share": priced / tot, "mapped_mwp": round(lt - priced, 1),
                     "mapped_share": (lt - priced) / tot}
            for basis, key in (("DC", "register_dc_mwp"), ("AC", "register_ac_mw"),
                               ("unstated", "register_unstated_mw")):
                lt400[key] = round(sum(float(status[i].get("below400_gross_level_mw") or 0.0)
                                       for i in b4l
                                       if status[i].get("below400_capacity_basis") == basis), 1)
        elif iso in b4l:
            basis = status[iso].get("below400_capacity_basis")
            gross = float(status[iso].get("below400_gross_level_mw") or 0.0)
            lt400 = {"measured": "level only", "mwp": 0.0, "mapped_mwp": round(lt, 1),
                     "mapped_share": lt / tot if tot else 0.0,
                     "register_level_mw": gross, "register_unit": _mw_unit(basis),
                     "register_level_class": status[iso].get("below400_class"),
                     "register_dc_mwp": gross if basis == "DC" else None,
                     "register_ac_mw": gross if basis == "AC" else None,
                     "register_unstated_mw": gross if basis == "unstated" else None}
        elif iso in b4m:
            lt400 = {"measured": True, "mwp": round(lt, 1), "share": lt / tot}
        else:
            lt400 = {"measured": False, "mapped_mwp": round(lt, 1),
                     "mapped_share": lt / tot if tot else 0.0}
        cnt = [r.get("count_ge400_p25_kwp"), r.get("count_median_ge400_kwp"), r.get("count_ge400_p75_kwp")]
        return {
            "name": name, "iso": iso, "europe": europe,
            "best": round(float(agg["mwp_best"].sum() if europe else agg.loc[iso, "mwp_best"]), 1),
            "register_scope_label": None if europe else _level_scope(status, names, iso),
            "floor_absorption_mwp": r.get("size_floor_absorption_mwp")
            if not europe else r.get("floor_absorption_mwp"),
            "component_reconciliation": r.get("component_reconciliation"),
            "ge400": ge, "cls": cls, "lt400": lt400, "all_mwp": round(tot, 1),
            "cap": [round(r[f"cap_ge400_{k}_kwp"], 1) for k in ("p25", "median", "p75")],
            "cnt": None if not cnt[1] else [round(v, 1) if v else None for v in cnt],
            "n": int(r.get("n_located_ge400") or 0),
            "from_bins": not europe and int(r.get("n_located_ge400") or 0) == 0,
            "all": ([round(r[k], 1) for k in ("cap_p25_kwp", "cap_median_kwp", "cap_p75_kwp")]
                    if (europe is False and iso in b4m) else None),
        }

    sizes = [size_row(summary["sizes"][iso], names[iso], iso) for iso in order]
    sizes.sort(key=lambda r: -r["cap"][1])
    eu_row = size_row(es, f"Europe, {n_c} countries", europe=True)
    sizes.insert(0, eu_row)
    # ── method text
    m2 = by_method.get("roofclf placement", [])
    method_roofband_html = (
        f"<b>Small-PV estimates from registers: {len(b4m)} cell-allocated rooftop-below-400 "
        f"countries and {len(b4l)} gross register-class totals shown separately.</b> "
        "Below about 400 m² an array is smaller than the pixels it sits in and cannot be "
        "outlined. Where a register counts small installations per municipality, its total "
        "is shared out over buildings. <i>Roofband</i> multiplies the roof area of every "
        "building in a size band by one constant fitted against the register"
        + (f"; <i>roofclf placement</i> ({_and(m2)}) weights each roof also by the "
           "probability Pakistan's rooftop classifier gives it from its Sentinel-2 "
           "reflectance, where that placed the register's municipalities better than roof "
           "area alone" if m2 else "")
        + ". Nothing is observed on any one roof: the register sets the level, the buildings "
        "the geography. Mapped rooftop PV below 400 m² is combined with it per cell, not "
        "added, and roofs under a detected or mapped installation are left to it. Each "
        "country's register, size class and test are listed below the steps. In the other "
        f"{n_c - len(b4m) - len(b4l)} countries no small-PV register estimate is available. "
        + (f"State 3 ({_and(b4l_names)}) shows gross register totals beside Best, not net "
           "increments to it; their units and size/placement classes are stated."
           if b4l else ""))
    b4_items = []
    for i in b4m:
        st = status[i]
        if st.get("below400_source") != "europepv":
            b4_items.append(
                f"<li><b>{_esc(names[i])}</b>: roofband, priced against "
                f"{_esc(st.get('below400_register') or 'its register')}, as on its own atlas.</li>")
            continue
        regs_i = st.get("below400_registers") or []
        reg_bits = "; ".join(
            f"{_esc(r['short'])} ({_esc(r['vintage'])}): "
            f"{FAMILY_LABEL.get(r['family'], r['family'])}, leave-one-out median error "
            f"{100 * r['loo_median_ape']:.0f}% over {r['units_tested']:,} units"
            + (_state2_note(r) if r.get("state") == 2 else "")
            + (_overlap_note(r["level_overlap"]) if r.get("level_overlap") else "")
            + (f"; the {r['partly_imaged']['municipalities']:,} units its atlas imaged only in "
               "part are priced at their own register figure times the share imaged, not at "
               "the constant" if (r.get("partly_imaged") or {}).get("municipalities") else "")
            for r in regs_i)
        nm = st.get("below400_not_measured")
        b4_items.append(
            f"<li><b>{_esc(names[i])}</b>: {_esc(st.get('below400_class') or '')}, tested per "
            f"{_esc(st.get('below400_tested_per') or 'municipality')}. {reg_bits}. "
            f"{_fmt(st.get('below400_central_mwp') or 0)} MWp after mapped rooftop PV"
            + (". Its atlas was built on another machine, so the half is added to the cells "
               "its page imaged, under the same per-cell floor, and roofs under its model's "
               "detections are not left out (elsewhere that removes under 0.5%)"
               if st.get("below400_page_only") else "")
            + (f". Not measured: {_esc(nm)}" if nm else "") + ".</li>")
    for i in b4l:
        st = status[i]
        r = (st.get("below400_registers") or [{}])[0]
        basis = st.get("below400_capacity_basis")
        placement = st.get("below400_placement") or "any"
        placement_text = "not split" if placement == "any" else placement
        label = _level_scope(status, names, i) or names[i]
        source_label = r.get("short") or r.get("register")
        if r.get("publisher"):
            source_label = f"{source_label}, {r['publisher']}"
        source = (f'<a href="{_esc(r["url"])}">{_esc(source_label)}</a>'
                  if r.get("url") else _esc(source_label))
        b4_items.append(
            f"<li><b>{_esc(label)}</b>: gross register total from {source} "
            f"({_esc(r.get('vintage'))}): "
            f"<b>{_fmt(st.get('below400_gross_level_mw') or 0)} "
            f"{_esc(_mw_unit(basis))}</b>. {_esc(st.get('below400_class') or '')}. "
            f"Capacity basis: {_esc(basis or 'unstated')}; placement: {_esc(placement_text)}. "
            "Shown separately, not added to Best; no overlap is computed and no cell geography "
            "is claimed. Not measured: "
            f"{_esc(st.get('below400_not_measured') or 'the geographic distribution')}. "
            + (f"Licence: {_esc(r.get('licence'))}. " if r.get("licence") else "")
            + (f"Processing: {_esc(r.get('processing'))}. " if r.get("processing") else "")
            + (f"Retrieved: {_esc(r.get('retrieved'))}. " if r.get("retrieved") else "")
            + "</li>")
    state2 = [names[i] for i in eu_added
              if any(r.get("state") == 2 for r in status[i].get("below400_registers") or [])]
    every_size = [names[i] for i in eu_added
                  if any(r.get("level_overlap") for r in status[i].get("below400_registers") or [])]
    method_b4_html = (
        "<p><b>Small PV and below 400 m², country by country.</b> "
        + (f"{_and([names[i] for i in page_half])} carry the half their own atlases publish. "
           if page_half else "")
        + (f"{_and([names[i] for i in eu_added])} carry a half this page adds and their own "
           "atlases do not have yet (release 1 of the EuropePV plan below 400 m²), so their "
           "totals here are higher than on their atlases. A state 1 fit passed the plan's "
           "gates at the unit named: a median error per unit no worse than Germany's 35.6%, "
           "and no settlement-size quintile off by more than a third."
           + (f" {_and(state2)} {'is' if len(state2) == 1 else 'are'} state 2: the placement "
              "beat roofband on the register, with a paired 90% bootstrap interval clear of "
              "zero on the median and the capacity-weighted error, but missed a state 1 gate, "
              "so the geography is modelled more than measured." if state2 else "")
           + " A register's size class is what it measures; between its edge and about 72 kWp "
           "(400 m² of modules) the rooftop PV is not measured."
           + (f" The {'register' if len(every_size) == 1 else 'registers'} of "
              f"{_and(every_size)} {'counts' if len(every_size) == 1 else 'count'} "
              "installations of every size, so what this atlas already counts there is taken "
              "off the register's level first (combined, not added), and the rooftops of 72 kWp "
              "and up the model missed stay inside the half." if every_size else "")
           if eu_added else "")
        + f"</p><ul>{''.join(b4_items)}</ul>")
    method_join_html = (
        f"<p><b>Joining {n_c} countries.</b> Each country is its own atlas, with its own "
        "segmentation model fine-tuned on its own mapping and its own calibration; this page "
        "adds their 0.1° cells on one global lattice. A country's page also counts the "
        "model's detections just across its border; here they are left out "
        f"({_fmt(sum(s.get('beyond_border_left_out_mwp', 0) or 0 for s in status.values()))} "
        "MWp), so nothing is counted twice. Germany's and France's pages sit on grids of their "
        "own and are moved onto the lattice installation by installation, and by area for "
        "what has no location. The 90% range adds each country's own uncertainty, drawn "
        "independently apart from the two area-to-capacity constants they share.</p>"
        + method_b4_html)

    # ── confidence and quality
    img = {i: (pages[i][0]["totals"].get("imagery_dates") or {}).get("median") for i in order}
    older = sorted((i for i in order if img[i] and img[i] < "2026-01-01"), key=lambda i: img[i])
    confidence_html = (
        f"<p><b>Every country in this atlas is Bronze.</b> Each is a first estimate whose "
        "model has not been checked against enough mapped ground truth to rise a level; "
        "<i>What has been checked so far</i> above lists each country's state, and each "
        "country's own atlas says what it still needs.</p>"
        f"<p><b>Not measured.</b> Rooftop PV below 400 m² is cell-allocated in {_and(b4m_names)}; "
        + (f"{_and(b4l_names)} have gross register totals shown separately, not in Best; "
           if b4l else "")
        + f"in the other {n_c - len(b4m) - len(b4l)} countries the total is a floor. "
        + ("Where it is measured, only each register's size class and area is: "
           + "; ".join(f"{names[i]}, {status[i].get('below400_class')}"
                       for i in eu_added if status[i].get("below400_class"))
           + ". " if eu_added else "")
        + "</p>"
        "<p><b>Dates differ.</b> The Sentinel-2 composites were taken in different years: "
        + _and([f"{names[i]} {_month(img[i])}" for i in older])
        + (" at the median, every other country in 2026" if older else "")
        + ". The page's date pools the countries, weighted by the cells each imaged.</p>"
        f"<p><b>The 90% range</b> ({_fmt(tot['mwp_best_ci'][0])} to {_fmt(tot['mwp_best_ci'][1])} "
        "MWp) combines each country's measured uncertainty. Errors that would run the same "
        "way in every country, a shared bias of the segmentation models for example, are not "
        "in it, so it is narrower than the true uncertainty. The register-priced half below "
        "400 m² carries the spread of the module constant only, not its fit's error per "
        "municipality. Gross level-only register totals are not in Best or this interval.</p>"
        f"<p><b>Size-bin reconciliation.</b> Re-binning differs from cell Best by up to "
        f"{_fmt(abs(size_reconciliation['difference_mwp']))} MWp in "
        f"{_esc(size_reconciliation['country'])}, within the atlas's documented per-country "
        "tolerance of max(1 MWp, 2%)."
        + (f" Floor absorption is a separate negative tile; the component split is unreconciled in "
           f"{_and(size_reconciliation['unreconciled'])}."
           if size_reconciliation["unreconciled"] else
           " The residual is stated, not hidden in an unsplit tile.")
        + "</p>"
        "<p><b>Not in this atlas:</b> Cyprus and Malta (EU members), and Iceland, Moldova and "
        "Turkey.</p>")
    q_rows = []
    for iso in sorted(order, key=lambda i: names[i]):
        st = status[iso]
        url = f"{DOCS}/atlas-{st['aoi'].replace('_', '-')}/"
        if iso in b4m:
            b4 = (f"{_esc(b4_method[iso])} ({_esc(st.get('below400_register'))})"
                  + ("*" if iso in eu_added else ""))
        elif iso in b4l:
            scope = _level_scope(status, names, iso)
            b4 = (f"{_esc(b4_method[iso])} ({_esc(st.get('below400_register'))}); "
                  + (f"{_esc(scope)} " if scope else "")
                  + "gross register total, not in Best*")
        else:
            b4 = '<span class="nm">not measured</span>'
        best_cell = _fmt(status[iso]["layout_mwp_best"]) + (
            f"*<br><small>its atlas {_fmt(st['page_mwp_best'])}</small>"
            if iso in eu_added else "")
        q_rows.append(
            f'<tr><td><a href="{url}" target="_blank" rel="noopener">{_esc(names[iso])}</a></td>'
            f"<td>{_esc(st.get('tier', 'bronze')).title()}</td><td>{b4}</td>"
            f"<td>{_month(img[iso]) if img[iso] else '–'}</td>"
            f"<td>{best_cell}</td></tr>")
    quality_html = (
        turns.overview_html({status[i]["aoi"]: names[i] for i in status})
        + f'<p class="qa-sum">Europe\'s level is its countries\': <b>all {n_c} are Bronze</b>. '
        "A country rises when its model is retrained on the mapping its leads prompted and its "
        "smaller installations are checked by people; each country's atlas lists its own 16 "
        "checks. Below, what differs between them.</p>"
        '<div style="overflow-x:auto;"><table id="qtable"><thead><tr><th>Country</th>'
        "<th>Level</th><th>Small PV, register scope</th>"
        "<th>Median imagery date</th><th>Best, MWp</th></tr></thead>"
        f"<tbody>{''.join(q_rows)}</tbody></table></div>"
        + ('<p class="qa-foot">* A cell-allocated half this page adds and the country\'s own '
           "atlas does not carry yet; its atlas's Best is beneath (with the detections just "
           "across its border, left out here).</p>" if eu_added else "")
        + ('<p class="qa-foot">* Gross register totals appear in the small-PV column only and '
           "are not added to Best. Best differences from country pages are detections beyond "
           "the border, left out here.</p>" if b4l else "")
        + f'<p class="qa-foot">As of {dt.date.today().strftime("%-d %B %Y")}. Each country\'s name links its own atlas; '
        f'<a href="{DOCS}/atlas-quality-levels/" target="_blank" rel="noopener">what the levels mean</a>.</p>')

    # ── downloads: the 0.1 degree data and the atlite layout, beside the page
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "europe_pv_evidence_atlas"
    # The cell GeoParquet is the capacity card's link at the top of the Data section (owner,
    # 2026-12-17: one Data section), so it is released but not listed again below.
    shutil.copy2(layout / "europepv_cells_0p1.geoparquet", out_dir / f"{stem}_capacity_by_cell.parquet")
    files = [
        ("europepv_cells_0p1.csv", "europepv_cells_0p1.csv", "Capacity per 0.1° cell, CSV",
         "The same table without geometry; <code>lon0</code>/<code>lat0</code> are the "
         "south-west corner."),
        ("europepv_cells_0p1_by_country.parquet", "europepv_cells_0p1_by_country.parquet",
         "Capacity per 0.1° cell and country",
         "A cell on a border has a row per country, split by where the installations are."),
        ("europepv_layout.nc", "europepv_layout.nc", "atlite layout, PyPSA-Eur's 0.3° cutout",
         "Installed MW per cutout cell (x, y as the cutout's cell centres), by placement and "
         "below 400 m², NaN where nothing was imaged: pass <code>best_mw</code> as atlite's "
         "<code>layout</code>, or the rooftop and ground layers apart."),
        ("europepv_cutout_by_country.parquet", "europepv_cutout_by_country.parquet",
         "Cutout cells by country", "The layout split by country (cell indices kx, ky from the "
         "cutout's south-west centre), the rows scripts/europepv_atlite.py turns into atlite's "
         "matrix."),
        ("europepv_cutout_cells.geoparquet", "europepv_cutout_cells.geoparquet",
         "Cutout cells, GeoParquet", "The layout as polygons, for GIS."),
        ("europepv_sizes_by_country.csv", "europepv_sizes_by_country.csv",
         "Installation sizes by country", "Capacity by size bin and placement and the size "
         "quartiles of every country, as in <i>Sizes across Europe</i>."),
        ("europepv_installations.parquet", "europepv_installations.parquet",
         "Located installations", "Every installation located on the map: OpenStreetMap's "
         "at their priced capacity and the model's outlines at their estimate, with position, "
         "area, placement and country."),
        ("europepv_country_totals.parquet", "europepv_country_totals.parquet",
         "Country totals and allocation status",
         "Cell Best and gross register-level totals in their source units. Level-only rows are "
         "reference totals beside Best, not net increments and not cell allocations."),
        ("summary.json", "europepv_summary.json", "Layout summary",
         "Totals, per-country reconciliation with each country's page, sizes and imagery dates."),
    ]
    for year in sorted(p.name for p in (layout / "atlite").iterdir() if p.is_dir()):
        for f, what in (("profiles.nc", "hourly generation per country and placement"),
                        ("capacity_factor.nc", "mean capacity factor per cutout cell"),
                        ("summary.json", "TWh and kWh/kWp per country")):
            if (layout / "atlite" / year / f).exists():
                files.append((f"atlite/{year}/{f}", f"europepv_atlite_{year}_{f.replace('.', '_', f.count('.') - 1)}",
                              f"atlite {year}: {what}",
                              f"atlite on PyPSA-Eur's cutout with {year} weather (ERA5, SARAH-3)."))
    downloads = []
    base = data_release_url.rstrip("/") + "/" if data_release_url else ""
    for src, dst, label, note in files:
        if src == "europepv_installations.parquet":
            withheld = write_installations(layout / src, out_dir / dst,
                                           {i: status[i]["aoi"] for i in order})
            if withheld:
                note += (" Not included: " + ", ".join(names[i] for i in withheld)
                         + ", published as 0.1° cell capacity only.")
        else:
            shutil.copy2(layout / src, out_dir / dst)
        downloads.append({"label": label, "note": note, "url": base + dst, "file": dst,
                          "size_bytes": (out_dir / dst).stat().st_size})

    # ── every member's mapping leads in one file (owner, 2026-12-17), beside the data files;
    # no OSM lifecycle layer: Europe's map draws neither planned parks nor parks under
    # construction (LIFECYCLE_PATCHES).
    leads = None
    if cfg.get("leads_dirs"):
        leads = europe_leads([(i, names[i], status[i]["aoi"]) for i in order],
                             [Path(d) for d in cfg["leads_dirs"]], out_dir / LEADS_FILE,
                             base + LEADS_FILE if base else LEADS_FILE)

    D = summary["imagery_dates"]
    first_up = {k: tot[k] for k in ("mwp_best_ci", "mwp_verified_ci", "ci_pct")}
    T = {
        "mwp_verified": round(verified, 1), "mwp_best": round(best, 1),
        "mwp_large": round(float(cells["mwp_large"].sum()), 1),
        "osm_mwp": round(float(cells["osm_mwp"].sum()), 1),
        "osm_mwp_unmatched": round(float(cells["osm_mwp_unmatched"].sum()), 1),
        "osm_n": int(round(cells["osm_n"].sum())),
        "osm_n_ge400": int((osm["area_m2"] >= 400).sum()),
        "osm_n_lt400": int((osm["area_m2"] < 400).sum()),
        "small_central": round(float(cells["small_central"].sum()), 1),
        "small_ground": None, "small_ground_status": {"measured": False},
        "csp_mwp": round(float(cells["csp_mwp"].sum()), 1), "csp_n": len(csp_plants),
        "csp_status": {"checked": True, "n_plants": len(csp_plants),
                       "mw": round(float(cells["csp_mwp"].sum()), 1), "mw_per_km2": 27.2,
                       "plants": csp_plants},
        "small_rooftop_status": {
            # Partial coverage stays visible: do not mark the whole of Europe measured.
            "measured": False, "level_only": bool(b4l), "has_estimate": bool(b4m or b4l),
            "europe_measured": b4m, "europe_level_only": b4l},
        "register_level_only": {
            "countries": b4l,
            "dc_mwp": tot.get("register_level_only_dc_mwp", 0.0),
            "ac_mw": tot.get("register_level_only_ac_mw", 0.0),
            "unstated_mw": tot.get("register_level_only_unstated_mw", 0.0),
            "note": ("Sums of displayed gross totals (mixed classes and vintages), shown separately; "
                     "not added to Best, cells, placement or intervals, and not a like-for-like Europe total")},
        "pv_buildings": int(round(cells["n_pv_buildings"].sum())),
        "n_cells": int(len(cells)), "n_cells_country": int(len(imaged) + n_unimaged),
        "n_cells_processed": int(len(imaged)), "n_domain_cells": 0,
        "kwp_per_m2": 0.18, "roofclf_weighting": {}, "n_calib_boxes": 0, "n_calib_rule1": 0,
        **first_up,
        "uncertainty": {"n_draws": tot["n_draws"], **first_up, "components": {},
                        "best_floor_offset_mwp": round(float(cells["best_floor_lift"].sum()), 1)},
        "generated_at": dt.date.today().isoformat(),
        "import_ceiling": import_ceiling, "references": ref_list, "imagery_dates": D,
        "mwp_roof": round(mwp_roof, 1), "mwp_ground": round(mwp_ground, 1),
        "size_floor_absorption_mwp": round(float(es.get("floor_absorption_mwp") or 0.0), 3),
        "size_reconciliation": size_reconciliation,
        "size_unbinned_roof_mwp": round(unb["roof"], 1),
        "size_unbinned_ground_mwp": round(unb["ground"], 1),
        "downloads": downloads,
        **({"leads": leads} if leads else {}),
        "europe": {
            "countries": [{"iso": i, "name": names[i], "aoi": status[i]["aoi"],
                           "b4m": i in b4m, "b4l": i in b4l,
                           "register_level_mw": status[i].get("below400_gross_level_mw"),
                           "register_unit": _mw_unit(status[i].get("below400_capacity_basis"))
                           if i in b4l else None,
                           "register_capacity_basis": status[i].get("below400_capacity_basis"),
                           "register_level_class": status[i].get("below400_class"),
                           "register_scope_label": _level_scope(status, names, i),
                           "b4": b4_method.get(i)} for i in order],
            "size_classes": [c for c, _ in SIZE_CLASSES], "sizes": sizes,
            "atlas_rows": atlas_rows, "ref_notes": ref_notes, "ref_lede": ref_lede,
            "method_roofband_html": method_roofband_html, "method_join_html": method_join_html,
        },
    }
    if generation:
        T["generation"] = generation
    data = {"bounds": MAP_VIEW, "cells": cell_list, "cell_cols": CELL_COLS,
            "unimaged": unimaged, "provinces": provinces,
            "cities": [list(CAPITALS[i]) for i in sorted(order, key=lambda i: -status[i]["layout_mwp_best"])
                       if i in CAPITALS],
            "calibBoxes": [], "totals": T, "bins": bins}

    # ── the page
    eu = {"n_countries": n_c, "b4m_names": b4m_names, "b4m_registers": b4m_regs,
          "b4m_how": b4m_how, "b4l_names": b4l_names}
    text = TEMPLATE.read_text()
    text = apply_patches(text, europe_patches(eu))
    text = province_word_patches(text)
    # A cells-only member (Ukraine) is in neither the Overpass download query nor the live
    # OpenStreetMap layer.
    cells_only = sorted(i for i in order if atlas_config.publishes_cells_only(status[i]["aoi"]))
    if cells_only:
        data["live_exclude_iso"] = cells_only
    iso_re = "|".join(sorted(set(order) - set(cells_only)))
    members = {status[i]["aoi"]: names[i] for i in status}
    n_turned = sum(bool(turns.count(a)) for a in members)
    badge = atlas.validation_badge_html(
        "bronze", wheel=turns.badge_overview_html(n_turned, len(members)), sub=f"All {n_c} countries are Bronze: first estimates, not yet checked "
                      "against enough mapped ground truth")
    fills = {
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/"),
        "__PAGE_TITLE__": "EuropePV: Europe's PV Atlas",
        "__H1__": "Europe's PV Atlas",
        "__DOWNLOAD_SECTION__": atlas.download_section_html(
            "europe", f"{base}{stem}_capacity_by_cell.parquet", card=True),
        "__VALIDATION_BADGE__": badge,
        "__QUALITY_HTML__": quality_html,
        "__AOI_TITLE__": "Europe",
        "__AOI_KEY__": "europe",
        "__AOI_OVERPASS_AREA_TAGS__": ('["boundary"="administrative"]\n  ["admin_level"="2"]\n'
                                       f'  ["ISO3166-1"~"^({iso_re})$"]'),
        "__LAYERS_JSON__": "[]",
        "__SMALL_ROOF_JSON__": json.dumps({"method": "per_country", "measured_in": b4m,
                                            "level_only_in": b4l}),
        "__COMPOSITION_NOTE__": "",
        "__CONFIDENCE_HTML__": confidence_html,
    }
    for k, v in fills.items():
        if k not in text:
            raise ValueError(f"template has no {k}")
        text = text.replace(k, v)
    left = re.findall(r"__[A-Z0-9_]+__", text)
    if left:
        raise ValueError(f"unfilled placeholders: {sorted(set(left))}")
    out = out_dir / f"{stem}.html"
    out.write_text(text)
    log.info("EuropePV page: %s (%.1f MB), %d cells, %d unimaged, Best %.1f MWp; "
             "separate gross register totals %.1f MWp DC, %.1f MW AC, %.1f MW unstated",
             out, out.stat().st_size / 1e6, len(cells), n_unimaged, best,
             tot.get("register_level_only_dc_mwp", 0.0), tot.get("register_level_only_ac_mw", 0.0),
             tot.get("register_level_only_unstated_mw", 0.0))
    return out

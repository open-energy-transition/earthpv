"""Write every docs/atlas*.md page from one table, grouped into calibration tiers.

The PV Atlas pages are full-bleed wrappers around each country's interactive evidence
atlas, with a country switcher on top (the pages hide the left navigation, so the
switcher is the only way across). Writing them by hand meant adding a switcher line to
every page for every new country. This writes them all, so a new country is one row in
ATLASES.

**Tiers, by calibration status** (owner request 2026-10-19). A page's tier is read from
the calibration badge its own atlas carries (`atlas.VALIDATION_TIERS`, set by
`derive_validation_score` or `--validation-score` when the atlas is built), so the switcher,
the navigation and the badge on the map cannot disagree:

- **Gold**: installations above and below the 400 m2 floor, the small half calibrated on
  areas mapped panel by panel or a register, and the rooftop classifier checked by people by
  random validation and point data inspection (owner, 2026-11-02). No country yet. A judgement
  set in `configs/atlas/<aoi>.yaml`, never derived from files on disk.
- **Silver**: 400 m2 and up validated against local hand-mapped ground truth; any estimate
  below the floor is not yet checked. Pakistan's and Germany's small halves stop here for
  that reason (Germany's fails its own register check; `configs/atlas/<aoi>.yaml`).
- **Bronze**: 400 m2 and up only, with no local calibration.

Gold and Silver also need the leads mapped in OpenStreetMap to localize the model (owner,
2026-11-01; `atlas.leads_retrained`): a third of a lead file's leads of 1 ha and up and of
its very large outlines with a verdict (owner, 2026-11-19: the two review pages' outlines),
and the segmentation model retrained on that mapping once, one turn of the mapping flywheel.
It replaced "every lead checked" (2026-10-31). A page whose
calibration earns more than Bronze but lacks it shows Bronze, and its badge keeps the earned
tier as `data-earned`; its banner says what is missing (`atlas.lead_rule_gaps`).

Silver and Bronze pages open with a banner of two short sentences saying what is not yet
calibrated or verified, and one link to where a reader can help in the Contribute
section (docs/contribute/; owner, 2026-11-06).
`docs/atlas-quality-levels.md` lists every criterion and ends on the flywheel figure the
levels follow (`quality_page`); the switcher links it.

    python scripts/build_atlas_pages.py          # rewrites docs/atlas*.md
    python scripts/build_atlas_pages.py --nav    # also prints the mkdocs.yml nav block
    # Paste only the Countries block over the old one: other nav sections may follow it.
"""

from __future__ import annotations

import argparse
import hashlib
import html as htmlmod
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
sys.path.insert(0, str(REPO / "src"))

TIERS = {
    "gold": ("Gold", "Installations above and below the 400 m2 floor, calibrated on ground "
             "truth or a register, with the rooftop classifier checked by people"),
    "silver": ("Silver", "400 m2 and up validated against local ground truth; leads mapped in "
               "OpenStreetMap to localize the model; any estimate below 400 m2 not yet checked"),
    "bronze": ("Bronze", "400 m2 and up only, not yet calibrated, or not yet enough leads "
               "mapped in OpenStreetMap to localize the model"),
}

# (page stem, country, interactive file, iframe title)
ATLASES = [
    ("atlas", "Pakistan", "pakistan_evidence_atlas.html",
     "Pakistan PV evidence atlas: best estimate by 0.1-degree cell"),
    ("atlas-germany", "Germany", "germany_pv_evidence_atlas.html", None),
    ("atlas-france", "France", "france_pv_evidence_atlas.html", None),
    ("atlas-albania", "Albania", "albania_pv_evidence_atlas.html", None),
    ("atlas-australia", "Australia", "australia_pv_evidence_atlas.html", None),
    ("atlas-austria", "Austria", "austria_pv_evidence_atlas.html", None),
    ("atlas-belgium", "Belgium", "belgium_pv_evidence_atlas.html", None),
    ("atlas-bosnia-herzegovina", "Bosnia and Herzegovina",
     "bosnia_herzegovina_pv_evidence_atlas.html", None),
    ("atlas-bulgaria", "Bulgaria", "bulgaria_pv_evidence_atlas.html", None),
    ("atlas-california", "California", "california_pv_evidence_atlas.html", None),
    ("atlas-canada", "Canada", "canada_pv_evidence_atlas.html", None),
    ("atlas-chile", "Chile", "chile_pv_evidence_atlas.html", None),
    ("atlas-croatia", "Croatia", "croatia_pv_evidence_atlas.html", None),
    ("atlas-czechia", "Czechia", "czechia_pv_evidence_atlas.html", None),
    ("atlas-denmark", "Denmark", "denmark_pv_evidence_atlas.html", None),
    ("atlas-egypt", "Egypt", "egypt_pv_evidence_atlas.html", None),
    ("atlas-estonia", "Estonia", "estonia_pv_evidence_atlas.html", None),
    ("atlas-finland", "Finland", "finland_pv_evidence_atlas.html", None),
    ("atlas-florida", "Florida", "florida_pv_evidence_atlas.html", None),
    ("atlas-greece", "Greece", "greece_pv_evidence_atlas.html", None),
    ("atlas-hungary", "Hungary", "hungary_pv_evidence_atlas.html", None),
    ("atlas-india", "India", "india_pv_evidence_atlas.html", None),
    ("atlas-indonesia", "Indonesia", "indonesia_pv_evidence_atlas.html", None),
    ("atlas-ireland", "Ireland", "ireland_pv_evidence_atlas.html", None),
    ("atlas-italy", "Italy", "italy_pv_evidence_atlas.html", None),
    ("atlas-japan", "Japan", "japan_pv_evidence_atlas.html", None),
    ("atlas-jiangsu", "Jiangsu", "jiangsu_pv_evidence_atlas.html", None),
    ("atlas-kosovo", "Kosovo", "kosovo_pv_evidence_atlas.html", None),
    ("atlas-latvia", "Latvia", "latvia_pv_evidence_atlas.html", None),
    ("atlas-lithuania", "Lithuania", "lithuania_pv_evidence_atlas.html", None),
    ("atlas-luxembourg", "Luxembourg", "luxembourg_pv_evidence_atlas.html", None),
    ("atlas-mexico", "Mexico", "mexico_pv_evidence_atlas.html", None),
    ("atlas-moldova", "Moldova", "moldova_pv_evidence_atlas.html", None),
    ("atlas-montenegro", "Montenegro", "montenegro_pv_evidence_atlas.html", None),
    ("atlas-morocco", "Morocco", "morocco_pv_evidence_atlas.html", None),
    ("atlas-namibia", "Namibia", "namibia_pv_evidence_atlas.html", None),
    ("atlas-netherlands", "Netherlands", "netherlands_pv_evidence_atlas.html", None),
    ("atlas-nigeria", "Nigeria", "nigeria_pv_evidence_atlas.html", None),
    ("atlas-north-macedonia", "North Macedonia", "north_macedonia_pv_evidence_atlas.html", None),
    ("atlas-norway", "Norway", "norway_pv_evidence_atlas.html", None),
    ("atlas-oregon", "Oregon", "oregon_pv_evidence_atlas.html", None),
    ("atlas-poland", "Poland", "poland_pv_evidence_atlas.html", None),
    ("atlas-portugal", "Portugal", "portugal_pv_evidence_atlas.html", None),
    ("atlas-romania", "Romania", "romania_pv_evidence_atlas.html", None),
    ("atlas-serbia", "Serbia", "serbia_pv_evidence_atlas.html", None),
    ("atlas-shandong", "Shandong", "shandong_pv_evidence_atlas.html", None),
    ("atlas-slovakia", "Slovakia", "slovakia_pv_evidence_atlas.html", None),
    ("atlas-slovenia", "Slovenia", "slovenia_pv_evidence_atlas.html", None),
    ("atlas-south-africa", "South Africa", "south_africa_pv_evidence_atlas.html", None),
    ("atlas-spain", "Spain", "spain_pv_evidence_atlas.html", None),
    ("atlas-sweden", "Sweden", "sweden_pv_evidence_atlas.html", None),
    ("atlas-switzerland", "Switzerland", "switzerland_pv_evidence_atlas.html", None),
    ("atlas-texas", "Texas", "texas_pv_evidence_atlas.html", None),
    ("atlas-turkiye", "Turkey", "turkiye_pv_evidence_atlas.html", None),
    ("atlas-united-kingdom", "United Kingdom", "united_kingdom_pv_evidence_atlas.html", None),
    ("atlas-vietnam", "Vietnam", "vietnam_pv_evidence_atlas.html", None),
    ("atlas-washington", "Washington", "washington_pv_evidence_atlas.html", None),
    ("atlas-yemen", "Yemen", "yemen_pv_evidence_atlas.html", None),
    ("atlas-zambia", "Zambia", "zambia_pv_evidence_atlas.html", None),
]

# Atlases joining several countries' atlases (EuropePV: scripts/europepv_page.py), listed
# apart under "Regions". Never in ATLASES: the landing globe sums the Best of every ATLASES
# row, and a region's Best is its members' Best again.
REGIONS = [
    ("atlas-europe", "Europe", "europe_pv_evidence_atlas.html",
     "Europe's PV atlas: verified and best estimate by 0.1-degree cell, country atlases joined"),
]
REGIONS_DESC = "Several countries' atlases joined on one map, each country as on its own atlas"


def tier_of(html: str) -> str:
    """The tier the atlas's own calibration badge shows."""
    text = (DOCS / "assets" / "interactive" / html).read_text()
    m = re.search(r'class="vscore-tier">(Gold|Silver|Bronze)<', text)
    if not m:
        raise SystemExit(f"{html}: no calibration badge found; rebuild the atlas first")
    return m.group(1).lower()


def earned_of(html: str) -> str:
    """The tier the atlas's calibration evidence earned: its badge's `data-earned` when the
    badge shows a lower one because the leads are not all checked, else the shown tier."""
    text = (DOCS / "assets" / "interactive" / html).read_text()
    m = re.search(r'class="vscore vscore--[a-z]+"[^>]*?data-earned="([a-z]+)"', text)
    return m.group(1) if m else tier_of(html)


def aoi_of(html: str) -> str:
    """The AOI key behind an interactive file name (`pakistan_evidence_atlas.html` included)."""
    return re.sub(r"(_pv)?_evidence_atlas\.html$", "", html)


def data_block_of(html: str) -> str:
    """The page's raw embedded JSON, whose fingerprint the campaign scenario checks."""
    text = (DOCS / "assets" / "interactive" / html).read_text()
    m = re.search(r'<script id="pv" type="application/json">(.*?)</script>', text, re.S)
    return m.group(1) if m else ""


def data_of(html: str) -> dict:
    """The page's whole data block (`totals`, `provinces`, ...)."""
    raw = data_block_of(html)
    return json.loads(raw) if raw else {}


def totals_of(html: str) -> dict:
    """The page's own `totals` block."""
    return data_of(html).get("totals", {})


# The banner on a Silver or Bronze page: two short sentences saying what is not yet
# calibrated or verified, then one link to where a reader can help (owner, 2026-11-06;
# it was three paragraphs). The atlas's own confidence section carries the detail.
WARNING = {
    "silver": (
        "<strong>This Silver atlas is not yet verified.</strong> Only arrays of about "
        "400 m&sup2; and up are checked against hand-mapped ground truth."
    ),
    "bronze": (
        "<strong>This Bronze atlas is not yet calibrated or verified.</strong> It counts only "
        "mapped installations and arrays of about 400 m&sup2; and up, so every figure is a "
        "floor."
    ),
}
# A country whose reason for its tier is not the generic one (its tier is set in
# configs/atlas/<aoi>.yaml `validation`). Replaces WARNING for that page.
TIER_NOTE = {
    # Silver by the owner's decision (2026-11-02): the small-installation estimate is
    # calibrated, but the checks Gold asks of the rooftop classifier are not done.
    "Pakistan": (
        "<strong>This Silver atlas is not yet verified.</strong> Its estimate below "
        "400 m&sup2; is calibrated, but nobody has checked it by hand yet."
    ),
    # Germany and Yemen show the leads banner below until they meet the lead rule; these
    # are their Silver banners after that.
    "Germany": (
        "<strong>This Silver atlas is not yet verified.</strong> Its estimate below "
        "400 m&sup2; misses Germany's register by about half, so read the map as where "
        "capacity sits."
    ),
    # Silver by the owner's decision (2026-10-23): household rooftops below 400 m2 are
    # still unmeasured.
    "Yemen": (
        "<strong>This Silver atlas is not yet verified.</strong> Farm solar is calibrated on "
        "hand-mapped areas, but small rooftop systems are not estimated yet."
    ),
}
# A page that earned Silver or Gold on its calibration but shows Bronze because not enough
# of its leads have been mapped in OpenStreetMap to localize the model (owner rule,
# 2026-11-01; it replaced "every lead checked"). SMALL_GAP says what its calibration leaves
# out; LEADS_NEED what the lead rule still asks, keyed by `atlas.lead_rule_gaps`.
LEADS_WARNING = "<strong>This Bronze atlas is not yet verified.</strong> {small}, and {needs}."
# A page that earned Gold but shows Silver because solar glint has not yet been measured on
# enough of its large installations (owner, 2026-11-19; atlas.glint_surveyed).
GLINT_WARNING = ("<strong>This atlas earned Gold on its calibration.</strong> It shows Silver "
                 "until solar glint has been measured from space on enough of its large "
                 "installations.")
SMALL_GAP = {
    # Germany: none since the owner declared its half below 400 m2 validated (2026-11-13), so
    # its banner reads "It earned Silver on its calibration".
    "France": "Nothing below 400 m&sup2; is estimated",
    "Yemen": "Small rooftop systems are not estimated",
}
LEADS_NEED = {
    ("leads_mapped", "leads_retrained"): "too few of its large leads have been checked",
    ("leads_retrained",): "the model is not yet retrained on the mapped leads",
}
# Where a reader can help: the Contribute section (docs/contribute/).
CTA = {
    "calibrate": '<a class="atlas-tier-cta" href="../contribute/calibration-areas/">Contribute: '
                 'map a calibration area &rarr;</a>',
    # The lead rule counts the review pages' outlines (owner, 2026-11-19), so a reader
    # helps it most by judging them.
    "leads": '<a class="atlas-tier-cta" href="../contribute/review/">Contribute: judge the '
             'large installations &rarr;</a>',
}

# A region's banner is the #tracethesun mapping campaign (owner, 2026-12-17). Its continuous
# bar has three stages (owner, 2026-12-20): solar PV mapped in OpenStreetMap (Verified), the
# atlas's current Best (EarthPV), and an illustrative future scenario at 100%. Only unmatched,
# unconfirmed leads add capacity; the retrain uplift applies only to that new increment, never
# to existing Best components. It is not a forecast or a new Best. Every member with mapping
# leads still to check follows, most first, linked to its own atlas's lead files.
CAMPAIGN = "#tracethesun"
CAMPAIGN_SCENARIO = REPO / "configs" / "europepv_campaign.json"
CAMPAIGN_CTA = (f'<a class="atlas-tier-cta" href="../contribute/leads/">Join {CAMPAIGN}: '
                'read the JOSM guide, then check leads in OpenStreetMap &rarr;</a>')


def _gw(mw: float) -> str:
    return f"{mw / 1000:,.1f}&nbsp;GW"


def _gw_text(mw: float) -> str:
    return f"{mw / 1000:,.1f} GW"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scenario_source(name: str) -> Path:
    path = Path(name)
    return path if path.is_absolute() else REPO / path


def region_campaign(html: str) -> str:
    """A region's banner (REGIONS): the three-stage campaign meter and the countries with
    leads to check, read from the page (`provinces`, `totals.leads.by_country`, written by
    scripts/europepv_leads.py) and the tracked scenario aggregate. Closable like the tier
    banners (docs/assets/javascripts/atlas-banner.js)."""
    raw_data = data_block_of(html)
    data = json.loads(raw_data) if raw_data else {}
    T = data["totals"]
    members = T["europe"]["countries"]
    by_country = T.get("leads", {}).get("by_country")
    if not by_country:
        raise SystemExit(f"{html}: the campaign banner needs totals.leads.by_country "
                         "(scripts/europepv_leads.py --from-file <the released lead file> "
                         "--relink-page <page>)")
    verified = {p["name"]: p["mwp_verified"] for p in data["provinces"]}
    stem_of = {aoi_of(r[2]): r[0] for r in ATLASES}
    lost = [c["name"] for c in members
            if c["name"] not in verified or c["aoi"] not in stem_of or c["iso"] not in by_country]
    if lost:
        raise SystemExit(f"{html}: no Verified, atlas page or lead counts for {lost}")

    # Only previously unmatched, unconfirmed leads add capacity. The recall uplift applies to
    # that new increment, not to Best's existing recall-corrected or register-priced components.
    best_of = {p["name"]: p["mwp_best"] for p in data["provinces"]}
    mapped = sum(verified[c["name"]] for c in members)
    best = sum(best_of[c["name"]] for c in members)
    scenario = json.loads(CAMPAIGN_SCENARIO.read_text())
    leads = T["leads"]
    download = next((d for d in T.get("downloads", [])
                     if d.get("file") == Path(scenario["sources"]["installations"]).name), None)
    checks = {
        "page fingerprint": scenario["page_data_sha256"]
        == hashlib.sha256(raw_data.encode()).hexdigest(),
        "page date": scenario["base_page_generated_at"] == T["generated_at"],
        "Verified": abs(scenario["base_verified_mwp"] - mapped) <= 0.001,
        "Best": abs(scenario["base_best_mwp"] - best) <= 0.001,
        "lead date": scenario["leads_made"] == leads["made"],
        "lead count": scenario["n_leads"] == leads["n"],
        "lead kinds": scenario["n_by_kind"] == leads["n_by_kind"],
        "lead size": scenario["leads_size_bytes"] == leads["size_bytes"],
        "installations size": bool(download) and scenario["installations_size_bytes"]
        == download["size_bytes"],
    }
    # A clean docs checkout has no data/ products; locally, also compare their content hashes.
    for key in ("leads", "installations"):
        source = _scenario_source(scenario["sources"][key])
        if source.exists():
            checks[f"{key} content"] = scenario[f"{key}_sha256"] == _file_sha256(source)
    candidate_sources = scenario["candidate_sources"]
    present = 0
    for candidate in candidate_sources:
        source = _scenario_source(candidate["path"])
        if source.exists():
            present += 1
            checks[f"candidate {candidate['iso']} content"] = (
                candidate["sha256"] == _file_sha256(source))
    if present and present != len(candidate_sources):
        checks["candidate cache complete"] = False
    checks["candidate population"] = bool(candidate_sources) and scenario["n_best_points"] == sum(
        c["n_points"] for c in candidate_sources)
    uplift = scenario["retrain_recall_after"] / scenario["retrain_recall_before"] - 1.0
    detection_uplift = scenario["uncredited_lead_mwp"] * uplift
    future = best + scenario["uncredited_lead_mwp"] + detection_uplift
    checks["scenario arithmetic"] = abs(future - scenario["future_mwp"]) <= 0.001
    stale = [name for name, ok in checks.items() if not ok]
    if stale:
        raise SystemExit(f"{html}: stale campaign scenario ({', '.join(stale)}); rerun "
                         "scripts/europepv_campaign_scenario.py")
    share, bshare = 100 * mapped / future, 100 * best / future
    mapped_width = round(share, 3)
    best_width = round(bshare - share, 3)
    future_width = round(100.0 - mapped_width - best_width, 3)
    if not mapped <= best <= future:
        raise SystemExit(f"{html}: campaign stages are out of order: {mapped:.1f}, "
                         f"{best:.1f}, {future:.1f} MWp")
    held_names = [c["name"] for c in scenario.get("held_fixed", [])]
    held_tip = (f" {', '.join(held_names)} held fixed because priced Best candidates are "
                "unavailable; no lead increment or uplift is added there." if held_names else "")
    tip = (
        "OpenStreetMap: this atlas's Verified, the capacity of solar PV mapped in "
        "OpenStreetMap, from each installation's mapped area. EarthPV: this atlas's current "
        "Best, including cell-allocated rooftop PV below 400 m² where measured. Gross "
        "level-only register totals remain separate and are not added. Future scenario (100%): "
        "an illustrative detection-limited scenario, not a measured forecast or a new Best. "
        "Every lead is treated as real and mapped. It starts with today's Best and adds "
        f"{_gw_text(scenario['uncredited_lead_mwp'])} for "
        f"{scenario['n_leads_unmatched']:,} previously unmatched, unconfirmed leads in "
        f"{len(scenario['countries_with_best_candidates'])} countries with priced Best candidates; "
        f"matched or person-confirmed leads add zero.{held_tip} It then adds "
        f"{_gw_text(detection_uplift)} by "
        "applying Yemen's mapped-leads retrain recall gain from "
        f"{scenario['retrain_recall_before']:.3f} to {scenario['retrain_recall_after']:.3f} "
        f"at matched precision ({uplift:.2%} relative) only to that new increment. Existing "
        "recall-corrected and register-priced components are not uplifted. The scenario "
        "assumes installation-count recall scales capacity proportionally and that leads keep "
        "their outline area. Actual localized retraining can raise or lower detections and "
        f"differs by country. Current Best covers all {len(members)} countries.")
    assumption_items = "".join(f"<li>{htmlmod.escape(a)}</li>"
                               for a in scenario["assumptions"])
    held_note = (f" {', '.join(held_names)} held fixed (no priced Best candidates)."
                 if held_names else "")
    scenario_note = (
        f"Illustrative only: {scenario['n_leads_unmatched']:,} unmatched, unconfirmed leads add "
        f"capacity; matched or confirmed leads add zero.{held_note} The uplift applies only to "
        "that new increment, "
        "not to existing recall-corrected or register-priced components.")
    assumptions_html = (
        '    <details class="atlas-campaign__assumptions" '
        'id="atlas-campaign-assumptions">\n'
        '      <summary>Scenario method and assumptions</summary>\n'
        f'      <p>{htmlmod.escape(scenario["formula"])}.</p>\n'
        f'      <ul>{assumption_items}</ul>\n'
        '    </details>\n')
    meter = (
        '  <div class="atlas-campaign__meter">\n'
        '    <div class="atlas-campaign__figure">\n'
        f'      <p><i class="atlas-campaign__sw is-mapped">1</i>'
        f'<span class="atlas-campaign__label">OpenStreetMap</span>'
        f'<b>{_gw(mapped)} ({share:.0f}%)</b></p>\n'
        f'      <p><i class="atlas-campaign__sw is-best">2</i>'
        f'<span class="atlas-campaign__label">EarthPV</span>'
        f'<b>{_gw(best)} ({bshare:.0f}%)</b></p>\n'
        f'      <p><i class="atlas-campaign__sw is-future">3</i>'
        f'<span class="atlas-campaign__label">Future scenario</span>'
        f'<b>{_gw(future)} (100%)</b></p>\n'
        "    </div>\n"
        f'    <div class="atlas-campaign__track" role="img" aria-label="OpenStreetMap: '
        f'{mapped / 1000:,.1f} GW ({share:.0f}%); EarthPV: {best / 1000:,.1f} GW '
        f'({bshare:.0f}%); illustrative future scenario: {future / 1000:,.1f} GW (100%)" '
        'aria-describedby="atlas-campaign-scenario-note atlas-campaign-assumptions" '
        f'title="{htmlmod.escape(tip)}">'
        f'<span class="atlas-campaign__fill" style="width: {mapped_width:.3f}%">'
        '<span class="atlas-campaign__level"><b>1</b><span>OpenStreetMap</span></span></span>'
        f'<span class="atlas-campaign__best" style="width: {best_width:.3f}%">'
        '<span class="atlas-campaign__level"><b>2</b><span>EarthPV</span></span></span>'
        f'<span class="atlas-campaign__future" style="width: {future_width:.3f}%">'
        '<span class="atlas-campaign__level"><b>3</b><span>Future</span></span></span>'
        "</div>\n"
        '    <p class="atlas-campaign__scenario" id="atlas-campaign-scenario-note">'
        f'<span>{htmlmod.escape(scenario_note)}</span><b>Not a forecast</b></p>\n'
        + assumptions_html
        + "  </div>\n")

    # The countries with leads to check, most first.
    def link(c: dict) -> str:
        return f"../{stem_of[c['aoi']]}/#downloads"

    rows = []
    for c in members:
        k = by_country[c["iso"]]
        n_check = k.get("lead", 0) + k.get("blob", 0)
        if not n_check:
            continue
        what = [f"{k['lead']:,} leads"] if k.get("lead") else []
        if k.get("blob"):
            what.append(f"{k['blob']:,} outlines above 100,000 m²")
        t = f"{c['name']}: {' and '.join(what)} to check"
        if k.get("osm_as_of"):
            t += f", against OpenStreetMap as of {k['osm_as_of']}"
        t += "."
        if k.get("confirmed"):
            t += f" {k['confirmed']:,} more judged solar, ready to trace."
        t += (f" Mapped so far: {verified[c['name']] / 1000:,.1f} GW, EarthPV "
              f"{best_of[c['name']] / 1000:,.1f} GW.")
        t += " Opens its atlas at its lead files."
        rows.append((-n_check, c["name"], n_check, c, t))
    rows.sort(key=lambda r: r[:2])
    n_check = sum(r[2] for r in rows)
    options = "".join(
        f'        <option value="{link(c)}" title="{htmlmod.escape(t)}">'
        f'{htmlmod.escape(c["name"])} &mdash; {n:,}</option>\n'
        for _, _, n, c, t in rows)
    chips = "".join(
        f'<li><a href="{link(c)}" title="{htmlmod.escape(t)}">{c["name"]} <b>{n:,}</b></a></li>'
        for _, _, n, c, t in rows)
    leads = (
        '  <div class="atlas-campaign__leadpicker">\n'
        f'    <p class="atlas-campaign__leads"><b>{n_check:,} mapping leads</b> wait to be '
        f"checked in {len(rows)} countries, most first. Open a country's leads, check each on "
        "recent imagery, and map the real ones: every one moves the bar.</p>\n"
        '    <div class="atlas-campaign__picker">\n'
        '      <label for="atlas-campaign-country">Choose a country</label>\n'
        '      <select id="atlas-campaign-country" class="atlas-campaign__countries" '
        'data-atlas-navigate>\n'
        f'        <option value="">Most leads first ({len(rows)})</option>\n'
        f'{options}'
        '      </select>\n'
        f'      <noscript><ul class="atlas-campaign__countries">{chips}</ul></noscript>\n'
        '    </div>\n'
        '  </div>\n')

    return (
        '<div class="atlas-tier-alert atlas-campaign" role="note">\n'
        '  <div class="atlas-campaign__head">\n'
        f'    <p class="atlas-campaign__lede"><strong>{CAMPAIGN}</strong> Help map Europe\'s '
        "solar PV in OpenStreetMap.</p>\n"
        f'    <p class="atlas-campaign__cta">{CAMPAIGN_CTA}</p>\n'
        '  </div>\n'
        + meter + leads
        + '  <button class="atlas-tier-close" type="button" aria-label="Close this notice" '
        'title="Close" hidden>&times;</button>\n</div>')


def _href(stem: str) -> str:
    return f"../{stem}/"


def switcher(current: str) -> str:
    groups = []
    for tier, (label, desc) in TIERS.items():
        rows = [r for r in ATLASES if tier_of(r[2]) == tier]
        if rows:
            groups.append((label, desc, rows, tier))
    groups.append(("Regions", REGIONS_DESC, REGIONS, "region"))
    lines = ['<nav class="atlas-switch" aria-label="Choose a country atlas">',
             '  <label class="atlas-switch__label" for="atlas-country-select">'
             'Country atlas</label>',
             '  <select id="atlas-country-select" class="atlas-switch__select" '
             'data-atlas-navigate>']
    for label, desc, rows, _ in groups:
        lines.append(f'    <optgroup label="{htmlmod.escape(label)}" '
                     f'title="{htmlmod.escape(desc)}">')
        for stem, country, *_ in rows:
            selected = ' selected aria-current="page"' if stem == current else ""
            lines.append(f'      <option value="{_href(stem)}"{selected}>'
                         f'{htmlmod.escape(country)}</option>')
        lines.append("    </optgroup>")
    lines.append("  </select>")
    lines.append('  <noscript><div class="atlas-switch__fallback">')
    for label, desc, rows, tier in groups:
        lines.append(f'    <span class="atlas-switch__tier atlas-switch__tier--{tier}" '
                     f'title="{htmlmod.escape(desc)}">{htmlmod.escape(label)}</span>')
        for stem, country, *_ in rows:
            if stem == current:
                lines.append(f'    <span aria-current="page">{htmlmod.escape(country)}</span>')
            else:
                lines.append(f'    <a href="{_href(stem)}">{htmlmod.escape(country)}</a>')
    lines.append("  </div></noscript>")
    lines.append('  <a class="atlas-switch__about" href="../atlas-quality-levels/">'
                 'What the levels mean</a>')
    lines.append("</nav>")
    return "\n".join(lines)


def banner(tier: str, text: str, cta: str) -> str:
    """The Silver/Bronze banner: two short sentences, then one link. A reader can close it
    (owner, 2026-11-06); docs/assets/javascripts/atlas-banner.js shows the button and
    remembers the choice, so without scripts the button stays hidden."""
    return (f'<div class="atlas-tier-alert atlas-tier-alert--{tier}" role="note">\n'
            f"  <p>{text}</p>\n  <p>{cta}</p>\n"
            '  <button class="atlas-tier-close" type="button" aria-label="Close this notice" '
            'title="Close" hidden>&times;</button>\n</div>')


def page(stem: str, country: str, html: str, title: str | None) -> str:
    from earthpv import atlas

    tier = tier_of(html)
    title = title or f"{country} PV evidence atlas: verified and best estimate by 0.1-degree cell"
    # `fit`: embed-theme.js sizes the frame to the whole atlas, so the page scrolls as one
    # and the switcher and tier banner scroll away above the map (owner, 2026-11-06)
    # instead of staying pinned over an atlas scrolling inside a viewport-high frame.
    # Everything inside is raw HTML. Do not add `markdown`: md_in_html rewrites nested
    # select and meter markup, including breaking the campaign banner's closing tags.
    parts = ["---", f'title: "EarthPV: {country}"', "hide:", "  - navigation", "  - toc",
             "---", "", '<div class="page-full-bleed fit">', switcher(stem)]
    earned = earned_of(html)
    if earned == "gold" and tier == "silver" and not atlas.lead_rule_gaps(aoi_of(html)):
        # Gold's glint rule (atlas.glint_surveyed): not a reader's to do, so the usual link.
        if atlas.glint_surveyed(aoi_of(html))["met"]:
            raise SystemExit(f"{html}: its badge shows silver below the gold it earned, but "
                             "its config meets the glint rule; re-badge it first "
                             "(scripts/patch_atlas_leads.py)")
        parts.append(banner(tier, GLINT_WARNING, CTA["calibrate"]))
    elif earned != tier:
        gaps = tuple(atlas.lead_rule_gaps(aoi_of(html)))
        if not gaps:
            raise SystemExit(f"{html}: its badge shows {tier}, below the {earned} it earned, "
                             "but its config meets every lead rule; re-badge it first "
                             "(scripts/patch_atlas_leads.py)")
        small = SMALL_GAP.get(country, f"It earned {TIERS[earned][0]} on its calibration")
        text = LEADS_WARNING.format(small=small, needs=LEADS_NEED[gaps])
        # Only mapping is a reader's to do; a model retrain is not.
        cta = CTA["leads" if "leads_mapped" in gaps else "calibrate"]
        parts.append(banner(tier, text, cta))
    elif any(r[2] == html for r in REGIONS):
        parts.append(region_campaign(html))
    elif tier in WARNING:
        parts.append(banner(tier, TIER_NOTE.get(country, WARNING[tier]), CTA["calibrate"]))
    # `allow="fullscreen"`: the atlas map has a fullscreen button, which a frame without
    # the permission silently disables. The local-network ones let the "Open in JOSM"
    # button reach JOSM's Remote Control on 127.0.0.1 under Chrome's Local Network Access
    # (named `local-network-access` from Chrome 142, `loopback-network` from 145). A
    # same-origin frame inherits them anyway; named so the page still works if the atlas
    # is ever served from another origin.
    parts.append(f'<iframe src="../assets/interactive/{html}" title="{title}" '
                 'allow="fullscreen; local-network-access; loopback-network"></iframe>')
    parts.append("</div>")
    return "\n".join(parts) + "\n"


def nav_block() -> str:
    # The quality-levels page goes last: a section opens on its first page, and clicking
    # Countries must land on the top-tier country's map, not on the criteria.
    out = ["  - Countries:"]
    for tier, (label, _) in TIERS.items():
        rows = [r for r in ATLASES if tier_of(r[2]) == tier]
        if rows:          # mkdocs rejects a section with no pages
            out.append(f"      - {label}:")
            out += [f"          - {country}: {stem}.md" for stem, country, *_ in rows]
    out.append("      - Regions:")
    out += [f"          - {name}: {stem}.md" for stem, name, *_ in REGIONS]
    out.append("      - Quality levels: atlas-quality-levels.md")
    return "\n".join(out)


# --------------------------------------------------------------------------------------
# docs/atlas-quality-levels.md: every criterion, and the flywheel the levels follow
# --------------------------------------------------------------------------------------
# Each criterion: (name, what it means, where it is set). The levels add up: Silver needs
# all of Bronze, Gold all of Silver. Keep in step with atlas.derive_validation_score,
# atlas.leads_retrained, density.load_oversize_admission and the country-run rules in
# CLAUDE.md.
CRITERIA = {
    "bronze": [
        ("Model trained on the country's own map",
         "The segmentation model is fine-tuned on the country's own OpenStreetMap solar, and "
         "the shipped checkpoint is whichever of that local model and a general one finds "
         "more mapped installations in a held-out region chosen before training; a tie goes "
         "to the local model. Zambia, run before this rule, uses a general model.",
         "`scripts/pick_val_region.py`, `scripts/compare_local_vs_v5.py`"),
        ("Imagery over every populated cell",
         "A dry-season Sentinel-2 composite over every 0.1&deg; cell with at least 1,000 "
         "buildings, plus every cell holding mapped solar. Cells nobody imaged are hatched on the map, so "
         "bare land means imaged with nothing found.",
         "`earthpv compose`"),
        ("Hand-mapped solar counted once",
         "<em>Verified</em> is OpenStreetMap's own solar, clipped to the border and dissolved "
         "so a plant outline and the panels mapped inside it count once.",
         "`scripts/prepare_national_osm_solar.py`"),
        ("Model outlines priced by measured precision",
         "<em>Best</em> adds the model's outlines of about 400 m&sup2; and up, each weighted "
         "by the share of outlines of its size and placement that turned out to be real. "
         "Without a local recall reference this is a floor.",
         "`configs/calibration/<aoi>_candidate_precision.yaml`"),
        ("Very large outlines counted only once checked",
         "An outline above 100,000 m&sup2; (10 ha) is a blob: 10 m pixels merge everything "
         "bright and touching into one shape, so it is as often a sheet of false alarms as a "
         "solar park the map does not have yet. A blob counts towards capacity only once it "
         "is mapped in OpenStreetMap or a person has judged it solar on the Sentinel-2 "
         "imagery the model saw; until then it is an unchecked lead.",
         "`density.load_oversize_admission`, `scripts/oversize_review.py`"),
        ("Plausibility gate",
         "Before publication each region's ground-mount to rooftop ratio and its "
         "single-cell concentration are checked; a failure is looked at and stated on the "
         "page.",
         "`earthpv check-density`"),
        ("Mapping leads drawn up",
         "The model's outlines more than 100 m from any solar installation in "
         "OpenStreetMap. Mappers are offered only those a person has judged solar on the "
         "country's review pages, in one file, largest first; an outline judged not solar "
         "is dropped. Leads under 1,000 m&sup2; on ground steeper "
         "than 15&deg; are left out (shaded slopes and cliff edges read like panels); "
         "larger ones on steep ground stay, marked <code>steep_review</code>, because a "
         "solar farm can stand on a mountainside, unless the ground is steeper than 30&deg;, "
         "where a lead of any size is left out. France's audited lead release predates "
         "this rule.",
         "`scripts/release_leads.py`"),
    ],
    "silver": [
        ("Local ground truth",
         "The model's precision table is fitted against the country's own mapped "
         "installations as a recall reference, or the country has calibration areas in use "
         "where every visible panel is mapped (Rule 1).",
         "`atlas.derive_validation_score`"),
        ("Leads mapped to localize the model",
         "The mapping flywheel has turned at least once: people have checked a third of a "
         "lead file's leads of 1 ha and up, largest first, reviewing them in JOSM and "
         "mapping the real installations into OpenStreetMap, and a third of its very large "
         "outlines, judged on Sentinel-2 or mapped; and the localized segmentation model has "
         "been trained again on the country's OpenStreetMap solar, now holding that mapping. "
         "Until this is recorded the atlas shows Bronze, whatever its calibration earns.",
         "`validation.retrained_on_leads` in `configs/atlas/<aoi>.yaml`"),
    ],
    "gold": [
        ("Installations below 400 m&sup2; calibrated",
         "An estimate below the 400 m&sup2; floor, where 10 m pixels cannot outline an "
         "array: the rooftop classifier priced by a coverage ratio fitted on calibration "
         "areas mapped panel by panel, its interval from resampling those areas, or a "
         "legally complete national register.",
         "`roofclf`, `sub400_capacity.py`"),
        ("The small-installation estimate holds up",
         "That estimate survives the check against its own ground truth: leaving each "
         "mapped area out in turn, or the register's municipal totals.",
         "owner judgement, `validation.score`"),
        ("The rooftop classifier checked by people",
         "A person has checked the classifier's results on the national scoring behind the "
         "page, in two ways. <em>Random validation:</em> cells drawn at random from the whole "
         "country, away from the calibration areas, are reviewed on imagery and the real and "
         "false detections logged, because calibration areas are chosen on purpose and a "
         "classifier that does well there may not do well elsewhere. <em>Point data "
         "inspection:</em> the classifier's score for every building, exported as points, is "
         "looked through on a map for where it fires and where it stays silent. Until both "
         "are recorded the atlas shows Silver.",
         "`scripts/tile_roofclf_detections_geojson.py`, "
         "`results/roofclf_random_validation_log.csv`, `scripts/export_roofclf_points.py`; "
         "owner judgement, `validation.score`"),
        ("Solar glint measured on the large installations",
         "Sentinel-2 catches the sun's reflection off a panel on the few dates when sun, panel "
         "and satellite line up: a check from space that is independent of the model and of "
         "the mappers, and the only one that measures how the panels are tilted and turned. A "
         "glint survey has read at least ten clear scenes over a census or a random draw of "
         "the installations of 1 ha and more mapped in OpenStreetMap, which carry most of the "
         "capacity: at least a third of them, never fewer than 100 (all of them where a "
         "country has fewer), and 1,000 where a third would be more. Whether a panel pose "
         "then fits depends on latitude, season and tilt, so it is reported, not required. "
         "Until this is recorded the atlas shows Silver.",
         "`scripts/glint_pose_survey.py`, `scripts/glint_coverage.py`; "
         "`validation.glint_survey` in `configs/atlas/<aoi>.yaml`"),
    ],
}
# The flywheel figure's alt text, as docs/how-it-works.md carries it (build_docs_figures.py
# draws the figure).
FLYWHEEL_ALT = (
    "The mapping flywheel: six numbered stations run clockwise round a ring with the "
    "OpenStreetMap logo at the hub. 1, detect from space with each country's TerraMind model "
    "and the small-installation classifiers. 2, publish the evidence atlas with mapping leads"
    " and areas to map. 3, people check the leads, judging the largest on review pages and "
    "mapping the real ones. 4, people map "
    "calibration areas completely. 5, people investigate local datasets such as registers and"
    " official statistics. 6, retrain the model and recalibrate on what was mapped. Arrows "
    "from stations 3 and 4 carry mapped panels into OpenStreetMap, and arrows out of it carry"
    " them to the atlas as counted capacity and to retraining as labels. A dashed frame round"
    " the whole wheel marks an LLM assistant that helps at every station but never edits "
    "OpenStreetMap, declares an area complete or signs off a number."
)


def quality_page() -> str:
    # The owner removed the per-country standings table, the judgements and the code line
    # from the published page (67820b5, 2026-11-01): it lists the criteria only.
    out = ["---", 'title: "EarthPV: quality levels"', "---", "",
           "# Quality levels: Gold, Silver and Bronze", "",
           "Every country atlas carries a calibration badge in its corner: **Gold**, "
           "**Silver** or **Bronze**. It says how far the atlas's figures have been checked, "
           "against installations mapped by hand and by people looking at what the model "
           "found, not how much solar a country has. The levels add up: Silver needs everything Bronze asks for, and Gold "
           "everything Silver asks for. A country shows the highest level whose every "
           "criterion it meets.", "",
           "Near its end, below the panel orientation, every atlas also carries a checklist, "
           "*What has been checked so "
           "far, and what is still open*: each step below and the two reviews, marked "
           "done, under way or not yet, with the numbers behind it and the level that needs "
           "it. It is read from the country's records (review verdicts, declarations, the "
           "checks the pipeline ran) and refreshed whenever the page is patched, so it can be "
           "ahead of the badge: a step done but not yet recorded shows as under way.", ""]
    heads = {"bronze": "Bronze: every published atlas",
             "silver": "Silver: Bronze, plus local ground truth and leads mapped to "
                       "localize the model",
             "gold": "Gold: Silver, plus installations below 400 m&sup2; checked by people, "
                     "and glint measured from space"}
    for tier in ("bronze", "silver", "gold"):
        out += [f"## {heads[tier]}", "", "| Criterion | What it means | Where it is set |",
                "| --- | --- | --- |"]
        out += [f"| **{n}** | {w} | {where} |" for n, w, where in CRITERIA[tier]]
        out.append("")
    # Verdicts rest on imagery EarthPV may use for them (owner, 2026-11-20; 7705a24 wrote
    # this section into the page, here it is the generator's own).
    out += ["## When a lead counts as checked", "",
            "A lead is checked when a person has looked at it and either mapped the "
            "installation in OpenStreetMap or found it not solar. **A check EarthPV uses rests "
            "on imagery it may use for that**: the Sentinel-2 imagery the model saw, free "
            "Copernicus data, or the high-resolution imagery of an OpenStreetMap editor used "
            "for what its licence allows, tracing into OpenStreetMap, so that what EarthPV "
            "takes from it is the mapped installation. Since 20 November 2026 no verdict on "
            "EarthPV's own figures is drawn from Google, Bing, Esri or Mapbox imagery; the "
            "rooftop classifier's random-cell check under Gold still shows Esri and Mapbox and "
            "has yet to move to imagery or mapping that allows it.", "",
            "- **The large installations, 1 to 10 ha**, are reviewed in "
            "[JOSM](contribute/review.md#the-large-installation-review-review-in-josm-while-mapping)"
            " while mapping: the real ones are mapped into OpenStreetMap and from then on count "
            "from the map at their real shape; a lead with no solar is marked so it leaves the "
            "review, and keeps the share its size class turns out real. Rooftop leads in towns "
            "and leads beside roads deserve the same look as the rest: dark asphalt junctions "
            "and shadows are the model's commonest false alarms. Leads marked "
            "<code>steep_review</code> need a look at the terrain as well.",
            "- **The very large outlines, above 10 ha**, are judged on the country's "
            "[solar farm review](contribute/review.md#the-solar-farm-review-judge-on-sentinel-2),"
            " three Sentinel-2 pictures of the imagery the model saw, which also shows a park "
            "built after any high-resolution capture. One judged not solar is dropped from the "
            "lead files; one judged solar moves to the country's confirmed-lead file, the only "
            "lead file mappers are offered, and is mapped from there: map the panels or the "
            "park's outline, never the blob. What 10 m pixels cannot settle is left unsure, or "
            "mapped.", "",
            "Verdicts given on the review pages before 20 November 2026, which showed Esri "
            "World Imagery beside Sentinel-2, stand as they were given; the checklist on each "
            "atlas names them as given on the earlier review page. The "
            "[lead mapping guide](contribute/leads.md) walks through mapping in JOSM.", "",
            "## How much to check: a third of the large leads", "",
            "Only the leads of 1 ha and up count, and the very large outlines above 10 ha: "
            "they are the outlines of the two reviews, the large ones reviewed in JOSM and the "
            "very large ones judged on Sentinel-2. Smaller leads reach neither, so they are "
            "not counted. Checking "
            "everything does not pay: where people worked through a whole ranked lead file, "
            "the top third held more than two thirds of the leads they went on to map in "
            "Pakistan (385 of v3's 4,435 leads of July 2026) and nearly nine in ten in Yemen "
            "(246 of 2,259 in a week of October 2026), and below it only 2 to 4% of leads "
            "were real. So a third of the large leads and a third of the very large outlines, "
            "largest first, checked and the real ones mapped, is what a retrain needs. "
            "A maintainer records it as "
            "`validation.retrained_on_leads`, naming the lead file, the shares checked and "
            "the model trained on the result. It needs doing once: it does not lapse when a "
            "new lead file is made.", "",
            "## The levels follow the mapping flywheel", "",
            f"![{FLYWHEEL_ALT}](assets/figures/osm_ai_flywheel.svg#only-light)",
            f"![{FLYWHEEL_ALT}](assets/figures/osm_ai_flywheel.dark.svg#only-dark)", "",
            "The levels say how far a country has come round the "
            "[mapping flywheel](how-it-works.md#workflow), the loop in which the model and "
            "the people mapping solar in OpenStreetMap improve each other's work.", "",
            "- **Bronze: the wheel is set up.** A model trained on the country's own "
            "OpenStreetMap solar detects arrays from space (station 1), and the atlas is "
            "published with its mapping leads and the areas to map (station 2).",
            "- **Silver: the wheel has turned once.** People check a third of the large leads, "
            "reviewing them in JOSM and mapping the real installations, the very largest "
            "judged on Sentinel-2 (station 3), and the model is retrained on what they mapped "
            "(station 6), so its next leads come from a model that has learned the country's "
            "own false alarms and missed arrays. The figures are checked against local "
            "ground truth: mapped installations, complete calibration areas (station 4) or a "
            "register (station 5).",
            "- **Gold: the wheel reaches below the floor.** Installations under 400 m&sup2; "
            "are too small for the model to outline, so no lead finds them. Calibration areas "
            "mapped panel by panel (station 4), or a legally complete register (station 5), "
            "are what the small-installation estimate is fitted on and checked against. People "
            "then check the rooftop classifier's results directly, on cells drawn at random and "
            "on its score for every building, and solar glint, caught from space, corroborates "
            "the large installations and measures how their panels are mounted.", "",
            "Each further turn adds labels the model learns from and areas the estimates are "
            "fitted on, so a country moves up by being mapped. The first turn counts for good.",
            ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--nav", action="store_true", help="print the mkdocs.yml nav block")
    a = ap.parse_args()
    import os
    os.chdir(REPO)
    for row in ATLASES + REGIONS:
        (DOCS / f"{row[0]}.md").write_text(page(*row))
    (DOCS / "atlas-quality-levels.md").write_text(quality_page())
    print(f"wrote {len(ATLASES)} atlas pages, {len(REGIONS)} region pages and "
          "atlas-quality-levels.md")
    # The Electrify Earth globe at the site root is drawn from these same atlases.
    import build_landing_page

    build_landing_page.write()
    if a.nav:
        print(nav_block())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

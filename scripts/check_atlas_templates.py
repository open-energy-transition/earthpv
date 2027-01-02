"""Fail if an atlas template loses a feature, or gains a placeholder nothing substitutes.

Both failures are silent without this. A template that drops `__VALIDATION_BADGE__` simply
stops showing the calibration stamp on every atlas built afterwards, and nobody notices
until someone looks at a page. A template that GAINS a placeholder the builder does not
provide ships the literal `__NAME__` to readers. `atlas._assert_no_placeholders` catches the
second at build time, which is too late for a country whose atlas is rebuilt monthly; this
catches both in CI.

    pixi run python scripts/check_atlas_templates.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TPL = ROOT / "src" / "earthpv" / "templates"
ATLAS = ROOT / "src" / "earthpv" / "atlas.py"

# What each SHIPPING template must carry. Anything absent here is not checked, so a
# template that is not published does not have to grow features it has no use for.
REQUIRED = {
    "pv_evidence_atlas.html": [
        ("__VALIDATION_BADGE__", "the calibration score stamp"),
        ("__DOWNLOAD_SECTION__", "the per-cell CSV and GeoParquet downloads"),
        ("comp-sizes", "the installation-size bands under the composition bar"),
        ("__COMPOSITION_NOTE__", "the per-country composition sentence"),
        ('id="pv"', "the embedded per-cell data the downloads are built from"),
        ("__LAYERS_JSON__", "the per-country extra map layers (configs/atlas/<aoi>.yaml)"),
        ("__SMALL_ROOF_JSON__", "how the rooftop estimate below 400 m2 is made, so the page "
                                "names it (configs/atlas/<aoi>.yaml `small_rooftop`)"),
        ('class="dlbar"', "the PNG/SVG/CSV download buttons on each figure"),
        ("__AOI_KEY__", "the key the page fetches its published calibration areas by"),
        ("calib-hit", "the click target that opens a calibration area in JOSM or iD"),
        ("farm-dot", "the farm calibration area's own (green) marker, apart from building areas"),
        ('id="references"', "the comparison with official and published figures and Ember imports"),
        ("__QUALITY_HTML__", "the quality checklist: what has been checked and what is open"),
        ("SHOW_CAP_UNC", "the switch that keeps the Capacity and Uncertainty pair off the page "
                         "until the owner signs it off (check_cap_unc_switch)"),
        ('class="title-link"', "the titles that link to their own part of the page, to share "
                               "(check_title_links)"),
    ],
    "pv_growth_evidence_atlas.html": [
        ("__VALIDATION_BADGE__", "the calibration score stamp"),
        ("__DOWNLOAD_SECTION__", "the per-cell downloads"),
    ],
    "pv_atlas.html": [
        ("__VALIDATION_BADGE__", "the calibration score stamp"),
        ("__DOWNLOAD_SECTION__", "the per-cell downloads"),
    ],
}


def provided_keys(src: str) -> dict[str, set[str]]:
    """Placeholder keys each builder substitutes, keyed by the template constant it reads."""
    out: dict[str, set[str]] = {}
    lines = src.split("\n")
    for i, line in enumerate(lines):
        m = re.search(r"html = (\w+)\.read_text\(\)", line)
        if not m:
            continue
        const = m.group(1)
        keys = set()
        for l in lines[i:i + 200]:
            keys.update(re.findall(r'"(__[A-Z0-9_]+__)"\s*:', l))
            if re.match(r"^\s{4}\w", l) and "html" not in l and keys:
                break
        out.setdefault(const, set()).update(keys)
    return out


def const_for(template: str, src: str) -> str | None:
    m = re.search(r'(\w+TEMPLATE)\s*=\s*Path\(__file__\).*?"' + re.escape(template) + '"', src)
    return m.group(1) if m else None



# Every AOI whose atlas is published, and the display name a reader would recognise it by.
# A country's page must not name another country in its own prose -- the failure this check
# exists for shipped Pakistan's NEPRA corroboration on the German, French and Zambian
# atlases for weeks, and nothing in the build noticed.
PUBLISHED = {
    "pakistan_evidence_atlas.html": ("pakistan", "Pakistan"),
    "germany_pv_evidence_atlas.html": ("germany", "Germany"),
    "france_pv_evidence_atlas.html": ("france", "France"),
    "zambia_pv_evidence_atlas.html": ("zambia", "Zambia"),
    # Nigeria was published 2026-09-23 without an entry here, which left its page
    # unguarded; Vietnam and India are registered before their pages exist (a missing
    # page is skipped, so this is safe to land first).
    "nigeria_pv_evidence_atlas.html": ("nigeria", "Nigeria"),
    "vietnam_pv_evidence_atlas.html": ("vietnam", "Vietnam"),
    "india_pv_evidence_atlas.html": ("india", "India"),
    # The 2026-10-10 run, registered before the pages exist like Vietnam and India.
    "morocco_pv_evidence_atlas.html": ("morocco", "Morocco"),
    "egypt_pv_evidence_atlas.html": ("egypt", "Egypt"),
    "yemen_pv_evidence_atlas.html": ("yemen", "Yemen"),
    "south_africa_pv_evidence_atlas.html": ("south_africa", "South Africa"),
    # 2026-10-19, registered before its page exists.
    "poland_pv_evidence_atlas.html": ("poland", "Poland"),
    "namibia_pv_evidence_atlas.html": ("namibia", "Namibia"),
    "turkiye_pv_evidence_atlas.html": ("turkiye", "Turkey"),
    "spain_pv_evidence_atlas.html": ("spain", "Spain"),
    "belgium_pv_evidence_atlas.html": ("belgium", "Belgium"),
    "portugal_pv_evidence_atlas.html": ("portugal", "Portugal"),
    "netherlands_pv_evidence_atlas.html": ("netherlands", "Netherlands"),
    "luxembourg_pv_evidence_atlas.html": ("luxembourg", "Luxembourg"),
    "italy_pv_evidence_atlas.html": ("italy", "Italy"),
    "denmark_pv_evidence_atlas.html": ("denmark", "Denmark"),
    "texas_pv_evidence_atlas.html": ("texas", "Texas"),
    "california_pv_evidence_atlas.html": ("california", "California"),
    "sweden_pv_evidence_atlas.html": ("sweden", "Sweden"),
    "mexico_pv_evidence_atlas.html": ("mexico", "Mexico"),
    "chile_pv_evidence_atlas.html": ("chile", "Chile"),
    "australia_pv_evidence_atlas.html": ("australia", "Australia"),
    "indonesia_pv_evidence_atlas.html": ("indonesia", "Indonesia"),
    "austria_pv_evidence_atlas.html": ("austria", "Austria"),
    "croatia_pv_evidence_atlas.html": ("croatia", "Croatia"),
    "czechia_pv_evidence_atlas.html": ("czechia", "Czechia"),
    "greece_pv_evidence_atlas.html": ("greece", "Greece"),
    "hungary_pv_evidence_atlas.html": ("hungary", "Hungary"),
    "slovakia_pv_evidence_atlas.html": ("slovakia", "Slovakia"),
    "slovenia_pv_evidence_atlas.html": ("slovenia", "Slovenia"),
    "switzerland_pv_evidence_atlas.html": ("switzerland", "Switzerland"),
    "united_kingdom_pv_evidence_atlas.html": ("united_kingdom", "United Kingdom"),
    "estonia_pv_evidence_atlas.html": ("estonia", "Estonia"),
    "latvia_pv_evidence_atlas.html": ("latvia", "Latvia"),
    "lithuania_pv_evidence_atlas.html": ("lithuania", "Lithuania"),
    "bulgaria_pv_evidence_atlas.html": ("bulgaria", "Bulgaria"),
    "finland_pv_evidence_atlas.html": ("finland", "Finland"),
    "norway_pv_evidence_atlas.html": ("norway", "Norway"),
    "ireland_pv_evidence_atlas.html": ("ireland", "Ireland"),
    "romania_pv_evidence_atlas.html": ("romania", "Romania"),
    "serbia_pv_evidence_atlas.html": ("serbia", "Serbia"),
    "bosnia_herzegovina_pv_evidence_atlas.html": ("bosnia_herzegovina", "Bosnia and Herzegovina"),
    "north_macedonia_pv_evidence_atlas.html": ("north_macedonia", "North Macedonia"),
    "japan_pv_evidence_atlas.html": ("japan", "Japan"),
    "florida_pv_evidence_atlas.html": ("florida", "Florida"),
    "oregon_pv_evidence_atlas.html": ("oregon", "Oregon"),
    "washington_pv_evidence_atlas.html": ("washington", "Washington"),
    "canada_pv_evidence_atlas.html": ("canada", "Canada"),
    "shandong_pv_evidence_atlas.html": ("shandong", "Shandong"),
    "jiangsu_pv_evidence_atlas.html": ("jiangsu", "Jiangsu"),
    "albania_pv_evidence_atlas.html": ("albania", "Albania"),
    "montenegro_pv_evidence_atlas.html": ("montenegro", "Montenegro"),
    "moldova_pv_evidence_atlas.html": ("moldova", "Moldova"),
    "kosovo_pv_evidence_atlas.html": ("kosovo", "Kosovo"),
    "tunisia_pv_evidence_atlas.html": ("tunisia", "Tunisia"),
    "argentina_pv_evidence_atlas.html": ("argentina", "Argentina"),
    "singapore_pv_evidence_atlas.html": ("singapore", "Singapore"),
    "philippines_pv_evidence_atlas.html": ("philippines", "Philippines"),
    "myanmar_pv_evidence_atlas.html": ("myanmar", "Myanmar"),
    "laos_pv_evidence_atlas.html": ("laos", "Laos"),
    "cambodia_pv_evidence_atlas.html": ("cambodia", "Cambodia"),
    "brunei_pv_evidence_atlas.html": ("brunei", "Brunei"),
    "malaysia_pv_evidence_atlas.html": ("malaysia", "Malaysia"),
    "ukraine_pv_evidence_atlas.html": ("ukraine", "Ukraine"),
}
# Not listed, on purpose: europe_pv_evidence_atlas.html (EuropePV, scripts/europepv_page.py;
# build_atlas_pages.REGIONS) joins the country atlases, so it names each of them by design.
# The checks of every published page below (the Capacity switch, title links) still hold it.


def _visible_text(html: str) -> str:
    """Body text only: scripts, styles and comments carry cross-country references on
    purpose (a JS comment explaining a label-collision fix cites Lahore and Karachi) and
    are not what a reader sees."""
    out = re.sub(r"(?s)<script.*?</script>", " ", html)
    out = re.sub(r"(?s)<style.*?</style>", " ", out)
    out = re.sub(r"(?s)<!--.*?-->", " ", out)
    return out


def check_published_atlases(problems: list[str]) -> None:
    """No published atlas may name another country, or link another country's pages.

    A country's OWN `configs/atlas/<aoi>.yaml` is exempt: Germany's page compares its
    municipal error to Pakistan's on purpose, and France's explains why the classifier
    that carries Pakistan's estimate does not carry its own. That is a deliberate,
    reviewed comparison written for that page. What this checks is the text the BUILDER
    emits, which is the same strings for every country and therefore must name none.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from earthpv import atlas_config

    pub = ROOT / "docs" / "assets" / "interactive"
    others = {name: [o for k, (_, o) in PUBLISHED.items() if k != name]
              for name in PUBLISHED}
    for name, (aoi, _) in PUBLISHED.items():
        path = pub / name
        if not path.exists():
            continue                      # not every AOI is published in every checkout
        html = path.read_text()
        text = _visible_text(html)
        cfg = atlas_config.load(aoi, ROOT / "configs" / "atlas")
        for supplied in (cfg.ground_truth, cfg.corroboration, *cfg.caveats):
            text = text.replace(supplied, " ")
        for other in others[name]:
            if other in text:
                problems.append(
                    f"{name}: its visible text names {other}, which is another country's "
                    f"atlas. Country-specific prose belongs in configs/atlas/{aoi}.yaml.")
        # a link to another country's page is just as wrong, and survives in raw HTML
        for link_aoi in (a for k, (a, _) in PUBLISHED.items() if a != aoi):
            if f'href="{link_aoi}_' in html:
                problems.append(f"{name}: links to a {link_aoi} page "
                                f"(set `composition_page` in configs/atlas/{aoi}.yaml)")


CAP_UNC = re.compile(r"const SHOW_CAP_UNC = (true|false);")


def check_cap_unc_switch(problems: list[str]) -> None:
    """Every published evidence atlas shows Capacity and Uncertainty exactly when the template does.

    The owner took the pair off the pages on 2026-11-25 until it is reworked. A page built
    from a template older than the switch (a checkout behind origin, a sync source made before
    it) draws the pair unconditionally, so it is held here to the template's value, and the
    fix is `scripts/retemplate_atlas.py` on that page.
    """
    m = CAP_UNC.search((TPL / "pv_evidence_atlas.html").read_text())
    if not m:
        problems.append("pv_evidence_atlas.html: no `const SHOW_CAP_UNC = true|false;` line")
        return
    want = m.group(1)
    for path in sorted((ROOT / "docs" / "assets" / "interactive").glob("*evidence_atlas.html")):
        html = path.read_text()
        got = CAP_UNC.search(html)
        if got is None or 'id="capUnc"' not in html:
            problems.append(f"{path.name}: built from a template without the Capacity and "
                            f"Uncertainty switch, so it shows both charts; re-template it "
                            f"(scripts/retemplate_atlas.py)")
        elif got.group(1) != want:
            problems.append(f"{path.name}: SHOW_CAP_UNC is {got.group(1)}, the template's is "
                            f"{want}; re-template it (scripts/retemplate_atlas.py)")


def check_title_links(problems: list[str]) -> None:
    """Every published evidence atlas links its titles to their own part of the page.

    A shared link to one part of an atlas (atlas-germany/#quality; owner, 2026-12-11) opens
    the page at its top on a page without the anchors, with nothing to say why. A page built
    from an older template (a checkout behind origin, a sync source made before the links)
    lacks them; `scripts/patch_atlas_anchors.py` adds them.
    """
    for path in sorted((ROOT / "docs" / "assets" / "interactive").glob("*evidence_atlas.html")):
        if 'class="title-link"' not in path.read_text():
            problems.append(f"{path.name}: its titles are not links to their own part of the "
                            f"page; run scripts/patch_atlas_anchors.py on it")


def check_atlas_configs(problems: list[str]) -> None:
    """Every configs/atlas/*.yaml parses, and none of its prose was mangled by wrapping.

    A YAML folded scalar (`>-`) joins its lines with a space, so a line break placed mid
    word -- which `textwrap` will happily do on a hyphen -- ships as "recent- enough" to
    every reader of that page.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from earthpv import atlas_config

    for path in sorted((ROOT / "configs" / "atlas").glob("*.yaml")):
        try:
            cfg = atlas_config.load(path.stem, ROOT / "configs" / "atlas")
        except Exception as exc:                            # noqa: BLE001 - report, don't raise
            problems.append(f"configs/atlas/{path.name}: {exc}")
            continue
        prose = [cfg.ground_truth, cfg.corroboration, *cfg.caveats]
        for text in prose:
            m = re.search(r"[a-z]- [a-z]", text)
            if m:
                problems.append(
                    f"configs/atlas/{path.name}: a word is split across a folded line "
                    f"(...{text[max(0, m.start() - 30):m.end() + 30]}...)")


def check_calibration_areas(problems: list[str]) -> None:
    """The published boundary files the atlas's editor buttons load are complete and safe.

    They are committed output of `scripts/publish_calibration_areas.py`, which CI cannot
    re-run (data/ is gitignored), so a config box added without re-publishing would give
    a calibration area whose JOSM button imports nothing. Each file must also be one
    polygon carrying `do_not_upload`, the tag a mapper sees in JOSM on the boundary layer.
    """
    sys.path.insert(0, str(ROOT / "src"))
    import json

    from earthpv import atlas_config

    out = ROOT / "docs" / "assets" / "labels" / "calibration_areas"
    for path in sorted((ROOT / "configs" / "atlas").glob("*.yaml")):
        aoi = path.stem
        if atlas_config.load(aoi, ROOT / "configs" / "atlas").publish_cells_only:
            # Owner rule (2026-12-17, Ukraine): no calibration areas are published for a
            # cells-only country, so no index file is expected.
            continue
        index = out / f"{aoi}.geojson"
        if not index.exists():
            problems.append(f"{index.relative_to(ROOT)} is missing; run `pixi run calib-publish`")
            continue
        feats = json.loads(index.read_text()).get("features", [])
        ids = {f["properties"]["id"] for f in feats}
        listed = {f["properties"]["id"] for f in feats if f["properties"].get("kind") == "calibration"}
        cfg = atlas_config.load(aoi, ROOT / "configs" / "atlas")
        for box in cfg.calibration_boxes:
            if box["stem"] not in listed:
                problems.append(f"{index.relative_to(ROOT)}: no published boundary for configured box "
                                f"{box['stem']!r}; run `pixi run calib-publish`")
        files = {p.stem for p in (out / aoi).glob("*.geojson")} if (out / aoi).is_dir() else set()
        for stem in sorted(files ^ ids):
            problems.append(f"calibration_areas/{aoi}: {stem!r} is in only one of the index and the "
                            "per-area files; run `pixi run calib-publish`")
        for stem in sorted(files & ids):
            one = json.loads((out / aoi / f"{stem}.geojson").read_text()).get("features", [])
            ok = (len(one) == 1 and one[0]["geometry"]["type"] in ("Polygon", "MultiPolygon")
                  and one[0]["properties"].get("do_not_upload") and one[0]["properties"]["id"] == stem)
            if not ok:
                problems.append(f"calibration_areas/{aoi}/{stem}.geojson: must be exactly one polygon "
                                "with its own id and a do_not_upload property")


def main() -> int:
    src = ATLAS.read_text()
    provided = provided_keys(src)
    problems: list[str] = []

    for name, wants in REQUIRED.items():
        path = TPL / name
        if not path.exists():
            problems.append(f"{name}: template is missing entirely")
            continue
        text = path.read_text()
        for token, why in wants:
            if token not in text:
                problems.append(f"{name}: lost {token} ({why})")

    # every placeholder a template uses must be substituted by the builder that reads it
    for path in sorted(TPL.glob("*.html")):
        tokens = set(re.findall(r"__[A-Z0-9_]+__", path.read_text()))
        if not tokens:
            continue
        const = const_for(path.name, src)
        if const is None:
            continue                      # template not wired to a builder; nothing to check
        have = provided.get(const, set())
        for t in sorted(tokens - have):
            problems.append(
                f"{path.name}: uses {t} but {const}'s builder never substitutes it, so the "
                f"literal text would ship to readers")

    check_atlas_configs(problems)
    check_published_atlases(problems)
    check_cap_unc_switch(problems)
    check_title_links(problems)
    check_calibration_areas(problems)

    if problems:
        print("Atlas template check FAILED:")
        for p in problems:
            print(f"  - {p}")
        return 1
    n_cfg = len(list((ROOT / "configs" / "atlas").glob("*.yaml")))
    n_pub = sum(1 for n in PUBLISHED if (ROOT / "docs/assets/interactive" / n).exists())
    print(f"atlas templates: {len(REQUIRED)} checked, all features present and every "
          f"placeholder substituted; {n_cfg} AOI configs valid; {n_pub} published atlases "
          f"carry no other country's text")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Every results page quotes the figures its atlas publishes.

`docs/results/<country>.md` is written by hand and the atlas is rebuilt by a script, so a
rebuild can leave the page behind (Indonesia's quoted the first atlas for weeks after the
2026-11-27 rebuild). This reads the headline table of each page and the totals embedded in
`docs/assets/interactive/<country>_pv_evidence_atlas.html`, both tracked, and compares
Verified, Best and their 90% ranges within the rounding the page prints.

It reads the other figures the country pages have in common too (generation, rooftop and
ground, cells, features, leads, imagery date), the globe's, and those in the description of the
atlas picture on the README and the overview, which only a screen reader reads aloud. It says
nothing about whether a figure is right, only that the two agree.

Run with `python tests/test_results_pages.py` (standard library only; also collected by
pytest, which is not a declared dependency).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = '<script id="pv" type="application/json">'
# Pages whose headline is a sentence: the atlas they quote, and the sentence, with a group per
# figure. A reworded sentence fails here on purpose: update its pattern with it.
N = r"(\d[\d,]*(?:\.\d+)?)"
IN_PROSE = {
    "capacity": ("pakistan_evidence_atlas", {
        "mwp_best": rf"\*\*Best estimate: {N} MWp\*\* \(90% range {N} &ndash; {N}",
        "mwp_verified": rf"^Verified, the internal floor, [^:]*: {N}\s+MWp "
                        rf"\(90% range {N} to {N}\)"}),
    "france": ("france_pv_evidence_atlas", {
        "mwp_verified": rf"^National, [^*]*\*\*Verified {N} MWp \(90% {N}-{N}\)",
        "mwp_best": rf", Best\s+estimate {N} MWp \(90% {N}-{N}\)\*\*"}),
    "germany": ("germany_pv_evidence_atlas", {
        "mwp_verified": rf"The evidence atlas reports Verified {N} MWp and Best",
        "mwp_best": rf"The evidence atlas reports Verified [\d,.]+ MWp and Best {N} MWp"}),
}
NO_ATLAS = {"capacity-by-size", "growth", "gujarat", "leads", "pv-pose"}


def atlas_totals(name: str) -> dict:
    text = (ROOT / "docs" / "assets" / "interactive" / f"{name}.html").read_text(encoding="utf-8")
    return json.JSONDecoder().raw_decode(text, text.index(DATA) + len(DATA))[0]["totals"]


def quoted(text: str, name: str) -> list[str]:
    """The numbers of the headline table's `name` row, as printed: figure, low, high."""
    row = re.search(rf"^\|[^|\n]*\b{name}\b[^|\n]*\|(.+)\|\s*$", text, re.MULTILINE)
    return re.findall(r"\d[\d,]*(?:\.\d+)?", row.group(1).replace("90%", "")) if row else []


def agrees(printed: str, value: float) -> bool:
    """Within half of the last printed digit, and a little because the atlas rounds too."""
    decimals = len(printed.partition(".")[2])
    return abs(float(printed.replace(",", "")) - value) <= 0.55 * 10 ** -decimals


def table_mismatches(text: str, totals: dict) -> list[str]:
    found = []
    for name, key in (("Verified", "mwp_verified"), ("Best", "mwp_best")):
        page, atlas = quoted(text, name)[:3], [totals[key], *totals[f"{key}_ci"]]
        if len(page) != 3:
            found.append(f"the headline table's {name} row has no figure with its 90% range")
        elif not all(map(agrees, page, atlas)):
            found.append(f"{name} {page}, atlas {[round(v, 1) for v in atlas]}")
    return found


def prose_mismatches(text: str, totals: dict, sentences: dict[str, str]) -> list[str]:
    found = []
    for key, pattern in sentences.items():
        said = re.search(pattern, text, re.MULTILINE)
        atlas = [totals[key], *totals[f"{key}_ci"]]
        if said is None:
            found.append(f"the sentence quoting {key} is not where it was")
        elif not all(map(agrees, said.groups(), atlas)):
            found.append(f"{key} {list(said.groups())}, atlas {[round(v, 1) for v in atlas]}")
    return found


def test_every_results_page_quotes_its_atlas():
    wrong, checked = [], 0
    for page in sorted((ROOT / "docs" / "results").glob("*.md")):
        if page.stem in NO_ATLAS:
            continue
        text, checked = page.read_text(encoding="utf-8"), checked + 1
        if page.stem in IN_PROSE:
            atlas, sentences = IN_PROSE[page.stem]
            found = prose_mismatches(text, atlas_totals(atlas), sentences)
        else:
            found = table_mismatches(
                text, atlas_totals(page.stem.replace("-", "_") + "_pv_evidence_atlas"))
        wrong += [f"{page.stem}: {m}" for m in found]
    assert checked, "no results page found"
    assert not wrong, "\n  " + "\n  ".join(wrong)


def common_figures(totals: dict, polygons: dict) -> dict[str, tuple[str, list]]:
    """What the country pages say in the same words: a pattern, and the atlas's own values."""
    leads, power = totals.get("leads") or {}, totals.get("generation") or {}
    yearly = [power.get("gwh", 0), *power.get("gwh_ci", [0, 0])]
    each = power.get("kwh_per_kwp")
    row = rf"\| Generation \| {N} %s/yr from Best \(90%% {N} to {N}\), {N} kWh/kWp"
    return {
        "generation, TWh": (row % "TWh", [*(v / 1000 for v in yearly), each]),
        "generation, GWh": (row % "GWh", [*yearly, each]),
        "rooftop and ground": ((rf"Best is\s+{N}\s+MWp\s+rooftop[^.]{{0,90}}?"
                               rf"and\s+{N}\s+MWp\s+ground"),
                               [totals["mwp_roof"], totals["mwp_ground"]]),
        "imaged cells": (rf"\| Grid \| {N} imaged cells of 0\.1&deg;[^|]*?of the {N} that cover",
                         [totals.get("n_cells_processed"), totals.get("n_cells_country")]),
        "mapped features": (rf"\*\*Verified\*\* is\s+{N}\s+OpenStreetMap\s+features",
                            [totals.get("osm_n")]),
        "leads": (rf"\*\*Mapping leads\*\*: {N}\s+leads(?:\s+and\s+{N}\s+blobs)?",
                  [leads.get("n"), (leads.get("blobs") or {}).get("n", 0)]),
        "polygon file": (rf"polygons\s+file\s+\({N}\s+model\s+outlines\s+and\s+{N}\s+OpenStreetMap",
                         [polygons.get("n_model"), polygons.get("n_osm")]),
    }


def common_mismatches(text: str, totals: dict, polygons: dict) -> tuple[list[str], set[str]]:
    """(what differs, which of the common figures the page has)"""
    wrong, has = [], set()
    for name, (pattern, atlas) in common_figures(totals, polygons).items():
        said = re.search(pattern, text)
        if said is None:
            continue
        has.add(name)
        if any(v is None or not agrees(p, v) for p, v in zip(said.groups(), atlas) if p):
            wrong.append(f"{name} {[p for p in said.groups() if p]}, atlas {atlas}")
    said, median = re.search(r"median scene (\d+ \w+ \d{4})", text), (
        totals.get("imagery_dates") or {}).get("median")
    if said and median:
        has.add("median scene")
        if datetime.strptime(said[1], "%d %B %Y").date().isoformat() != median:
            wrong.append(f"median scene {said[1]}, atlas {median}")
    return wrong, has


def test_the_figures_the_pages_have_in_common():
    polygons = json.loads((ROOT / "configs" / "atlas_polygons.json").read_text())["aois"]
    wrong, pages = [], Counter()
    for page in sorted((ROOT / "docs" / "results").glob("*.md")):
        aoi = page.stem.replace("-", "_")
        if (ROOT / "docs" / "assets" / "interactive" / f"{aoi}_pv_evidence_atlas.html").exists():
            found, has = common_mismatches(
                page.read_text(encoding="utf-8"), atlas_totals(f"{aoi}_pv_evidence_atlas"),
                polygons.get(aoi) or {})
            wrong += [f"{page.stem}: {m}" for m in found]
            pages.update(has)
    assert not wrong, "\n  " + "\n  ".join(wrong)
    # A pattern that stops matching must not read as agreement.
    few = {name: pages[name] for name in ("generation, TWh", "rooftop and ground", "leads",
                                          "mapped features", "median scene") if pages[name] < 20}
    assert not few, f"patterns that match hardly any page any more: {few}"


def test_the_globe_shows_what_the_atlases_publish():
    globe = json.loads((ROOT / "docs" / "assets" / "landing" / "earth.json").read_text())
    wrong = []
    for country in globe["atlases"]:
        name = country["href"].strip("/").removeprefix("atlas-").replace("-", "_")
        totals = atlas_totals("pakistan_evidence_atlas" if name == "atlas"
                              else f"{name}_pv_evidence_atlas")
        got = country["best"], country["verified"]
        atlas = round(totals["mwp_best"], 1), round(totals["mwp_verified"], 1)
        if any(abs(a - b) > 0.06 for a, b in zip(got, atlas)):
            wrong.append(f"{name}: globe {got}, atlas {atlas}")
    assert not wrong, "\n  " + "\n  ".join(wrong)


def test_the_description_of_the_atlas_picture():
    totals = atlas_totals("pakistan_evidence_atlas")
    for page in ("README.md", "docs/overview.md"):
        said = re.search(rf"best estimate {N} MWp \(90 percent range {N} to {N}\)",
                         (ROOT / page).read_text(encoding="utf-8"))
        assert said, f"{page}: no figures in the description"
        atlas = [totals["mwp_best"], *totals["mwp_best_ci"]]
        assert all(map(agrees, said.groups(), atlas)), f"{page}: {said.groups()}, atlas {atlas}"


def test_the_check_sees_what_it_should():
    table = "| | |\n| --- | --- |\n| Verified | **1,003.7 MWp** (90% 826 to 1,257) |\n" \
            "| Best estimate | **1,125.5 MWp** (90% 1,048 to 1,290) |\n"
    atlas = {"mwp_verified": 1003.7, "mwp_verified_ci": [825.8, 1256.5],
             "mwp_best": 1125.5, "mwp_best_ci": [1048.2, 1289.8]}
    assert table_mismatches(table, atlas) == []
    for text, totals in (
            (table, {**atlas, "mwp_best": 1125.9}),
            (table, {**atlas, "mwp_verified_ci": [824.0, 1256.5]}),
            (table.replace("Best estimate", "Estimate"), atlas),
            (table.replace(" (90% 826 to 1,257)", ""), atlas),
            (table.replace("**1,003.7 MWp** (90% 826 to 1,257)", "see the atlas"), atlas)):
        assert len(table_mismatches(text, totals)) == 1, (text, totals)


def test_the_check_reads_the_headline_sentence_and_not_any_mention():
    """Each page also names older figures, and the right ones elsewhere."""
    for page, (atlas, sentences) in IN_PROSE.items():
        text = (ROOT / "docs" / "results" / f"{page}.md").read_text(encoding="utf-8")
        totals = atlas_totals(atlas)
        assert prose_mismatches(text, totals, sentences) == [], page
        for key, pattern in sentences.items():
            said = re.search(pattern, text, re.MULTILINE)
            for k in range(1, said.re.groups + 1):
                wrong = text[:said.start(k)] + "38,508" + text[said.end(k):]
                assert len(prose_mismatches(wrong, totals, sentences)) >= 1, (page, key, k)


def main() -> None:
    failed = 0
    for name, test in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
        try:
            test()
            print(f"ok    {name}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {name}: {exc or 'assertion'}")
    if failed:
        raise SystemExit(f"{failed} failed")


if __name__ == "__main__":
    main()

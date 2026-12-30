#!/usr/bin/env python
"""Set the mapping wheel's turn count and the model block on published evidence atlases.

`earthpv atlas` writes both (`earthpv.turns`: the badge line and the head of the quality
section). This puts them on pages already built, or refreshes them after a new entry in
`configs/flywheel_turns.yaml`, a review sitting or a new checkpoint decision. Nothing else
on a page changes: no figure, no checklist row, no tier. Safe to run again.

    pixi run python scripts/patch_atlas_turns.py            # every page and its sync source
    pixi run python scripts/patch_atlas_turns.py PAGE ...   # these pages
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from earthpv import quality, turns  # noqa: E402
from retemplate_atlas import aoi_of  # noqa: E402

INTERACTIVE = Path("docs/assets/interactive")
BLOCK = re.compile(re.escape(turns.MARK_START) + r".*?" + re.escape(turns.MARK_END) + r"\n?",
                   re.S)
HOOK = re.compile(r'(<section class="sec" id="quality">.*?<div class="qa">\n)', re.S)
BADGE = re.compile(r'<(a|div) class="vscore vscore--[a-z]+".*?</\1>', re.S)
OLD_ROW = re.compile(re.escape(turns.BADGE_START) + r".*?" + re.escape(turns.BADGE_END), re.S)
DATA = re.compile(r'<script[^>]*\bid="pv"[^>]*>(.*?)</script>', re.S)
MEMBER = re.compile(r'/atlas-([a-z-]+)/"[^>]*>([^<]+)</a></td>')


def default_pages() -> list[Path]:
    """Every published evidence atlas, and the file `docs-figures` would copy over it."""
    published = sorted(INTERACTIVE.glob("*evidence_atlas.html"))
    sources = [Path("results") / p.name for p in published]
    sources.append(Path("data/predictions/germany/density/germany_pv_evidence_atlas.html"))
    return published + [p for p in sources if p.exists()]


def with_badge_row(html: str, row: str) -> str:
    m = BADGE.search(html)
    if not m:
        raise ValueError("no calibration badge")
    badge = OLD_ROW.sub("", m.group(0))
    # Above the call to action where the badge has one, else last in the text column.
    if '<span class="vscore-cta">' in badge:
        badge = badge.replace('<span class="vscore-cta">', row + '<span class="vscore-cta">')
    else:
        end = f"</span></{m.group(1)}>"
        if not badge.endswith(end):
            raise ValueError("the badge does not end as the builder writes it")
        badge = badge[: -len(end)] + row + end
    return html[: m.start()] + badge + html[m.end():]


def patch(page: Path) -> str:
    html = BLOCK.sub("", page.read_text())
    if not HOOK.search(html):
        raise ValueError("no quality section")
    if page.name.startswith("europe_"):
        members = {slug.replace("-", "_"): name for slug, name in MEMBER.findall(html)}
        if not members:
            raise ValueError("no member countries in the quality table")
        n = sum(bool(turns.count(a)) for a in members)
        block = turns.overview_html(members)
        row = turns.badge_overview_html(n, len(members))
        what = f"turned in {n} of {len(members)} countries"
    else:
        aoi = "pakistan" if page.name == "pakistan_evidence_atlas.html" else aoi_of(page)
        data = json.loads(DATA.search(html).group(1))
        totals = data.get("totals") or {}
        farm = any(b.get("farm") for b in data.get("calibBoxes") or [])
        rooftop = bool((totals.get("small_rooftop_status") or {}).get("measured"))
        block = turns.section_html(aoi, totals, farm, quality.register_fit(aoi, rooftop))
        row = turns.badge_html(aoi)
        what = f"[{aoi}] {turns.label(turns.count(aoi))}"
    html = HOOK.sub(lambda m: m.group(1) + block + "\n", html, count=1)
    page.write_text(with_badge_row(html, row))
    return what


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="*", type=Path)
    args = ap.parse_args()
    pages = [p.resolve() for p in args.pages]
    os.chdir(ROOT)
    failed = 0
    for page in pages or default_pages():
        try:
            print(f"  wrote {page}: {patch(page)}")
        except Exception as err:  # noqa: BLE001 - report every page, then fail
            failed += 1
            print(f"  FAIL {page}: {type(err).__name__}: {err}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

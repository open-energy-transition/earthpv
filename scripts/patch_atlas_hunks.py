#!/usr/bin/env python
"""Carry a template change into published evidence atlases as string edits, hunk by hunk.

The published pages were built from different template revisions and many were patched
since (`patch_atlas_all_leads.py`, `patch_atlas_anchors.py`), so most of them no longer
round-trip against any one template and `retemplate_atlas.py` refuses them (40 of 58 on
2026-12-17). Re-templating would also pull every later template change into an older page.
This moves exactly one change: it diffs the template at `--old-template` against
`--new-template`, cuts the difference into hunks with two lines of context, and replaces each
hunk's old text with its new text in every page. A hunk whose old text a page does not hold
exactly once fails that page, which is left untouched: nothing is guessed. The data block is
compared before and after, so no figure can change.

Written for the solar parks OpenStreetMap tags as planned or under construction (owner,
2026-12-17): their map layer, legend keys, hover card and the page's fetch of
docs/assets/labels/osm_lifecycle/<aoi>.geojson.

    pixi run python scripts/patch_atlas_hunks.py --old-template HEAD \\
        docs/assets/interactive/*_pv_evidence_atlas.html results/*_pv_evidence_atlas.html
    pixi run python scripts/patch_atlas_hunks.py --old-template <rev> --new-template <rev> PAGE --dry-run
    pixi run python scripts/patch_atlas_hunks.py --context 1 ...   # older pages, narrower hunks

`--old-template` and `--new-template` take a git revision or a file; the new one defaults to
the working tree's template. Patch the sync sources in results/ too, or `pixi run
docs-figures` copies the old pages back.
"""

from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
from pathlib import Path

TEMPLATE = "src/earthpv/templates/pv_evidence_atlas.html"
DATA = re.compile(r'<script id="pv" type="application/json">(.*?)</script>', re.S)


def read_template(spec: str) -> str:
    p = Path(spec)
    if p.is_file():
        return p.read_text()
    return subprocess.run(["git", "show", f"{spec}:{TEMPLATE}"], check=True,
                          capture_output=True, text=True).stdout


def hunks(old: str, new: str, context: int = 2) -> list[tuple[str, str]]:
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for g in sm.get_grouped_opcodes(context):
        i1, i2, j1, j2 = g[0][1], g[-1][2], g[0][3], g[-1][4]
        if i1 == i2 and i1 > 0:
            # A pure insertion with no context (`--context 0`) is anchored on the line before.
            i1, j1 = i1 - 1, j1 - 1
        o, n = "".join(a[i1:i2]), "".join(b[j1:j2])
        if old.count(o) != 1:
            raise SystemExit(f"a hunk's old text is not unique in the old template: {o[:120]!r}")
        out.append((o, n))
    return out


def patch(html: str, hs: list[tuple[str, str]]) -> str:
    for k, (o, n) in enumerate(hs):
        c = html.count(o)
        if c == 1:
            html = html.replace(o, n)
        elif html.count(n) == 1 and n:
            continue  # already applied
        else:
            raise ValueError(f"hunk {k} found {c} times: {o.strip()[:80]!r}")
    return html


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--old-template", default="HEAD",
                    help="git revision or file: the template the change starts from")
    ap.add_argument("--new-template", default=TEMPLATE,
                    help="git revision or file: the template with the change (default: the "
                         "working tree's)")
    ap.add_argument("--context", type=int, default=2,
                    help="lines of context around each change (default 2); fewer reach pages "
                         "built from older templates whose neighbouring lines differ, as long "
                         "as each hunk's old text stays unique")
    ap.add_argument("--dry-run", action="store_true", help="check every page, write none")
    args = ap.parse_args()
    hs = hunks(read_template(args.old_template), read_template(args.new_template), args.context)
    print(f"{len(hs)} hunks")
    failed = 0
    for page in args.pages:
        html = page.read_text()
        try:
            new = patch(html, hs)
            d0, d1 = DATA.search(html), DATA.search(new)
            if (d0 and d0.group(1)) != (d1 and d1.group(1)):
                raise ValueError("the data block changed")
        except ValueError as err:
            failed += 1
            print(f"  FAIL {page}: {err}")
            continue
        if new == html:
            print(f"  already patched {page}")
            continue
        if not args.dry_run:
            page.write_text(new)
        print(f"  {'checked' if args.dry_run else 'patched'} {page}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

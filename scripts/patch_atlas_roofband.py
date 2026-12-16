#!/usr/bin/env python
"""Name the register-priced half below 400 m2 "roofband" on published atlases (owner, 2026-12-16).

The method is the roof area of buildings in a size band, priced by a constant fitted against a
PV register per municipality (`earthpv.band_roof`, `scripts/sub400_band.py`; config
`small_rooftop: {method: roof_area}`). Until now every surface called it "roof area priced
against <register>". The owner named it roofband.

The text sits in three kinds of place, all changed here by exact replacement:

* the shared template's JavaScript, which every page embeds (`TEMPLATE_EDITS`: applied to the
  template, where each must occur once, and to each page that carries it);
* builder prose written into a page (`PROSE_EDITS`: `atlas._composition_note`,
  `quality.py`'s checklist row, and the country configs' caveats and quality notes, which this
  commit edits the same way);
* Germany's page, built before the 2026-11-25 label fix, whose size-chart legend still calls
  this half "Satellite rooftop" (`OLDER_PAGE_EDITS`).

No figure, data block or other text changes. A page is written only if, afterwards, no naming
of the method as "roof area" is left (`FORBIDDEN`) and every inline script still parses
(`node --check`). The three pages that carry this half are Germany, Switzerland and the United
Kingdom; the other pages embed the same template lines, which render only where the config
names `roof_area`, and are left on the template they were built from.

    python scripts/patch_atlas_roofband.py --template      # once, on the template
    python scripts/patch_atlas_roofband.py PAGE... [--dry-run]

Run it on the published pages and on their sync sources (`build_docs_figures.INTERACTIVE`:
`results/<aoi>_pv_evidence_atlas.html`, Germany's under `data/predictions/germany/density/`),
or `pixi run docs-figures` copies the old label back.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "src" / "earthpv" / "templates" / "pv_evidence_atlas.html"

TEMPLATE_EDITS = [
    ("     is roof area priced against its register, with no classifier, and the page says so. -->",
     "     is roofband, roof area priced against its register, with no classifier, and the page "
     "says so. -->"),
    ("  // the config names `roof_area`, the roof area of a building-size band at a constant fitted",
     "  // the config names `roof_area`: roofband, the roof area of a building-size band at a "
     "constant fitted"),
    ("is a stand-in whose constant carries the roofs below it, so a roof-area page never reads it.",
     "is a stand-in whose constant carries the roofs below it, so a roofband page never reads it."),
    ("    // Roof area priced against a register registers no installation itself (2026-11-25).",
     "    // Roofband registers no installation itself (2026-11-25)."),
    ("+ `capacity there is roof area priced against ${SMALL_ROOF.register}, and no `",
     "+ `capacity there is roofband, roof area priced against ${SMALL_ROOF.register}, and no `"),
    ("    // A roof-area half is no satellite figure (owner, 2026-11-25: name it correctly).",
     "    // A roofband half is no satellite figure (owner, 2026-11-25: name it correctly)."),
    ("label: ROOF_AREA ? `Roof area priced against ${SMALL_ROOF.register}, < 400 m²`",
     "label: ROOF_AREA ? `Roofband priced against ${SMALL_ROOF.register}, < 400 m²`"),
    ("? `Roof area priced against ${SMALL_ROOF.register} for rooftop PV below the 400 m² "
     "segmentation floor, no classifier`",
     "? `Roofband: roof area in a building-size band, priced against ${SMALL_ROOF.register}, "
     "for rooftop PV below the 400 m² segmentation floor, no classifier`"),
    ("roofclf: { name: ROOF_AREA ? `Roof area priced against ${SMALL_ROOF.register}`",
     "roofclf: { name: ROOF_AREA ? `Roofband priced against ${SMALL_ROOF.register}`"),
    ("? `The roof area of buildings of ${roofAreaBand()}, at ",
     "? `Roofband: the roof area of buildings of ${roofAreaBand()}, at "),
    ("`roofclf` is also the colour group of a roof-area\n",
     "`roofclf` is also the colour group of a roofband\n"),
    ('const csvMethod = m => m === "roofclf" && ROOF_AREA ? "roof_area" : m;',
     'const csvMethod = m => m === "roofclf" && ROOF_AREA ? "roofband" : m;'),
    ("`<b>Smaller rooftop arrays, from roof area.</b> Below about 400 m²",
     "`<b>Smaller rooftop arrays, by roofband.</b> Below about 400 m²"),
    ("so here no classifier is used: the roof area of every building `",
     "so here no classifier is used: roofband multiplies the roof area of every building `"),
    ("+ `of ${roofAreaBand()} is multiplied by ", "+ `of ${roofAreaBand()} by "),
    ("  // cells a roof-area estimate covers. With none,",
     "  // cells a roofband estimate covers. With none,"),
    ('"of 0.1&deg; cells with a roof-area estimate below 400&nbsp;m&sup2;";',
     '"of 0.1&deg; cells with a roofband estimate below 400&nbsp;m&sup2;";'),
    ("HAS_SMALL_ROOF ? (ROOF_AREA ? `roof area priced against ${SMALL_ROOF.register}`",
     "HAS_SMALL_ROOF ? (ROOF_AREA ? `roofband priced against ${SMALL_ROOF.register}`"),
]

# Germany's page predates the 2026-11-25 legend fix: one line, ROOF_AREA is already in scope.
OLDER_PAGE_EDITS = [
    ('    {id: "small", prop: "s", label: "Satellite rooftop, < 400 m²",\n',
     '    {id: "small", prop: "s", label: ROOF_AREA ? `Roofband priced against '
     '${SMALL_ROOF.register}, < 400 m²` : "Satellite rooftop, < 400 m²",\n'),
]

# Builder prose: atlas._composition_note (either case, the register filled in), quality.py's
# roofclf_checked row, and the configs' caveats and Germany's quality note.
PROSE_EDITS = [
    (re.compile(r"([Rr])oof area priced against ([^<(]{2,60}?) \(rooftop PV below 400 m&sup2;, "
                r"no classifier\)"),
     lambda m: f"{m.group(1)}oofband (roof area priced against {m.group(2)}; rooftop PV below "
               "400 m&sup2;, no classifier)"),
    ("The rooftop estimate below 400 m&sup2; is roof area priced against a register, ",
     "The rooftop estimate below 400 m&sup2; is roofband, roof area priced against a register, "),
    ("The estimate below 400 m&sup2; prices roof area against the register, with no classifier;",
     "The estimate below 400 m&sup2; is roofband: it prices roof area against the register, with "
     "no classifier;"),
    ("<b>Rooftops below 400 m&sup2; are estimated from roof area, not detected.</b>",
     "<b>Rooftops below 400 m&sup2; are estimated by roofband, from roof area, not detected.</b>"),
    ("not with the roof-area estimate, and most nations with a park fail it.",
     "not with the roofband estimate, and most nations with a park fail it."),
    ("<b>Household rooftops are estimated from roof area, not detected.</b>",
     "<b>Household rooftops are estimated by roofband, from roof area, not detected.</b>"),
    ("<b>In Germany, multiplying roof area by a constant does as well as the classifier.</b> "
     "Against a per-municipality roof-area baseline, the classifier's median error (48.4%) is "
     "worse than the baseline's (37.8%).",
     "<b>In Germany, roofband (roof area times a constant) does as well as the classifier.</b> "
     "Against roofband per municipality, the classifier's median error (48.4%) is worse than "
     "roofband's (37.8%)."),
]

# What may not be left once a page is patched: the method named as roof area.
FORBIDDEN = [
    re.compile(r"(?<!oofband, )(?<!oofband \()(?<!oofband: it prices )[Rr]oof area priced"),
    re.compile(r"estimated from roof area, not detected"),
    re.compile(r"Smaller rooftop arrays, from roof area"),
    re.compile(r"roof-area (estimate|baseline|half|page)"),
    re.compile(r"multiplying roof area by a constant"),
    re.compile(r'ROOF_AREA \? "roof_area" : m'),
    re.compile(r'\{id: "small", prop: "s", label: "Satellite rooftop'),
]


def _apply(text: str, edits, where: str, exact: bool) -> tuple[str, int]:
    n = 0
    for old, new in edits:
        if isinstance(old, re.Pattern):
            text, k = old.subn(new, text)
        else:
            k = text.count(old)
            if k > 1 or (exact and k != 1):
                raise SystemExit(f"{where}: {k} copies of {old[:70]!r}")
            text = text.replace(old, new)
        n += k
    return text, n


def check_scripts(html: str, where: str) -> None:
    """`node --check` every inline script that is JavaScript (not a JSON or module block)."""
    node = shutil.which("node")
    if node is None:
        raise SystemExit("no node binary to check the page's scripts with")
    blocks = re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*type=\"application/(?:ld\+)?json\")"
                        r"(?![^>]*type=\"module\")[^>]*>(.*?)</script>", html, flags=re.S)
    with tempfile.TemporaryDirectory() as tmp:
        for i, js in enumerate(blocks):
            f = Path(tmp) / f"block{i}.js"
            f.write_text(js)
            r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            if r.returncode:
                raise SystemExit(f"{where}: script block {i} does not parse:\n{r.stderr[:800]}")


def patch_page(path: Path, dry_run: bool) -> None:
    html = path.read_text()
    out, n_t = _apply(html, TEMPLATE_EDITS, path.name, exact=False)
    out, n_o = _apply(out, OLDER_PAGE_EDITS, path.name, exact=False)
    out, n_p = _apply(out, PROSE_EDITS, path.name, exact=False)
    left = [p.pattern for p in FORBIDDEN if p.search(out)]
    if left:
        raise SystemExit(f"{path}: still names the method as roof area: {left}")
    if n_t + n_o + n_p == 0:
        print(f"  unchanged {path} (nothing to rename)")
        return
    check_scripts(out, path.name)
    if not dry_run:
        path.write_text(out)
    print(f"  {'checked' if dry_run else 'wrote'} {path}: {n_t} template, {n_o} legend, "
          f"{n_p} prose replacements")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pages", nargs="*", type=Path)
    ap.add_argument("--template", action="store_true", help="patch the shared template")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.template:
        text, n = _apply(TEMPLATE.read_text(), TEMPLATE_EDITS, TEMPLATE.name, exact=True)
        if not args.dry_run:
            TEMPLATE.write_text(text)
        print(f"  {'checked' if args.dry_run else 'wrote'} {TEMPLATE.relative_to(ROOT)}: {n}")
    for page in args.pages:
        patch_page(page, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""Make the titles of an evidence atlas links to their own part of the page.

Owner request, 2026-12-11: a link that opens an atlas at one part of it, to share. Every
section title (`.sec-title`: #references, #pose, #quality, #background, #downloads, and the
hidden #composition and #uncertainty), the size chart's title (#sizebins) and the province
chart's title (#provinces) becomes a link to its own anchor, with a `#` after it on hover.
A page opened at such an anchor scrolls to it once the page has drawn, opening a closed
<details> on the way.

In the docs site the atlas sits in a frame sized to its content, which has no address bar
of its own: `docs/assets/javascripts/embed-theme.js` points the title links at the site page
(`atlas-germany/#quality`), puts the anchor in the site's address bar when a title is
clicked, and scrolls a site page opened at one to that part of the atlas.

The same edit is the template's (`src/earthpv/templates/pv_evidence_atlas.html` was made by
running this on it), so it reaches the published pages without a rebuild or a re-template,
which would also pull in every later template change. It is idempotent; a page it cannot
patch completely is left unwritten and reported.

    pixi run python scripts/patch_atlas_anchors.py docs/assets/interactive/*evidence_atlas.html
    pixi run python scripts/patch_atlas_anchors.py PAGE --dry-run

Run it on the sync sources too (`results/<aoi>_pv_evidence_atlas.html`, Germany's
`data/predictions/germany/density/`), or `pixi run docs-figures` copies the unpatched pages
back over the published ones.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

MARKER = 'class="title-link"'

CSS_ANCHOR = "  /* ── kpi strip ───"
CSS = """\
  /* A title is a link to its own part of the page (#quality, #provinces, ...), to share
     (owner, 2026-12-11; scripts/patch_atlas_anchors.py). It reads as the title it is: in
     ink, underlined and marked with a "#" only under the pointer or keyboard focus. */
  .wrap a.title-link { color: inherit; font: inherit; letter-spacing: inherit;
    text-decoration: none; }
  .wrap a.title-link:hover, .wrap a.title-link:focus-visible { text-decoration: underline;
    text-decoration-color: var(--link-line); text-decoration-thickness: 1px;
    text-underline-offset: 0.16em; }
  .wrap a.title-link::after { content: "#"; content: "#" / ""; display: inline-block;
    margin-left: 0.3em; color: var(--muted); font-weight: 400; opacity: 0;
    transition: opacity 0.12s; }
  .wrap a.title-link:hover::after, .wrap a.title-link:focus-visible::after { opacity: 1; }
  .sec, #sizebins, #provinces { scroll-margin-top: var(--sp-4); }

"""

SEC_TITLE = re.compile(
    r'(<section class="sec[^"]*" id="([\w-]+)">\s*<div class="sec-head">\s*<div>\s*'
    r'<div class="sec-label">[^<]*</div>\s*<div class="sec-title">)((?:(?!</div>).)*)(</div>)',
    re.S,
)
N_SEC_TITLES = 7

SIZE_TITLE = (
    '<div class="map-title">The same Sentinel-2-detectable total, by installation size</div>',
    '<div class="map-title"><a class="title-link" href="#sizebins">The same Sentinel-2-detectable '
    'total, by installation size</a></div>',
)
PROV_TITLE = (
    '<h3 style="margin:2px 0 0;">Provinces, ranked by capacity</h3>',
    '<h3 id="provinces" style="margin:2px 0 0;"><a class="title-link" href="#provinces">'
    'Provinces, ranked by capacity</a></h3>',
)

SCRIPT = """\
<script>
// A page opened at one of its anchors (#quality, #provinces, ..., the title links; owner,
// 2026-12-11) is brought to it. The browser jumps there while the page is still being drawn,
// and the charts, tables and web fonts that arrive afterwards push the target down, so it
// scrolls again as the page grows, for a few seconds or until the reader scrolls. A target
// inside a closed <details> is opened first. In the docs site the frame has no hash of its
// own and docs/assets/javascripts/embed-theme.js does this against the site page instead.
(function () {
  function target() {
    let id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (err) { return null; }
    return id ? document.getElementById(id) : null;
  }
  function go(behavior) {
    const el = target();
    if (!el) return false;
    for (let d = el.closest("details"); d; d = d.parentElement && d.parentElement.closest("details"))
      d.open = true;
    if (!el.getClientRects().length) return false;
    el.scrollIntoView({ block: "start", behavior: behavior || "auto" });
    return true;
  }
  addEventListener("hashchange", () => go("smooth"));
  if (!target()) return;
  let settled = false;
  const t0 = Date.now();
  for (const t of ["wheel", "touchstart", "keydown", "mousedown"])
    addEventListener(t, () => { settled = true; }, { once: true, passive: true });
  const again = () => { if (!settled && Date.now() - t0 < 6000) go(); };
  go();
  addEventListener("load", again);
  if (document.fonts) document.fonts.ready.then(again);
  if (window.ResizeObserver) new ResizeObserver(again).observe(document.body);
})();
</script>
"""


def patch(html: str) -> str:
    """`html` with linked titles; raises ValueError if any part cannot be placed."""
    if MARKER in html:
        return html
    if html.count(CSS_ANCHOR) != 1:
        raise ValueError("no single kpi-strip CSS rule to put the title-link style before")
    html = html.replace(CSS_ANCHOR, CSS + CSS_ANCHOR)

    def link(m: re.Match) -> str:
        return f'{m.group(1)}<a class="title-link" href="#{m.group(2)}">{m.group(3)}</a>{m.group(4)}'

    html, n = SEC_TITLE.subn(link, html)
    if n != N_SEC_TITLES:
        raise ValueError(f"found {n} section titles, expected {N_SEC_TITLES}")
    for old, new in (SIZE_TITLE, PROV_TITLE):
        if html.count(old) != 1:
            raise ValueError(f"no single {old[:60]}...")
        html = html.replace(old, new)
    if not html.rstrip().endswith("</script>"):
        raise ValueError("the page does not end on its last script")
    return html.rstrip("\n") + "\n" + SCRIPT


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="check every page, write none")
    args = ap.parse_args()
    failed = 0
    for page in args.pages:
        html = page.read_text()
        try:
            new = patch(html)
        except ValueError as err:
            failed += 1
            print(f"  FAIL {page}: {err}")
            continue
        if new == html:
            print(f"  already linked {page}")
            continue
        if not args.dry_run:
            page.write_text(new)
        print(f"  {'checked' if args.dry_run else 'linked'} {page}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""Link every mapping-lead file on the published evidence atlases again (owner, 2026-12-11).

From 2026-11-19 the atlases linked only a country's confirmed file (outlines a person judged
solar on the review pages), so most pages ended without any lead file. The owner reversed
that: every atlas ends with the files a mapper needs. The Downloads card lists the confirmed
file first, then the model's unchecked lead file and its very large outlines (blobs), with
the release notes, as the card did before 2026-11-19.

Like scripts/patch_atlas_anchors.py this is a string edit, the same on every page and on the
template (`--template`), not a re-template: the published pages were built from different
template revisions, and re-templating would pull later template changes into older pages.
Every page carries the same leads card, `renderLeads` and `hasLeads` lines (checked: a page
whose blocks differ is refused, never guessed). Besides that markup it changes two things on
a page, both from configs/atlas_leads.json (scripts/release_leads.py): `totals.leads` in the
data block (`atlas.leads_for_page`, now with each file's link), set where the builder puts
it, after `import_ceiling`, every other key re-serialised byte for byte (checked before
writing); and the quality checklist's "Mapping leads drawn up" row
(`quality.leads_detail`), the only row that reads those links. A page whose row changes
status (Sweden, which had no lead file) gets that row's status and the checklist's summary
recounted from its own rows; no other row is recomputed.

Bulgaria's unchecked-leads card (`renderUnchecked`, configs/atlas_unchecked_leads.json)
stays in the page but shows only where `totals.leads` links no lead file of its own, so a
page never offers the same leads twice.

    pixi run python scripts/patch_atlas_all_leads.py --template src/earthpv/templates/pv_evidence_atlas.html
    pixi run python scripts/patch_atlas_all_leads.py docs/assets/interactive/*evidence_atlas.html
    pixi run python scripts/patch_atlas_all_leads.py PAGE --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from patch_atlas_coverage import _insert_after  # noqa: E402
from patch_atlas_pose import DUMPS  # noqa: E402

NAME_OLD = ('<div class="dl-name">Mapping leads: solar installations a person has checked that '
            'OpenStreetMap does not have yet</div>')
NAME_NEW = ('<div class="dl-name">Mapping leads: solar arrays the model found that '
            'OpenStreetMap does not have yet</div>')

RENDER_OLD = '''  // Mapping leads: only the outlines a person judged solar on the country's review pages
  // (scripts/oversize_review.py) that OpenStreetMap does not have yet, the confirmed file of
  // scripts/release_leads.py. The model's unchecked lead and blob files are not offered to
  // mappers (owner, 2026-11-19), so a page whose AOI has no confirmed file shows no card,
  // and the card does not link the release, whose page lists those files too.
  function renderLeads(C, L){
    const day = s => new Date(s + "T00:00:00Z").toLocaleDateString("en-GB",
      {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
    document.getElementById("leadsNote").innerHTML =
      `${fmt(C.n)} installation${C.n === 1 ? "" : "s"} the model found and a person judged solar, `
      + `missing from OpenStreetMap`
      + (L.osm_as_of ? ` on ${day(L.osm_as_of)}` : ``) + `, largest first. Trace each one from `
      + `high-resolution imagery, never from the outline. How, and other ways to help: `
      + `<a href="https://open-energy-transition.github.io/earthpv/contribute/" target="_blank" `
      + `rel="noopener">Contribute</a>.`;
    document.getElementById("leadsLink").innerHTML =
      `<a href="${esc(C.url)}" target="_blank" rel="noopener">${esc(C.file)}</a>`
      + `<span class="dl-size">GeoJSON · ${fmt(C.n)} judged solar · ${fmtBytes(C.size_bytes)}</span>`;
    document.getElementById("leadsItem").hidden = false;
  }
'''

RENDER_NEW = '''  // Mapping leads (scripts/release_leads.py): every file is linked (owner, 2026-12-11). The
  // confirmed file first, outlines a person judged solar on the review pages that
  // OpenStreetMap does not have yet; then the model's unchecked leads, most promising first,
  // and its very large outlines (blobs), largest first, with the screens applied to them.
  // A country whose model run is not at hand (`from_review`, Sweden) has the confirmed file
  // only; France's audited files are on a release of their own (`note`).
  function renderLeads(L){
    const day = s => new Date(s + "T00:00:00Z").toLocaleDateString("en-GB",
      {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
    const C = L.confirmed && L.confirmed.url ? L.confirmed : null;
    const B = L.blobs && L.blobs.url && L.blobs.n ? L.blobs : null;
    const main = L.url || (C && C.url);
    const release = main.replace(/\\/releases\\/download\\/([^/]+)\\/.*/, "/releases/tag/$1");
    const asOf = L.osm_as_of ? ` as of ${day(L.osm_as_of)}` : ``;
    const guide = ` The GeoJSON opens in JOSM, iD and QGIS; the `
      + `<a href="https://open-energy-transition.github.io/earthpv/contribute/leads/" `
      + `target="_blank" rel="noopener">mapping guide</a> explains how to work through it, and `
      + `<a href="https://open-energy-transition.github.io/earthpv/contribute/" target="_blank" `
      + `rel="noopener">Contribute</a> gives other ways to help.`;
    document.getElementById("leadsNote").innerHTML = (!L.url
      ? `${fmt(C.n)} solar park${C.n === 1 ? "" : "s"} above ${fmt(100000)} m² that `
        + `a person judged solar on this country's solar farm review and that OpenStreetMap `
        + `does not have${asOf}, largest first. Each is a point inside the model's outline, `
        + `which this file does not carry: find the park on `
        + `recent high-resolution imagery and trace it there. The model's other leads are not `
        + `drawn up yet.`
      : (L.note
        || `${fmt(L.n)} places where the segmentation model outlined a solar array in the `
          + `Sentinel-2 imagery more than ${fmt(L.min_distance_m)} m from every solar installation `
          + `in OpenStreetMap${asOf}, most promising first. They are `
          + `${L.checked && L.checked.all ? `` : `unchecked `}outlines drawn from `
          + `10 m pixels: check each one against recent high-resolution imagery and trace what you `
          + `see there, never the outline, and expect some bright roofs, greenhouses and dark `
          + `fields among them. Anything mapped since that date can still appear.`)
        + (C ? ` Start with the ${fmt(C.n)} outline${C.n === 1 ? "" : "s"} a person has judged `
          + `solar on this country's review pages and that OpenStreetMap does not have yet, in a `
          + `file of their own, largest first: each one is a real installation waiting to be `
          + `traced.` : ``)
        + (L.steep ? ` Leads under ${fmt(L.steep.max_area_m2)} m² on ground steeper than `
          + `${L.steep.slope_deg}°`
          + (L.steep.cap_deg ? `, and leads of any size above ${L.steep.cap_deg}°,` : ``)
          + ` were left out (${fmt(L.steep.dropped)}): shaded slopes, cliff edges and gullies `
          + `read like panels. ${fmt(L.steep.review)} larger ones on steep ground are kept and `
          + `marked <code>steep_review</code>, since a solar farm can stand on a mountainside.`
          : ``)
        + (L.lowconf ? ` Leads with no building nearby whose highest model probability is `
          + `below ${L.lowconf.max_confidence} were left out as well (${fmt(L.lowconf.dropped)}): `
          + `fields, riverbeds, shaded slopes and scrub.` : ``)
        + (L.water ? ` So were ${fmt(L.water.dropped)} leads off rooftops at least `
          + `${Math.round(100 * L.water.ever_wet_min)}% of whose outline has been under water `
          + `since 1984: seasonal pans, salt pans and ponds.` : ``)
        + (B ? ` The ${fmt(B.n)} very large outlines, above ${fmt(B.min_area_m2)} m², `
          + `are in a file of their own, largest first: as often a sheet of false alarms as a `
          + `solar park the map does not have yet. Map the park's outline or its panel blocks, `
          + `never the model's outline.` : ``)
        + (L.judged_not_pv && (L.judged_not_pv.leads + L.judged_not_pv.blobs)
          ? ` ${fmt(L.judged_not_pv.leads + L.judged_not_pv.blobs)} outlines a person judged `
            + `not solar are left out of every file.` : ``)
        + (L.checked && L.checked.all ? ` Every lead in this file has been checked by a person`
          + (L.checked.date ? ` (${esc(L.checked.by || "")}, ${day(L.checked.date)})` : ``) + `.`
          : ``))
      + guide;
    const link = (F, what) => `<a href="${esc(F.url)}" target="_blank" rel="noopener">`
      + `${esc(F.file)}</a><span class="dl-size">GeoJSON · ${what} · `
      + `${fmtBytes(F.size_bytes)}</span>`;
    document.getElementById("leadsLink").innerHTML =
      (C ? link(C, `${fmt(C.n)} judged solar`) : ``)
      + (L.url ? link(L, `${fmt(L.n)} leads`) : ``)
      + (B ? link(B, `${fmt(B.n)} very large outlines`) : ``)
      + (release !== main ? `<a href="${esc(release)}" target="_blank" rel="noopener">release notes</a>` : ``);
    document.getElementById("leadsItem").hidden = false;
  }
'''

HAS_OLD = '''  // Only checked leads are offered (renderLeads); the unchecked files are counted, not linked,
  // except where the owner has named a country's unchecked file (renderUnchecked).
  const hasLeads = !!(T.leads && T.leads.confirmed && T.leads.confirmed.url);
  const hasUnchecked = !!(T.unchecked_leads && T.unchecked_leads.url);
'''
HAS_NEW = '''  // Every lead file is linked (renderLeads; owner, 2026-12-11). A country's own unchecked
  // file (renderUnchecked, Bulgaria) shows only where the page links no lead file of its own.
  const hasLeads = !!(T.leads && (T.leads.url || (T.leads.confirmed && T.leads.confirmed.url)));
  const hasUnchecked = !!(T.unchecked_leads && T.unchecked_leads.url)
    && !(T.leads && T.leads.url);
'''
# Pages built before Bulgaria's unchecked card (f051c6e) carry no `hasUnchecked`.
HAS_OLD_PRE_UNCHECKED = '''  // Only checked leads are offered (renderLeads); the unchecked files are counted, not linked.
  const hasLeads = !!(T.leads && T.leads.confirmed && T.leads.confirmed.url);
'''
HAS_NEW_PRE_UNCHECKED = '''  // Every lead file is linked (renderLeads; owner, 2026-12-11).
  const hasLeads = !!(T.leads && (T.leads.url || (T.leads.confirmed && T.leads.confirmed.url)));
'''
CALL_OLD = "  if (hasLeads) renderLeads(T.leads.confirmed, T.leads);\n"
CALL_NEW = "  if (hasLeads) renderLeads(T.leads);\n"

# Each edit: its variants (old, new), of which a page carries exactly one.
EDITS = [[(NAME_OLD, NAME_NEW)], [(RENDER_OLD, RENDER_NEW)],
         [(HAS_OLD, HAS_NEW), (HAS_OLD_PRE_UNCHECKED, HAS_NEW_PRE_UNCHECKED)],
         [(CALL_OLD, CALL_NEW)]]
DATA = re.compile(r'(<script id="pv" type="application/json">)(.*?)(</script>)', re.S)
LEADS_ROW = re.compile(r'<li class="qa-row qa--([a-z]+)" data-check="leads">.*?</li>', re.S)
SUMMARY = re.compile(r'<p class="qa-sum">(.*?)</p>', re.S)
ROW = re.compile(r'<li class="qa-row qa--([a-z]+)" data-check="([a-z_0-9]+)">.*?'
                 r'<div class="qa-lb">(.*?)(?:<span class="qa-tier qa-tier--([a-z]+)"[^>]*>'
                 r'[^<]*</span>)?</div>', re.S)


def _rows(html: str) -> list[dict]:
    """The checklist rows a page carries, as `quality.summary` reads them."""
    return [{"status": st, "id": i, "label": lb, "tier": t or None}
            for st, i, lb, t in ROW.findall(html)]


def edit_markup(html: str, name: str) -> str:
    """The four string edits: of each, exactly one variant's old block occurs exactly once
    (or its new block, on a page already patched)."""
    for variants in EDITS:
        if any(html.count(new) == 1 and old not in html for old, new in variants):
            continue
        found = [(old, new) for old, new in variants if html.count(old) == 1]
        if len(found) != 1:
            first = variants[0][0].strip().splitlines()[0][:70]
            raise ValueError(f"{name}: expected one copy of {first!r} or its variants, "
                             f"found {[html.count(old) for old, _ in variants]}")
        html = html.replace(*found[0])
    return html


def patch_page(html: str, aoi: str, name: str) -> tuple[str, str]:
    from earthpv import atlas, quality

    html = edit_markup(html, name)
    m = DATA.search(html)
    raw = m.group(2)
    data = json.loads(raw)
    if json.dumps(data, **DUMPS) != raw:
        raise ValueError(f"{name}: the data block does not re-serialise byte for byte")
    leads = atlas.leads_for_page(aoi)
    if not leads:
        data["totals"] = {k: v for k, v in data["totals"].items() if k != "leads"}
    elif "leads" in data["totals"]:  # where it was
        data["totals"] = {k: (leads if k == "leads" else v) for k, v in data["totals"].items()}
    else:  # where the builder puts it
        data["totals"] = _insert_after(data["totals"], "import_ceiling", {"leads": leads})
    html = html[:m.start(2)] + json.dumps(data, **DUMPS) + html[m.end(2):]

    row = LEADS_ROW.search(html)
    if not row:
        return html, "no checklist"
    status = "done" if leads else "todo"
    detail = quality.leads_detail(leads) if leads else "No leads drawn up yet."
    new_row = re.sub(r'(<div class="qa-dt">).*?(</div>)',
                     lambda mm: mm.group(1) + detail + mm.group(2), row.group(0), count=1,
                     flags=re.S)
    if row.group(1) == status:
        return html[:row.start()] + new_row + html[row.end():], "leads row"
    # The row changes status (Sweden, which had no lead file): its status too, and the
    # summary above the checklist, recounted from the page's own rows (checked to reproduce
    # the summary the page carries), so no other row is recomputed.
    new_row = new_row.replace(f'qa-row qa--{row.group(1)}"', f'qa-row qa--{status}"', 1)
    new_row = re.sub(r'(<span class="qa-st">)[^<]*(</span>)',
                     lambda mm: mm.group(1) + quality.STATUS_TEXT[status] + mm.group(2),
                     new_row, count=1)
    shown = quality.BADGE.search(html).group(1)
    old_sum = SUMMARY.search(html)
    if quality.summary(_rows(html), shown) != old_sum.group(1):
        raise ValueError(f"{name}: the checklist summary does not reproduce from its rows")
    html = html[:row.start()] + new_row + html[row.end():]
    old_sum = SUMMARY.search(html)
    html = (html[:old_sum.start(1)] + quality.summary(_rows(html), shown)
            + html[old_sum.end(1):])
    return html, "leads row and summary"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="*", type=Path)
    ap.add_argument("--template", type=Path, help="apply the markup edits to this template")
    ap.add_argument("--aoi", help="the AOI of a single page (default: from its file name)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.chdir(ROOT)
    from retemplate_atlas import aoi_of

    failed = 0
    if args.template:
        html = edit_markup(args.template.read_text(), str(args.template))
        if not args.dry_run:
            args.template.write_text(html)
        print(f"  {'checked' if args.dry_run else 'wrote'} {args.template}")
    for page in args.pages:
        aoi = args.aoi or aoi_of(page)
        try:
            html, what = patch_page(page.read_text(), aoi, page.name)
        except Exception as err:  # noqa: BLE001 - report every page, then fail
            failed += 1
            print(f"  FAIL {page}: {err}")
            continue
        if not args.dry_run:
            page.write_text(html)
        from earthpv import atlas

        L = atlas.leads_for_page(aoi) or {}
        files = [f for f in (L.get("confirmed"), L if "url" in L else None,
                             L.get("blobs") if (L.get("blobs") or {}).get("url")
                             and L["blobs"].get("n") else None) if f]
        print(f"  {'checked' if args.dry_run else 'wrote'} {page} [{aoi}]: "
              + (", ".join(f"{f['file']} ({f['n']:,})" for f in files) or "NO LEAD FILE")
              + f"; {what}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

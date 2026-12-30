#!/usr/bin/env python
"""Link the two lead files (new since the last iteration, and all) on published atlases
(owner, 2026-12-30; scripts/lead_history.py).

A string edit, not a re-template, as scripts/patch_atlas_all_leads.py was: the page's
`renderLeads` function is replaced by the template's, and `totals.leads` gains the manifest's
`since_last` and `all`. Nothing else changes. A page whose lead files are not the manifest's
(another run) is refused. A page with no `renderLeads` or no leads is left alone.

    pixi run python scripts/patch_atlas_new_leads.py docs/assets/interactive/*evidence_atlas.html
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from patch_atlas_pose import DUMPS  # noqa: E402
from retemplate_atlas import TEMPLATE, aoi_of  # noqa: E402

FUNCTION = re.compile(r"  function renderLeads\(L\)\{\n.*?\n  \}\n", re.S)
DATA = re.compile(r'(<script id="pv" type="application/json">)(.*?)(</script>)', re.S)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--template", type=Path, default=TEMPLATE)
    ap.add_argument("--manifest", type=Path, default=ROOT / "configs" / "atlas_leads.json")
    args = ap.parse_args()
    new_function = FUNCTION.search(args.template.read_text()).group(0)
    manifest = json.loads(args.manifest.read_text())["aois"]
    failed = 0
    for page in args.pages:
        html = page.read_text()
        entry = manifest.get(aoi_of(page)) or {}
        data = DATA.search(html)
        if "all" not in entry or not FUNCTION.search(html) or not data:
            print(f"  skip {page.name}: no lead card or no joined files")
            continue
        parsed = json.loads(data.group(2))
        leads = parsed["totals"].get("leads")
        if json.dumps(parsed, **DUMPS) != data.group(2) or not leads:
            failed += bool(leads)
            print(f"  {'FAIL' if leads else 'skip'} {page.name}: data block")
            continue
        if (leads.get("n"), leads.get("made")) != (entry.get("n"), entry.get("made")):
            failed += 1
            print(f"  FAIL {page.name}: page links {leads.get('n')} leads of {leads.get('made')}, "
                  f"manifest {entry.get('n')} of {entry.get('made')}")
            continue
        leads["since_last"], leads["all"] = entry["since_last"], entry["all"]
        html = (html[:data.start(2)] + json.dumps(parsed, **DUMPS) + html[data.end(2):])
        html = FUNCTION.sub(lambda _: new_function, html, count=1)
        page.write_text(html)
        print(f"  wrote {page.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

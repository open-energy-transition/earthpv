#!/usr/bin/env python
"""Add the ground-mounted PV download to a published evidence atlas without rebuilding it.

`earthpv atlas` embeds `totals.ground_pv` (`atlas.ground_pv_release`, from the manifest
`scripts/release_ground_pv.py manifest` writes), which the Downloads section turns into a
card after the polygon file's: the country's ground-mount installations on their own, OSM's
and the model's, each with an SPPI check (owner, 2026-12-10). A page built before has no
such key.

This recovers the page's placeholder values exactly as `retemplate_atlas.py` does, sets
`totals.ground_pv` from the manifest after `polygons`, and fills the current template. Every
other key is re-serialised byte for byte, which is checked before writing, so no figure can
change. A page whose AOI has no manifest entry is left alone. Patch the sync source in
results/ too, or `pixi run docs-figures` copies the old page back.

    pixi run python scripts/patch_atlas_ground_pv.py docs/assets/interactive/india_pv_evidence_atlas.html \
        results/india_pv_evidence_atlas.html --old-template 3c6d2ac
    pixi run python scripts/patch_atlas_ground_pv.py PAGE --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from patch_atlas_coverage import _insert_after  # noqa: E402
from patch_atlas_pose import DUMPS  # noqa: E402
from retemplate_atlas import PLACEHOLDER, TEMPLATE, aoi_of, extract, read_old_template  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--old-template", default="HEAD",
                    help="git revision (or file) of the template the pages were built from")
    ap.add_argument("--template", type=Path, default=TEMPLATE,
                    help="template to fill (default: the working tree's)")
    ap.add_argument("--aoi")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "src"))
    from earthpv import atlas

    old = read_old_template(args.old_template)
    new = args.template.read_text()
    failed = 0
    for page in args.pages:
        try:
            aoi = args.aoi or aoi_of(page)
            ground = atlas.ground_pv_release(aoi)
            if not ground:
                print(f"  skip {page} [{aoi}]: no ground-mount file in the manifest")
                continue
            values = extract(old, page.read_text())
            raw = values["__PV_DATA_JSON__"]
            data = json.loads(raw)
            if json.dumps(data, **DUMPS) != raw:
                raise ValueError("the data block does not re-serialise byte for byte")
            T = {k: v for k, v in data["totals"].items() if k != "ground_pv"}
            after = next(k for k in ("polygons", "leads", "import_ceiling") if k in T)
            data["totals"] = _insert_after(T, after, {"ground_pv": ground})
            values["__PV_DATA_JSON__"] = json.dumps(data, **DUMPS)
            fresh = {"__LAYERS_JSON__": lambda: atlas.map_layers_json(aoi),
                     "__AOI_KEY__": lambda: aoi}
            html = new
            for key in sorted(set(PLACEHOLDER.findall(new))):
                html = html.replace(key, values[key] if key in values else fresh[key]())
            html = atlas._assert_no_placeholders(html, page.name)
        except Exception as err:  # noqa: BLE001 - report every page, then fail
            failed += 1
            print(f"  FAIL {page}: {err}")
            continue
        if not args.dry_run:
            page.write_text(html)
        n = ground["n_osm"] + ground["n_judged"] + ground["n_detected"] \
            + ground.get("n_unjudged_above_cap", 0)
        print(f"  {'checked' if args.dry_run else 'wrote'} {page} [{aoi}]: {n:,} ground-mount "
              f"outlines ({ground['n_osm']:,} OSM), {ground['file']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

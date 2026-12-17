#!/usr/bin/env python
"""Join every member's mapping leads into Europe's one lead file (earthpv.europepv_page).

    pixi run python scripts/europepv_leads.py --out data/europepv/page \
        --data-release-url https://github.com/open-energy-transition/earthpv/releases/download/europe-atlas-data-<date>
    # and on the published page, which is not rebuilt: the lead card, the map view and no
    # OSM lifecycle layer (europepv_page.patch_published)
    pixi run python scripts/europepv_leads.py ... --patch-page docs/assets/interactive/europe_pv_evidence_atlas.html

The members are the published page's own (`totals.europe.countries`), their files the ones
each country's atlas links (configs/atlas_leads.json), found in configs/europepv.yaml's
`leads_dirs`. A full page build (scripts/europepv_page.py) makes the same file when the
config names `leads_dirs`. Upload the file to the data release and add it to its SHA256SUMS.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import yaml

from earthpv.europepv_page import LEADS_FILE, europe_leads, page_data, patch_published

PAGE = Path("docs/assets/interactive/europe_pv_evidence_atlas.html")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--page", type=Path, default=PAGE, help="the page whose members to join")
    ap.add_argument("--out", type=Path, default=Path("data/europepv/page"))
    ap.add_argument("--data-release-url", required=True,
                    help="the data release's /releases/download/<tag> URL the page links")
    ap.add_argument("--patch-page", type=Path, default=None,
                    help="also link the file on this published page (with its map view and "
                         "no lifecycle layer)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = yaml.safe_load(args.config.read_text())
    data, _ = page_data(args.page)
    members = [(c["iso"], c["name"], c["aoi"]) for c in data["totals"]["europe"]["countries"]]
    args.out.mkdir(parents=True, exist_ok=True)
    entry = europe_leads(members, [Path(d) for d in cfg["leads_dirs"]], args.out / LEADS_FILE,
                         args.data_release_url.rstrip("/") + "/" + LEADS_FILE)
    (args.out / "europe_pv_leads_entry.json").write_text(json.dumps(entry, indent=1) + "\n")
    if args.patch_page:
        patch_published(args.patch_page, entry)
    print(json.dumps({k: v for k, v in entry.items() if k != "note"}, indent=1))


if __name__ == "__main__":
    main()

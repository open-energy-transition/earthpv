#!/usr/bin/env python
"""Build EuropePV's page from scripts/europepv_layout.py's outputs (earthpv.europepv_page).

    pixi run python scripts/europepv_page.py --layout data/europepv --out data/europepv/page
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

from earthpv.europepv_page import build


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--layout", type=Path, default=Path("data/europepv"))
    ap.add_argument("--out", type=Path, default=Path("data/europepv/page"))
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--weather-year", default="2024", help="atlite year for the generation tile")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(build(args.layout, args.out, args.config, args.weather_year))


if __name__ == "__main__":
    main()

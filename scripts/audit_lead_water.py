"""Show what the optional JRC water screen would do to a published lead file.

With earthpv installed, run e.g.
python scripts/audit_lead_water.py tunisia_pv_new_leads.geojson > water.csv

The input is the complete atlas export, not a set of verdicts. The screen
uses Planetary Computer. A blank wet fraction means no coverage, not dry land.
The CSV describes decisions only, not whether any installation is real.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

from earthpv.export import water_lead_screen


def audit(leads: gpd.GeoDataFrame) -> pd.DataFrame:
    """Preserve export order and reject ambiguous joins before fetching JRC data."""
    if leads.empty or leads.crs is None:
        raise ValueError("expected a non-empty georeferenced lead file")
    report = leads[["candidate_id", "placement"]].copy()
    if report.isna().any().any() or not report.candidate_id.is_unique:
        raise ValueError("expected unique candidate IDs and a placement for every lead")
    wet, drop = water_lead_screen(leads)
    report["ever_wet_frac"] = wet
    report["would_drop"] = drop
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geojson", type=Path)
    args = parser.parse_args()
    report = audit(gpd.read_file(args.geojson))
    report.to_csv(sys.stdout, index=False)
    print(f"{report.would_drop.sum()} of {len(report)} leads would be screened out, "
          f"{report.ever_wet_frac.isna().sum()} without water data", file=sys.stderr)

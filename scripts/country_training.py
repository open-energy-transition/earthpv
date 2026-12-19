"""Read a country's training-data switches and settings.

    python scripts/country_training.py <aoi> <osm_hardneg|roof_ignore|register_ignore|
        fine_tune_v28>
    python scripts/country_training.py <aoi> <register|register_cutoff|register_min_kwp|
        hard_negative_centers>

The environment variable of the setting's name in capitals wins over the file, then the
country's entry, then `defaults`. Used by scripts/run_country_compute.sh.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
KEYS = ("osm_hardneg", "roof_ignore", "register_ignore", "fine_tune_v28")


def setting(aoi: str, key: str):
    env = os.environ.get(key.upper())
    if env not in (None, ""):
        return env
    cfg = yaml.safe_load((REPO / "configs" / "country_training.yaml").read_text()) or {}
    entry = (cfg.get("countries") or {}).get(aoi) or {}
    return entry.get(key, (cfg.get("defaults") or {}).get(key))


def get(aoi: str, key: str) -> bool:
    if key not in KEYS:
        raise SystemExit(f"unknown switch {key!r}; known: {KEYS}")
    value = setting(aoi, key)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


if __name__ == "__main__":
    if sys.argv[2] in KEYS:
        print(int(get(sys.argv[1], sys.argv[2])))
    else:
        print(setting(sys.argv[1], sys.argv[2]) or "")

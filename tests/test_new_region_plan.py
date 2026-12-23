"""Check the label commands printed by `scripts/new_region.py plan`.

Its first command is taken from the printed text and handed to the script it names, with the
Overpass call replaced, so a command the shell or argparse would refuse fails here. No network.

Run with `pixi run -e default python tests/test_new_region_plan.py` (also collected by pytest,
which is not a declared dependency).
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import shlex
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]  # as when scripts/ is run


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _label_step(aoi: str) -> list[str]:
    """The commands of step 1, continuation lines joined."""
    keep, sys.argv = sys.argv, ["new_region.py", "plan", "--aoi", aoi]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            _load("new_region").main()
    except SystemExit as exc:
        assert not exc.code, exc
    finally:
        sys.argv = keep
    step = out.getvalue().split("  1. ")[1].split("  2. ")[0].replace("\\\n", " ")
    return [line.strip() for line in step.splitlines() if line.strip().startswith("pixi run")]


def _tiles(words: list[str]) -> list[tuple]:
    """Run the fetch stage offline and record the requested boxes."""
    import geopandas as gpd

    from earthpv import overpass

    asked = []

    def fetch(bbox, **kwargs):
        asked.append(bbox)
        return gpd.GeoDataFrame(geometry=gpd.points_from_xy([bbox[0]], [bbox[1]]), crs=4326)

    keep = sys.argv, overpass.fetch_solar_overpass
    overpass.fetch_solar_overpass = fetch
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            sys.argv = [*words, "--out-dir", tmp, "--fetch-only"]
            assert _load("overpass_labels_chunked").main() == 0
    except SystemExit as exc:
        raise AssertionError(f"the command does not parse: {' '.join(words)}") from exc
    finally:
        logging.disable(previous)
        sys.argv, overpass.fetch_solar_overpass = keep
    return asked


def test_a_large_area_is_pulled_in_small_tiles():
    """Countries on both sides of Greenwich, and a state as large as one."""
    from earthpv.config import Settings

    for aoi in ("morocco", "chile", "bulgaria", "texas"):
        commands = _label_step(aoi)
        pull = commands[0]
        words = shlex.split(pull)
        assert words[:4] == ["pixi", "run", "python", "scripts/overpass_labels_chunked.py"], words
        boxes, whole = _tiles(words[3:]), Settings.load().aois[aoi]["bbox"]
        assert max(max(b[2] - b[0], b[3] - b[1]) for b in boxes) <= 2.5 + 1e-9, (aoi, boxes[0])
        covered = [f(b[k] for b in boxes) for k, f in enumerate((min, min, max, max))]
        assert all(abs(a - b) < 1e-9 for a, b in zip(covered, whole)), (aoi, covered, whole)
        assert commands[1:] == [f"pixi run python scripts/drop_solar_thermal.py --aoi {aoi}"]


def test_a_small_area_is_one_query():
    commands = _label_step("kosovo")
    pull = commands[0]
    assert "earthpv overpass-labels --bbox" in pull and "--iso3 XKX" in pull, pull
    assert commands[1:] == ["pixi run python scripts/drop_solar_thermal.py --aoi kosovo"]


def main() -> None:
    failed = 0
    for name, test in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
        try:
            test()
            print(f"ok    {name}")
        except (AssertionError, ValueError) as exc:
            failed += 1
            print(f"FAIL  {name}: {exc or 'assertion'}")
    if failed:
        raise SystemExit(f"{failed} failed")


if __name__ == "__main__":
    main()

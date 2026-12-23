"""Self-tests for `scripts/europepv_atlite.py` on a tiny grid, without atlite or weather.

A stand-in for `atlite.Cutout` answers every cell with a capacity factor of 1, so a row's
output is the capacity that reached the matrix and the right answers are known in advance:
5 MW at cell (0, 0) and 7 MW at cell (2, 1) of a 3 x 2 grid are 12 MW, or an error.

Run with `pixi run -e default python tests/test_europepv_atlite.py` (also collected by
pytest, which is not a declared dependency).
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml

ROOT = Path(__file__).resolve().parents[1]
SIZE = {}  # the weather file's columns and rows, by path


class FakeCutout:
    def __init__(self, path):
        nx, ny = SIZE[path]
        x, y = 0.3 * np.arange(nx) - 12.0, 0.3 * np.arange(ny) + 33.0
        self.data = xr.Dataset(coords={"x": x, "y": y})
        gx, gy = np.meshgrid(x, y)
        self.grid = pd.DataFrame({"x": gx.ravel(), "y": gy.ravel()})

    def pv(self, panel, orientation, matrix=None, index=None, aggregate_time=None):
        if matrix is None:
            return xr.DataArray(np.ones(len(self.grid)), dims="cell")
        rows = np.repeat(np.asarray(matrix.sum(axis=1)), 2, axis=1)  # two hours at full output
        return xr.DataArray(rows, dims=("row", "time"), coords={"row": index, "time": [0, 1]})


_spec = importlib.util.spec_from_file_location(
    "europepv_atlite", ROOT / "scripts" / "europepv_atlite.py")
step = importlib.util.module_from_spec(_spec)
_previous = sys.modules.get("atlite")
sys.modules["atlite"] = types.SimpleNamespace(Cutout=FakeCutout)
try:
    _spec.loader.exec_module(step)
finally:
    if _previous is None:
        del sys.modules["atlite"]
    else:
        sys.modules["atlite"] = _previous


def _run(cells: list[tuple], weather: tuple[int, int]) -> dict:
    """summary.json for `cells` [(country, kx, ky, rooftop MW)] on a configured 3 x 2 grid."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        SIZE["weather.nc"] = weather
        (tmp / "config.yaml").write_text(yaml.safe_dump({
            "cutout": {"name": "tiny", "x": [-12.0, -11.4], "y": [33.0, 33.3], "dx": 0.3,
                       "dy": 0.3, "weather": {"2013": "weather.nc"}},
            "pv": {"panel": "CSi", "orientation": {"slope": 35.0, "azimuth": 180.0}}}))
        frame = pd.DataFrame(cells, columns=["country", "kx", "ky", "best_roof_mw"])
        frame.assign(best_ground_mw=0.0, best_unk_mw=0.0).to_parquet(
            tmp / "europepv_cutout_by_country.parquet")
        keep, sys.argv = sys.argv, ["x", "--year", "2013", "--config", str(tmp / "config.yaml"),
                                    "--layout", str(tmp)]
        try:
            step.main()
        finally:
            sys.argv = keep
        return json.loads((tmp / "atlite" / "2013" / "summary.json").read_text())


BOTH = [("ES", 0, 0, 5.0), ("PT", 2, 1, 7.0)]


def test_a_weather_file_on_the_whole_grid_keeps_everything():
    got = _run(BOTH, (3, 2))
    assert got["mw"] == 12.0 and set(got["countries"]) == {"ES", "PT"}


def test_a_shorter_weather_file_is_refused_where_it_would_drop_capacity():
    for weather in ((2, 2), (3, 1)):  # a column short, a row short
        try:
            got = _run(BOTH, weather)
        except SystemExit as exc:
            assert "7 MW" in str(exc) and "PT" in str(exc) and "ES" not in str(exc), exc
        else:
            raise AssertionError(f"{weather}: 7 MW dropped, reported as {got['mw']} MW")


def test_a_small_rooftop_is_not_reported_as_zero():
    try:
        _run([("PT", 2, 1, 0.005)], (2, 2))
    except SystemExit as exc:
        assert "0.005 MW" in str(exc), exc
    else:
        raise AssertionError("small rooftop dropped")


def test_a_shorter_weather_file_is_fine_where_nothing_stands():
    assert _run([("ES", 0, 0, 5.0), ("PT", 2, 1, 0.0)], (2, 2))["mw"] == 5.0


def test_capacity_outside_the_configured_grid_is_left_out_as_documented():
    """The Canary Islands, Madeira and the Azores: beyond every edge, on any weather file."""
    islands = [("ES", -40, -9, 100.0), ("PT", 1, -1, 30.0), ("PT", 3, 0, 20.0)]
    assert _run(BOTH + islands, (3, 2))["mw"] == 12.0


def main() -> None:
    failed = 0
    for name, test in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
        try:
            test()
            print(f"ok    {name}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {name}: {exc or 'assertion'}")
    if failed:
        raise SystemExit(f"{failed} failed")


if __name__ == "__main__":
    main()

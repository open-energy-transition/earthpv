"""What the surface-water lead screen may drop, on a synthetic water tile, offline.

`surface_water.water_history` runs for real on an invented JRC tile: one pond, one reservoir,
dry land and sea (no data). The screen exists to drop leads on pans and ponds; these tests
hold what it must never drop: anything on a roof, a lead the water data does not cover, a
panel that merely stands near water, and any lead in a country where real solar floats or
stands on wet ground (India, Vietnam). A floating plant and a pond read exactly alike to it,
which is why that last guard is a country switch and not a threshold.

Run with `pixi run -e default python tests/test_water_screen.py` (also collected by pytest,
which is not a declared dependency).
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import numpy as np
from affine import Affine
from shapely.geometry import box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pystac_client
import rasterio

from earthpv import export, surface_water

PX = 0.00025  # JRC's pixel, about 28 m
T = Affine(PX, 0, 70.0, 0, -PX, 30.0)  # the tile's north-west corner at 70 E, 30 N
N = 400  # pixels a side


def _tile() -> np.ndarray:
    """(extent, occurrence): 1 where ever wet; 255 is sea, no data."""
    a = np.zeros((2, N, N), dtype=np.uint8)
    a[:, 100:104, 100:104] = [[[1]], [[40]]]    # a pond of 4 x 4 pixels, seasonal
    a[:, 200:240, 200:240] = [[[1]], [[95]]]    # a reservoir
    a[:, :, 380:] = 255
    return a


def _at(col: float, row: float, w: float, h: float):
    """An outline `w` x `h` pixels, its north-west corner at (col, row)."""
    x, y = 70.0 + col * PX, 30.0 - row * PX
    return box(x, y - h * PX, x + w * PX, y)


OUTLINES = {
    "pond": _at(100.1, 100.1, 3.8, 3.8),
    "floating plant": _at(210.1, 210.1, 8, 8),
    "dark roof": _at(50.1, 50.1, 1, 1),
    "roof JRC once called water": _at(101.1, 101.1, 1, 1),
    "panels beside the pond": _at(104.1, 100.1, 3.8, 3.8),
    "panels with a corner in the pond": _at(103.1, 103.1, 4.8, 4.8),
    "a quarter wet": _at(103.1, 100.1, 3.8, 3.8),  # 4 of its 16 pixels
    "just under a quarter": _at(103.1, 101.1, 3.8, 3.8),  # 3 of 16
    "at sea": _at(390.1, 50.1, 3, 3),
}
ROOFS = {"dark roof", "roof JRC once called water"}


def _leads(names=tuple(OUTLINES), **columns) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({
        "name": list(names),
        "placement": ["rooftop" if n in ROOFS else "no_building" for n in names], **columns,
    }, geometry=[OUTLINES[n] for n in names], crs=4326)


class _Source:
    """As much of an open raster as `water_history` asks for."""

    transform, height, width = T, N, N

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _screen(leads) -> tuple[dict, set]:
    """({name: share ever wet}, {names dropped}) with the synthetic tile in JRC's place."""
    asset = types.SimpleNamespace(href="synthetic.tif")
    item = types.SimpleNamespace(assets={"extent": asset, "occurrence": asset})
    catalogue = types.SimpleNamespace(
        search=lambda **k: types.SimpleNamespace(items=lambda: [item]))
    tile = _tile()

    def fetch_block(hrefs, tag, r, c, shape):
        return tile[:, r * 512:(r + 1) * 512, c * 512:(c + 1) * 512]

    with (
        patch.object(pystac_client.Client, "open", return_value=catalogue),
        patch.object(rasterio, "open", return_value=_Source()),
        patch.object(surface_water, "_token", return_value="token"),
        patch.object(surface_water, "_fetch_block", side_effect=fetch_block),
    ):
        wet, drop = export.water_lead_screen(leads)
    return dict(zip(leads["name"], wet)), set(leads["name"][drop])


def test_ponds_go_and_everything_else_that_should_stay_stays():
    wet, dropped = _screen(_leads())
    assert wet["pond"] == 1.0 and wet["dark roof"] == 0.0, wet
    assert dropped == {"pond", "floating plant", "a quarter wet"}, (dropped, wet)


def test_a_roof_is_never_dropped_however_wet_it_reads():
    wet, dropped = _screen(_leads(["roof JRC once called water"]))
    assert wet["roof JRC once called water"] == 1.0 and not dropped


def test_panels_near_water_stay():
    wet, dropped = _screen(_leads(["panels beside the pond", "panels with a corner in the pond"]))
    assert wet["panels beside the pond"] == 0.0, wet
    assert 0 < wet["panels with a corner in the pond"] < export.WATER_EVER_WET_MIN, wet
    assert not dropped


def test_the_line_is_a_quarter_of_the_outline():
    wet, dropped = _screen(_leads(["a quarter wet", "just under a quarter"]))
    assert wet == {"a quarter wet": 4 / 16, "just under a quarter": 3 / 16}, wet
    assert dropped == {"a quarter wet"}, dropped


def test_no_data_is_not_water():
    wet, dropped = _screen(_leads(["at sea"]))
    assert np.isnan(wet["at sea"]) and not dropped


def test_a_lead_kept_for_a_person_to_check_is_not_dropped():
    _, dropped = _screen(_leads(["pond"], steep_review=[True]))
    assert not dropped


def test_no_leads():
    wet, drop = export.water_lead_screen(_leads([]))
    assert len(wet) == len(drop) == 0


def test_a_floating_plant_reads_like_a_pond_so_india_and_vietnam_are_switched_off():
    wet, _ = _screen(_leads(["pond", "floating plant"]))
    assert wet["pond"] == wet["floating plant"] == 1.0
    for aoi in ("india", "vietnam", "gujarat", "indonesia"):
        assert not export.lead_water_screen_enabled(aoi), aoi
    for aoi in ("pakistan", "egypt", "namibia"):
        assert export.lead_water_screen_enabled(aoi), aoi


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

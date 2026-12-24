"""Self-tests for `compose`'s opt-in `roi_features` cells (power lines and the like).

Synthetic geometry on a 6 x 4 grid of 0.1 degree cells, so every expected cell can be read off
the coordinates; no network, no imagery. What has to hold: cells are the ones the features
touch, on the AOI's own lattice; nothing outside the border is searched, not even where a line
runs along it on the far side; and the selection without the key, and the order of the cells
it already had with it, stay exactly as they were, so a resumed run is unchanged.

Run with `pixi run -e default python tests/test_compose_roi.py` (also collected by pytest,
which is not a declared dependency).
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from earthpv import compose

X0, Y0 = 10.0, 50.0
CFG = {"bbox": [X0, Y0, X0 + 0.6, Y0 + 0.4], "grid_origin": [X0, Y0]}
# Buildings per cell: (0, 0) dense, (1, 0) below the floor, (5, 3) dense.
COUNTS = pd.DataFrame({"ix": [0, 5, 1], "iy": [0, 3, 0], "n": [5000, 2000, 10]})


def at(cx: float, cy: float) -> tuple[float, float]:
    """A position in cell units: (2.5, 1.5) is the middle of cell (2, 1)."""
    return X0 + cx * 0.1, Y0 + cy * 0.1


def select(features=None, boundary=None, ring=0, labels=frozenset(), crs=4326, suffix=".geojson"):
    """The (ix, iy) cells `populated_cells` returns, in order, and the frame itself."""
    keep = compose._aoi_boundary, compose._point_cell_counts, compose._solar_label_cells
    compose._aoi_boundary = lambda *a: None if boundary is None else gpd.GeoDataFrame(
        geometry=[boundary], crs=4326)
    compose._point_cell_counts = lambda *a: COUNTS.copy()
    compose._solar_label_cells = lambda *a, **k: set(labels)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {**CFG, "ring_cells": ring}
            if features is not None:
                path = Path(tmp) / f"lines{suffix}"
                gdf = gpd.GeoDataFrame(geometry=list(features), crs=4326).to_crs(crs)
                gdf.to_parquet(path) if suffix == ".parquet" else gdf.to_file(path)
                cfg["roi_features"] = str(path)
            cells = compose.populated_cells("testland", cfg, None, min_buildings=1000)
    finally:
        compose._aoi_boundary, compose._point_cell_counts, compose._solar_label_cells = keep
    return list(zip(cells.ix.tolist(), cells.iy.tolist())), cells


LINE = LineString([at(0.5, 0.5), at(3.5, 0.5)])  # through cells 0 to 3 of the bottom row


def test_without_the_key_nothing_changes():
    assert select()[0] == [(0, 0), (5, 3)]


def test_a_line_adds_the_cells_it_crosses_after_the_ones_already_there():
    got, cells = select([LINE])
    assert got[:2] == [(0, 0), (5, 3)]
    assert got[2:] == [(1, 0), (2, 0), (3, 0)], got  # the one with buildings first
    added = cells.iloc[2]
    assert added.n == 10 and abs(added.lon0 - (X0 + 0.1)) < 1e-9 and abs(added.lat0 - Y0) < 1e-9


def test_duplicates_overlaps_and_known_cells_count_once():
    got, _ = select([LINE, LINE, LineString([at(2.2, 0.2), at(2.8, 0.8)])])
    assert len(got) == len(set(got)) == 5


def test_a_diagonal_adds_every_cell_on_its_way_and_no_other():
    got, _ = select([LineString([at(2.5, 1.2), at(4.5, 2.8)])])
    assert set(got[2:]) == {(2, 1), (3, 1), (3, 2), (4, 2)}, got


def test_outside_the_grid_nothing_is_added():
    far = [LineString([at(-3.5, 0.5), at(-0.5, 0.5)]), LineString([at(6.5, 1.5), at(9.5, 1.5)]),
           LineString([at(1.5, -2), at(1.5, -0.5)])]
    assert select(far)[0] == [(0, 0), (5, 3)]
    got, _ = select([LineString([at(-2, 1.5), at(1.5, 1.5)])])  # comes in from the west
    assert set(got[2:]) == {(0, 1), (1, 1)}, got


def test_a_snapped_grid_does_not_expand_the_search_area():
    # Both points are inside edge cells but outside the configured region.
    with patch.dict(CFG, bbox=[*at(0.2, 0.2), *at(5.8, 3.8)]):
        got, _ = select([Point(at(0.1, 2)), Point(at(5.9, 2)), Point(at(3.5, 1.5))])
    assert got == [(0, 0), (5, 3), (3, 1)], got


def test_only_the_part_inside_the_border_counts():
    border = box(*at(0, 0), *at(3.5, 4))  # cuts through the fourth column
    beyond = [LineString([at(3.8, 0), at(3.8, 4)]), LineString([at(4.5, 0), at(4.5, 4)])]
    got, _ = select([LINE, *beyond], boundary=border)
    assert (3, 0) in got  # LINE ends on the border, inside that cell
    # The line at 3.8 runs through border cells, but on the neighbour's side of them.
    assert not set(got[2:]) & {(3, 1), (3, 2), (3, 3), (4, 0), (4, 1)}, got


def test_the_ring_is_not_grown_around_the_line():
    """`ring_cells` widens around buildings and mapped solar; the lines come after it."""
    ring_only, _ = select(ring=1)
    both, _ = select([LineString([at(2.5, 0.5), at(4.5, 0.5)])], ring=1)
    assert both[:len(ring_only)] == ring_only
    assert set(both[len(ring_only):]) == {(2, 0), (3, 0), (4, 0)}, both


def test_label_cells_keep_their_place():
    got, _ = select([LINE], labels={(4, 1)})
    assert got[:3] == [(4, 1), (0, 0), (5, 3)]
    assert set(got[3:]) == {(1, 0), (2, 0), (3, 0)}


def test_other_projections_formats_and_shapes():
    substations = [Point(at(2.5, 2.5)), Polygon([at(3.1, 2.1), at(3.9, 2.1), at(3.5, 2.9)])]
    for crs, suffix in ((3857, ".gpkg"), (4326, ".parquet")):
        got, _ = select([LINE, *substations], crs=crs, suffix=suffix)
        assert set(got[2:]) == {(1, 0), (2, 0), (3, 0), (2, 2), (3, 2)}, (crs, got)


def _added(path: Path) -> tuple[set, list[str]]:
    """The cells `path`'s features add to an empty selection, and the warnings logged."""
    class Warnings(logging.Handler):
        def __init__(self):
            super().__init__(logging.WARNING)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    log, none = Warnings(), pd.DataFrame(columns=["ix", "iy", "n", "lon0", "lat0"])
    compose.log.addHandler(log)
    try:
        got = compose._add_feature_cells(none, path, COUNTS, (X0, Y0, X0 + 0.6, Y0 + 0.4), None)
    finally:
        compose.log.removeHandler(log)
    return set(zip(got.ix.tolist(), got.iy.tolist())), log.lines


def test_every_layer_of_a_file_is_read():
    """An OpenStreetMap extract keeps its nodes in the first layer and its lines in another."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "extract.gpkg"
        gpd.GeoDataFrame(geometry=[Point(at(5.5, 3.5))], crs=4326).to_file(path, layer="points")
        gpd.GeoDataFrame(geometry=[LINE], crs=4326).to_crs(3857).to_file(path, layer="lines")
        got, warnings = _added(path)
        assert got == {(5, 3), (0, 0), (1, 0), (2, 0), (3, 0)} and not warnings, (got, warnings)
        with contextlib.closing(sqlite3.connect(path)) as db:  # as QGIS does, saving a style
            db.execute("CREATE TABLE layer_styles (id INTEGER PRIMARY KEY, styleName TEXT)")
            db.execute("INSERT INTO layer_styles (styleName) VALUES ('red')")
            db.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier) "
                       "VALUES ('layer_styles', 'attributes', 'layer_styles')")
            db.commit()
        assert "layer_styles" in set(gpd.list_layers(path).name)
        assert _added(path)[0] == got
        osm = Path(tmp) / "extract.osm"
        nodes = "".join(f'<node id="{k}" lon="{x}" lat="{y}" version="1"/>'
                        for k, (x, y) in enumerate(LINE.coords, start=1))
        osm.write_text(f'<osm version="0.6">{nodes}<way id="9" version="1"><nd ref="1"/>'
                       '<nd ref="2"/><tag k="power" v="line"/></way></osm>')
        assert _added(osm)[0] == {(0, 0), (1, 0), (2, 0), (3, 0)}


def test_a_file_that_touches_nothing_here_says_so():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "swapped.gpkg"  # latitude and longitude the wrong way round
        gpd.GeoDataFrame(geometry=[LineString([(y, x) for x, y in LINE.coords])],
                         crs=4326).to_file(path)
        got, warnings = _added(path)
        assert not got and len(warnings) == 1 and "touch no cell" in warnings[0], warnings


def test_a_network_merged_into_one_feature_adds_the_same_cells():
    lines = [LINE, LineString([at(2.5, 1.2), at(4.5, 2.8)])]
    assert set(select(lines)[0]) == set(select([MultiLineString(lines)])[0])


def test_a_missing_file_is_an_error_not_an_empty_search():
    keep = dict(CFG)
    CFG["roi_features"] = "/nonexistent/lines.gpkg"
    try:
        select()
    except FileNotFoundError as exc:
        assert "roi_features" in str(exc)
    else:
        raise AssertionError("a mistyped path silently searched nothing")
    finally:
        CFG.clear()
        CFG.update(keep)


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

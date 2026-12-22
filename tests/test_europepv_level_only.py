"""Focused checks for EuropePV's gross, non-spatial state-3 register totals.

Run as a plain script (pytest is not a project dependency):
    PYTHONPATH=src .pixi/envs/default/bin/python tests/test_europepv_level_only.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import europepv_below400 as below400  # noqa: E402
import europepv_layout as layout  # noqa: E402
import sub400_band as sb  # noqa: E402
from earthpv import cutout_layout as cl  # noqa: E402
from earthpv.europepv_page import _and, _level_scope, _mw_unit  # noqa: E402

KEYS = ("sub400_central_cells", "ge400_roof_cells",
        "global_sub400_central_cells", "global_ge400_roof_cells")


def write_page(path: Path, sub400: bool, ge400_evidence: bool | None = False,
               ge400_mwp: float = 0.0) -> None:
    # Current pages always emit this component, even at zero with no ge400 input.
    components = {"ge400_roof": {"mwp": ge400_mwp if ge400_evidence else 0.0}}
    totals = {
        "small_rooftop_status": {"measured": sub400},
        "uncertainty": {"components": components},
    }
    if ge400_evidence is not None:
        totals["roofclf_weighting"] = (
            {"ge400_roof": "probability"} if ge400_evidence else {})
    data = {"totals": totals}
    path.write_text(f'<script id="pv" type="application/json">{json.dumps(data)}</script>')


def test_record_requires_level_and_declared_basis() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "example").mkdir()
        record = root / "example" / "level_only.json"
        record.write_text(json.dumps({"level_mw": 12.5, "capacity_basis": "DC"}))
        cfg = {"below400": {"example": {"level_only": True}}, "level_only_dir": str(root)}
        assert layout.level_only_record("example", cfg)["level_mw"] == 12.5
        record.write_text(json.dumps({"level_mw": 12.5}))
        try:
            layout.level_only_record("example", cfg)
        except SystemExit as e:
            assert "capacity_basis" in str(e)
        else:
            raise AssertionError("a record with no declared capacity basis was accepted")


def test_stale_cell_halves_are_independent() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        write_page(page, sub400=False)
        out = layout.level_only_inputs({k: "stale" for k in KEYS}, {}, page, {"level_mw": 1})
        assert all(out[k] is None for k in KEYS)

        # A ge400-only page keeps its genuine replacement while stale sub-400 is removed.
        write_page(page, sub400=False, ge400_evidence=True, ge400_mwp=10.0)
        inp = {k: "stale" for k in KEYS}
        out = layout.level_only_inputs(inp, {}, page, {"level_mw": 1})
        assert out["sub400_central_cells"] is None
        assert out["global_sub400_central_cells"] is None
        assert out["ge400_roof_cells"] == "stale"
        assert out["global_ge400_roof_cells"] == "stale"

        # Explicit config wins, and a published sub-400 half is preserved independently.
        write_page(page, sub400=True)
        inp = {k: "stale" for k in KEYS}
        inp["sub400_central_cells"] = "explicit"
        out = layout.level_only_inputs(
            inp, {"sub400_central_cells": "explicit"}, page, {"level_mw": 1})
        assert out["sub400_central_cells"] == "explicit"
        assert out["global_sub400_central_cells"] == "stale"
        assert out["ge400_roof_cells"] is None
        assert out["global_ge400_roof_cells"] is None

        # Zero capacity is still published ge400 evidence and must not be cleared.
        write_page(page, sub400=False, ge400_evidence=True, ge400_mwp=0.0)
        out = layout.level_only_inputs({k: "stale" for k in KEYS}, {}, page, {"level_mw": 1})
        assert out["ge400_roof_cells"] == "stale"
        assert out["global_ge400_roof_cells"] == "stale"

        # Missing schemas are ambiguous and fail closed.
        write_page(page, sub400=False, ge400_evidence=None)
        try:
            layout.level_only_inputs({k: "stale" for k in KEYS}, {}, page, {"level_mw": 1})
        except SystemExit as e:
            assert "no ge400 weighting evidence" in str(e)
        else:
            raise AssertionError("ambiguous ge400 evidence was cleared")


def test_gross_status_never_makes_a_net_increment() -> None:
    rec = {"level_mw": 100.0, "capacity_basis": "AC", "placement": "any",
           "size_scope": "register_class", "below400_scope": False,
           "method": "register total", "register": "example"}
    status = layout.below400_status({"level_only_record": rec}, {}, {}, {})
    assert status["small_pv_level_only"] is True
    assert status["below400_level_only"] is False
    assert status["below400_measured"] is False
    assert status["below400_gross_level_mw"] == 100.0
    assert status["below400_capacity_basis"] == "AC"
    assert "not added to Best" in status["below400_overlap"]
    assert not any(k.startswith("best_level_only") for k in status)

    rec = {**rec, "capacity_basis": "DC", "placement": "roof", "below400_scope": True}
    status = layout.below400_status({"level_only_record": rec}, {}, {}, {})
    assert status["below400_level_only"] is True
    assert status["below400_measured"] is False  # still no cell allocation
    assert status["below400_gross_level_mw"] == 100.0


def test_builder_reads_gross_total_without_a_fit() -> None:
    original = sb.registers

    def fake_registers():
        return {"fake": {
            "short": "Fake register", "name": "Fake register", "resolution": "national",
            "national": {"small_rooftop_mw": 12.5}, "vintage": "2026-01-01",
        }}

    sb.registers = fake_registers
    try:
        with tempfile.TemporaryDirectory() as tmp:
            rec = below400.build_level_only(
                "fake", {"registers": ["fake"], "placement": "any", "capacity_basis": "DC"},
                Path(tmp))
            assert rec["level_mw"] == 12.5
            assert rec["capacity_basis"] == "DC"
            assert rec["method"] == "register total"
            assert rec["source_fit"] is None
            assert list((Path(tmp) / "fake").glob("*.parquet")) == []
    finally:
        sb.registers = original


def test_builder_refuses_undeclared_or_invalid_sub400_claims() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        try:
            below400.build_level_only(
                "czechia", {"registers": ["czechia"], "placement": "any"}, Path(tmp))
        except SystemExit as e:
            assert "capacity_basis" in str(e)
        else:
            raise AssertionError("an undeclared capacity basis was accepted")
        try:
            below400.build_level_only(
                "czechia",
                {"registers": ["czechia"], "placement": "roof", "below400_scope": True,
                 "capacity_basis": "AC"},
                Path(tmp))
        except SystemExit as e:
            assert "capacity_basis: DC" in str(e)
        else:
            raise AssertionError("an AC register was marked as DC rooftop below 400 m2")


def test_empty_names_and_units() -> None:
    assert _and([]) == ""
    assert _mw_unit("DC") == "MWp"
    assert _mw_unit("AC") == "MWac"
    assert _mw_unit("unstated") == "MW (basis unstated)"
    status = {
        "ES": {"below400_scope_kind": "region", "below400_scope_label": "Catalonia"},
        "NO": {"below400_scope_kind": "register", "below400_scope_label": "elhub"},
    }
    names = {"ES": "Spain", "NO": "Norway"}
    assert _level_scope(status, names, "ES") == "Catalonia (Spain)"
    assert _level_scope(status, names, "NO") is None


def test_every_size_register_is_not_a_below400_proof() -> None:
    assert not layout.every_size_register({})
    assert not layout.every_size_register(
        {"below400_record": {"registers": [{"level_overlap": None}]}})
    assert layout.every_size_register(
        {"below400_record": {"registers": [{"level_overlap": {"scale": 0.99}}]}})


def test_cell_content_hash() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cells.parquet"
        path.write_bytes(b"abc")
        assert layout.file_sha256(path) == hashlib.sha256(b"abc").hexdigest()
        path.write_bytes(b"abd")
        assert layout.file_sha256(path) != hashlib.sha256(b"abc").hexdigest()


def test_split_preserves_item_values_and_areas() -> None:
    grid = cl.CutoutGrid(x0=0.05, y0=0.05, dx=0.1, dy=0.1, nx=1, ny=1)
    items = cl._items(["a", "a"], [0.06, 0.07], [0.06, 0.07], [2.0, 3.0],
                      ["roof|S|in", "ground|S|in"], [100.0, 500.0])
    parts = pd.DataFrame({"cell": ["b"], "kx": [0], "ky": [0], "frac": [1.0]})
    values = pd.Series([10.0, 5.0], index=["a", "b"])
    pieces, by_area, item_values = cl.split(values, items, parts, "roof|U|in", grid)
    assert abs(pieces["v"].sum() - 15.0) < 1e-9
    assert abs(by_area - 1.0 / 3.0) < 1e-9  # cell b is one third of the total value
    located = item_values[item_values["cell"] == "a"].sort_values("area_m2")
    assert located["v"].tolist() == [4.0, 6.0]
    assert located["area_m2"].tolist() == [100.0, 500.0]
    area_only = item_values[item_values["cell"] == "b"].iloc[0]
    assert area_only["v"] == 5.0
    assert pd.isna(area_only["area_m2"])


def main() -> None:
    test_record_requires_level_and_declared_basis()
    test_stale_cell_halves_are_independent()
    test_gross_status_never_makes_a_net_increment()
    test_builder_reads_gross_total_without_a_fit()
    test_builder_refuses_undeclared_or_invalid_sub400_claims()
    test_empty_names_and_units()
    test_every_size_register_is_not_a_below400_proof()
    test_cell_content_hash()
    test_split_preserves_item_values_and_areas()
    print("EuropePV gross level-only checks passed")


if __name__ == "__main__":
    main()

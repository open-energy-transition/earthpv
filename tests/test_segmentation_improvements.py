"""Synthetic regression tests for register masks, v28 fine-tuning and whole-cell selection."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import yaml
from rasterio.transform import from_origin
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from earthpv.chips import burn_register_ignore, load_register_points  # noqa: E402
from fine_tune_v28 import make_config  # noqa: E402
from register_ignore import apply_register_ignore  # noqa: E402
import wholecell_select  # noqa: E402


def test_register_mask_and_rewrite() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mask_path = root / "mask.tif"
        transform = from_origin(500000, 5700000, 10, 10)
        with rasterio.open(
            mask_path, "w", driver="GTiff", width=20, height=20, count=1,
            dtype="int16", crs="EPSG:32632", transform=transform,
        ) as dst:
            dst.write(np.zeros((20, 20), dtype="int16"), 1)
        index = pd.DataFrame([
            {"chip_id": "a", "split": "train", "mask": str(mask_path)},
            {"chip_id": "b", "split": "val", "mask": str(mask_path)},
        ])
        index_path = root / "index.parquet"
        index.to_parquet(index_path)
        register_path = root / "register.parquet"
        gpd.GeoDataFrame(
            {"kwp": [50.0]}, geometry=[Point(500100, 5699900)], crs="EPSG:32632"
        ).to_parquet(register_path)
        points = load_register_points(register_path)
        summary = apply_register_ignore(index_path, root / "out", points, register_path)
        assert summary["masks_changed"] == 1
        result = pd.read_parquet(root / "out" / "index.parquet")
        assert result.loc[0, "mask"] != str(mask_path)
        assert result.loc[1, "mask"] == str(mask_path)
        with rasterio.open(result.loc[0, "mask"]) as src:
            assert (src.read(1) == -1).sum() > 0
        raw = gpd.GeoDataFrame(
            {"radius_m": [30.0]}, geometry=[Point(500100, 5699900)], crs="EPSG:32632"
        )
        original = np.zeros((20, 20), dtype="int16")
        original[0, 0] = 1
        updated, n = burn_register_ignore(original, raw, transform, "EPSG:32632")
        assert n > 0 and updated[0, 0] == 1


def test_finetune_config() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        index_path = root / "index.parquet"
        pd.DataFrame({"split": ["train", "train", "val"]}).to_parquet(index_path)
        source = root / "source.yaml"
        source.write_text(yaml.safe_dump({
            "data": {"index_path": "old", "batch_size": 8},
            "task": {"loss": "tversky", "tversky_args": {"alpha": 0.3, "beta": 0.7}},
            "trainer": {"max_epochs": 60, "accumulate_grad_batches": 2},
        }))
        out = make_config(
            source, index_path, root / "model", root / "v28.ckpt", root / "ft.yaml"
        )
        cfg = yaml.safe_load(out.read_text())
        assert cfg["init_from"] == str(root / "v28.ckpt")
        assert cfg["data"]["index_path"] == str(index_path)
        assert cfg["task"]["loss"] == "tversky"
        assert cfg["task"]["model_args"]["backbone_pretrained"] is False
        assert cfg["trainer"]["max_epochs"] == 6
        assert cfg["task"]["scheduler_hparams"]["milestones"]


def test_wholecell_decision() -> None:
    curve = pd.DataFrame([
        {"model": "a", "thr": 0.3, "unmapped_objects_per_1000km2": 2.0, "flagged_km2": 1.0},
        {"model": "a", "thr": 0.9, "unmapped_objects_per_1000km2": 0.2, "flagged_km2": 0.2},
        {"model": "b", "thr": 0.3, "unmapped_objects_per_1000km2": 1.0, "flagged_km2": 1.0},
        {"model": "b", "thr": 0.9, "unmapped_objects_per_1000km2": 0.1, "flagged_km2": 0.1},
    ])
    inst = pd.DataFrame({
        "area_m2": [500] * 4,
        "placement": ["rooftop", "rooftop", "ground", "ground"],
        "p_a": [0.8, 0.1, 0.8, 0.1],
        "p_b": [0.8, 0.8, 0.1, 0.1],
    })
    groups = {
        "rooftop_400_5000": inst.placement.eq("rooftop"),
        "ground_ge400": inst.placement.eq("ground"),
    }
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cells = root / "cells.txt"
        cells.write_text("c0\nc1\nc2\nc3\n")

        def fake_curve(aoi, subset, dirs, labels, thresholds, log_every=0):
            return curve.copy(), inst.copy(), groups, 10.0, Path("labels.parquet")

        with patch.object(wholecell_select, "_ensure_prob_dirs", return_value=({"a": root, "b": root}, [])), \
             patch.object(wholecell_select, "curve_table", side_effect=fake_curve):
            result = wholecell_select.select_whole_cell(
                "test", {"a": Path("a.ckpt"), "b": Path("b.ckpt")},
                {"a": 0.3, "b": 0.3}, cells_file=cells, reference="b", preferred="b",
                work=root / "work", keep_rasters=True,
            )
        assert result["chosen"] == "b"
        assert result["threshold"] == 0.3
        assert result["confirmed"]


if __name__ == "__main__":
    test_register_mask_and_rewrite()
    test_finetune_config()
    test_wholecell_decision()
    print("segmentation improvement tests passed")

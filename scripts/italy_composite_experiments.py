"""Italy-only resumable composite ablation; experimental outputs never enter production.

All variants hold the window, 12-item cap, production GeoBox, nearest resampling, Earth
Search provider, SCL/DN mask and BOA-offset correction constant:
* tile-median: coverage/eo:cloud_cover ranking + median (control);
* scl-median: cell-local SCL ranking + median (A alone);
* tile-adaptive: control's exact item IDs + adaptive reducer (B alone);
* scl-adaptive: SCL item IDs + adaptive reducer (interaction).

SCL cloudiness is 1 - (SCL 4/5/6/7 pixels / all cell pixels), so cloud, shadow, snow and
missing SCL are unusable. The production full-coverage guard remains the first sort key.
Every candidate's SCL is read only for A, in one `groupby="id"` call that preserves input
order (odc.stac otherwise sorts by time and can attach scores to the wrong scene). Atomic
selection manifests make resume reuse the original item IDs. Median and adaptive outputs for
a ranking come from one loaded stack. v1 outputs were quarantined after this ordering bug;
v2 is the first valid SCL-scored version.
The per-band/pixel adaptive reducer uses an inlier mean when n >= 4 and inliers are at least
max(3, ceil(n/2)), else the median. Its bright-only modified-z mask (MAD, minimum 50 DN)
never rejects dark PV.

Atomic tiled/overviewed GeoTIFFs go only to
<experimental_root>/composite/v2/<variant>/composites/<cell>/composite_0.tif, tagged
earthpv_experimental=true with config/scene hashes. Never symlink them into data/composites.
Production COGs are read-only and supply the exact grid. Tile-median is an internal control,
not a claim of bit-identity with production (provider/archive history can differ).

Cheap checks (no STAC and no output writes)::

    EXP=/run/media/tobi/b20cbdca-5a92-4cc0-a21d-48d30839b238/earthpv/italy_resnet_experiments
    CELLS=/absolute/path/to/italy_cells.txt     # one NNNN_NNNN name per line
    mkdir -p "$EXP/tmp"
    ln -s "$EXP/tmp" /tmp/earthpv-itmp  # short path; PyTorch worker sockets have a length cap
    TMPDIR=/tmp/earthpv-itmp pixi run python scripts/italy_composite_experiments.py self-test
    TMPDIR=/tmp/earthpv-itmp pixi run python scripts/italy_composite_experiments.py smoke \
        --cells-file "$CELLS" --limit 2

Explicit small network compose (not run during implementation)::

    TMPDIR=/tmp/earthpv-itmp pixi run python scripts/italy_composite_experiments.py compose \
        --cells-file "$CELLS" --limit 4

For a small fixed-checkpoint comparison, run inference in an isolated working directory per
variant and score the SAME whole cells against the existing OSM labels. Do not regenerate a
national chip corpus from a handful of cells or claim a retraining result from this screen.
Isolated working directories are required because the CLI resolves data/composites relative
to the cwd::

    REPO=/run/media/tobi/aidisc/earthpv
    CKPT=/absolute/path/to/fixed.ckpt
    for VAR in tile-median scl-median tile-adaptive scl-adaptive; do
        RUN="/tmp/opencode/italy-composite-$VAR"
        mkdir -p "$RUN/data/composites"
        ln -s "$EXP/composite/v2/$VAR" "$RUN/data/composites/italy"
        ln -s "$REPO/data/labels" "$RUN/data/labels"
        (cd "$RUN" && \
        TMPDIR=/tmp/earthpv-itmp PYTHONPATH="$REPO/src" "$REPO/.pixi/envs/ml/bin/python" \
            -m earthpv.cli infer --aoi italy --checkpoint "$CKPT" \
            --tiles "$(paste -sd, "$CELLS")" \
            --out-dir "$EXP/composite/v2/predictions/$VAR")
    done

Compare installation recall at matched pixel precision and whole-cell unmapped objects. A
training claim requires a separate, versioned whole-AOI (or complete holdout) recompose and
new chips. No training or inference fusion is included here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import unittest
import warnings
from pathlib import Path

import numpy as np
import yaml

REPO = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO / "configs/italy_resnet_experiments/composite/v2.yaml"
BANDS = ("B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12")
CELL_RE = re.compile(r"^(\d{4})_(\d{4})$")
LOG = logging.getLogger("italy-composite-experiments")


def load_config(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    cfg = yaml.safe_load(raw)
    if cfg.get("aoi") != "italy":
        raise ValueError("this script is Italy-only")
    if not re.fullmatch(r"v\d+[a-z0-9_.-]*", str(cfg.get("version", ""))):
        raise ValueError("use an explicit version like v1; increment it for algorithm edits")
    if cfg.get("resampling") != "nearest" or cfg.get("max_scenes") != 12:
        raise ValueError("this experiment holds resampling=nearest and max_scenes=12 constant")
    if cfg.get("provider") != "earth-search":
        raise ValueError("all paired variants must use earth-search")
    expected = {"tile-median", "scl-median", "tile-adaptive", "scl-adaptive"}
    if set(cfg.get("variants", {})) != expected:
        raise ValueError("the four factorial variants are required")
    adaptive = cfg.get("adaptive", {})
    if adaptive.get("min_observations", 0) < 2 or adaptive.get("min_inliers", 0) < 1:
        raise ValueError("invalid adaptive observation floors")
    return cfg, hashlib.sha256(raw).hexdigest()


def experiment_paths(cfg: dict) -> tuple[Path, Path]:
    root = Path(cfg["experimental_root"]).resolve()
    production = Path(cfg["production_composites"]).resolve()
    if production != (REPO / "data/composites/italy").resolve():
        raise ValueError("production_composites must resolve to data/composites/italy")
    if root == production or root in production.parents or production in root.parents:
        raise ValueError("experimental and production roots must be unrelated")
    data = (REPO / "data/composites").resolve()
    if root == data or data in root.parents:
        raise ValueError("refusing to write below production data/composites")
    return root / "composite" / cfg["version"], production


def read_cells(path: Path) -> list[str]:
    cells = []
    for line in path.read_text().splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        if not CELL_RE.fullmatch(name):
            raise ValueError(f"invalid cell {name!r}; expected NNNN_NNNN")
        cells.append(name)
    cells = list(dict.fromkeys(cells))
    if not cells:
        raise ValueError(f"no cells in {path}")
    return cells


def cell_bbox(name: str, cfg: dict) -> tuple[float, float, float, float]:
    match = CELL_RE.fullmatch(name)
    assert match is not None
    ix, iy = (int(v) for v in match.groups())
    x0, y0 = (float(v) for v in cfg["grid_origin"])
    step = float(cfg["cell_deg"])
    return x0 + ix * step, y0 + iy * step, x0 + (ix + 1) * step, y0 + (iy + 1) * step


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def _valid(stack: np.ndarray) -> np.ndarray:
    return np.isfinite(stack) & (stack > 0)


def _nanstat(func, stack: np.ndarray) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return func(stack, axis=0)


def median_reduce(stack: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    valid = _valid(stack)
    masked = np.where(valid, stack, np.nan)
    return _nanstat(np.nanmedian, masked), {"n_valid": valid.sum(axis=0)}


def adaptive_reduce(stack: np.ndarray, cfg: dict) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """One band's (time,y,x) stack -> bright-outlier mean with median fallback."""
    valid = _valid(stack)
    masked = np.where(valid, stack, np.nan)
    n_valid = valid.sum(axis=0)
    median = _nanstat(np.nanmedian, masked)
    mad = _nanstat(np.nanmedian, np.abs(masked - median))
    threshold = np.maximum(
        float(cfg["min_delta_dn"]),
        float(cfg["robust_z"]) * float(cfg["mad_scale"]) * mad,
    )
    outlier = valid & (masked > median + threshold)  # one-sided: never reject dark PV
    keep = valid & ~outlier
    n_keep = keep.sum(axis=0)
    required = np.maximum(
        int(cfg["min_inliers"]),
        np.ceil(float(cfg["min_inlier_fraction"]) * n_valid).astype(int),
    )
    enough = (n_valid >= int(cfg["min_observations"])) & (n_keep >= required) & (n_keep > 0)
    inlier_mean = _nanstat(np.nanmean, np.where(keep, stack, np.nan))
    info = {
        "n_valid": n_valid, "n_keep": n_keep, "n_outlier": outlier.sum(axis=0),
        "fallback": (~enough) & (n_valid > 0),
    }
    return np.where(enough, inlier_mean, median), info


class AdaptiveReducerTests(unittest.TestCase):
    cfg: dict

    def reduce(self, values: list[float]):
        stack = np.asarray(values, dtype="float32").reshape(-1, 1, 1)
        out, info = adaptive_reduce(stack, self.cfg)
        return float(out[0, 0]), {k: v[0, 0] for k, v in info.items()}

    def test_low_n_uses_median(self):
        out, info = self.reduce([100, 100, 400])
        self.assertEqual((out, info["fallback"]), (100, True))  # mean would be 200
        out, info = self.reduce([100, 400])
        self.assertEqual((out, info["fallback"]), (250, True))

    def test_no_valid_observations_stays_nodata(self):
        out, info = self.reduce([np.nan, 0, -5])
        self.assertTrue(np.isnan(out))
        self.assertEqual((info["n_valid"], info["fallback"]), (0, False))

    def test_residual_bright_cloud_is_removed(self):
        out, info = self.reduce([100, 102, 98, 101, 99, 5000])
        self.assertEqual((out, info["n_outlier"], info["n_keep"]), (100, 1, 5))
        self.assertFalse(info["fallback"])

    def test_dark_observation_is_never_masked(self):
        out, info = self.reduce([1000, 1000, 1000, 1000, 100])
        self.assertEqual((info["n_outlier"], info["n_keep"], out), (0, 5, 820))
        self.assertLess(out, 1000)  # dark observation contributes; median would be 1000

    def test_stable_dark_pv_survives_residual_cloud(self):
        out, info = self.reduce([80, 82, 78, 81, 79, 5000])
        self.assertEqual((out, info["n_outlier"], info["n_keep"]), (80, 1, 5))

    def test_single_observation_is_preserved(self):
        out, info = self.reduce([73])
        self.assertEqual((out, info["fallback"]), (73, True))


class SclScoresTests(unittest.TestCase):
    def test_batched_read_preserves_order_and_masks(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        import xarray as xr

        items = [SimpleNamespace(
            id=f"scene-{i}", datetime=datetime(2026, 5, i + 1, tzinfo=timezone.utc),
            properties={"eo:cloud_cover": i},
        ) for i in range(2)]
        values = np.array([[[4, 8], [5, 0]], [[4, 4], [6, 7]]], dtype="uint8")

        class Stac:
            calls = 0

            def load(self, selected, **kwargs):
                self.calls += 1
                assert kwargs["groupby"] == "id"
                assert kwargs["preserve_original_order"] is True
                indices = [items.index(item) for item in selected]
                return xr.Dataset(
                    {"scl": (("time", "y", "x"), values[indices])}, coords={"time": indices}
                )

        odc = SimpleNamespace(stac=Stac())
        imagery = SimpleNamespace(_SCL_VALID=(4, 5, 6, 7))
        cfg = {"scl_cloud_classes": [1, 3, 8, 9, 10]}
        scores = scl_scores(items, None, imagery, cfg, odc)
        self.assertEqual(odc.stac.calls, 1)
        self.assertEqual([s["id"] for s in scores], ["scene-0", "scene-1"])
        self.assertEqual(scores[0]["clear_fraction"], 0.5)
        self.assertAlmostEqual(scores[0]["strict_cloud_fraction"], 1 / 3)
        self.assertEqual(scores[1]["clear_fraction"], 1.0)
        self.assertEqual(scores[1]["strict_cloud_fraction"], 0.0)


def run_self_tests(cfg: dict) -> None:
    AdaptiveReducerTests.cfg = cfg["adaptive"]
    suite = unittest.TestSuite()
    for case in (AdaptiveReducerTests, SclScoresTests):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(case))
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise RuntimeError("synthetic composite tests failed")


def production_metadata(name: str, cfg: dict, production: Path) -> dict:
    """Read one local header and enforce the held-constant production contract."""
    import rasterio

    path = production / "composites" / name / "composite_0.tif"
    if not path.is_file():
        raise FileNotFoundError(f"missing production cell {name}: {path}")
    with rasterio.open(path) as src:
        tags = src.tags()
        expected = {
            "earthpv_reducer": "median", "earthpv_resampling": cfg["resampling"],
            "earthpv_window": ":".join(cfg["window"]),
        }
        if src.count != len(BANDS) or any(tags.get(k) != v for k, v in expected.items()):
            raise ValueError(f"{name}: production bands/reducer/resampling/window mismatch")
        if int(tags.get("earthpv_max_items", cfg["max_scenes"])) != cfg["max_scenes"]:
            raise ValueError(f"{name}: production scene cap differs from {cfg['max_scenes']}")
        if tags.get("earthpv_experimental"):
            raise ValueError(f"{name}: refusing an experimental file as the production grid")
        return {"path": str(path), "shape": (src.height, src.width),
                "crs": src.crs, "transform": src.transform}


def imagery_module():
    """Lazy import: help, unit tests and smoke never initialize STAC."""
    sys.path.insert(0, str(REPO / "src"))
    from earthpv import imagery
    return imagery


def search_items(imagery, bbox: tuple, cfg: dict) -> list:
    with imagery._SEARCH_LOCK:
        items = imagery._es_catalog().search(
            collections=["sentinel-2-l2a"], bbox=bbox,
            datetime=f"{cfg['window'][0]}/{cfg['window'][1]}",
            query={"eo:cloud_cover": {"lt": cfg["max_cloud"]}},
        ).items()
        return sorted(items, key=lambda it: it.properties.get("eo:cloud_cover", 100))


def scl_scores(items: list, geobox, imagery, cfg: dict, odc) -> list[dict]:
    """Score candidates in one STAC read; per-item reads are needlessly slow at country scale."""
    if not items:
        return []
    ds = odc.stac.load(
        items, bands=["scl"], geobox=geobox, chunks={"x": 2048, "y": 2048},
        fail_on_error=False, resampling="nearest", groupby="id",
        preserve_original_order=True,
    )
    cube = ds["scl"]
    if "time" not in cube.dims:
        cube = cube.expand_dims("time")
    arr = np.asarray(cube.transpose("time", ...).values)
    if arr.shape[0] != len(items):
        raise RuntimeError(f"SCL read returned {arr.shape[0]} times for {len(items)} candidates")
    scores = []
    for item, band in zip(items, arr):
        clear = float(np.isin(band, imagery._SCL_VALID).mean())
        nonnull = int((band != 0).sum())
        cloud = int(np.isin(band, cfg["scl_cloud_classes"]).sum())
        scores.append({
            "id": item.id, "datetime": item.datetime.isoformat(),
            "tile_cloud_cover": item.properties.get("eo:cloud_cover"),
            "clear_fraction": clear, "cloudiness": 1.0 - clear,
            "strict_cloud_fraction": cloud / nonnull if nonnull else 1.0,
            "scl_nonnull_fraction": nonnull / band.size,
        })
    return scores


def scl_score(item, geobox, imagery, cfg: dict, odc) -> dict:
    """Single-item compatibility wrapper used by the synthetic tests."""
    return scl_scores([item], geobox, imagery, cfg, odc)[0]


def make_selection(items: list, name: str, ranking: str, bbox: tuple, geobox,
                   cfg: dict, config_hash: str, imagery, odc) -> dict:
    from shapely.geometry import box, shape

    cell = box(*bbox)

    def partial(item) -> bool:
        try:
            return shape(item.geometry).intersection(cell).area / cell.area < imagery.FULL_COVERAGE
        except Exception:  # noqa: BLE001 - match imagery._rank_items
            return False

    if ranking == "scl":
        scores = scl_scores(items, geobox, imagery, cfg, odc)
        if not scores or max(s["clear_fraction"] for s in scores) <= 0:
            raise RuntimeError(f"{name}: every candidate SCL read is empty")
        by_id = {s["id"]: s for s in scores}
        # Stable sorting retains catalog/eo:cloud_cover order for exact ties.
        selected = sorted(items, key=lambda it: (
            partial(it), by_id[it.id]["cloudiness"], by_id[it.id]["strict_cloud_fraction"],
        ))[: cfg["max_scenes"]]
    elif ranking == "tile":
        selected = imagery._rank_items(items, bbox)[: cfg["max_scenes"]]
        scores = [{
            "id": it.id, "datetime": it.datetime.isoformat(),
            "tile_cloud_cover": it.properties.get("eo:cloud_cover"),
        } for it in items]
    else:
        raise ValueError(ranking)
    if not selected:
        raise RuntimeError(f"{name}: no candidate scenes")
    return {
        "algorithm": f"italy-composite-selection-{cfg['version']}",
        "config_sha256": config_hash, "cell": name, "ranking": ranking, "bbox": bbox,
        "window": cfg["window"], "max_scenes": cfg["max_scenes"],
        "max_cloud": cfg["max_cloud"], "resampling": cfg["resampling"],
        "provider": cfg["provider"], "selected_ids": [it.id for it in selected],
        "candidate_ids": [it.id for it in items], "scores": scores,
    }


def read_selection(path: Path, name: str, ranking: str, bbox: tuple, config_hash: str) -> dict:
    manifest = json.loads(path.read_text())
    found = (manifest.get("config_sha256"), manifest.get("cell"),
             manifest.get("ranking"), manifest.get("bbox"))
    if found != (config_hash, name, ranking, list(bbox)):
        raise ValueError(f"stale selection {path}; use a new config version")
    return manifest


def load_selection(path: Path, items: list, name: str, ranking: str, bbox: tuple,
                   cfg: dict, config_hash: str, imagery, odc, geobox) -> tuple[dict, list]:
    if path.exists():
        manifest = read_selection(path, name, ranking, bbox, config_hash)
    else:
        manifest = make_selection(
            items, name, ranking, bbox, geobox, cfg, config_hash, imagery, odc)
        atomic_json(path, manifest)
    by_id = {it.id: it for it in items}
    missing = [item_id for item_id in manifest["selected_ids"] if item_id not in by_id]
    if missing:
        raise RuntimeError(f"{name}: archived selection items missing from catalog: {missing}")
    return manifest, [by_id[item_id] for item_id in manifest["selected_ids"]]


def load_stack(selected: list, geobox, cfg: dict, imagery, odc):
    """Match imagery.scene_stack's Earth Search mask and radiometric correction."""
    import xarray as xr

    es_bands = [imagery._ES_BAND_FOR[b] for b in (*BANDS, "SCL")]
    ds = odc.stac.load(
        selected, bands=es_bands, groupby="solar_day", geobox=geobox,
        chunks={"x": 2048, "y": 2048}, fail_on_error=False,
        resampling=imagery._resampling_spec(cfg["resampling"], es=True),
    ).rename({imagery._ES_BAND_FOR[b]: b for b in (*BANDS, "SCL")})
    masked = imagery._mask_valid(ds, list(BANDS), ds["SCL"].isin(imagery._SCL_VALID)).astype("float32")
    per_day = {
        it.datetime.date(): 1000 if it.properties.get("earthsearch:boa_offset_applied") else 0
        for it in selected
    }
    offsets = [per_day.get(d, 1000) for d in ds["time"].dt.date.values]
    masked = masked + xr.DataArray(offsets, coords={"time": ds["time"]}, dims="time")
    out = masked.compute()
    arr = np.stack([out[b].values for b in BANDS], axis=1)  # time, band, y, x
    return arr, [str(np.datetime64(t, "D")) for t in out["time"].values]


def reduced_array(stack: np.ndarray, reducer: str, cfg: dict):
    out = np.empty(stack.shape[1:], dtype="float32")
    totals = {"n_valid": 0, "n_keep": 0, "n_outlier": 0, "fallback": 0, "pixels": 0}
    for band in range(stack.shape[1]):
        if reducer == "median":
            out[band], info = median_reduce(stack[:, band])
        elif reducer == "adaptive":
            out[band], info = adaptive_reduce(stack[:, band], cfg["adaptive"])
        else:
            raise ValueError(reducer)
        for key in ("n_valid", "n_keep", "n_outlier", "fallback"):
            if key in info:
                totals[key] += int(info[key].sum())
        totals["pixels"] += info["n_valid"].size
    arr = np.nan_to_num(out, nan=0.0).clip(0, 65535).astype("uint16")
    diagnostics = {k: v / totals["pixels"] for k, v in totals.items() if k != "pixels"}
    diagnostics["outlier_fraction_of_valid"] = (
        totals["n_outlier"] / totals["n_valid"] if totals["n_valid"] else 0.0
    )
    return arr, diagnostics


def output_tags(variant: str, ranking: str, reducer: str, cfg: dict,
                config_hash: str, selection: dict) -> dict:
    scene_hash = hashlib.sha256("\n".join(selection["selected_ids"]).encode()).hexdigest()
    return {
        "earthpv_experimental": "true", "earthpv_do_not_mix": "true",
        "earthpv_experiment": f"italy-composite-{cfg['version']}",
        "earthpv_variant": variant, "earthpv_ranking": ranking,
        "earthpv_reducer": "median" if reducer == "median" else f"adaptive-{cfg['version']}",
        "earthpv_resampling": cfg["resampling"], "earthpv_max_items": str(cfg["max_scenes"]),
        "earthpv_window": ":".join(cfg["window"]), "earthpv_provider": cfg["provider"],
        "earthpv_config_sha256": config_hash, "earthpv_scene_ids_sha256": scene_hash,
    }


def valid_existing_output(path: Path, tags: dict) -> bool:
    if not path.exists():
        return False
    import rasterio
    with rasterio.open(path) as src:
        found = src.tags()
    if any(found.get(k) != v for k, v in tags.items()):
        raise ValueError(f"existing output has different provenance: {path}; use a new version")
    return True


def write_cog(path: Path, arr: np.ndarray, metadata: dict, tags: dict, version_root: Path,
              imagery) -> None:
    """Atomic tiled/internal-overview GeoTIFF, with production band-dropout guards."""
    import rasterio
    from rasterio.enums import Resampling

    if not path.resolve().is_relative_to(version_root.resolve()):
        raise ValueError(f"refusing to write outside {version_root}: {path}")
    if (arr != 0).mean() < 0.01:
        raise RuntimeError("composite is more than 99% empty")
    empty = (arr == 0).reshape(arr.shape[0], -1).mean(axis=1)
    if empty.max() - empty.min() > imagery.BAND_DROPOUT_MAX:
        raise RuntimeError(f"band dropout {dict(zip(BANDS, empty))}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tif.tmp")
    try:
        with rasterio.open(
            tmp, "w", driver="GTiff", width=arr.shape[2], height=arr.shape[1],
            count=arr.shape[0], dtype="uint16", crs=metadata["crs"],
            transform=metadata["transform"], compress="deflate", predictor=2,
            tiled=True, blockxsize=256, blockysize=256,
        ) as dst:
            dst.write(arr)
            dst.descriptions = BANDS
            dst.update_tags(**tags)
            levels = [n for n in (2, 4, 8, 16, 32) if min(arr.shape[1:]) // n >= 16]
            if levels:
                dst.build_overviews(levels, Resampling.average)
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink()


def compose_cell(name: str, variants: list[str], cfg: dict, config_hash: str,
                 version_root: Path, production: Path) -> None:
    import odc.stac
    from odc.geo.geobox import GeoBox

    imagery = imagery_module()
    metadata = production_metadata(name, cfg, production)
    geobox = GeoBox(metadata["shape"], metadata["transform"], metadata["crs"])
    bbox, items = cell_bbox(name, cfg), None
    for ranking in ("tile", "scl"):
        requested = [v for v in variants if cfg["variants"][v]["ranking"] == ranking]
        if not requested:
            continue
        selection_path = version_root / "selections" / f"{name}.{ranking}.json"

        def pending_for(selection: dict) -> list:
            pending = []
            for variant in requested:
                reducer = cfg["variants"][variant]["reducer"]
                tags = output_tags(variant, ranking, reducer, cfg, config_hash, selection)
                path = version_root / variant / "composites" / name / "composite_0.tif"
                if not valid_existing_output(path, tags):
                    pending.append((variant, reducer, path, tags))
            return pending

        # Complete resumed cells need only local manifests/COG headers, not a catalog search.
        selection = read_selection(selection_path, name, ranking, bbox, config_hash) \
            if selection_path.exists() else None
        pending = pending_for(selection) if selection is not None else None
        if pending == []:
            LOG.info("%s %s: complete, skip", name, ranking)
            continue
        if items is None:
            items = search_items(imagery, bbox, cfg)
        selection, selected = load_selection(
            selection_path, items, name, ranking, bbox, cfg, config_hash, imagery, odc, geobox,
        )
        if pending is None:
            pending = pending_for(selection)
        if not pending:
            continue
        stack, dates = load_stack(selected, geobox, cfg, imagery, odc)
        for variant, reducer, path, tags in pending:
            arr, diagnostics = reduced_array(stack, reducer, cfg)
            if arr.shape[1:] != metadata["shape"]:
                raise RuntimeError(f"{name}/{variant}: grid shape changed")
            write_cog(path, arr, metadata, tags, version_root, imagery)
            atomic_json(path.with_suffix(".json"), {
                "config_sha256": config_hash, "cell": name, "variant": variant,
                "selection": str(selection_path), "selected_ids": selection["selected_ids"],
                "loaded_solar_days": dates, "diagnostics": diagnostics, "tags": tags,
                "production_grid": metadata["path"],
            })
            LOG.info("%s %s: wrote %s", name, variant, path)


def command_compose(args: argparse.Namespace) -> None:
    cfg, config_hash = load_config(args.config)
    run_self_tests(cfg)
    version_root, production = experiment_paths(cfg)
    if not Path(cfg["experimental_root"]).is_dir():
        raise RuntimeError("experimental root is unavailable; mount the SD card before compose")
    cells = read_cells(args.cells_file)
    if args.limit < 0:
        raise ValueError("--limit must be non-negative")
    if args.limit:
        cells = cells[: args.limit]
    variants = list(dict.fromkeys(v.strip() for v in args.variants.split(",")))
    if set(variants) - set(cfg["variants"]):
        raise ValueError("unknown variant")
    LOG.warning("EXPERIMENTAL ONLY: %d Italy cells -> %s; production is read-only",
                len(cells), version_root)
    failures = []
    for name in cells:
        try:
            compose_cell(name, variants, cfg, config_hash, version_root, production)
        except Exception as exc:  # noqa: BLE001 - other cells remain independently resumable
            failures.append(name)
            LOG.error("%s failed: %s", name, exc)
    if failures:
        raise RuntimeError(f"failed cells: {failures}")


def command_smoke(args: argparse.Namespace) -> None:
    cfg, _ = load_config(args.config)
    run_self_tests(cfg)
    version_root, production = experiment_paths(cfg)
    cells = read_cells(args.cells_file)
    if args.limit < 0:
        raise ValueError("--limit must be non-negative")
    if args.limit:
        cells = cells[: args.limit]
    for name in cells:
        metadata = production_metadata(name, cfg, production)
        LOG.info("%s: local grid %s %s", name, metadata["shape"], metadata["crs"])
    for variant in cfg["variants"]:
        LOG.info("would write: %s", version_root / variant / "composites")
    print(f"SMOKE OK: synthetic tests + {len(cells)} local COG headers; no network and no writes")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("self-test", help="synthetic reducer tests; no network/writes")
    smoke = sub.add_parser("smoke", help="unit tests + local headers only; no network/writes")
    smoke.add_argument("--cells-file", type=Path, required=True)
    smoke.add_argument("--limit", type=int, default=2)
    compose = sub.add_parser("compose", help="EXPLICIT network compose for a small cells file")
    compose.add_argument("--cells-file", type=Path, required=True)
    compose.add_argument("--limit", type=int, default=8, help="safety cap; 0 means whole file")
    compose.add_argument("--variants", default="tile-median,scl-median,tile-adaptive,scl-adaptive")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "self-test":
        cfg, _ = load_config(args.config)
        run_self_tests(cfg)
    elif args.command == "smoke":
        command_smoke(args)
    else:
        command_compose(args)


if __name__ == "__main__":
    main()

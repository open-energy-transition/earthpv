#!/usr/bin/env python
from __future__ import annotations

import argparse
import bisect
import csv
import html
import importlib.util
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]

FIELD_MAP = {
    "val/loss": "val_loss",
    "val/mIoU": "val_miou",
    "val/mIoU_Micro": "val_miou_micro",
    "val/IoU_0": "val_iou_background",
    "val/IoU_1": "val_iou_pv",
    "val/Accuracy": "val_balanced_accuracy",
    "val/Pixel_Accuracy": "val_pixel_accuracy",
    "val/F1_Score": "val_f1",
    "val/Boundary_mIoU": "val_boundary_miou",
    "train/mIoU": "train_miou",
    "train/IoU_1": "train_iou_pv",
}


def family(backbone: str | None) -> str:
    value = backbone or "unknown"
    if "resnet" in value:
        return "ResNet-50"
    if "thor" in value:
        return "THOR"
    if "small" in value:
        return "TerraMind Small"
    if "base" in value:
        return "TerraMind Base"
    if "fullres" in value:
        return "TerraMind Fullres"
    if "earthpv_terramind" in value:
        return "TerraMind standardized"
    if "terramind" in value:
        return "TerraMind Tiny"
    return value


def finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [finite(item) for item in value]
    return value


def checkpoint_label(value: Any) -> str | None:
    if not value:
        return None
    path = Path(str(value))
    if path.parent.name == "snapshots" and path.parent.parent.name:
        return f"{path.parent.parent.name}/snapshots/{path.name}"
    if path.parent.name and path.parent.name != ".":
        return f"{path.parent.name}/{path.name}"
    return path.name


def checkpoint_run(value: Any) -> str | None:
    if not value:
        return None
    path = Path(str(value))
    if path.parent.name == "snapshots":
        return path.parent.parent.name or None
    return path.parent.name or None


def relative_path(value: Any) -> str | None:
    if not value:
        return None
    path = Path(str(value))
    if not path.is_absolute():
        return str(path)
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return checkpoint_label(path)


def hparams(path: Path) -> dict[str, Any]:
    text = path.read_text(errors="replace") if path.exists() else ""

    def value(key: str) -> str | None:
        match = re.search(rf"^\s*{re.escape(key)}:\s*([^#\n]+)", text, re.MULTILINE)
        return match.group(1).strip().strip("'\"") if match else None

    backbone = value("backbone")
    lr = value("lr")
    alpha = value("alpha")
    beta = value("beta")
    return {
        "backbone": None if backbone in (None, "null") else backbone,
        "lr": float(lr) if lr and lr != "null" else None,
        "decoder": value("decoder"),
        "model_factory": value("model_factory"),
        "loss": "Tversky" if "TverskyLoss" in text else value("loss"),
        "tversky_alpha": float(alpha) if alpha else None,
        "tversky_beta": float(beta) if beta else None,
    }


def iso_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def read_lightning_run(directory: Path) -> dict[str, Any] | None:
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

    if not any(directory.glob("events.out.tfevents.*")):
        return None
    # The directory, not its first file: a logger that reopens a run starts another one.
    accumulator = EventAccumulator(str(directory), size_guidance={"scalars": 0})
    accumulator.Reload()
    tags = set(accumulator.Tags().get("scalars", []))

    def events(tag: str) -> list[Any]:
        return accumulator.Scalars(tag) if tag in tags else []

    epoch_events = sorted(events("epoch"), key=lambda event: event.step)
    epoch_by_step = {event.step: event.value for event in epoch_events}
    epoch_steps = [event.step for event in epoch_events]

    def epoch_at(step: int) -> float | None:
        if step in epoch_by_step:
            return epoch_by_step[step]
        index = bisect.bisect_right(epoch_steps, step) - 1
        return epoch_events[index].value if index >= 0 else None

    series: dict[str, dict[int, float]] = {}
    for tag in [*FIELD_MAP, "train/loss"]:
        if tag in tags:
            series[tag] = {event.step: event.value for event in events(tag)}

    val_tags = [tag for tag in FIELD_MAP if tag.startswith("val/") and tag in series]
    validation_steps = {step for tag in val_tags for step in series[tag]}
    steps = sorted(validation_steps)
    loss_by_epoch: dict[float, list[float]] = {}
    for step, value in series.get("train/loss", {}).items():
        epoch = epoch_at(step)
        if epoch is not None:
            loss_by_epoch.setdefault(epoch, []).append(value)
    mean_train_loss = {
        epoch: sum(values) / len(values) for epoch, values in loss_by_epoch.items()
    }
    history: list[dict[str, Any]] = []
    if not steps:
        history = [
            {"epoch": epoch, "step": None, "train_loss": value}
            for epoch, value in sorted(mean_train_loss.items())
        ]
    else:
        for step in steps:
            epoch = epoch_at(step)
            row: dict[str, Any] = {"epoch": epoch, "step": step}
            for tag, field in FIELD_MAP.items():
                if tag in series and step in series[tag]:
                    row[field] = series[tag][step]
            if epoch in mean_train_loss:
                row["train_loss"] = mean_train_loss[epoch]
            history.append(row)

    with_miou = [
        row for row in history
        if row.get("val_miou") is not None and math.isfinite(row["val_miou"])
    ]
    best = max(with_miou, key=lambda row: row["val_miou"]) if with_miou else None
    final = history[-1] if history else {}
    wall_times = [
        event.wall_time
        for tag in ["epoch", "train/loss", *val_tags]
        for event in events(tag)
    ]
    metadata = hparams(directory / "hparams.yaml")
    version = int(directory.name.rsplit("_", 1)[-1])
    return {
        "id": directory.name,
        "version": version,
        "label": f"Lightning version {version}",
        "linked_run": None,
        **metadata,
        "family": family(metadata["backbone"]),
        "start": iso_time(min(wall_times)) if wall_times else None,
        "end": iso_time(max(wall_times)) if wall_times else None,
        "validation_points": len(validation_steps),
        "last_epoch": max(
            (row["epoch"] for row in history if row.get("epoch") is not None),
            default=None,
        ),
        "best_epoch": best.get("epoch") if best else None,
        "best_val_miou": best.get("val_miou") if best else None,
        "final": final,
        "history": history,
    }


def read_configs(config_dir: Path) -> list[dict[str, Any]]:
    paths = sorted([*config_dir.glob("terramind_pv*.yaml"), *config_dir.glob("thor_pv*.yaml")])
    records: list[dict[str, Any]] = []
    for path in paths:
        try:
            config = yaml.safe_load(path.read_text()) or {}
        except (OSError, yaml.YAMLError):
            continue
        task = config.get("task") or {}
        model_args = task.get("model_args") or {}
        data = config.get("data") or {}
        trainer = config.get("trainer") or {}
        checkpoint_dir = config.get("checkpoint_dir") or "data/models"
        backbone = model_args.get("backbone")
        version_match = re.search(r"(?:^|_)v(\d+)(?:r)?", path.name)
        checkpoint_path = Path(checkpoint_dir)
        if not checkpoint_path.is_absolute():
            checkpoint_path = ROOT / checkpoint_path
        shared_directory = str(checkpoint_dir).rstrip("/") == "data/models"
        name = path.stem if shared_directory else checkpoint_path.name
        records.append({
            "id": name,
            "name": name,
            "config": str(path.relative_to(ROOT)),
            "version": int(version_match.group(1)) if version_match else None,
            "backbone": backbone,
            "family": family(backbone),
            "checkpoint_dir": relative_path(checkpoint_dir),
            "checkpoint_present": (checkpoint_path / "last.ckpt").exists(),
            "shared_checkpoint_directory": shared_directory,
            "index_path": relative_path(data.get("index_path")),
            "batch_size": data.get("batch_size"),
            "max_epochs": trainer.get("max_epochs"),
            "seed": config.get("seed"),
            "early_stopping": config.get("early_stopping"),
            "ema": config.get("ema"),
            "snapshots": config.get("snapshots"),
            "resume": config.get("resume"),
            "init_from": relative_path(config.get("init_from")),
            "lr": task.get("lr"),
        })
    return records


def link_runs(
    training_runs: list[dict[str, Any]],
    configs: list[dict[str, Any]],
    models_dir: Path,
) -> None:
    by_run = {config["name"]: config for config in configs}
    checkpoints = []
    for last in models_dir.glob("*/last.ckpt"):
        if last.is_file() and last.parent.name in by_run:
            checkpoints.append((last.parent.name, last.stat().st_mtime))
    for run in training_runs:
        if not run.get("end"):
            continue
        end = datetime.fromisoformat(run["end"].replace("Z", "+00:00")).timestamp()
        candidates = []
        for name, modified in checkpoints:
            config = by_run[name]
            if config.get("backbone") != run.get("backbone"):
                continue
            distance = abs(end - modified)
            if distance <= 10:
                candidates.append((distance, name))
        if candidates:
            _, name = min(candidates)
            run["linked_run"] = name
            run["label"] = name


def score_block(score: dict[str, Any]) -> dict[str, Any]:
    block = score.get("matched") or score.get("at_fixed_threshold") or {}
    values = {**score, **block}
    fields = [
        "threshold",
        "precision",
        "pixel_iou",
        "pixel_f1",
        "installations_ge500",
        "detected_ge500",
        "recall_ge500",
    ]
    result = {
        field: finite(block.get(field) if block.get(field) is not None else score.get(field))
        for field in fields
        if field in values
    }
    if score.get("by_bucket") is not None:
        result["by_bucket"] = finite(score["by_bucket"])
    return result


def read_decisions(results_dir: Path) -> list[dict[str, Any]]:
    records = []
    for path in sorted(results_dir.glob("*checkpoint_decision.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        chosen = checkpoint_label(data.get("chosen_checkpoint"))
        records.append({
            "aoi": data.get("aoi"),
            "decided_at": data.get("decided_at"),
            "winner": data.get("winner"),
            "chosen_run": checkpoint_run(data.get("chosen_checkpoint")),
            "chosen_checkpoint": chosen,
            "chosen_threshold": finite(data.get("chosen_threshold")),
            "matching": data.get("matching"),
            "reason": data.get("reason"),
            "rule": data.get("rule"),
            "scores": {
                side: score_block(score)
                for side, score in (data.get("scores") or {}).items()
                if isinstance(score, dict)
            },
        })
    return records


def read_picks(results_dir: Path) -> list[dict[str, Any]]:
    records = []
    for path in sorted(results_dir.glob("*checkpoint_pick.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        candidates = []
        for label, candidate in (data.get("candidates") or {}).items():
            if not isinstance(candidate, dict):
                continue
            candidates.append({
                "label": label,
                "eligible": candidate.get("eligible"),
                "why": candidate.get("why"),
                "select": finite(candidate.get("select")),
                "confirm": finite(candidate.get("confirm")),
                "at_reference_threshold": finite(candidate.get("at_reference_threshold")),
            })
        records.append({
            "aoi": data.get("aoi"),
            "decided_at": data.get("decided_at"),
            "chosen": data.get("chosen"),
            "chosen_run": checkpoint_run(data.get("chosen_checkpoint")),
            "chosen_checkpoint": checkpoint_label(data.get("chosen_checkpoint")),
            "reference": checkpoint_label(data.get("reference")),
            "threshold": finite(data.get("threshold")),
            "matched_threshold": finite(data.get("matched_threshold")),
            "reason": data.get("reason"),
            "rule": data.get("rule"),
            "candidates": candidates,
        })
    return records


def csv_value(value: str) -> Any:
    if value == "":
        return None
    if re.fullmatch(r"[-+]?\d+", value):
        return int(value)
    if re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?|[-+]?\d+[eE][-+]?\d+", value):
        return float(value)
    return value


def read_benchmarks(results_dir: Path) -> list[dict[str, Any]]:
    records = []
    for name in ("release_model_benchmark.csv", "release_model_benchmark_v28.csv"):
        path = results_dir / name
        if not path.exists():
            continue
        with path.open(newline="") as handle:
            for row in csv.DictReader(handle):
                records.append({
                    "source": name,
                    **{key: csv_value(value) for key, value in row.items()},
                })
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--logs-dir", default=str(ROOT / "logs/lightning_logs"))
    parser.add_argument("--models-dir", default=str(ROOT / "data/models"))
    parser.add_argument("--results-dir", default=str(ROOT / "results"))
    parser.add_argument("--configs-dir", default=str(ROOT / "configs"))
    parser.add_argument(
        "--data-out", default=str(ROOT / "docs/assets/registry/segmentation_training_runs.json")
    )
    parser.add_argument(
        "--html-out", default=str(ROOT / "docs/assets/interactive/training_runs.html")
    )
    parser.add_argument(
        "--template", default=str(ROOT / "src/earthpv/templates/training_runs.html")
    )
    args = parser.parse_args()

    if importlib.util.find_spec("tensorboard") is None:
        raise SystemExit("Install the ml environment or run with .pixi/envs/ml/bin/python")

    logs_dir = Path(args.logs_dir)
    training_runs = []
    directories = sorted(
        logs_dir.glob("version_*"),
        key=lambda path: int(path.name.rsplit("_", 1)[-1]),
    )
    for directory in directories:
        run = read_lightning_run(directory)
        if run:
            training_runs.append(run)
    configs = read_configs(Path(args.configs_dir))
    link_runs(training_runs, configs, Path(args.models_dir))
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "training_runs": training_runs,
        "configured_runs": configs,
        "decisions": read_decisions(Path(args.results_dir)),
        "picks": read_picks(Path(args.results_dir)),
        "benchmarks": read_benchmarks(Path(args.results_dir)),
    }
    data = finite(data)
    data_path = Path(args.data_out)
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")

    template = Path(args.template).read_text()
    embedded = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    page = template.replace("__TRAINING_DATA_JSON__", embedded)
    page = page.replace("__GENERATED_AT__", html.escape(data["generated_at"]))
    html_path = Path(args.html_out)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(page)
    print(
        f"wrote {data_path} and {html_path}: {len(training_runs)} training logs, "
        f"{len(configs)} configs, {len(data['decisions'])} decisions, "
        f"{len(data['picks'])} checkpoint picks, {len(data['benchmarks'])} benchmark rows"
    )


if __name__ == "__main__":
    main()

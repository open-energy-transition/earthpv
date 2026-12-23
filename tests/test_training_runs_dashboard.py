"""Self-tests for the event-log reader of `scripts/build_training_runs_dashboard.py`.

The logs are synthetic Lightning run directories written with TensorBoard's own writer. A
directory holds more than one event file when a logger reopens it: a requeued cluster job
keeps its version, and a logger that logs again after a fit starts a new file.

Needs tensorboard, so run it in the ml environment:
`pixi run -e ml python tests/test_training_runs_dashboard.py`. Without it the tests are
skipped, and say so.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path
from unittest import SkipTest

if importlib.util.find_spec("tensorboard") is None:
    if __name__ == "__main__":
        print("SKIPPED: tensorboard is not installed (pixi run -e ml ...)")
        sys.exit(0)
    raise SkipTest("tensorboard is not installed (pixi run -e ml ...)")

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_training_runs_dashboard", ROOT / "scripts" / "build_training_runs_dashboard.py")
dash = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dash)

T0 = 1_790_000_000  # a fixed wall time; a file's name starts with its creation time


def _write(directory: Path, created: int, epochs: dict[int, float],
           restart_step: int | None = None) -> None:
    """One event file holding `epochs` ({epoch: val/mIoU}), 100 steps to an epoch."""
    from tensorboard.compat.proto.event_pb2 import Event, SessionLog
    from tensorboard.compat.proto.summary_pb2 import Summary
    from tensorboard.summary.writer.record_writer import RecordWriter

    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"events.out.tfevents.{created}.host.1.0").open("wb") as handle:
        writer = RecordWriter(handle)
        writer.write(Event(wall_time=created, file_version="brain.Event:2").SerializeToString())
        if restart_step is not None:
            writer.write(Event(wall_time=created, step=restart_step,
                               session_log=SessionLog(status=SessionLog.START)).SerializeToString())
        for epoch, miou in epochs.items():
            step = (epoch + 1) * 100
            values = [Summary.Value(tag=tag, simple_value=value) for tag, value in
                      (("epoch", epoch), ("train/loss", 1 - miou), ("val/mIoU", miou))]
            writer.write(Event(wall_time=created + step, step=step,
                               summary=Summary(value=values)).SerializeToString())
        writer.flush()


def _read(*files: dict[int, float]):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "version_0"
        directory.mkdir()
        for k, epochs in enumerate(files):
            _write(directory, T0 + 10_000 * k, epochs)
        return dash.read_lightning_run(directory)


def _miou(run) -> dict[float, float]:
    return {row["epoch"]: round(row["val_miou"], 3) for row in run["history"]}


def test_one_file():
    run = _read({0: 0.5, 1: 0.6, 2: 0.55})
    assert _miou(run) == {0: 0.5, 1: 0.6, 2: 0.55}
    assert run["best_epoch"] == 1 and run["last_epoch"] == 2


def test_a_second_file_continues_the_run():
    run = _read({0: 0.5, 1: 0.6}, {2: 0.65, 3: 0.7})
    assert _miou(run) == {0: 0.5, 1: 0.6, 2: 0.65, 3: 0.7}, _miou(run)
    assert (run["best_epoch"], round(run["best_val_miou"], 3), run["last_epoch"]) == (3, 0.7, 3)
    assert run["validation_points"] == 4 and run["end"] > run["start"]


def test_an_epoch_trained_again_after_a_restart_is_read_once_from_the_later_file():
    run = _read({0: 0.5, 1: 0.6, 2: 0.9}, {2: 0.62, 3: 0.64})
    assert _miou(run) == {0: 0.5, 1: 0.6, 2: 0.62, 3: 0.64}, _miou(run)
    assert run["best_epoch"] == 3
    assert abs(run["history"][2]["train_loss"] - 0.38) < 1e-6, run["history"][2]


def test_restart_marker_discards_steps_from_the_abandoned_run():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "version_0"
        _write(directory, T0, {0: 0.5, 1: 0.6, 2: 0.9})
        _write(directory, T0 + 10_000, {1: 0.7}, restart_step=200)
        run = dash.read_lightning_run(directory)
        assert _miou(run) == {0: 0.5, 1: 0.7}
        assert run["best_epoch"] == run["last_epoch"] == 1


def test_an_empty_first_file_does_not_hide_the_run():
    run = _read({}, {0: 0.5, 1: 0.6})
    assert _miou(run) == {0: 0.5, 1: 0.6}, _miou(run)


def test_nothing_logged():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "version_0"
        directory.mkdir()
        assert dash.read_lightning_run(directory) is None
    run = _read({})
    assert run["history"] == [] and run["best_epoch"] is None and run["start"] is None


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

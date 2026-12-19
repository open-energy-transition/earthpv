"""Shared paths, GPU-lock courtesy and guards for the France improvement loop (README.md)."""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

LOOP = REPO / "data" / "france_loop"  # -> /home/tobi/earthpv_data/france_loop
RUNS = LOOP / "runs"
PROBS = LOOP / "probs"
VARIANTS = LOOP / "variants"
MINE = LOOP / "mine"
HOLD = LOOP / "holdout"
STATE = LOOP / "state.json"
LOG = LOOP / "loop.log"

V28 = REPO / "data/models/v28_resnet50_south_africa/last.ckpt"
V28_CONFIG = REPO / "configs/terramind_pv_v28_resnet50_south_africa.yaml"
BASE_INDEX = REPO / "data/chips/combined_south_africa/index.parquet"  # v28's corpus
FR_INDEX = REPO / "data/chips/france/index.parquet"
FR_PREP = REPO / "data/fair_score/prep/france"  # fair_score's holdout prep (masks, roofs, inst)
LEADS = REPO / "results/france_osm_leads/france_pv_leads.geojson"
GLINT_NAME = "france_loop"
GLINT_DIR = REPO / "data/glint" / f"{GLINT_NAME}_pose"
# France chips are 2024 summer composites (compose_window 2024-05-01..09-30): a glint can only
# vouch for a panel the composite shows if it was seen by then.
GLINT_START, GLINT_END = "2023-10-01", "2024-09-30"

GPU_LOCK = REPO / "data/.gpu.lock"
ML_PY = REPO / ".pixi/envs/ml/bin/python"
# Owner's run of record this week: the UK atlas. From its compose_done until its national
# inference is written, this loop does not take the card at all.
UK_START = REPO / "data/country_queue_markers/united_kingdom_compose_done"
UK_UNTIL = REPO / "data/united_kingdom_pipeline_markers/infer"

DEADLINE = datetime(2026, 11, 28, 18, 0)  # 3 days from launch (owner, 2026-11-25)
FINAL_RESERVE_H = 3.5  # sealed test + whole-cell scan + report
MIN_FREE_GB = 5.0  # owner 2026-11-26: 5 GB on every drive (was 12; / also holds the UK composites)

log = logging.getLogger("france_loop")


def setup_logging() -> None:
    LOOP.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    if not root.handlers:
        for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(LOG)):
            h.setFormatter(fmt)
            root.addHandler(h)
        root.setLevel(logging.INFO)


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(s: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, default=str))
    tmp.replace(STATE)


def free_gb(path: Path = LOOP) -> float:
    return shutil.disk_usage(path.resolve()).free / 1e9


def wait_for_disk() -> None:
    while (f := free_gb()) < MIN_FREE_GB:
        log.warning("only %.1f GB free on the loop's disk (< %.0f): waiting 15 min", f, MIN_FREE_GB)
        time.sleep(900)


def _proc_start(p: Path) -> float:
    """A process's start time, epoch seconds (/proc/<pid>/stat field 22 + boot time)."""
    btime = next(int(x.split()[1]) for x in Path("/proc/stat").read_text().splitlines()
                 if x.startswith("btime"))
    fields = (p / "stat").read_text().rsplit(")", 1)[1].split()
    return btime + int(fields[19]) / os.sysconf("SC_CLK_TCK")


def _waiting_flocks(before: float | None = None) -> list[int]:
    """Other processes blocked in `flock data/.gpu.lock` (no child yet), only those that began
    waiting before `before` when given: first come, first served."""
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            if (p / "comm").read_text().strip() != "flock":
                continue
            if b"gpu.lock" not in (p / "cmdline").read_bytes():
                continue
            children = (p / "task" / p.name / "children").read_text().split()
            if children or (before is not None and _proc_start(p) >= before):
                continue
        except (OSError, StopIteration, IndexError, ValueError):
            continue
        out.append(int(p.name))
    return out


def _uk_reserved() -> bool:
    return UK_START.exists() and not UK_UNTIL.exists()


def _foreign_gpu_mb() -> int:
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=used_memory",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=60)
        return max([int(x) for x in r.stdout.split() if x.strip().isdigit()] or [0])
    except Exception:  # noqa: BLE001
        return 0


@contextlib.contextmanager
def gpu(what: str):
    """Take data/.gpu.lock fairly: never ahead of a job that was already waiting when this one
    began to wait (first come, first served; a job queued later competes on equal terms, as every
    flock here does), never while the UK atlas is between compose and inference, never beside a
    foreign >1 GB GPU process. (Until 2026-11-26 15:50 it yielded to every waiter, later ones
    included, and other sessions' back-to-back trainings starved it for hours.)"""
    LOOP.mkdir(parents=True, exist_ok=True)
    since = LOOP / "gpu_wait_since"  # a restarted loop keeps its place in the queue
    try:
        t0 = float(since.read_text())
    except (OSError, ValueError):
        t0 = time.time()
        since.write_text(str(t0))
    last_note = 0.0
    with open(GPU_LOCK, "a") as fh:
        while True:
            earlier = _waiting_flocks(before=t0)
            why = ("UK atlas reserved (compose done, inference not yet)" if _uk_reserved()
                   else f"yielding to earlier waiting flock {earlier}" if earlier else None)
            if why is None:
                if _waiting_flocks():  # later arrivals are blocked in flock: wait among them
                    fcntl.flock(fh, fcntl.LOCK_EX)
                    got = True
                else:
                    try:
                        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        got = True
                    except BlockingIOError:
                        got, why = False, "lock held by another job"
                if got:
                    if _uk_reserved():
                        fcntl.flock(fh, fcntl.LOCK_UN)
                        why = "UK atlas reserved (compose done, inference not yet)"
                    elif _foreign_gpu_mb() > 1024:
                        fcntl.flock(fh, fcntl.LOCK_UN)
                        why = "a foreign process holds > 1 GB of GPU memory"
                    else:
                        break
            if time.time() - last_note > 1800:
                log.info("GPU wait for %s: %s (%.0f min so far)", what, why, (time.time() - t0) / 60)
                last_note = time.time()
            time.sleep(60)
        since.unlink(missing_ok=True)
        waited = (time.time() - t0) / 60
        if waited > 2:
            log.info("GPU taken for %s after %.0f min", what, waited)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def hours_left() -> float:
    return (DEADLINE - datetime.now()).total_seconds() / 3600


def run(cmd: list[str], logfile: Path, env: dict | None = None) -> int:
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "a") as lf:
        lf.write(f"\n# {datetime.now():%F %T} {' '.join(map(str, cmd))}\n")
        lf.flush()
        p = subprocess.Popen([str(c) for c in cmd], cwd=REPO, stdout=lf, stderr=subprocess.STDOUT,
                             env={**os.environ, **(env or {})})
        try:
            return p.wait()
        except BaseException:
            p.terminate()
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()
            raise

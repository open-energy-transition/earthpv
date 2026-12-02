#!/usr/bin/env python
"""Give one country's compute chain the GPU first (owner, 2026-11-07: Spain).

Every GPU job on this machine (earthpv and subdetect) takes `data/.gpu.lock` with flock(1),
which serves whichever waiter the kernel happens to wake first. A country's chain takes the
lock once per GPU step (train, the recall pick, the local-vs-v5 decision, national
inference), so between its steps a queued job from another unit can take the card for hours.

From START (the queue's `<aoi>_compose_done` marker: the compute chain starts within minutes)
until UNTIL (the chain's `infer` marker), this watcher:

- pauses (SIGSTOP) every other process WAITING for the lock: a `flock` with the lock file
  open, no child yet, asleep in the kernel's lock wait. A stopped waiter leaves the wait and
  re-enters it on SIGCONT (the syscall restarts), so nothing fails and nothing is lost. A job
  already RUNNING on the GPU is never touched: the country waits for it to finish;
- holds the lock itself whenever the country is not using it, so a runner that calls flock
  while the lock is free cannot take it either, and hands it over as soon as the country's
  own `flock` (a process in `earthpv-<aoi>-compute.service`) is waiting.

`--now` reserves from the moment it starts instead (owner, 2026-11-07: Spain's training and
inference should run directly, so no long job may start in the hours before it needs the card;
the GPU may sit idle meanwhile). If the compute unit is not active for `--idle-release-min`
once compose is done (it failed, or the
queue has not relaunched it), the watcher lets go until it is active again. At UNTIL, after
`--max-hours`, on SIGTERM and on any error it unlocks and resumes every process it paused. If
it is killed hard (SIGKILL, OOM) the paused waiters stay stopped: `pkill -CONT -x flock`.

    systemd-run --user --collect --unit=earthpv-gpu-priority-spain -p WorkingDirectory=$PWD \\
        .pixi/envs/default/bin/python scripts/gpu_priority.py --aoi spain
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def log(msg: str) -> None:
    print(f"{dt.datetime.now():%F %T} GPU-PRIORITY: {msg}", flush=True)


def _starttime(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except OSError:
        return None


def _children(pid: int) -> bool:
    try:
        return bool(Path(f"/proc/{pid}/task/{pid}/children").read_text().split())
    except OSError:
        return False


def lock_processes(lock: Path):
    """(pid, unit cgroup, waiting) for every `flock` process with `lock` open."""
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if (d / "comm").read_text().strip() != "flock":
                continue
            fds = [os.readlink(f) for f in (d / "fd").iterdir()]
        except OSError:
            continue
        if str(lock) not in fds:
            continue
        pid = int(d.name)
        try:
            cg = (d / "cgroup").read_text().strip()
            wchan = (d / "wchan").read_text()
            state = (d / "stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            continue
        waiting = not _children(pid) and ("lock" in wchan or state == "T")
        out.append((pid, cg, waiting, state))
    return out


def unit_active(unit: str) -> bool:
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0


class Holder:
    """The watcher's own hold on the lock, taken by a blocking flock in a thread, so it sits
    in the kernel's queue and wins the moment the running job lets go."""

    def __init__(self, lock: Path):
        self.fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o664)
        self.held = threading.Event()
        self.thread: threading.Thread | None = None

    def arm(self) -> None:
        if self.held.is_set() or (self.thread and self.thread.is_alive()):
            return

        def take():
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            self.held.set()
            log("holding the lock for the country")

        self.thread = threading.Thread(target=take, daemon=True)
        self.thread.start()

    def release(self) -> None:
        if self.held.is_set():
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            self.held.clear()


def _unit_of(pid: int) -> str | None:
    """The systemd unit of an earthpv/subdetect job process, else None (desktop apps, us)."""
    try:
        cg = Path(f"/proc/{pid}/cgroup").read_text().strip().rsplit("/", 1)[-1]
    except OSError:
        return None
    return cg if cg.endswith(".service") and cg.startswith(("earthpv-", "subdetect-")) else None


def gpu_job_units(lock: Path) -> set[str]:
    """Units holding or waiting on the lock, and units with a process on the GPU."""
    units = {_unit_of(pid) for pid, _, _, _ in lock_processes(lock)}
    out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"],
                         capture_output=True, text=True).stdout.split()
    units |= {_unit_of(int(x)) for x in out if x.strip().isdigit()}
    return {u for u in units if u}


def run_preempt(a, lock: Path, unit: str, until_marker: Path) -> int:
    """`--preempt` (owner, 2026-11-07): other jobs use the GPU until the country asks for it;
    then every other GPU job's unit is FROZEN (cgroup freezer: the whole job, data workers
    included, keeps its memory and its lock and continues on thaw) and the country's step runs
    at once. The country's `gpu()` (run_country_compute.sh) asks through `<marker>.wants` and
    runs on `<marker>.go`, bypassing the lock, which a frozen job may hold; the watcher holds the
    lock whenever it is free, so no unfrozen newcomer can start. Others thaw after
    `--idle-thaw-min` without a country step, when the chain stops, at UNTIL, or on SIGTERM."""
    prio = REPO / f"data/.gpu_priority_{a.aoi}"
    wants, go = Path(f"{prio}.wants"), Path(f"{prio}.go")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o664)
    held = False
    frozen: set[str] = set()
    last_step = None
    unit_gone = None

    def thaw_all(why: str) -> None:
        nonlocal held
        go.unlink(missing_ok=True)
        if held:
            fcntl.flock(fd, fcntl.LOCK_UN)
            held = False
        for u in sorted(frozen):
            subprocess.run(["systemctl", "--user", "thaw", u])
        if frozen:
            log(f"thawed {', '.join(sorted(frozen))} ({why})")
        frozen.clear()

    def finish(why: str) -> None:
        thaw_all(why)
        prio.unlink(missing_ok=True)
        log(f"done ({why})")

    def on_term(signum, frame):
        finish(f"signal {signum}")
        sys.exit(0)

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    prio.write_text(f"{os.getpid()} {dt.datetime.now():%F %T}\n")
    log(f"preempt mode: other jobs keep the GPU until {unit} asks ({wants.name}); "
        f"ends at {until_marker}")
    try:
        while True:
            if until_marker.exists():
                finish(f"{a.aoi} inference is done")
                return 0
            if wants.exists():
                if not unit_active(unit):
                    unit_gone = unit_gone or time.time()
                    if time.time() - unit_gone > 300:  # a step's request left by a dead chain
                        wants.unlink(missing_ok=True)
                        thaw_all(f"{unit} not running")
                        unit_gone = None
                        continue
                else:
                    unit_gone = None
                for u in sorted(gpu_job_units(lock) - frozen - {unit}):
                    if subprocess.run(["systemctl", "--user", "freeze", u]).returncode == 0:
                        frozen.add(u)
                        log(f"froze {u}")
                if not held:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        held = True
                    except BlockingIOError:
                        pass  # a frozen job holds it; no one else can take it while it is frozen
                if not go.exists():
                    mem = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                                          "--format=csv,noheader"], capture_output=True, text=True)
                    go.write_text("go\n")
                    log(f"granted the GPU to {a.aoi} (GPU memory in use {mem.stdout.strip()})")
                last_step = time.time()
            else:
                if go.exists():
                    go.unlink(missing_ok=True)
                    log(f"{a.aoi} step finished")
                if frozen and last_step and time.time() - last_step > a.idle_thaw_min * 60:
                    thaw_all(f"no {a.aoi} GPU step for {a.idle_thaw_min:.0f} min")
            time.sleep(1.0)
    except Exception as e:  # noqa: BLE001 - never leave jobs frozen
        finish(f"error: {e!r}")
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--qmark", type=Path, default=REPO / "data/country_queue_markers")
    ap.add_argument("--idle-release-min", type=float, default=45.0)
    ap.add_argument("--max-hours", type=float, default=60.0)
    ap.add_argument("--poll-s", type=float, default=0.25)
    ap.add_argument("--now", action="store_true",
                    help="reserve from now, not from compose_done (the GPU may sit idle until "
                         "the chain needs it; the idle release still waits for compose_done)")
    ap.add_argument("--preempt", action="store_true",
                    help="let other jobs run until the country asks, then freeze them (see run_preempt)")
    ap.add_argument("--idle-thaw-min", type=float, default=10.0,
                    help="--preempt: thaw the others after this long without a country step")
    ap.add_argument("--lock", type=Path, help="(tests) another lock file")
    ap.add_argument("--until-marker", type=Path, help="(tests) another end marker")
    ap.add_argument("--unit", help="the chain's systemd unit when it is not "
                                   "earthpv-<aoi>-compute (e.g. earthpv-australia-v62r, 2026-11-26)")
    a = ap.parse_args()

    lock = (a.lock or REPO / "data/.gpu.lock").resolve()
    unit = a.unit or f"earthpv-{a.aoi}-compute.service"
    if not unit.endswith(".service"):
        unit += ".service"
    start_marker = a.qmark / f"{a.aoi}_compose_done"
    until_marker = a.until_marker or REPO / f"data/{a.aoi}_pipeline_markers/infer"
    if a.preempt:
        return run_preempt(a, lock, unit, until_marker)
    paused: dict[int, str | None] = {}
    holder: Holder | None = None
    t_start = None
    idle_since = None

    def resume_all(why: str) -> None:
        nonlocal holder
        if holder is not None:
            holder.release()
        for pid, st in list(paused.items()):
            if _starttime(pid) == st:
                try:
                    os.kill(pid, signal.SIGCONT)
                except OSError:
                    pass
            paused.pop(pid, None)
        log(f"released ({why}); every paused waiter resumed")

    def on_term(signum, frame):
        resume_all(f"signal {signum}")
        sys.exit(0)

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    log(f"watching for {start_marker.name}; the GPU goes to {unit} until {until_marker}")
    try:
        while True:
            if until_marker.exists():
                resume_all(f"{a.aoi} inference is done")
                return 0
            if not (a.now or start_marker.exists()):
                time.sleep(60)
                continue
            if t_start is None:
                t_start = time.time()
                log(f"reserving the GPU for {a.aoi} "
                    f"({'from now' if not start_marker.exists() else start_marker.name + ' exists'})")
            if time.time() - t_start > a.max_hours * 3600:
                resume_all(f"over {a.max_hours} h")
                return 1
            # Let go while the country's chain is not running at all (failed, not relaunched).
            if start_marker.exists() and not unit_active(unit):
                idle_since = idle_since or time.time()
                if time.time() - idle_since > a.idle_release_min * 60:
                    if paused or (holder and holder.held.is_set()):
                        resume_all(f"{unit} inactive for {a.idle_release_min:.0f} min")
                    time.sleep(60)
                    continue
            else:
                if idle_since and time.time() - idle_since > a.idle_release_min * 60:
                    log(f"{unit} active again: reserving the GPU once more")
                idle_since = None
            if holder is None:
                holder = Holder(lock)
            procs = lock_processes(lock)
            mine = [p for p in procs if unit in p[1]]
            for pid, cg, waiting, state in procs:
                if unit in cg or not waiting or pid in paused or state == "T":
                    continue
                try:
                    os.kill(pid, signal.SIGSTOP)
                    paused[pid] = _starttime(pid)
                    log(f"paused waiter {pid} ({cg.rsplit('/', 1)[-1]})")
                except OSError:
                    pass
            country_waiting = any(w for _, _, w, _ in mine)
            if holder.held.is_set() and country_waiting:
                holder.release()
                log("handed the lock to the country")
                # Give its flock the lock before ours asks again (an immediate re-request
                # would win the free lock back from the woken waiter).
                t0 = time.time()
                while time.time() - t0 < 10:
                    if not any(w for p, cg, w, _ in lock_processes(lock) if unit in cg):
                        break
                    time.sleep(0.1)
            if not country_waiting:
                holder.arm()
            time.sleep(a.poll_s)
    except Exception as e:  # noqa: BLE001 - never leave waiters stopped
        resume_all(f"error: {e!r}")
        raise


if __name__ == "__main__":
    raise SystemExit(main())

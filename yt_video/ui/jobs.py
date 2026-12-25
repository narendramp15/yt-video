"""Run the pipeline CLI as a background process that outlives browser sessions.

One job at a time, recorded in ``state/ui_job.json``. A job keeps running when
the browser tab closes, and is found again if the Streamlit server restarts.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psutil

from yt_video.memory._io import read_json, write_json_atomic
from yt_video.pipeline.run_store import RUN_FILE, Run, RunStateCorruptError, _read_run_state
from yt_video.settings import PROJECT_ROOT, Settings

JOB_FILE = "ui_job.json"
LOG_FILE = "ui_job.log"
RUN_ID_FORMAT = "%Y-%m-%d_%H%M%S"
JobKind = Literal["run", "topics"]

_lock = threading.Lock()
_processes: dict[int, subprocess.Popen] = {}


class JobActiveError(RuntimeError):
    """A pipeline process started by the UI is still running."""


@dataclass(frozen=True)
class Job:
    pid: int
    create_time: float
    kind: JobKind
    args: list[str]
    started_id: str           # launch time in run-id format
    run_id: str | None        # the run being resumed; None when a new one is created
    exit_code: int | None = None
    ended: bool = False
    stopped: bool = False


def command(args: list[str]) -> list[str]:
    return [sys.executable, str(PROJECT_ROOT / "main.py"), *args]


def _environment(overrides: dict[str, str]) -> dict[str, str]:
    # A redirected stdout would otherwise use cp1252 on Windows and crash on "₹".
    return {**os.environ, **overrides, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}


def _save(settings: Settings, job: Job) -> None:
    write_json_atomic(settings.state_dir / JOB_FILE, asdict(job), ensure_ascii=False)


def _process(job: Job) -> psutil.Process | None:
    """The job's live process; a reused pid does not count."""
    try:
        proc = psutil.Process(job.pid)
        if abs(proc.create_time() - job.create_time) > 1 or not proc.is_running():
            return None
        return None if proc.status() == psutil.STATUS_ZOMBIE else proc
    except psutil.Error:
        return None


def current(settings: Settings) -> Job | None:
    """The latest job, with its end recorded once the process is gone."""
    data = read_json(settings.state_dir / JOB_FILE)
    if not data:
        return None
    try:
        job = Job(**data)
    except TypeError:
        return None
    if job.ended:
        return job
    popen = _processes.get(job.pid)
    if popen is not None:
        # Ask only the handle: checking the pid as well could lose the exit code of a
        # process that ends between the two checks.
        code = popen.poll()
        if code is None:
            return job
    elif _process(job) is not None:
        return job
    else:
        code = None  # started by an earlier server; its exit code is unknown
    _processes.pop(job.pid, None)
    job = replace(job, ended=True, exit_code=code)
    _save(settings, job)
    return job


def is_active(job: Job | None) -> bool:
    return job is not None and not job.ended


def start(
    settings: Settings,
    kind: JobKind,
    args: list[str],
    overrides: dict[str, str],
    run_id: str | None,
) -> Job:
    """Launch ``main.py`` with ``args``; output goes to ``state/ui_job.log``."""
    with _lock:
        if is_active(current(settings)):
            raise JobActiveError("A run is already in progress.")
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        started_id = datetime.now().strftime(RUN_ID_FORMAT)
        # Own process group: Ctrl+C in the Streamlit terminal must not kill a long render.
        detach: dict[str, Any] = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if sys.platform == "win32" else {"start_new_session": True}
        )
        with open(settings.state_dir / LOG_FILE, "wb") as log:
            popen = subprocess.Popen(
                command(args), cwd=PROJECT_ROOT, env=_environment(overrides),
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **detach,
            )
        _processes[popen.pid] = popen
        try:
            created = psutil.Process(popen.pid).create_time()
        except psutil.Error:
            created = 0.0
        job = Job(popen.pid, created, kind, args, started_id, run_id)
        _save(settings, job)
        return job


def stop(settings: Settings) -> None:
    """Kill the job and its children (claude, ffmpeg). The run stays resumable."""
    with _lock:
        job = current(settings)
        if job is None or job.ended:
            return
        proc = _process(job)
        if proc is not None:
            try:
                family = [*proc.children(recursive=True), proc]
            except psutil.Error:
                family = [proc]
            for member in family:
                try:
                    member.kill()
                except psutil.Error:
                    pass
            psutil.wait_procs(family, timeout=10)
        popen = _processes.pop(job.pid, None)
        if popen is not None:
            popen.wait(timeout=10)
        _save(settings, replace(job, ended=True, stopped=True))


def run_now(args: list[str], overrides: dict[str, str]) -> tuple[int, str]:
    """Run a quick CLI command (approve, reject) and return its exit code and output."""
    proc = subprocess.run(
        command(args), cwd=PROJECT_ROOT, env=_environment(overrides), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def list_runs(settings: Settings) -> list[Run]:
    """All readable runs, newest first."""
    runs = []
    for run_file in settings.runs_dir.glob(f"*/{RUN_FILE}"):
        try:
            runs.append(Run(run_file.parent, _read_run_state(run_file)))
        except (RunStateCorruptError, OSError):
            continue  # corrupt, or mid-replace: the next refresh picks it up
    return sorted(runs, key=lambda r: r.id, reverse=True)


def run_for_job(job: Job, runs: list[Run]) -> Run | None:
    """The run a job works on; None until a new run's folder exists."""
    if job.run_id is not None:
        return next((r for r in runs if r.id == job.run_id), None)
    return next((r for r in runs if r.id >= job.started_id), None)


def read_tail(path: Path, max_bytes: int = 64_000) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_bytes))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""

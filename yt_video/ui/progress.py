"""Turn a run's checkpoint and logs into stage-by-stage progress. No Streamlit here."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from yt_video.domain.text import scene_labels
from yt_video.pipeline.run_store import Run

StageStatus = Literal["done", "running", "waiting", "stopped", "pending"]

STAGE_LABELS: dict[str, str] = {
    "discover": "Find trending topics",
    "rank_topics": "Rank topics",
    "pick_format": "Pick a format",
    "write_script": "Write the script",
    "packaging": "Write titles and hooks",
    "review": "Review the script",
    "voice": "Record the voiceover",
    "images": "Create scene images",
    "transcribe": "Time captions to the voice",
    "learn_tts": "Learn from the voiceover",
    "render": "Render the videos",
    "publish": "Publish",
}
# The long video dominates rendering (about 67 of 75 minutes in a real run).
_LONG_VIDEO_SHARE = 0.9
_FRAMES_RE = re.compile(r"frame_index:\s*\d+%\|[^|]*\|\s*(\d+)/(\d+)\s*\[[^<\]]*<([\d:]+)")


@dataclass(frozen=True)
class StageRow:
    name: str
    label: str
    status: StageStatus
    seconds: float | None = None
    fraction: float = 0.0
    detail: str = ""


def choosing_topic(run: Run) -> bool:
    """True when topics are ranked and the run has not started building on one."""
    return run.is_done("rank_topics") and "pick_format" not in run.timings and not run.is_done(
        "pick_format"
    )


def _seconds(timing: dict[str, str], now: datetime, running: bool) -> float | None:
    try:
        started = datetime.fromisoformat(timing["started_at"])
        finished = timing.get("finished_at")
        if finished is None and not running:
            return None
        end = datetime.fromisoformat(finished) if finished else now
    except (KeyError, ValueError):
        return None
    return max(0.0, (end - started).total_seconds())


def _image_progress(run: Run) -> tuple[float, str]:
    total = len(scene_labels(run.get("write_script").get("long_script", "")))
    folder = run.path("images")
    done = len(list(folder.glob("*_scene.jpg"))) if folder.is_dir() else 0
    if not total:
        return 0.0, ""
    done = min(done, total)
    return done / total, f"{done} of {total} images"


def render_progress(pipeline_log: str, job_log: str) -> tuple[float, str]:
    """Progress from MoviePy's frame counter in the captured process output."""
    this_render = pipeline_log.rpartition("stage render: start")[2]
    is_short = "assembling Shorts video" in this_render
    part = "Short" if is_short else "Long video"
    base = _LONG_VIDEO_SHARE if is_short else 0.0
    share = 1 - _LONG_VIDEO_SHARE if is_short else _LONG_VIDEO_SHARE
    # Skip the previous video's counter, which stays in the log until the next one starts.
    frames = _FRAMES_RE.findall(job_log.rpartition("MoviePy - Building video")[2])
    if not frames:
        return base, f"{part}: preparing"
    done, total, left = frames[-1]
    ratio = int(done) / max(int(total), 1)
    return base + share * ratio, f"{part}: {ratio:.0%}, about {left} left"


def stage_rows(
    run: Run, active: bool, now: datetime, pipeline_log: str = "", job_log: str = ""
) -> list[StageRow]:
    """One row per stage; the first unfinished one is where the run is (or stopped)."""
    rows: list[StageRow] = []
    reached = False
    for name, label in STAGE_LABELS.items():
        timing = run.timings.get(name, {})
        if run.is_done(name):
            rows.append(StageRow(name, label, "done", _seconds(timing, now, False), 1.0))
            continue
        if reached or run.status in ("done", "abandoned"):
            rows.append(StageRow(name, label, "pending"))
            continue
        reached = True
        status: StageStatus = "stopped"
        if active:
            status = "running"
        elif run.status == "awaiting_approval":
            status = "waiting"
        fraction, detail = 0.0, ""
        if not active and choosing_topic(run):
            status, detail = "waiting", "Waiting for you to choose a topic"
        elif name == "images":
            fraction, detail = _image_progress(run)
        elif name == "render" and active:
            fraction, detail = render_progress(pipeline_log, job_log)
        rows.append(
            StageRow(name, label, status, _seconds(timing, now, active), fraction, detail)
        )
    return rows


def overall(rows: list[StageRow]) -> float:
    return sum(r.fraction for r in rows) / len(rows) if rows else 0.0


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def last_error(log: str) -> str | None:
    """The final exception line after the last ``pipeline failed`` entry."""
    failed = log.rpartition("pipeline failed in run")[2] if "pipeline failed in run" in log else ""
    lines = [ln for ln in failed.splitlines() if re.match(r"[\w.]+(Error|Exception|Exit)\b", ln)]
    return lines[-1] if lines else None


def clean_log(log: str, lines: int = 200) -> str:
    """Last lines of a log, keeping only the final state of each progress bar."""
    kept = [ln.rstrip("\r").rpartition("\r")[2] for ln in log.split("\n")]
    return "\n".join([ln for ln in kept if ln.strip()][-lines:])

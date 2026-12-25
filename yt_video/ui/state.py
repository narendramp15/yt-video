"""Streamlit session helpers shared by the pages."""
from __future__ import annotations

from typing import Any

import streamlit as st

from yt_video.pipeline.run_store import UNFINISHED, Run
from yt_video.pipeline.stages.text import PENDING_FILE
from yt_video.settings import Settings
from yt_video.ui import jobs, options

PROGRESS_PAGE = "app_pages/progress.py"


def option_key(name: str) -> str:
    return f"opt_{name}"


def init_options(settings: Settings) -> None:
    """Fill the option widgets once per session: ``.env``, then the last launch's changes."""
    if "options_ready" in st.session_state:
        return
    saved = options.load_saved(settings)
    for name, value in {**options.defaults(settings), **saved["changes"]}.items():
        st.session_state[option_key(name)] = value
    st.session_state["claude_only"] = saved["claude_only"]
    st.session_state["options_ready"] = True


def reset_options(settings: Settings) -> None:
    for name, value in options.defaults(settings).items():
        st.session_state[option_key(name)] = value
    st.session_state["claude_only"] = False


def option_values(settings: Settings) -> dict[str, Any]:
    base = options.defaults(settings)
    return {name: st.session_state.get(option_key(name), base[name]) for name in base}


def unfinished(runs: list[Run]) -> Run | None:
    """The run the CLI would resume (its newest unfinished one)."""
    return next((r for r in runs if r.status in UNFINISHED), None)


def launch(
    settings: Settings, kind: jobs.JobKind, args: list[str], resume: Run | None
) -> bool:
    """Validate and start a job with the current options; shows why if it cannot start."""
    values = option_values(settings)
    claude_only = bool(st.session_state.get("claude_only"))
    issues = options.problems(values)
    if claude_only and "claude_cli" not in values["llm_providers"]:
        issues.append("“Claude only” needs claude_cli in the AI providers.")
    if issues:
        st.error("\n\n".join(issues), title="These options can't run")
        return False
    changes = options.changed(settings, values)
    env = options.env_overrides(changes)
    if resume is not None and resume.path(PENDING_FILE).exists():
        # Without this the pipeline ignores the decision file, and a rejected video
        # would be published publicly.
        env["PACKAGING_REQUIRE_APPROVAL"] = "true"
    options.save(settings, changes, claude_only)
    if claude_only:
        args = [*args, "--claude-only"]
    try:
        jobs.start(settings, kind, args, env, resume.id if resume else None)
    except (jobs.JobActiveError, OSError) as exc:
        st.error(str(exc))
        return False
    return True


def resume_run(settings: Settings, run: Run) -> bool:
    """Continue ``run`` with its own upload choice (unknown counts as no upload)."""
    args = [] if run.no_upload is False else ["--no-upload"]
    return launch(settings, "run", args, run)

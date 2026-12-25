"""Live progress of the current run, plus stop, resume and approval."""
from datetime import datetime

import streamlit as st

from yt_video.memory._io import read_json
from yt_video.pipeline.run_store import Run
from yt_video.pipeline.stages.text import PENDING_FILE
from yt_video.settings import load_settings
from yt_video.ui import jobs, progress, views
from yt_video.ui.state import init_options, resume_run, unfinished

ICONS = {
    "done": ":green[:material/check_circle:]",
    "running": ":blue[:material/pending:]",
    "waiting": ":orange[:material/rule:]",
    "stopped": ":red[:material/error:]",
    "pending": ":gray[:material/radio_button_unchecked:]",
}


def find_run(job: jobs.Job | None) -> Run | None:
    runs = jobs.list_runs(settings)
    if jobs.is_active(job):
        return jobs.run_for_job(job, runs)
    return unfinished(runs) or (runs[0] if runs else None)


def show_stages(run: Run, active: bool) -> None:
    pipeline_log = jobs.read_tail(run.path("pipeline.log"))
    job_log = jobs.read_tail(settings.state_dir / jobs.LOG_FILE) if active else ""
    rows = progress.stage_rows(run, active, datetime.now(), pipeline_log, job_log)
    at = next((i for i, r in enumerate(rows, 1) if r.status != "done"), len(rows))
    now = rows[at - 1]
    share = progress.overall(rows)
    st.progress(share, text=f"Step {at} of {len(rows)}: {now.label}"
                if now.status != "done" else "All steps finished")
    for row in rows:
        name, extra, took = st.columns([4, 4, 1], vertical_alignment="center")
        name.markdown(f"{ICONS[row.status]} {row.label}")
        if row.detail:
            extra.caption(row.detail)
        took.caption(progress.format_duration(row.seconds))


def live() -> None:
    job = jobs.current(settings)
    active = jobs.is_active(job)
    if was_active and not active:
        st.rerun()  # finished: redraw the whole page with the outcome
    run = find_run(job)
    if run is None:
        st.info("Starting…" if active else "Nothing has run yet. Start a video on the Create page.")
    else:
        st.subheader(views.run_title(run))
        show_stages(run, active)
    if active:
        with st.expander("Log"):
            log = run.path("pipeline.log") if run else settings.state_dir / jobs.LOG_FILE
            views.log_view(jobs.read_tail(log), 100)


def approval(run: Run) -> None:
    pending = read_json(run.path(PENDING_FILE)) or {}
    variants = pending.get("variants") or []
    st.subheader("Publish this video?")
    views.media(run)
    with st.expander("Review result"):
        views.review(run)
    if not variants:
        st.error("The approval file is missing or damaged. Use Resume to recreate it.")
        if st.button("Resume", icon=":material/resume:") and resume_run(settings, run):
            st.rerun()
        return
    winner_id = (pending.get("winner") or {}).get("variant_id")
    winner = next((i for i, v in enumerate(variants) if v.get("variant_id") == winner_id), 0)
    choice = st.radio(
        "Title", range(len(variants)), index=winner,
        format_func=lambda i: variants[i].get("title", ""),
        captions=[f"Thumbnail text: {v.get('hook', '')}" for v in variants],
    )
    with st.container(horizontal=True):
        publish = st.button("Publish publicly", type="primary", icon=":material/public:")
        private = st.button("Upload as private", icon=":material/lock:")
    if publish or private:
        decision = (["--approve-packaging", "--variant", str(choice)] if publish
                    else ["--reject-packaging"])
        code, output = jobs.run_now(decision, {})
        if code != 0:
            st.error(output or f"The command failed with exit code {code}.")
        elif resume_run(settings, run):
            st.rerun()


def outcome(job: jobs.Job | None) -> None:
    """What happened, once nothing is running."""
    run = find_run(job)
    if run is None or run.status == "abandoned":
        if job is not None and job.exit_code:
            st.error("The run could not start.")
            views.log_view(jobs.read_tail(settings.state_dir / jobs.LOG_FILE))
        return
    if run.status == "awaiting_approval":
        approval(run)
        return
    if run.status == "done":
        st.success("Finished.", icon=":material/check_circle:")
        views.media(run)
        return
    if progress.choosing_topic(run):
        st.info("Topics are ready. Choose one on the Create page.")
        if st.button("Choose a topic", icon=":material/add_circle:"):
            st.switch_page("app_pages/create.py")
        return
    log = jobs.read_tail(run.path("pipeline.log"))
    if job is not None and job.stopped:
        st.warning("You stopped this run. Resume continues at the step shown above.")
    else:
        st.error(progress.last_error(log) or "This run ended before it finished.",
                 title="The run stopped")
    st.caption("If you started this run in a terminal and it is still going there, don't resume it.")
    if st.button("Resume", type="primary", icon=":material/resume:") and resume_run(settings, run):
        st.rerun()
    with st.expander("Log"):
        views.log_view(log)


settings = load_settings()
init_options(settings)
current_job = jobs.current(settings)
was_active = jobs.is_active(current_job)

st.fragment(live, run_every=2 if was_active else None)()
if was_active:
    with st.popover("Stop run", icon=":material/stop_circle:"):
        st.markdown("Finished steps are kept. The current step starts over when you resume.")
        if st.button("Stop now", type="primary"):
            jobs.stop(settings)
            st.rerun()
else:
    outcome(current_job)

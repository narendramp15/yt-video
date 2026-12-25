"""Browse past runs."""
import streamlit as st

from yt_video.settings import load_settings
from yt_video.ui import jobs, views

settings = load_settings()
runs = {r.id: r for r in jobs.list_runs(settings)}
if not runs:
    st.info("No videos yet. Start one on the Create page.")
    st.stop()


def label(run_id: str) -> str:
    run = runs[run_id]
    return f"{run_id[:10]}  {views.run_title(run)} ({views.STATUS_LABELS.get(run.status, run.status)})"


chosen = runs[st.selectbox("Run", list(runs), format_func=label, key="video_run")]
st.subheader(views.run_title(chosen))
views.details(chosen, settings)

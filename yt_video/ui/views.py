"""Streamlit rendering shared by the Progress and Videos pages."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from yt_video.costs import CostLedger
from yt_video.domain.text import strip_scene_markers
from yt_video.pipeline.run_store import Run
from yt_video.settings import Settings
from yt_video.ui import jobs, progress

STATUS_LABELS = {
    "running": "Unfinished",
    "awaiting_approval": "Waiting for approval",
    "done": "Finished",
    "abandoned": "Set aside",
}


def run_title(run: Run) -> str:
    title = run.get("packaging").get("publish_title")
    return title or run.get("rank_topics").get("selected", {}).get("title") or "No topic yet"


def _existing(path: str | None) -> Path | None:
    found = Path(path) if path else None
    return found if found and found.is_file() else None


def media(run: Run) -> None:
    """Long video and Short side by side, then the YouTube links."""
    render = run.get("render")
    video, short = _existing(render.get("video_path")), _existing(render.get("shorts_path"))
    if video is None:
        st.info("No rendered video for this run.")
    else:
        wide, narrow = st.columns([3, 1])
        wide.video(str(video))
        wide.caption(f"`{video}`")
        if short is not None:
            narrow.video(str(short))
            narrow.caption("Short")
    publish = run.get("publish")
    if publish.get("video_id"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(str(publish.get("privacy", "")).capitalize() or "Uploaded")
            st.link_button("Open on YouTube", f"https://youtu.be/{publish['video_id']}",
                           icon=":material/open_in_new:")
            if publish.get("shorts_video_id"):
                st.link_button("Open Short", f"https://youtu.be/{publish['shorts_video_id']}",
                               icon=":material/open_in_new:")
    elif publish.get("skipped"):
        st.caption("Saved on this computer only. It was not uploaded.")


def review(run: Run) -> None:
    data = run.get("review")
    if not data:
        st.info("Not reviewed yet.")
        return
    with st.container(horizontal=True):
        st.metric("Review score", f"{data['score']} / 100", border=True)
        st.metric("Marked safe", data["safety"], border=True)
    st.caption("A public upload needs a score of 80 or more and a safety result of Yes.")
    st.markdown(data.get("notes", ""))


def _script(run: Run) -> None:
    data = run.get("write_script")
    if not data:
        st.info("No script yet.")
        return
    st.text_area("Long video", strip_scene_markers(data["long_script"]), height=400,
                 disabled=True, key=f"long_{run.id}")
    st.text_area("Short", strip_scene_markers(data["shorts_script"]), height=160,
                 disabled=True, key=f"short_{run.id}")
    st.text_area("Description", data["seo_description"], height=140,
                 disabled=True, key=f"desc_{run.id}")
    st.caption("Tags: " + ", ".join(data["seo_tags"]))


def _images(run: Run) -> None:
    data = run.get("images")
    thumbnail = _existing(data.get("thumbnail_path"))
    if thumbnail:
        st.image(str(thumbnail), caption="Thumbnail", width=480, alt="Video thumbnail")
    scenes = {k: p for k, v in data.get("scene_images", {}).items() if (p := _existing(v))}
    if not scenes:
        st.info("No scene images recorded yet.")
        return
    columns = st.columns(5)
    for i, (label, path) in enumerate(scenes.items()):
        columns[i % 5].image(str(path), caption=label, alt=f"Scene {label}")


def _costs(run: Run, settings: Settings) -> None:
    rows = CostLedger(settings.state_dir / "costs.db").run_rows(run.id)
    if not rows:
        st.info("No AI calls recorded for this run.")
        return
    st.metric("Paid cost", f"${sum(r['cost_usd'] for r in rows):.4f}")
    keep = ("stage", "provider", "model", "cost_usd", "notional_cost_usd", "fallback_reason")
    st.dataframe(
        [{k: r[k] for k in keep} for r in rows], hide_index=True,
        column_config={
            "stage": "Stage", "provider": "Provider", "model": "Model",
            "cost_usd": st.column_config.NumberColumn("Paid", format="$%.4f"),
            "notional_cost_usd": st.column_config.NumberColumn(
                "Subscription value", format="$%.4f",
                help="What the call would have cost; covered by the Claude subscription."),
            "fallback_reason": "Fallback reason",
        },
    )


def log_view(text: str, lines: int = 200) -> None:
    st.code(progress.clean_log(text, lines) or "Nothing logged yet.", language=None, height=360)


def details(run: Run, settings: Settings) -> None:
    """Everything stored for a run; only the chosen section is loaded."""
    section = st.segmented_control(
        "Section", ["Video", "Script", "Images", "Review", "Costs", "Log"],
        default="Video", required=True, key="details_section", label_visibility="collapsed",
        persist_state="session",
    )
    if section == "Video":
        media(run)
    elif section == "Script":
        _script(run)
    elif section == "Images":
        _images(run)
    elif section == "Review":
        review(run)
    elif section == "Costs":
        _costs(run, settings)
    else:
        log_view(jobs.read_tail(run.path("pipeline.log")), 500)

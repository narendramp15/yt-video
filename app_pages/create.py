"""Choose a topic, set options, run."""
import streamlit as st

from yt_video.pipeline.stages.text import topic_locked
from yt_video.settings import load_settings
from yt_video.ui import jobs, options, views
from yt_video.ui.state import (
    PROGRESS_PAGE,
    init_options,
    launch,
    option_key,
    option_values,
    reset_options,
    resume_run,
    unfinished,
)

AUTO, CHOOSE, CUSTOM = "Use the top topic", "Choose a topic", "Write my own"
OTHER_HEADLINE = "Another headline…"


@st.cache_data(ttl="1h", show_spinner="Loading voices…")
def voice_labels() -> dict[str, str]:
    """Voice id to label; empty when the voice service cannot be reached."""
    from yt_video.providers.tts import english_voices

    try:
        return {v["ShortName"]: f"{v['ShortName']} ({v['Gender']})" for v in english_voices()}
    except Exception:  # noqa: BLE001 - offline: the current voice can still be used
        return {}


@st.fragment(run_every=2)
def wait_for_topics() -> None:
    job = jobs.current(settings)
    if not jobs.is_active(job):
        st.rerun()
    st.info("Finding and ranking trending topics. This usually takes a minute or two.",
            icon=":material/travel_explore:")
    if st.button("Cancel", key="cancel_topics"):
        jobs.stop(settings)
        st.rerun()


def render_option(option: options.Option) -> None:
    key = option_key(option.name)
    common = {"key": key, "help": option.help, "persist_state": "session"}
    value = st.session_state[key]
    if option.kind == "bool":
        st.toggle(option.label, **common)
    elif option.kind in ("int", "percent", "hertz", "float"):
        cast = float if option.kind == "float" else int
        st.session_state[key] = cast(value)
        bounds = {
            k: cast(v)
            for k, v in (("min_value", option.min_value), ("max_value", option.max_value),
                         ("step", option.step))
            if v is not None
        }
        if option.kind in ("percent", "hertz"):
            st.slider(option.label, **bounds, **common)
        else:
            st.number_input(option.label, **bounds, **common)
    elif option.kind == "order":
        st.multiselect(option.label, option.choices, **common)
    elif option.kind in ("choice", "voice"):
        labels: dict[str, str] = {}
        choices = list(option.choices)
        if option.kind == "voice":
            labels = voice_labels()
            choices = list(labels)
        elif option.name == "default_category":
            labels = options.YOUTUBE_CATEGORIES
        elif option.name == "show_format":
            labels = options.SHOW_FORMATS
        elif option.name == "openai_fallback_model":
            choices = list(settings.openai_pricing)
        if value not in choices:
            choices.insert(0, value)
        st.selectbox(option.label, choices, format_func=lambda c: labels.get(c, c), **common)
    else:
        st.text_input(option.label, **common)


settings = load_settings()
init_options(settings)
runs = jobs.list_runs(settings)
job = jobs.current(settings)
busy = jobs.is_active(job)
finding = busy and job.kind == "topics"
open_run = unfinished(runs)
locked = open_run is not None and topic_locked(open_run)

# Fixed containers keep the options in place (and their open tab) when the content
# above them changes.
with st.container():
    if busy and not finding:
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            st.markdown("A video is being made. You can start another when it finishes.")
            if st.button("See progress", icon=":material/progress_activity:"):
                st.switch_page(PROGRESS_PAGE)
    elif locked:
        with st.container(border=True):
            st.markdown(f"**Unfinished video:** {views.run_title(open_run)}")
            if open_run.status == "awaiting_approval":
                st.caption("It is rendered and waiting for your decision.")
                if st.button("Review and decide", icon=":material/rule:"):
                    st.switch_page(PROGRESS_PAGE)
            else:
                upload_note = "then upload it" if open_run.no_upload is False else "without uploading"
                st.caption(f"Resume it from where it stopped, {upload_note}. "
                           "Starting a new one below sets it aside and keeps its files.")
                if st.button("Resume", icon=":material/resume:") and resume_run(settings, open_run):
                    st.switch_page(PROGRESS_PAGE)

# --- topic ---------------------------------------------------------------------
with st.container():
    st.subheader("Topic")
    mode = st.segmented_control(
        "How to pick the topic", [AUTO, CHOOSE, CUSTOM], default=AUTO, required=True,
        key="topic_mode", label_visibility="collapsed", persist_state="session",
    )
    ranked: list[dict] = []
    headlines: list[str] = []
    if open_run is not None and not locked:
        ranked = open_run.get("rank_topics").get("topics", [])
        headlines = open_run.get("discover").get("raw_signals", [])

    topic: str | None = None
    angle = ""
    ready = True
    if mode == AUTO:
        if ranked:
            st.markdown(f"Will use **{ranked[0]['title']}**, the top topic from your last search.")
        else:
            st.markdown("Finds what is trending now, ranks it, and uses the best match.")
    elif mode == CHOOSE:
        ready = False
        if finding:
            wait_for_topics()
        else:
            if job is not None and job.kind == "topics" and job.exit_code not in (0, None):
                st.error("The topic search failed. The log below shows why.")
                views.log_view(jobs.read_tail(settings.state_dir / jobs.LOG_FILE), 40)
            if ranked:
                titles = [t["title"] for t in ranked]
                notes = [f"Score {t['score']:g}. {t['angle']}" for t in ranked]
                others = [h for h in headlines if h not in titles]
                if others:
                    titles, notes = [*titles, OTHER_HEADLINE], [*notes, "Pick from everything found"]
                topic = st.radio("Ranked topics", titles, captions=notes,
                                 key=f"topic_{open_run.id}", persist_state="session")
                if topic == OTHER_HEADLINE:
                    topic = st.selectbox("Headline", others, index=None,
                                         placeholder="Choose a headline", key=f"head_{open_run.id}")
                angle = st.text_input("Angle (optional)", key=f"angle_{open_run.id}",
                                      placeholder="Leave blank to use the suggested angle")
                ready = bool(topic)
            else:
                st.markdown("Search for trending topics first, then choose one.")
            if st.button("Search again" if ranked else "Find topics", icon=":material/search:",
                         disabled=busy, type="secondary" if ranked else "primary"):
                args = ["--topics-only"]
                if open_run is not None and (locked or ranked):
                    args.append("--new")
                resume = None if "--new" in args else open_run
                if launch(settings, "topics", args, resume):
                    st.rerun()
    else:
        topic = st.text_input("Topic", key="custom_topic", persist_state="session", max_chars=200,
                              placeholder="e.g. Why Chennai's metro expansion matters") or ""
        angle = st.text_input("Angle (optional)", key="custom_angle", persist_state="session",
                              placeholder="e.g. Simple explainer for first-time viewers")
        ready = bool(topic.strip())

# --- options -------------------------------------------------------------------
st.subheader("Options")
for tab, (section, section_options) in zip(
    st.tabs(list(options.SECTIONS), key="option_tabs"), options.SECTIONS.items()
):
    with tab:
        left, right = st.columns(2, gap="large")
        half = (len(section_options) + 1) // 2
        for i, option in enumerate(section_options):
            with left if i < half else right:
                render_option(option)
        if section == "Script and AI":
            right.toggle("Claude only", key="claude_only", persist_state="session",
                         help="Never fall back to paid OpenAI models for writing.")

changes = options.changed(settings, option_values(settings))
with st.container(horizontal=True, vertical_alignment="center"):
    st.caption(
        f"{len(changes)} changed from .env: "
        + ", ".join(options.ALL_OPTIONS[c].label for c in changes)
        if changes else "All options match .env."
    )
    if changes or st.session_state["claude_only"]:
        st.button("Reset to .env", on_click=reset_options, args=(settings,), type="tertiary",
                  icon=":material/restart_alt:")

# --- run -----------------------------------------------------------------------
st.subheader("Run")
upload = st.toggle("Upload to YouTube when finished", key="upload", persist_state="session")
if upload:
    if option_values(settings)["packaging_require_approval"]:
        st.info("The run pauses for your approval before anything goes public. Videos that miss "
                "the review bar upload as private without asking.")
    else:
        st.warning("A video that passes review goes public without asking you. To decide first, "
                   "turn on “Ask me before a public upload” in Channel and publishing.")
    if not (settings.state_dir / "youtube_token.json").exists():
        st.info("A Google sign-in window will open before the upload.")
else:
    st.caption("The video is saved on this computer only.")

if st.button("Make and upload video" if upload else "Make video", type="primary",
             icon=":material/play_arrow:", disabled=busy or not ready, key="run"):
    run_args = [] if upload else ["--no-upload"]
    if topic:
        run_args += [f"--topic={topic.strip()}"]
        if angle.strip():
            run_args += [f"--angle={angle.strip()}"]
    # A typed topic gets its own run, so unrelated headlines don't reach its script.
    fresh = open_run is not None and (locked or (mode == CUSTOM and bool(headlines)))
    if fresh:
        run_args.append("--new")
    if launch(settings, "run", run_args, None if fresh else open_run):
        st.switch_page(PROGRESS_PAGE)

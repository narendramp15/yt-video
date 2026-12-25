"""Local web UI. Start with: uv run --extra ui streamlit run streamlit_app.py"""
import streamlit as st

st.set_page_config(page_title="yt-video", page_icon=":material/smart_display:", layout="wide")

page = st.navigation(
    [
        st.Page("app_pages/create.py", title="Create", icon=":material/add_circle:", default=True,
                help="Choose a topic, set the options and start a video."),
        st.Page("app_pages/progress.py", title="Progress", icon=":material/progress_activity:",
                help="Follow the current run stage by stage, stop it, or approve publishing."),
        st.Page("app_pages/videos.py", title="Videos", icon=":material/video_library:",
                help="Watch finished videos and read their scripts, reviews, costs and logs."),
    ],
    position="top",
)
st.title(page.title)
page.run()

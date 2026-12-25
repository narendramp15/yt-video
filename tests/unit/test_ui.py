"""UI support modules and pages. No network, no real pipeline processes."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime

import pytest

pytest.importorskip("streamlit")
pytest.importorskip("psutil")

from streamlit.testing.v1 import AppTest  # noqa: E402

from yt_video import settings as settings_module  # noqa: E402
from yt_video.pipeline.run_store import RunStore  # noqa: E402
from yt_video.pipeline.stages.publish import ALL_STAGES  # noqa: E402
from yt_video.settings import PROJECT_ROOT, Settings, load_settings  # noqa: E402
from yt_video.ui import jobs, options, progress  # noqa: E402

NOW = datetime(2026, 1, 1, 10, 0, 0)
TOPICS = [
    {"title": "Top pick", "angle": "a1", "audience": "x", "score": 9.0},
    {"title": "Second", "angle": "a2", "audience": "y", "score": 7.0},
]


# --- options --------------------------------------------------------------------

def test_every_option_is_a_setting_and_no_credentials_are_exposed():
    assert set(options.ALL_OPTIONS) <= set(Settings.model_fields)
    assert not [n for n in options.ALL_OPTIONS if "key" in n or "secret" in n or "token" in n]


def test_defaults_need_no_overrides_and_survive_the_round_trip(settings):
    values = options.defaults(settings)
    assert options.changed(settings, values) == {}
    assert options.problems(values) == []
    env = {k.lower(): v for k, v in options.env_overrides(values).items()}
    again = load_settings(env_file=settings.state_dir / "none", **env)
    for name in options.ALL_OPTIONS:
        assert getattr(again, name) == getattr(settings, name), name


def test_changes_become_environment_overrides(settings, monkeypatch):
    values = options.defaults(settings) | {
        "edge_tts_rate": 5, "shorts_enabled": False,
        "image_providers": ["placeholder", "cloudflare"], "channel_primary_niche": "AI, cricket",
    }
    env = options.env_overrides(options.changed(settings, values))
    assert env == {
        "EDGE_TTS_RATE": "+5%", "SHORTS_ENABLED": "false",
        "IMAGE_PROVIDERS": "placeholder,cloudflare", "CHANNEL_PRIMARY_NICHE": "AI, cricket",
    }


def test_clearing_the_niche_beats_the_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("CHANNEL_PRIMARY_NICHE=tech\n", encoding="utf-8")
    for key, value in options.env_overrides({"channel_primary_niche": ""}).items():
        monkeypatch.setenv(key, value)
    assert load_settings(env_file=env_file).channel_primary_niche == []


def test_problems_reports_empty_provider_list(settings):
    assert options.problems(options.defaults(settings) | {"llm_providers": []})


# --- jobs -----------------------------------------------------------------------

@pytest.fixture
def fake_command(monkeypatch):
    def use(code: str) -> None:
        monkeypatch.setattr(jobs, "command", lambda args: [sys.executable, "-c", code, *args])
    return use


def _wait(settings):
    for _ in range(200):
        job = jobs.current(settings)
        if job.ended:
            return job
        time.sleep(0.05)
    raise AssertionError("job did not end")


def test_job_passes_overrides_and_records_exit_code(settings, fake_command):
    fake_command("import os,sys; print(os.environ['SHORTS_ENABLED'], '₹', sys.argv[1]); sys.exit(3)")
    jobs.start(settings, "run", ["--no-upload"], {"SHORTS_ENABLED": "false"}, None)
    job = _wait(settings)
    assert job.exit_code == 3 and not job.stopped
    log = jobs.read_tail(settings.state_dir / jobs.LOG_FILE)
    assert "false ₹ --no-upload" in log


def test_only_one_job_at_a_time_and_stop_kills_children(settings, fake_command, tmp_path):
    import psutil

    pid_file = tmp_path / "child.pid"
    fake_command(
        "import subprocess,sys,time\n"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\n"
        f"open({str(pid_file)!r},'w').write(str(p.pid))\ntime.sleep(60)"
    )
    jobs.start(settings, "run", [], {}, None)
    with pytest.raises(jobs.JobActiveError):
        jobs.start(settings, "run", [], {}, None)
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text():
            break
        time.sleep(0.05)
    jobs.stop(settings)
    job = jobs.current(settings)
    assert job.ended and job.stopped
    assert not psutil.pid_exists(int(pid_file.read_text()))


def test_job_is_found_again_after_server_restart(settings, fake_command):
    fake_command("import time; time.sleep(60)")
    job = jobs.start(settings, "run", [], {}, None)
    jobs._processes.clear()
    assert jobs.is_active(jobs.current(settings))
    jobs.stop(settings)
    assert not jobs.is_active(jobs.current(settings))
    # A different process that reuses the pid must not look like our job.
    reused = {**job.__dict__, "create_time": 1.0}
    (settings.state_dir / jobs.JOB_FILE).write_text(json.dumps(reused), encoding="utf-8")
    assert not jobs.is_active(jobs.current(settings))


def test_new_run_is_not_confused_with_the_one_it_replaces(settings):
    store = RunStore(settings.runs_dir)
    old = store.create(NOW)
    store.abandon(old)
    job = jobs.Job(1, 0.0, "run", ["--new"], "2026-01-01_100500", None)
    assert jobs.run_for_job(job, jobs.list_runs(settings)) is None
    new = store.create(datetime(2026, 1, 1, 10, 5, 2))
    assert jobs.run_for_job(job, jobs.list_runs(settings)).id == new.id


# --- progress ---------------------------------------------------------------------

def test_stage_labels_match_the_pipeline():
    assert list(progress.STAGE_LABELS) == [s.name for s in ALL_STAGES]


def _finish(run, *stages):
    for name in stages:
        run.mark_done(name, {})


def test_rows_for_running_stopped_and_waiting(settings):
    run = RunStore(settings.runs_dir).create(NOW)
    run.mark_started("discover", NOW)
    run.mark_done("discover", {})
    run.mark_finished("discover", datetime(2026, 1, 1, 10, 0, 9))
    run.mark_started("rank_topics", datetime(2026, 1, 1, 10, 0, 9))
    later = datetime(2026, 1, 1, 10, 1, 9)
    rows = progress.stage_rows(run, True, later)
    assert [(r.status, r.seconds) for r in rows[:3]] == [
        ("done", 9.0), ("running", 60.0), ("pending", None)]
    stopped = progress.stage_rows(run, False, later)[1]
    assert (stopped.status, stopped.seconds) == ("stopped", None)
    run.set_status("awaiting_approval")
    assert progress.stage_rows(run, False, later)[1].status == "waiting"


def test_ranked_run_waits_for_a_topic_instead_of_looking_failed(settings):
    run = _topics_run(settings)
    row = progress.stage_rows(run, False, NOW)[2]
    assert (row.name, row.status) == ("pick_format", "waiting")
    run.mark_started("pick_format", NOW)
    assert progress.stage_rows(run, False, NOW)[2].status == "stopped"


def test_image_progress_counts_files(settings):
    run = RunStore(settings.runs_dir).create(NOW)
    _finish(run, "discover", "rank_topics", "pick_format", "packaging", "review", "voice")
    run.mark_done("write_script", {"long_script": "".join(f"[SCENE:s{i}]\nx\n" for i in range(4))})
    run.path("images").mkdir()
    run.path("images/s0_scene.jpg").write_bytes(b"x")
    row = progress.stage_rows(run, True, NOW)[7]
    assert (row.name, row.fraction, row.detail) == ("images", 0.25, "1 of 4 images")


def test_render_progress_tracks_long_video_then_short():
    log = "stage render: start\nassembling long video\n"
    bar = "\rframe_index:  50%|#####     | 600/1200 [10:00<09:58,  1.0it/s, now=None]"
    assert progress.render_progress(log, "") == (0.0, "Long video: preparing")
    assert progress.render_progress(log, "MoviePy - Building video a.mp4.\n" + bar) == (
        pytest.approx(0.45), "Long video: 50%, about 09:58 left")
    short = log + "assembling Shorts video (9:16)\n"
    stale = "MoviePy - Building video a.mp4.\n" + bar + "\nMoviePy - Building video b.mp4.\n"
    assert progress.render_progress(short, stale) == (0.9, "Short: preparing")


def test_last_error_and_clean_log():
    log = ("10:00:00 ERROR pipeline failed in run x (re-run to resume)\nTraceback:\n"
           "  File y\nRuntimeError: 9/30 scene images missing\n")
    assert progress.last_error(log) == "RuntimeError: 9/30 scene images missing"
    assert progress.last_error("all fine") is None
    assert progress.clean_log("a\r\n10%\r20%\r30%\nend\n") == "a\n30%\nend"


# --- pages ------------------------------------------------------------------------

@pytest.fixture
def launched(monkeypatch, settings):
    """Run pages against temp folders and capture launches instead of starting processes."""
    def fake_settings(env_file=None, **overrides):
        dirs = {k: getattr(settings, k) for k in ("state_dir", "runs_dir", "image_cache_dir")}
        return load_settings(env_file=settings.state_dir / "none", **dirs, **overrides)

    calls: list[dict] = []

    def fake_start(_settings, kind, args, overrides, run_id):
        calls.append({"kind": kind, "args": args, "env": overrides, "run_id": run_id})

    monkeypatch.setattr(settings_module, "load_settings", fake_settings)
    monkeypatch.setattr(jobs, "start", fake_start)
    monkeypatch.setattr("yt_video.providers.tts.english_voices", lambda: [
        {"ShortName": "en-IN-NeerjaNeural", "Gender": "Female", "Locale": "en-IN"}])
    return calls


def _app() -> AppTest:
    at = AppTest.from_file(str(PROJECT_ROOT / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception
    return at


def _topics_run(settings):
    run = RunStore(settings.runs_dir).create(NOW)
    run.mark_done("discover", {"raw_signals": ["Top pick", "Raw headline"]})
    run.mark_done("rank_topics", {"topics": TOPICS, "selected": TOPICS[0]})
    return run


def test_default_launch_does_not_upload(launched):
    at = _app()
    at.button(key="run").click().run()
    assert not at.exception
    assert launched == [{"kind": "run", "args": ["--no-upload"], "env": {}, "run_id": None}]


def test_options_and_upload_reach_the_run(launched):
    at = _app()
    at.toggle(key="opt_shorts_enabled").set_value(False)
    at.slider(key="opt_edge_tts_rate").set_value(3)
    at.toggle(key="claude_only").set_value(True)
    at.toggle(key="upload").set_value(True).run()
    assert "without asking" in at.warning[0].value
    at.button(key="run").click().run()
    assert launched[0]["args"] == ["--claude-only"]
    assert launched[0]["env"] == {"SHORTS_ENABLED": "false", "EDGE_TTS_RATE": "+3%"}


def test_choose_ranked_topic(launched, settings):
    run = _topics_run(settings)
    at = _app()
    at.segmented_control(key="topic_mode").set_value("Choose a topic").run()
    at.radio(key=f"topic_{run.id}").set_value("Second").run()
    at.button(key="run").click().run()
    assert launched[0]["args"] == ["--no-upload", "--topic=Second"]
    assert launched[0]["run_id"] == run.id


def test_choose_raw_headline(launched, settings):
    run = _topics_run(settings)
    at = _app()
    at.segmented_control(key="topic_mode").set_value("Choose a topic").run()
    at.radio(key=f"topic_{run.id}").set_value("Another headline…").run()
    assert at.button(key="run").disabled
    at.selectbox(key=f"head_{run.id}").set_value("Raw headline").run()
    at.button(key="run").click().run()
    assert "--topic=Raw headline" in launched[0]["args"]


def test_custom_topic_needs_text_and_gets_its_own_run(launched, settings):
    _topics_run(settings)
    at = _app()
    at.segmented_control(key="topic_mode").set_value("Write my own").run()
    assert at.button(key="run").disabled
    at.text_input(key="custom_topic").set_value("Metro expansion")
    at.text_input(key="custom_angle").set_value("Explainer").run()
    at.button(key="run").click().run()
    assert launched[0]["args"] == [
        "--no-upload", "--topic=Metro expansion", "--angle=Explainer", "--new"]
    assert launched[0]["run_id"] is None


def _awaiting_run(settings):
    run = _topics_run(settings)
    _finish(run, "pick_format", "write_script", "packaging", "review", "voice", "images",
            "transcribe", "learn_tts", "render")
    run.set_no_upload(False)
    run.set_status("awaiting_approval")
    variants = [{"variant_id": f"v{i}", "title": f"Title {i}", "hook": "H", "score": 1.0}
                for i in range(2)]
    run.path("packaging_pending.json").write_text(json.dumps(
        {"topic": "Top pick", "variants": variants, "winner": variants[0], "approved": False,
         "rejected": False, "chosen_index": None}), encoding="utf-8")
    return run


@pytest.mark.parametrize(("button", "decision"), [
    ("Publish publicly", ["--approve-packaging", "--variant", "1"]),
    ("Upload as private", ["--reject-packaging"]),
])
def test_approval_keeps_the_gate_on_when_resuming(
    launched, settings, monkeypatch, button, decision
):
    """Gate off on resume would ignore the decision and publish a rejected video publicly."""
    run = _awaiting_run(settings)
    decided = []
    monkeypatch.setattr(jobs, "run_now", lambda args, env: decided.append(args) or (0, ""))
    at = _app()
    at.switch_page("app_pages/progress.py").run()
    assert not at.exception and not launched
    at.radio[0].set_value(1).run()
    next(b for b in at.button if b.label == button).click().run()
    assert decided == [decision]
    assert launched[0]["args"] == [] and launched[0]["run_id"] == run.id
    assert launched[0]["env"]["PACKAGING_REQUIRE_APPROVAL"] == "true"


def test_failed_decision_does_not_resume(launched, settings, monkeypatch):
    _awaiting_run(settings)
    monkeypatch.setattr(jobs, "run_now", lambda args, env: (2, "nope"))
    at = _app()
    at.switch_page("app_pages/progress.py").run()
    next(b for b in at.button if b.label == "Upload as private").click().run()
    assert at.error and not launched


def test_resume_keeps_no_upload(launched, settings):
    run = _topics_run(settings)
    run.mark_done("pick_format", {"format_id": "numbers"})
    run.set_no_upload(True)
    at = _app()
    next(b for b in at.button if b.label == "Resume").click().run()
    assert launched[0]["args"] == ["--no-upload"] and launched[0]["run_id"] == run.id


def test_videos_page_sections(launched, settings):
    _topics_run(settings)
    at = _app()
    at.switch_page("app_pages/videos.py").run()
    for section in ("Script", "Images", "Review", "Costs", "Log", "Video"):
        at.segmented_control(key="details_section").set_value(section).run()
        assert not at.exception, section

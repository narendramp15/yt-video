"""CLI tests: no network, no real claude binary, no real providers."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime

import pytest

from yt_video import cli
from yt_video.cli import main
from yt_video.pipeline.run_store import RunStore
from yt_video.pipeline.runner import Pipeline
from yt_video.settings import PROJECT_ROOT

VARIANTS = [
    {"title": "Title A", "hook": "HOOK A HERE", "variant_id": "v1", "score": 5.0},
    {"title": "Title B With Number 12", "hook": "NUMBER HIT NOW", "variant_id": "v2", "score": 8.0},
    {"title": "Title C", "hook": "HOOK C HERE", "variant_id": "v3", "score": 6.0},
]


def _pending(variants=VARIANTS) -> dict:
    return {
        "topic": "AI chips",
        "angle": "tech",
        "variants": variants,
        "winner": variants[0],
        "slug": "ai-chips",
        "format_id": "numbers",
        "approved": False,
        "rejected": False,
        "chosen_index": None,
    }


@pytest.fixture(autouse=True)
def _offline(monkeypatch, settings):
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "_log_claude_version", lambda s: None)
    monkeypatch.setattr("yt_video.providers.llm.router.build_router", lambda *a, **k: object())
    monkeypatch.setattr("yt_video.providers.image.chain.build_image_chain", lambda *a, **k: object())


@pytest.fixture
def store(settings) -> RunStore:
    return RunStore(settings.runs_dir)


@pytest.fixture
def pending_run(store):
    run = store.create(datetime(2026, 1, 1, 10, 0, 0))
    run.set_status("awaiting_approval")
    path = run.path("packaging_pending.json")
    path.write_text(json.dumps(_pending()), encoding="utf-8")
    return run


def _read(run) -> dict:
    return json.loads(run.path("packaging_pending.json").read_text(encoding="utf-8"))


def test_approve_without_run_exits_2(capsys):
    assert main(["--approve-packaging"]) == 2


def test_reject_without_run_exits_2():
    assert main(["--reject-packaging"]) == 2


def test_approve_bad_variant_exits_2(pending_run):
    before = pending_run.path("packaging_pending.json").read_bytes()
    assert main(["--approve-packaging", "--variant", "5"]) == 2
    assert main(["--approve-packaging", "--variant", "-1"]) == 2
    assert pending_run.path("packaging_pending.json").read_bytes() == before


def test_approve_reject_roundtrip(pending_run):
    pending = _read(pending_run)
    assert pending["approved"] is False

    assert main(["--approve-packaging", "--variant", "1"]) == 0
    approved = _read(pending_run)
    assert approved["approved"] is True
    assert approved["rejected"] is False
    assert approved["chosen_index"] == 1
    assert approved["variants"][approved["chosen_index"]]["variant_id"] == "v2"

    assert main(["--reject-packaging"]) == 0
    rejected = _read(pending_run)
    assert rejected["rejected"] is True
    assert rejected["approved"] is False


def test_approve_without_variant_keeps_index_none(pending_run):
    assert main(["--approve-packaging"]) == 0
    data = _read(pending_run)
    assert data["approved"] is True and data["chosen_index"] is None


def test_list_packaging_prints_indices(pending_run, capsys):
    assert main(["--list-packaging"]) == 0
    out = capsys.readouterr().out
    assert "[0] v1" in out and "[2] v3" in out


def test_variant_requires_approve():
    assert main(["--variant", "1"]) == 2


def test_exclusive_packaging_flags():
    assert main(["--approve-packaging", "--reject-packaging"]) == 2


def test_corrupt_run_on_packaging_command_exits_2(settings):
    bad = settings.runs_dir / "2026-01-01_000000"
    bad.mkdir(parents=True)
    (bad / "run.json").write_text("{not json", encoding="utf-8")
    assert main(["--approve-packaging"]) == 2
    assert bad.exists()


def test_corrupt_run_default_exits_2_and_restart_discards(settings, monkeypatch):
    bad = settings.runs_dir / "2026-01-01_000000"
    bad.mkdir(parents=True)
    (bad / "run.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main([]) == 2
    assert bad.exists()
    assert main(["--restart"]) == 0
    assert not bad.exists()


def test_awaiting_returns_3(monkeypatch, capsys):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "awaiting_approval")
    assert main([]) == 3
    assert "--approve-packaging" in capsys.readouterr().out


def test_done_prints_summary_and_returns_0(monkeypatch, capsys):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--no-upload", "--claude-only"]) == 0
    assert "TOTAL" in capsys.readouterr().out


def test_pipeline_error_returns_1(monkeypatch):
    def boom(self, ctx):
        raise RuntimeError("boom")

    monkeypatch.setattr(Pipeline, "run", boom)
    assert main([]) == 1


def test_default_run_resumes_unfinished(store, monkeypatch):
    run = store.create(datetime(2026, 1, 1, 10, 0, 0))
    seen = []
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: seen.append(ctx.run.id) or "done")
    assert main([]) == 0
    assert seen == [run.id]


def test_restart_discards_unfinished(store, monkeypatch):
    old = store.create(datetime(2026, 1, 1, 10, 0, 0))
    seen = []
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: seen.append(ctx.run.id) or "done")
    assert main(["--restart"]) == 0
    assert not old.dir.exists()
    assert seen and seen[0] != old.id


def test_new_abandons_unfinished(store, monkeypatch):
    old = store.create(datetime(2026, 1, 1, 10, 0, 0))
    seen = []
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: seen.append(ctx.run.id) or "done")
    assert main(["--new"]) == 0
    assert old.dir.exists()
    assert json.loads(old.path("run.json").read_text(encoding="utf-8"))["status"] == "abandoned"
    assert seen[0] != old.id


def test_migrate_state_flag(monkeypatch, settings):
    calls = []
    monkeypatch.setattr(cli, "migrate_state", lambda state_dir, root: calls.append(state_dir))
    assert main(["--migrate-state"]) == 0
    assert calls == [settings.state_dir]


def test_list_voices(monkeypatch):
    called = []
    monkeypatch.setattr("yt_video.providers.tts.list_edge_voices", lambda: called.append(1))
    assert main(["--list-voices"]) == 0
    assert called


def test_fetch_analytics(monkeypatch):
    monkeypatch.setattr("yt_video.integrations.youtube.YouTubeClient", lambda *a, **k: type("Y", (), {"credentials": lambda s: None})())
    monkeypatch.setattr(
        "yt_video.memory.analytics_memory.AnalyticsMemory",
        lambda *a, **k: type("A", (), {"fetch_pending": lambda s: 2})(),
    )
    assert main(["--fetch-analytics"]) == 0


def test_fetch_analytics_migrates_first(monkeypatch):
    order = []
    monkeypatch.setattr(cli, "_ensure_migrated", lambda s: order.append("migrate"))
    monkeypatch.setattr("yt_video.integrations.youtube.YouTubeClient",
                        lambda *a, **k: type("Y", (), {"credentials": lambda s: None})())

    def fetch(s):
        order.append("fetch")
        return 0

    monkeypatch.setattr("yt_video.memory.analytics_memory.AnalyticsMemory",
                        lambda *a, **k: type("A", (), {"fetch_pending": fetch})())
    assert main(["--fetch-analytics"]) == 0
    assert order == ["migrate", "fetch"]


def test_setup_failure_returns_1_and_keeps_run(store, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no router")

    monkeypatch.setattr("yt_video.providers.llm.router.build_router", boom)
    assert main([]) == 1
    run = store.latest_unfinished()
    assert run is not None and run.status == "running"


def test_file_handler_failure_returns_1_and_keeps_run(store, monkeypatch):
    def boom(path):
        raise OSError("disk full")

    monkeypatch.setattr(cli, "add_run_file_handler", boom)
    assert main([]) == 1
    assert store.latest_unfinished() is not None


def test_summary_failure_does_not_change_exit(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")

    def boom(rows):
        raise RuntimeError("bad rows")

    monkeypatch.setattr(cli, "format_run_summary", boom)
    with caplog.at_level(logging.WARNING, logger="yt-video"):
        assert main([]) == 0
    assert "run summary unavailable" in caplog.text


def test_main_py_shim():
    proc = subprocess.run(
        ["uv", "run", "python", "main.py", "--variant", "1"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 2, proc.stderr


def test_image_summary_line():
    from yt_video.cli import format_image_summary

    line = format_image_summary(
        {"provider_counts": {"pollinations": 30, "placeholder": 2}, "disabled_providers": {"pollinations": 402}}
    )
    assert line == "Images: pollinations 30, placeholder 2 (pollinations disabled: HTTP 402)"
    assert format_image_summary(None) == "Images: none"


def test_done_prints_image_summary(monkeypatch, capsys):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: ctx.run.mark_done(
        "images", {"provider_counts": {"pollinations": 4}, "disabled_providers": {}}) or "done")
    assert main(["--no-upload", "--claude-only"]) == 0
    assert "Images: pollinations 4" in capsys.readouterr().out


def test_pipeline_failure_still_prints_summary_and_exits_1(monkeypatch, capsys):
    def boom(self, ctx):
        raise RuntimeError("stage blew up")

    monkeypatch.setattr(Pipeline, "run", boom)
    assert main([]) == 1
    assert "Images:" in capsys.readouterr().out


def test_summary_failure_after_pipeline_error_keeps_exit_1(monkeypatch):
    def boom(self, ctx):
        raise RuntimeError("stage blew up")

    monkeypatch.setattr(Pipeline, "run", boom)
    monkeypatch.setattr(cli, "format_run_summary", lambda rows: 1 / 0)
    assert main([]) == 1


def test_no_upload_is_stored_in_run_json(store, monkeypatch):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--no-upload"]) == 0
    run_dir = sorted(store.runs_dir.iterdir())[-1]
    state = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert state["no_upload"] is True


def test_resume_with_different_no_upload_warns_and_honours_current(store, monkeypatch, capsys):
    run = store.create(datetime(2026, 1, 1, 10, 0, 0))
    run.set_no_upload(True)
    seen = []
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: seen.append(ctx.no_upload) or "done")
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "WARNING" in out and "no-upload" in out
    assert seen == [False]


def test_resume_with_same_no_upload_does_not_warn(store, monkeypatch, capsys):
    run = store.create(datetime(2026, 1, 1, 10, 0, 0))
    run.set_no_upload(True)
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--no-upload"]) == 0
    assert "WARNING" not in capsys.readouterr().out


def test_restart_with_uploaded_video_warns_with_id_then_proceeds(store, monkeypatch, capsys):
    old = store.create(datetime(2026, 1, 1, 10, 0, 0))
    old.save_partial("publish", {"video_id": "abc123"})
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--restart"]) == 0
    assert "abc123" in capsys.readouterr().out
    assert not old.dir.exists()


def test_router_is_closed_after_run(monkeypatch):
    closed = []

    class R:
        def close(self):
            closed.append(1)

    monkeypatch.setattr("yt_video.providers.llm.router.build_router", lambda *a, **k: R())
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main([]) == 0
    assert closed == [1]


# --- topic selection (--topics-only / --topic / --angle) ----------------------

RANKED = {
    "topics": [
        {"title": "Top pick", "angle": "a1", "audience": "x", "score": 9.0},
        {"title": "Second", "angle": "a2", "audience": "y", "score": 7.0},
    ],
    "selected": {"title": "Top pick", "angle": "a1", "audience": "x", "score": 9.0},
}


@pytest.fixture
def ranked_run(store):
    run = store.create(datetime(2026, 1, 1, 10, 0, 0))
    run.mark_done("discover", {"raw_signals": ["Top pick", "Second", "Headline"]})
    run.mark_done("rank_topics", RANKED)
    return run


def _state(run) -> dict:
    return json.loads(run.path("run.json").read_text(encoding="utf-8"))


def test_topics_only_stops_after_ranking(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(Pipeline, "run",
                        lambda self, ctx, stop_after=None: seen.append(stop_after) or "stopped")
    assert main(["--topics-only"]) == 0
    assert seen == ["rank_topics"]


def test_topic_selects_ranked_candidate(ranked_run, monkeypatch):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--topic", "second"]) == 0
    data = _state(ranked_run)["stages"]["rank_topics"]["data"]
    assert data["selected"]["title"] == "Second" and data["selected"]["angle"] == "a2"
    assert [t["title"] for t in data["topics"]] == ["Second", "Top pick"]


def test_custom_topic_on_fresh_run_skips_discovery(store, monkeypatch):
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: "done")
    assert main(["--topic", "My own idea", "--angle", "Explainer"]) == 0
    state = json.loads(next(store.runs_dir.glob("*/run.json")).read_text(encoding="utf-8"))
    assert state["stages"]["discover"] == {"done": True, "data": {"raw_signals": []}}
    selected = state["stages"]["rank_topics"]["data"]["selected"]
    assert (selected["title"], selected["angle"]) == ("My own idea", "Explainer")


def test_topic_refused_once_run_has_moved_on(ranked_run, monkeypatch, capsys):
    ranked_run.mark_done("pick_format", {"format_id": "numbers"})
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: pytest.fail("must not run"))
    assert main(["--topic", "Second"]) == 2
    assert "--new" in capsys.readouterr().out
    assert _state(ranked_run)["stages"]["rank_topics"]["data"] == RANKED


def test_topic_with_new_starts_fresh_run(ranked_run, monkeypatch):
    ranked_run.mark_done("pick_format", {"format_id": "numbers"})
    seen = []
    monkeypatch.setattr(Pipeline, "run", lambda self, ctx: seen.append(ctx.run) or "done")
    assert main(["--new", "--topic", "Fresh"]) == 0
    assert seen[0].id != ranked_run.id
    assert seen[0].get("rank_topics")["selected"]["title"] == "Fresh"


@pytest.mark.parametrize("argv", [
    ["--topic", "  "], ["--angle", "x"], ["--topic", "x", "--topics-only"],
])
def test_invalid_topic_flags_exit_2(argv):
    assert main(argv) == 2

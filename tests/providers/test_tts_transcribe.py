import shutil
import subprocess
import sys

from yt_video.providers import tts
from yt_video.providers.tts import apply_corrections


def test_apply_corrections_whole_word():
    assert apply_corrections("API and RAPID", {"API": "A P I"}) == "A P I and RAPID"


def test_apply_corrections_case_sensitive_and_longest_first():
    out = apply_corrections("api API", {"API": "x"})
    assert out == "api x"
    assert apply_corrections("Nifty Bank", {"Nifty": "N", "Nifty Bank": "NB"}) == "NB"


def test_apply_corrections_empty():
    assert apply_corrections("hello", {}) == "hello"


def test_modules_import_without_heavy_deps():
    code = (
        "import sys, yt_video.providers.tts, yt_video.providers.transcribe;"
        "assert 'edge_tts' not in sys.modules;"
        "assert 'faster_whisper' not in sys.modules;"
        "assert 'openai' not in sys.modules"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


def _fake_openai(monkeypatch, **audio):
    import types

    class FakeOpenAI:
        def __init__(self, **kw):
            self.audio = types.SimpleNamespace(**audio)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))


def test_tts_fallback_records_ledger(tmp_path, monkeypatch):
    import sqlite3
    import types

    from yt_video.costs import CostLedger
    from yt_video.providers import tts
    from yt_video.settings import Settings

    def boom(*a, **k):
        raise RuntimeError("edge down")

    speech = types.SimpleNamespace(create=lambda **kw: types.SimpleNamespace(content=b"abc"))
    monkeypatch.setattr(tts, "_generate_edge", boom)
    monkeypatch.setattr(tts, "_normalize_audio", lambda p, max_pause_s=0: None)
    _fake_openai(monkeypatch, speech=speech)
    ledger = CostLedger(tmp_path / "c.db")
    out = tts.generate_voice("Hello world.", tmp_path / "a" / "v.mp3", Settings(), {}, ledger, "r1")
    assert out.read_bytes() == b"abc"
    row = sqlite3.connect(tmp_path / "c.db").execute(
        "select stage, kind, provider, model, cost_usd, fallback_reason from calls"
    ).fetchone()
    assert row[:4] == ("voice", "tts", "openai", "tts-1")
    assert row[4] == 12 * 15 / 1_000_000
    assert row[5] == "edge_tts_failed"


def test_transcribe_fallback_records_ledger(tmp_path, monkeypatch):
    import sqlite3
    import types

    from yt_video.costs import CostLedger
    from yt_video.providers import transcribe
    from yt_video.settings import Settings

    def missing(_p):
        raise ImportError("no fw")

    word = types.SimpleNamespace(word="hi", start=0.0, end=30.0)
    tr = types.SimpleNamespace(
        create=lambda **kw: types.SimpleNamespace(words=[word], duration=60.0)
    )
    monkeypatch.setattr(transcribe, "_transcribe_local", missing)
    _fake_openai(monkeypatch, transcriptions=tr)
    voice = tmp_path / "v.mp3"
    voice.write_bytes(b"x")
    ledger = CostLedger(tmp_path / "c.db")
    words = transcribe.transcribe_words(voice, Settings(), ledger, "r1")
    assert words == [{"word": "hi", "start": 0.0, "end": 30.0}]
    row = sqlite3.connect(tmp_path / "c.db").execute(
        "select stage, kind, cost_usd, fallback_reason from calls"
    ).fetchone()
    assert row == ("transcribe", "transcribe", 0.006, "faster_whisper_unavailable")


import pytest  # noqa: E402


@pytest.mark.parametrize("text", ["", "   \n\t "])
def test_generate_voice_rejects_empty_text(tmp_path, text):
    from yt_video.providers import tts
    from yt_video.settings import Settings

    out = tmp_path / "v.mp3"
    with pytest.raises(ValueError, match="empty"):
        tts.generate_voice(text, out, Settings(_env_file=None), {})
    assert not out.exists()


def _flaky_edge(monkeypatch, failures):
    """Replace the Edge network call: the first ``failures`` calls fail, the rest write audio."""
    from yt_video.providers import tts

    texts, sleeps = [], []

    async def fake_save(text, voice, out, rate, pitch):
        texts.append(text)
        if len(texts) <= failures:
            raise RuntimeError("No audio was received.")
        out.write_bytes(f"<{text}>".encode())

    monkeypatch.setattr(tts, "_edge_save", fake_save)
    monkeypatch.setattr(tts, "_sleep", sleeps.append, raising=False)
    monkeypatch.setattr(tts, "_normalize_audio", lambda p, max_pause_s=0: None)
    return texts, sleeps


def test_edge_tts_recovers_from_transient_failure_without_openai(tmp_path, monkeypatch):
    from yt_video.providers import tts
    from yt_video.settings import Settings

    def paid_call(*a, **k):
        raise AssertionError("paid OpenAI fallback used")

    _, sleeps = _flaky_edge(monkeypatch, failures=2)
    monkeypatch.setattr(tts, "_generate_openai", paid_call)
    out = tts.generate_voice("Hello world.", tmp_path / "v.mp3", Settings(_env_file=None), {})
    assert out.read_bytes() == b"<Hello world.>"
    assert sleeps == [5, 10]


def test_edge_tts_falls_back_to_openai_after_three_attempts(tmp_path, monkeypatch):
    from yt_video.providers import tts
    from yt_video.settings import Settings

    texts, sleeps = _flaky_edge(monkeypatch, failures=99)
    monkeypatch.setattr(tts, "_generate_openai", lambda text, out, *a: out.write_bytes(b"paid"))
    out = tts.generate_voice("Hello world.", tmp_path / "v.mp3", Settings(_env_file=None), {})
    assert out.read_bytes() == b"paid"
    assert len(texts) == 3
    assert sleeps == [5, 10]  # no pointless wait after the last attempt


def test_edge_tts_missing_dependency_is_not_retried(monkeypatch, tmp_path):
    calls: list[str] = []
    sleeps: list[float] = []

    async def missing(text, voice, out, rate, pitch):
        calls.append(text)
        raise ModuleNotFoundError("No module named 'edge_tts'")

    monkeypatch.setattr(tts, "_edge_save", missing)
    monkeypatch.setattr(tts, "_sleep", sleeps.append)

    with pytest.raises(ModuleNotFoundError):
        tts._edge_save_with_retry("hi", "voice", tmp_path / "a.mp3", "+0%", "+0Hz")

    assert calls == ["hi"]
    assert sleeps == []


def test_edge_tts_retries_only_the_failed_chunk(tmp_path, monkeypatch):
    from yt_video.providers import tts
    from yt_video.settings import Settings

    texts, _ = _flaky_edge(monkeypatch, failures=1)
    monkeypatch.setattr(tts, "_EDGE_CHUNK_CHARS", 12)
    monkeypatch.setattr(
        tts, "_concat_mp3", lambda parts, out: out.write_bytes(b"".join(p.read_bytes() for p in parts))
    )
    out = tts.generate_voice("First one. Second one.", tmp_path / "v.mp3", Settings(_env_file=None), {})
    assert out.read_bytes() == b"<First one.><Second one.>"
    assert texts == ["First one.", "First one.", "Second one."]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("max_pause, expected", [(0.35, 2.35), (0.0, 4.0)])
def test_long_pauses_are_shortened(tmp_path, max_pause, expected):
    """1 s tone, 2 s silence, 1 s tone."""
    path = tmp_path / "v.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
         "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
         "-filter_complex", "[0]asplit[a][b];[a][1][b]concat=n=3:v=0:a=1", str(path)],
        check=True,
    )
    tts._normalize_audio(path, max_pause)
    seconds = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout)
    assert seconds == pytest.approx(expected, abs=0.15)

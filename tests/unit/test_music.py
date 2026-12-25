"""Background music bed: audible in gaps, quieter under the voice, never changes the length."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from yt_video.media import music
from yt_video.settings import Settings

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
RATE = 44100


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *args], check=True, capture_output=True
    ).stdout


@pytest.fixture
def voice(tmp_path) -> Path:
    """4 s speaking (300 Hz), 4 s silent, 4 s speaking."""
    path = tmp_path / "voice.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=300:d=12:r=44100",
            "-af", "volume=4:enable='1',volume=0:enable='between(t,4,8)'", str(path))
    return path


@pytest.fixture
def settings(tmp_path) -> Settings:
    """A music folder holding one 3 s track (2000 Hz), shorter than the voice."""
    folder = tmp_path / "music"
    folder.mkdir()
    _ffmpeg("-f", "lavfi", "-i", "sine=f=2000:d=3:r=44100", str(folder / "bed.mp3"))
    return Settings(_env_file=None, background_music_dir=folder)


def _level(path: Path, freq: int, start: float, end: float) -> float:
    """Level in dB of one frequency between two times."""
    raw = _ffmpeg("-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-")
    part = np.frombuffer(raw, dtype=np.float32)[int(start * RATE):int(end * RATE)]
    tone = np.exp(-2j * np.pi * freq * np.arange(len(part)) / RATE)
    return 20 * np.log10(abs((part * tone).mean()) * 2 + 1e-9)


def _seconds(path: Path) -> float:
    raw = _ffmpeg("-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-")
    return len(raw) / 4 / RATE


def test_music_fills_gaps_and_stays_under_the_voice(tmp_path, voice, settings):
    out = music.add_background_music(voice, tmp_path / "mix.wav", settings)
    assert out == tmp_path / "mix.wav"
    gap, speaking = _level(out, 2000, 6.5, 7.5), _level(out, 2000, 2.5, 3.5)
    assert gap > -45  # audible where nobody speaks, although the track is only 3 s long
    assert 3 < gap - speaking < 12  # dips while speaking, but keeps playing
    assert _level(out, 300, 2.5, 3.5) - speaking > 12  # voice clearly on top
    assert _level(out, 300, 2.5, 3.5) == pytest.approx(_level(voice, 300, 2.5, 3.5), abs=1)
    assert _seconds(out) == pytest.approx(_seconds(voice), abs=0.05)


def test_quieter_setting_lowers_the_music(tmp_path, voice, settings):
    loud = music.add_background_music(voice, tmp_path / "a.wav", settings)
    settings.background_music_gap_db += 10
    quiet = music.add_background_music(voice, tmp_path / "b.wav", settings)
    drop = _level(loud, 2000, 6.5, 7.5) - _level(quiet, 2000, 6.5, 7.5)
    assert drop == pytest.approx(10, abs=2)


def test_voice_is_used_alone_when_music_is_off_missing_or_broken(tmp_path, voice, settings, caplog):
    out = tmp_path / "mix.wav"
    (settings.background_music_dir / "bed.mp3").write_bytes(b"not audio")
    assert music.add_background_music(voice, out, settings) == voice
    assert "music" in caplog.text.lower()
    (settings.background_music_dir / "bed.mp3").unlink()
    assert music.add_background_music(voice, out, settings) == voice
    settings.background_music_enabled = False
    assert music.add_background_music(voice, out, settings) == voice
    assert not out.exists()

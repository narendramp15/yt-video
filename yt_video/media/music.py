"""Background music under the voiceover, mixed with FFmpeg."""
from __future__ import annotations

import subprocess
from pathlib import Path

from yt_video.logging import get_logger
from yt_video.settings import Settings

logger = get_logger(__name__)

_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
_VOICE_LUFS = -14  # providers/tts.py normalizes the voiceover to this
_FADE_IN_S, _FADE_OUT_S = 1.5, 3.0


def resolve_track(settings: Settings) -> Path | None:
    """The configured track, else the first one in the music folder, else None."""
    if not settings.background_music_enabled:
        return None
    track = settings.background_music_track
    if track:
        if Path(track).is_file():
            return Path(track)
        logger.warning("Configured background music track not found: %s", track)
    folder = settings.background_music_dir
    if not folder or not Path(folder).is_dir():
        return None
    tracks = [
        p for p in sorted(Path(folder).iterdir())
        if p.is_file() and p.suffix.lower() in _EXTENSIONS
    ]
    return tracks[0] if tracks else None


def _seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out)


def add_background_music(voice_path: Path, out_path: Path, settings: Settings) -> Path:
    """Mix looped music under the voice into ``out_path`` and return the file to use.

    The music sits ``background_music_gap_db`` below the voice in the gaps, dips a few dB
    more while someone speaks, and never changes the length. Returns ``voice_path`` when
    there is no music or mixing fails.
    """
    track = resolve_track(settings)
    if track is None:
        logger.info("No background music track found - using voice only")
        return voice_path
    try:
        fade_out = max(_seconds(voice_path) - _FADE_OUT_S, 0.0)
        level = max(_VOICE_LUFS - settings.background_music_gap_db, -70)
        stereo = "aresample=44100,aformat=channel_layouts=stereo"
        graph = (
            f"[0:a]{stereo},asplit[voice][key];"
            f"[1:a]loudnorm=I={level}:TP=-2:LRA=7,{stereo},"
            f"afade=t=in:d={_FADE_IN_S},afade=t=out:st={fade_out}:d={_FADE_OUT_S}[music];"
            "[music][key]sidechaincompress=threshold=0.03:ratio=1.6:attack=80:release=700[bed];"
            "[voice][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0[out]"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(voice_path), "-stream_loop", "-1",
             "-i", str(track), "-filter_complex", graph, "-map", "[out]", str(out_path)],
            check=True, capture_output=True,
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", None) or exc
        logger.warning("Background music failed, using voice only (%s): %s", track, detail)
        out_path.unlink(missing_ok=True)
        return voice_path
    logger.info("Background music mixed under the voice: %s", track)
    return out_path

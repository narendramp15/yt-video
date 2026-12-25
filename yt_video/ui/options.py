"""Pipeline options the UI can change, and their mapping to environment overrides.

The UI never edits ``.env``: a run receives only the values that differ from it,
as environment variables, which pydantic-settings ranks above the ``.env`` file.
Credentials are deliberately not listed here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from yt_video.domain.formats import list_formats
from yt_video.memory._io import read_json, write_json_atomic
from yt_video.settings import Settings, load_settings

Kind = Literal["bool", "int", "float", "text", "choice", "order", "csv", "percent", "hertz", "voice"]

OPTIONS_FILE = "ui_options.json"
SHOW_FORMATS = {"auto": "Automatic", **{f.id: f.name for f in list_formats()}}
YOUTUBE_CATEGORIES = {
    "1": "Film & Animation", "10": "Music", "17": "Sports", "20": "Gaming",
    "22": "People & Blogs", "23": "Comedy", "24": "Entertainment", "25": "News & Politics",
    "26": "Howto & Style", "27": "Education", "28": "Science & Technology",
}
CLAUDE_MODELS = ("haiku", "sonnet", "opus")


@dataclass(frozen=True)
class Option:
    """One ``Settings`` field shown in the UI."""

    name: str
    label: str
    kind: Kind
    help: str | None = None
    choices: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None


SECTIONS: dict[str, list[Option]] = {
    "Video": [
        Option("show_format", "Video style", "choice",
               "Story Time tells one story for 4 to 6 minutes with no added commentary. "
               "The other styles are 8 to 12 minute explainers.",
               choices=tuple(SHOW_FORMATS)),
        Option("shorts_enabled", "Also make a Short", "bool"),
        Option("burn_captions_enabled", "Burn in captions", "bool"),
        Option("thumbnail_text_enabled", "Hook text on thumbnail", "bool"),
        Option("intro_card_enabled", "Intro card", "bool"),
        Option("chapter_cards_enabled", "Chapter cards", "bool"),
        Option("lower_thirds_enabled", "Lower thirds", "bool"),
        Option("background_music_enabled", "Background music", "bool"),
        Option("background_music_track", "Music track", "text",
               "Path to a track. Blank uses .env, then the first file in the music folder."),
        Option("background_music_gap_db", "Music below the voice (dB)", "float",
               "Higher is quieter. The music always dips a little more while someone speaks.",
               min_value=0, max_value=40, step=1),
    ],
    "Voice": [
        Option("edge_tts_voice", "Voice", "voice"),
        Option("edge_tts_rate", "Speed (%)", "percent", "0 is the voice's normal speed.",
               min_value=-50, max_value=50, step=1),
        Option("tts_max_pause_s", "Longest pause (seconds)", "float",
               "Shortens the gaps between sentences. 0 keeps the voice's own pauses.",
               min_value=0, max_value=2, step=0.05),
        Option("edge_tts_pitch", "Pitch (Hz)", "hertz", min_value=-50, max_value=50, step=1),
    ],
    "Images": [
        Option("image_providers", "Providers, in the order to try them", "order",
               "OpenAI images are paid. Providers without credentials are skipped.",
               choices=("pollinations", "cloudflare", "openai", "placeholder")),
        Option("pollinations_model", "Pollinations model", "text"),
        Option("pollinations_min_interval_s", "Seconds between Pollinations images", "float",
               "The free tier allows one image every 45 seconds.", min_value=0, step=5),
        Option("cloudflare_image_model", "Cloudflare model", "choice",
               choices=("@cf/black-forest-labs/flux-1-schnell",
                        "@cf/black-forest-labs/flux-2-klein-4b")),
        Option("openai_image_model", "OpenAI image model", "text"),
        Option("openai_image_quality", "OpenAI image quality", "choice",
               choices=("low", "medium", "high")),
        Option("clip_verify", "Check images match their scene", "bool",
               "Uses CLIP. Skipped if torch and transformers are not installed."),
        Option("clip_min_score", "Minimum match score", "float",
               min_value=0, max_value=1, step=0.01),
        Option("clip_model", "CLIP model", "text"),
    ],
    "Script and AI": [
        Option("llm_providers", "Providers, in the order to try them", "order",
               choices=("claude_cli", "openai")),
        Option("claude_model_script", "Claude model for scripts", "choice", choices=CLAUDE_MODELS),
        Option("claude_model_light", "Claude model for small tasks", "choice",
               choices=CLAUDE_MODELS),
        Option("claude_timeout_script_s", "Script timeout (seconds)", "int", min_value=30, step=30),
        Option("claude_timeout_light_s", "Small task timeout (seconds)", "int",
               min_value=30, step=30),
        Option("openai_fallback_model", "OpenAI fallback model", "choice"),
    ],
    "Channel and publishing": [
        Option("channel_name", "Channel name", "text"),
        Option("default_category", "Default YouTube category", "choice",
               choices=tuple(YOUTUBE_CATEGORIES)),
        Option("channel_primary_niche", "Niche keywords", "csv", "Comma-separated, e.g. tech, ai"),
        Option("niche_lock_enabled", "Keep topics inside the niche", "bool"),
        Option("niche_lock_days", "Niche lock length (days)", "int", min_value=1, step=1),
        Option("packaging_variants", "Title variants to write", "int",
               min_value=1, max_value=5, step=1),
        Option("packaging_require_approval", "Ask me before a public upload", "bool",
               "Pauses after rendering so you can watch the video and pick a title."),
        Option("x_daily_post_limit", "X posts per day", "int", min_value=0, step=1),
        Option("x_post_public_only", "Post to X only for public videos", "bool"),
        Option("twitter_woeid", "X trends location (WOEID)", "int", "23424848 is India.",
               min_value=1, step=1),
    ],
}
ALL_OPTIONS: dict[str, Option] = {o.name: o for opts in SECTIONS.values() for o in opts}


def _signed_int(value: Any) -> int:
    match = re.match(r"\s*([+-]?\d+)", str(value or ""))
    return int(match.group(1)) if match else 0


def to_widget(option: Option, value: Any) -> Any:
    """A ``Settings`` value as the option's widget value (always JSON-serializable)."""
    if option.kind in ("percent", "hertz"):
        return _signed_int(value)
    if option.kind == "csv":
        return ", ".join(value or [])
    if option.kind == "order":
        return list(value or [])
    if option.kind in ("bool", "int", "float"):
        return value
    return "" if value is None else str(value)


def to_env(option: Option, value: Any) -> str | None:
    """A widget value as an environment string, or None to leave ``.env`` in charge."""
    if option.kind == "bool":
        return "true" if value else "false"
    if option.kind == "percent":
        return f"{int(value):+d}%"
    if option.kind == "hertz":
        return f"{int(value):+d}Hz"
    if option.kind == "order":
        value = ",".join(value)
    text = str(value).strip()
    if not text:
        # Settings ignores empty variables; a space still parses as "no keywords".
        return " " if option.kind == "csv" else None
    return text


def defaults(settings: Settings) -> dict[str, Any]:
    """Widget values matching the current ``.env``."""
    return {name: to_widget(o, getattr(settings, name)) for name, o in ALL_OPTIONS.items()}


def changed(settings: Settings, values: dict[str, Any]) -> dict[str, Any]:
    """Only the widget values that differ from ``.env``."""
    base = defaults(settings)
    return {k: v for k, v in values.items() if k in base and v != base[k]}


def env_overrides(changes: dict[str, Any]) -> dict[str, str]:
    env = {name.upper(): to_env(ALL_OPTIONS[name], v) for name, v in changes.items()}
    return {k: v for k, v in env.items() if v is not None}


def problems(values: dict[str, Any]) -> list[str]:
    """Reasons these options cannot run; empty when they are fine."""
    found = [
        f"Pick at least one entry for “{ALL_OPTIONS[name].label}” ({section})."
        for section, opts in SECTIONS.items()
        for name in (o.name for o in opts if o.kind == "order")
        if name in values and not values[name]
    ]
    try:
        load_settings(**{
            k.lower(): v for k, v in env_overrides(values).items()
        })
    except ValueError as exc:
        found.append(f"Invalid option: {exc}")
    return found


def load_saved(settings: Settings) -> dict[str, Any]:
    """``{"changes": {...}, "claude_only": bool}`` from the last launch."""
    data = read_json(settings.state_dir / OPTIONS_FILE) or {}
    changes = data.get("changes")
    changes = changes if isinstance(changes, dict) else {}
    return {
        "changes": {k: v for k, v in changes.items() if k in ALL_OPTIONS},
        "claude_only": data.get("claude_only") is True,
    }


def save(settings: Settings, changes: dict[str, Any], claude_only: bool) -> None:
    write_json_atomic(
        settings.state_dir / OPTIONS_FILE,
        {"changes": changes, "claude_only": claude_only},
        ensure_ascii=False,
    )

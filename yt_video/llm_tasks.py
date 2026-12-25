"""Typed LLM tasks: each renders a prompt template and calls the router."""
from __future__ import annotations

from yt_video.domain.formats import FormatSpec, format_prompt_block
from yt_video.domain.packaging import fallback_variants
from yt_video.logging import get_logger
from yt_video.models import (
    PackagingVariant,
    PackagingVariants,
    RankedTopics,
    Review,
    ScenePromptList,
    ScriptOutput,
    StandardScript,
    StoryScript,
    Topic,
)
from yt_video.prompts import render_prompt
from yt_video.providers.llm.base import LLMError, LLMRequest
from yt_video.providers.llm.router import LLMRouter

log = get_logger(__name__)


def rank_topics(
    router: LLMRouter,
    signals: list[str],
    recent_titles: list[str],
    niche_note: str,
    analytics_note: str,
    top_n: int = 3,
) -> list[Topic]:
    """Filter sensitive topics and score the rest; may return an empty list.

    Asks for a wider pool (v1's ``pool_n``) so the deterministic rerank and niche
    filter have room; the caller truncates to ``top_n``. ``recent_titles`` is
    unused by the prompt (novelty lives in the rerank); kept for a stable signature.
    """
    shown = signals[:30]
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(shown))
    pool_n = min(max(top_n * 3, top_n), 12)
    system, prompt = render_prompt(
        "rank_topics",
        count=str(len(shown)),
        pool_n=str(pool_n),
        topics=numbered,
        niche_note=niche_note,
        analytics_note=analytics_note,
    )
    req = LLMRequest("rank_topics", system, prompt, RankedTopics, "light")
    result = router.complete(req, stage="rank_topics")
    assert isinstance(result.parsed, RankedTopics)
    return result.parsed.topics


def write_script(
    router: LLMRouter,
    topic: str,
    angle: str,
    trend_signals: list[str],
    spec: FormatSpec,
    tts_note: str,
    analytics_note: str,
    niche_note: str = "",
) -> ScriptOutput:
    is_story = spec.id == "story"
    trend_block = ""
    if trend_signals and not is_story:
        bullets = "\n".join(f"  • {t}" for t in trend_signals[:5])
        trend_block = (
            "\nOTHER HEADLINES TODAY (ignore any that are not directly about the video topic):\n"
            + bullets + "\n"
        )
    system, prompt = render_prompt(
        "write_script",
        topic=topic,
        angle_block=f"\nSUGGESTED ANGLE: {angle}\n" if angle else "",
        trend_block=trend_block,
        format_block=f"\n{format_prompt_block(spec)}\n",
        min_words=f"{spec.word_target[0]:,}",
        max_words=f"{spec.word_target[1]:,}",
        min_scenes=str(spec.scene_target[0]),
        max_scenes=str(spec.scene_target[1]),
        minutes=spec.minutes,
        structure=spec.structure,
        niche_note=niche_note,
        analytics_note=analytics_note,
        tts_note=tts_note,
    )
    schema = StoryScript if is_story else StandardScript
    req = LLMRequest("write_script", system, prompt, schema, "script")
    result = router.complete(req, stage="write_script")
    assert isinstance(result.parsed, ScriptOutput)
    return result.parsed


def packaging_variants(
    router: LLMRouter, topic: str, base_title: str, angle: str, n: int
) -> list[PackagingVariant]:
    """Title/hook variants; deterministic fallback when every provider fails."""
    count = max(1, min(int(n), 5))
    base = (base_title or topic or "Today's Trend").strip()
    system, prompt = render_prompt(
        "packaging_variants",
        topic=topic,
        base_title=base,
        angle_line=f"ANGLE: {angle}\n" if angle else "",
        n=str(count),
    )
    req = LLMRequest("packaging_variants", system, prompt, PackagingVariants, "light")
    try:
        result = router.complete(req, stage="packaging")
    except LLMError as exc:
        log.warning("packaging variants LLM failed (%s); using fallbacks", exc)
        return fallback_variants(base_title, topic, n)
    assert isinstance(result.parsed, PackagingVariants)
    return result.parsed.variants


def review(router: LLMRouter, long_script: str) -> Review:
    system, prompt = render_prompt("review", script=long_script)
    req = LLMRequest("review", system, prompt, Review, "light")
    result = router.complete(req, stage="review")
    assert isinstance(result.parsed, Review)
    return result.parsed


def refine_scene_prompts(
    router: LLMRouter,
    topic: str,
    angle: str | None,
    labels: list[str],
    scene_texts: dict[str, str],
    initial: dict[str, str],
) -> dict[str, str]:
    """Rewrite scene briefs into tight image prompts; ``initial`` on failure."""
    if not labels:
        return {}
    lines: list[str] = []
    for label in labels:
        narration = (scene_texts.get(label) or "").strip()
        existing = (initial.get(label) or "").strip()
        line = f"- {label}:"
        if existing:
            line += f"\n    initial: {existing[:200]}"
        if narration:
            line += f"\n    narration: {narration[:300]}"
        lines.append(line)
    system, prompt = render_prompt(
        "refine_scene_prompts",
        topic=topic,
        angle_line=f"ANGLE: {angle}\n" if angle else "",
        scenes_text="\n".join(lines),
    )
    req = LLMRequest("refine_scene_prompts", system, prompt, ScenePromptList, "script")
    try:
        result = router.complete(req, stage="images")
    except LLMError as exc:
        log.warning("refine_scene_prompts failed (%s); using initial prompts", exc)
        return dict(initial)
    assert isinstance(result.parsed, ScenePromptList)
    wanted = set(labels)
    refined = {sp.label: sp.prompt for sp in result.parsed.scene_prompts if sp.label in wanted and sp.prompt}
    for label in labels:
        if label not in refined and initial.get(label):
            refined[label] = initial[label]
    return refined

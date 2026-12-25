"""Phase C format picker heuristics (ported from test_format_service.py)."""

from datetime import date
from typing import get_args

from yt_video.domain.formats import format_prompt_block, get_format, list_formats, pick_format
from yt_video.settings import Settings


def _day(weekday: int) -> date:
    """2026-11-23 is a Monday, so weekday N is that date plus N days."""
    return date(2026, 11, 23 + weekday)


def test_list_formats_has_six():
    formats = list_formats()
    assert len(formats) == 6
    ids = {f.id for f in formats}
    assert ids == {
        "trend_vs_reality",
        "what_changed",
        "one_thing",
        "numbers",
        "comeback",
        "story",
    }


def test_pick_format_friday_what_changed():
    spec = pick_format("Market moves", angle="daily", today=_day(4))
    assert spec.id == "what_changed"


def test_pick_format_week_keyword():
    spec = pick_format("What changed this week in AI", today=_day(1))
    assert spec.id == "what_changed"


def test_pick_format_digits_numbers():
    spec = pick_format("UPI hits 15 billion", today=_day(1))
    assert spec.id == "numbers"


def test_pick_format_explain_one_thing():
    spec = pick_format("How to read RBI policy", angle="explained", today=_day(2))
    assert spec.id == "one_thing"


def test_pick_format_comeback():
    spec = pick_format("Kohli's batting comeback story", today=_day(2))
    assert spec.id == "comeback"


def test_pick_format_default_trend_vs_reality():
    spec = pick_format("Viral gadget claim", angle="hype check", today=_day(1))
    assert spec.id == "trend_vs_reality"


def test_format_prompt_block_contains_beat_sheet():
    spec = get_format("numbers")
    block = format_prompt_block(spec)
    assert "SHOW FORMAT" in block
    assert "numbers" in block
    assert "Beat sheet" in block


def test_pick_format_takes_explicit_date():
    assert date(2026, 11, 27).weekday() == 4  # Friday
    assert pick_format("Viral gadget claim", today=date(2026, 11, 27)).id == "what_changed"


TRAIN_STORY = "story similar to a 24 year old boy looking out of the train window"


def test_pick_format_story_even_on_friday_or_with_digits():
    for day in (1, 4):
        assert pick_format("Everyone Has a Story in Life", TRAIN_STORY, _day(day)).id == "story"
    assert pick_format("3 parables about patience", today=_day(1)).id == "story"


def test_pick_format_news_about_people_is_not_a_story():
    assert pick_format("A player's career story", today=_day(1)).id == "comeback"
    assert pick_format("New history museum opens", today=_day(1)).id == "trend_vs_reality"


def test_every_format_can_be_chosen_in_settings():
    choices = get_args(Settings.model_fields["show_format"].annotation)
    assert choices == ("auto", *(f.id for f in list_formats()))


def test_story_is_shorter_and_stays_in_the_story():
    story, other = get_format("story"), get_format("numbers")
    assert story.word_target[1] < other.word_target[0]
    assert "counter-argument" in story.structure

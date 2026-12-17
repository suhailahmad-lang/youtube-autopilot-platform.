import os

os.environ.setdefault("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")

from datetime import date, time
from zoneinfo import ZoneInfo

import pytest

from app.workflows.content_calendar import build_calendar_slots
from app.workflows.content_planning import ChannelStrategy, build_content_briefs


def test_calendar_spreads_slots_and_preserves_local_timezone():
    briefs = build_content_briefs(
        ChannelStrategy(niche="Science", default_video_format="both"), count=3
    )
    slots = build_calendar_slots(
        briefs,
        start_date=date(2026, 12, 21),  # Monday
        timezone_name="Asia/Kolkata",
        videos_per_week=3,
        weeks=2,
    )

    assert len(slots) == 6
    assert [slot.local_date.weekday() for slot in slots[:3]] == [0, 2, 4]
    assert all(slot.scheduled_at.hour == 17 for slot in slots)
    assert all(slot.scheduled_at.tzinfo == ZoneInfo("Asia/Kolkata") for slot in slots)
    assert slots[0].scheduled_at.utcoffset().total_seconds() == 19800


def test_calendar_cycles_briefs_and_respects_horizon():
    briefs = build_content_briefs(ChannelStrategy(niche="History"), count=2)
    slots = build_calendar_slots(
        briefs,
        start_date=date(2026, 12, 21),
        timezone_name="UTC",
        videos_per_week=1,
        weeks=2,
        publish_time=time(9, 30),
    )

    assert len(slots) == 2
    assert slots[0].brief == briefs[0]
    assert slots[1].brief == briefs[1]
    assert all(slot.scheduled_at.hour == 9 for slot in slots)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"videos_per_week": 0, "weeks": 1},
        {"videos_per_week": 1, "weeks": 13},
    ],
)
def test_calendar_rejects_invalid_limits(kwargs):
    briefs = build_content_briefs(ChannelStrategy(niche="History"), count=1)
    with pytest.raises(ValueError):
        build_calendar_slots(
            briefs,
            start_date=date(2026, 12, 21),
            timezone_name="UTC",
            **kwargs,
        )


def test_calendar_rejects_unknown_timezone():
    briefs = build_content_briefs(ChannelStrategy(niche="History"), count=1)
    with pytest.raises(Exception):
        build_calendar_slots(
            briefs,
            start_date=date(2026, 12, 21),
            timezone_name="Mars/Olympus",
            videos_per_week=1,
        )

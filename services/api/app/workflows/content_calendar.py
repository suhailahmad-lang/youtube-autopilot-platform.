"""Deterministic timezone-aware editorial calendar generation.

This creates proposed slots only. It never creates publish jobs or bypasses
script/video approval; a separate approved publishing workflow owns release.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.workflows.content_planning import ContentBrief


@dataclass(frozen=True, slots=True)
class CalendarSlot:
    scheduled_at: datetime
    local_date: date
    timezone: str
    brief: ContentBrief


def _publishing_weekdays(videos_per_week: int) -> tuple[int, ...]:
    if not 1 <= videos_per_week <= 7:
        raise ValueError("videos_per_week must be between 1 and 7")
    # Spread slots evenly over Monday..Sunday, with stable weekday selection.
    return tuple((index * 7) // videos_per_week for index in range(videos_per_week))


def build_calendar_slots(
    briefs: list[ContentBrief],
    *,
    start_date: date,
    timezone_name: str,
    videos_per_week: int,
    weeks: int = 4,
    publish_time: time = time(17, 0),
) -> list[CalendarSlot]:
    """Place editorial briefs into local-time slots over a bounded horizon."""
    if not briefs:
        raise ValueError("At least one content brief is required")
    if not 1 <= weeks <= 12:
        raise ValueError("weeks must be between 1 and 12")
    if publish_time.tzinfo is not None:
        raise ValueError("publish_time must be a local wall-clock time")
    zone = ZoneInfo(timezone_name)
    weekdays = set(_publishing_weekdays(videos_per_week))
    horizon_end = start_date + timedelta(days=weeks * 7)
    slots: list[CalendarSlot] = []
    current = start_date
    while current < horizon_end:
        if current.weekday() in weekdays:
            brief = briefs[len(slots) % len(briefs)]
            local_dt = datetime.combine(current, publish_time, tzinfo=zone)
            slots.append(
                CalendarSlot(
                    scheduled_at=local_dt,
                    local_date=current,
                    timezone=timezone_name,
                    brief=brief,
                )
            )
        current += timedelta(days=1)
    return slots

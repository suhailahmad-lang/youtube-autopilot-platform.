"""Owner-scoped editorial calendar preview API."""
from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import Channel, ChannelProfile, ContentPlanRecord
from app.db.session import get_db_session, set_owner_context
from app.workflows.content_calendar import build_calendar_slots
from app.workflows.content_planning import ChannelStrategy, ContentBrief, build_content_briefs

router = APIRouter(prefix="/channels", tags=["content calendar"])


class CalendarSlotResponse(BaseModel):
    scheduled_at: datetime
    local_date: date
    timezone: str
    working_title: str
    pillar: str
    format: str
    sequence: int


class CalendarResponse(BaseModel):
    channel_id: UUID
    timezone: str
    weeks: int
    slots: list[CalendarSlotResponse]
    approval_notice: str


def _brief_from_json(item: dict) -> ContentBrief:
    return ContentBrief(
        sequence=int(item["sequence"]),
        pillar=str(item["pillar"]),
        working_title=str(item["working_title"]),
        format=item["format"],
        audience_promise=str(item["audience_promise"]),
        hook_direction=str(item["hook_direction"]),
        narrative_beats=tuple(item["narrative_beats"]),
        call_to_action=str(item["call_to_action"]),
        research_checks=tuple(item["research_checks"]),
    )


@router.get("/{channel_id}/calendar", response_model=CalendarResponse)
def preview_channel_calendar(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    weeks: int = Query(default=4, ge=1, le=12),
    start_date: date | None = None,
) -> CalendarResponse:
    """Preview a channel's proposed local publishing slots; this does not publish."""
    set_owner_context(db, user.id)
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Configure this channel's strategy first")

    plan = db.scalar(
        select(ContentPlanRecord)
        .where(
            ContentPlanRecord.channel_id == channel_id,
            ContentPlanRecord.owner_id == user.id,
        )
        .order_by(ContentPlanRecord.created_at.desc())
    )
    if plan and plan.items_json:
        briefs = [_brief_from_json(item) for item in plan.items_json]
    else:
        strategy = ChannelStrategy(
            niche=profile.niche,
            target_audience=profile.target_audience,
            primary_language=profile.primary_language,
            content_pillars=tuple(profile.content_pillars or []),
            brand_voice=profile.brand_voice,
            default_video_format=profile.default_video_format,
        )
        briefs = build_content_briefs(strategy, count=min(profile.videos_per_week * weeks, 21))

    local_today = datetime.now(ZoneInfo(profile.timezone)).date()
    slots = build_calendar_slots(
        briefs,
        start_date=start_date or local_today,
        timezone_name=profile.timezone,
        videos_per_week=profile.videos_per_week,
        weeks=weeks,
    )
    return CalendarResponse(
        channel_id=channel_id,
        timezone=profile.timezone,
        weeks=weeks,
        slots=[
            CalendarSlotResponse(
                scheduled_at=slot.scheduled_at,
                local_date=slot.local_date,
                timezone=slot.timezone,
                working_title=slot.brief.working_title,
                pillar=slot.brief.pillar,
                format=slot.brief.format,
                sequence=slot.brief.sequence,
            )
            for slot in slots
        ],
        approval_notice=(
            "These are proposed editorial slots only. A final video still requires "
            "your explicit approval before a publishing job can be created."
        ),
    )

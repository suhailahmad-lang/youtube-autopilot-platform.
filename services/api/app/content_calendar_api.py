"""Owner-scoped editorial calendar preview API."""
from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import AuditEvent, CalendarEventRecord, Channel, ChannelProfile, ContentPlanRecord, PublishJobRecord, PublishJobState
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


class CalendarEventCreate(BaseModel):
    scheduled_at: datetime
    timezone: str = Field(min_length=1, max_length=64)
    working_title: str = Field(min_length=1, max_length=200)
    pillar: str = Field(default="General", max_length=120)
    format: str = Field(min_length=1, max_length=24)


class CalendarEventUpdate(BaseModel):
    scheduled_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    working_title: str | None = Field(default=None, min_length=1, max_length=200)
    pillar: str | None = Field(default=None, max_length=120)
    format: str | None = Field(default=None, min_length=1, max_length=24)


class CalendarEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    scheduled_at: datetime
    timezone: str
    working_title: str
    pillar: str
    format: str
    status: str
    publish_job_id: UUID | None = None


def _validate_event_fields(scheduled_at: datetime | None, timezone_name: str | None, video_format: str | None) -> None:
    if scheduled_at is not None and scheduled_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="scheduled_at must include a timezone offset")
    if scheduled_at is not None and timezone_name is not None:
        try:
            expected_offset = scheduled_at.astimezone(ZoneInfo(timezone_name)).utcoffset()
        except (KeyError, ValueError):
            expected_offset = None
        if expected_offset != scheduled_at.utcoffset():
            raise HTTPException(status_code=422, detail="scheduled_at offset does not match the selected timezone")
    if timezone_name is not None:
        try:
            ZoneInfo(timezone_name)
        except (KeyError, ValueError):
            raise HTTPException(status_code=422, detail="Unknown IANA timezone") from None
    if video_format is not None and video_format not in {"short", "long_form"}:
        raise HTTPException(status_code=422, detail="format must be short or long_form")


def _owned_channel(db: Session, channel_id: UUID, owner_id: UUID) -> Channel:
    channel = db.scalar(select(Channel).where(Channel.id == channel_id, Channel.owner_id == owner_id))
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    return channel


def _reschedule_linked_publish_job(db: Session, job_id: UUID, owner_id: UUID, scheduled_at: datetime) -> bool:
    if db.get_bind().dialect.name == "sqlite":
        job = db.get(PublishJobRecord, job_id)
        if job is None or job.owner_id != owner_id or job.state not in {PublishJobState.QUEUED, PublishJobState.RETRYABLE_FAILED}:
            return False
        job.scheduled_at = scheduled_at
        return True
    return bool(db.scalar(
        text("SELECT public.reschedule_queued_publish_job(:job_id, :owner_id, :scheduled_at)"),
        {"job_id": job_id, "owner_id": owner_id, "scheduled_at": scheduled_at},
    ))


def _cancel_linked_publish_job(db: Session, job_id: UUID, owner_id: UUID) -> bool:
    if db.get_bind().dialect.name == "sqlite":
        job = db.get(PublishJobRecord, job_id)
        if job is None or job.owner_id != owner_id or job.state not in {PublishJobState.QUEUED, PublishJobState.RETRYABLE_FAILED}:
            return False
        job.state = PublishJobState.CANCELLED
        return True
    return bool(db.scalar(
        text("SELECT public.cancel_queued_publish_job(:job_id, :owner_id)"),
        {"job_id": job_id, "owner_id": owner_id},
    ))


@router.get("/{channel_id}/calendar/events", response_model=list[CalendarEventResponse])
def list_calendar_events(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[CalendarEventRecord]:
    set_owner_context(db, user.id)
    _owned_channel(db, channel_id, user.id)
    return list(db.scalars(
        select(CalendarEventRecord)
        .where(CalendarEventRecord.channel_id == channel_id, CalendarEventRecord.owner_id == user.id)
        .order_by(CalendarEventRecord.scheduled_at)
        .limit(limit)
        .offset(offset)
    ))


@router.post("/{channel_id}/calendar/events", response_model=CalendarEventResponse, status_code=201)
def create_calendar_event(
    channel_id: UUID,
    payload: CalendarEventCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CalendarEventRecord:
    set_owner_context(db, user.id)
    _owned_channel(db, channel_id, user.id)
    _validate_event_fields(payload.scheduled_at, payload.timezone, payload.format)
    event = CalendarEventRecord(
        owner_id=user.id,
        channel_id=channel_id,
        scheduled_at=payload.scheduled_at,
        timezone=payload.timezone,
        working_title=payload.working_title.strip(),
        pillar=payload.pillar.strip() or "General",
        format=payload.format,
        status="planned",
    )
    if not event.working_title:
        raise HTTPException(status_code=422, detail="working_title cannot be empty")
    db.add(event)
    try:
        db.flush()
        db.add(AuditEvent(
            owner_id=user.id,
            channel_id=channel_id,
            actor_id=str(user.id),
            action="calendar_event.created",
            resource_type="calendar_event",
            resource_id=str(event.id),
            details_json={"scheduled_at": event.scheduled_at.isoformat(), "format": event.format},
        ))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This channel already has an event at that time") from None
    db.refresh(event)
    return event


@router.patch("/{channel_id}/calendar/events/{event_id}", response_model=CalendarEventResponse)
def update_calendar_event(
    channel_id: UUID,
    event_id: UUID,
    payload: CalendarEventUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CalendarEventRecord:
    set_owner_context(db, user.id)
    _owned_channel(db, channel_id, user.id)
    event = db.scalar(select(CalendarEventRecord).where(
        CalendarEventRecord.id == event_id,
        CalendarEventRecord.channel_id == channel_id,
        CalendarEventRecord.owner_id == user.id,
    ))
    if event is None or event.status == "cancelled":
        raise HTTPException(status_code=404, detail="Calendar event not found")
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Calendar event fields cannot be null")
    target_timezone = changes.get("timezone", event.timezone)
    target_format = changes.get("format", event.format)
    _validate_event_fields(changes.get("scheduled_at"), target_timezone, target_format)
    if "working_title" in changes:
        changes["working_title"] = changes["working_title"].strip()
        if not changes["working_title"]:
            raise HTTPException(status_code=422, detail="working_title cannot be empty")
    if "pillar" in changes:
        changes["pillar"] = changes["pillar"].strip() or "General"
    if event.publish_job_id is not None and "scheduled_at" in changes:
        rescheduled = _reschedule_linked_publish_job(
            db, event.publish_job_id, user.id, changes["scheduled_at"]
        )
        if not rescheduled:
            raise HTTPException(status_code=409, detail="This publish job has already started or finished")
    for key, value in changes.items():
        setattr(event, key, value)
    try:
        db.flush()
        db.add(AuditEvent(
            owner_id=user.id,
            channel_id=channel_id,
            actor_id=str(user.id),
            action="calendar_event.updated",
            resource_type="calendar_event",
            resource_id=str(event.id),
            details_json={"changed_fields": sorted(changes)},
        ))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This channel already has an event at that time") from None
    db.refresh(event)
    return event


@router.delete("/{channel_id}/calendar/events/{event_id}", response_model=CalendarEventResponse)
def cancel_calendar_event(
    channel_id: UUID,
    event_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CalendarEventRecord:
    set_owner_context(db, user.id)
    _owned_channel(db, channel_id, user.id)
    event = db.scalar(select(CalendarEventRecord).where(
        CalendarEventRecord.id == event_id,
        CalendarEventRecord.channel_id == channel_id,
        CalendarEventRecord.owner_id == user.id,
    ))
    if event is None:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    if event.status == "cancelled":
        return event
    if event.publish_job_id is not None:
        cancelled = _cancel_linked_publish_job(db, event.publish_job_id, user.id)
        if not cancelled:
            raise HTTPException(status_code=409, detail="This publish job has already started or finished")
    event.status = "cancelled"
    db.add(AuditEvent(
        owner_id=user.id,
        channel_id=channel_id,
        actor_id=str(user.id),
        action="calendar_event.cancelled",
        resource_type="calendar_event",
        resource_id=str(event.id),
        details_json={"publish_job_id": str(event.publish_job_id) if event.publish_job_id else None},
    ))
    db.commit()
    db.refresh(event)
    return event


portfolio_calendar_router = APIRouter(prefix="/calendar", tags=["content calendar"])


class PortfolioCalendarEventResponse(CalendarEventResponse):
    channel_name: str


@portfolio_calendar_router.get("/events", response_model=list[PortfolioCalendarEventResponse])
def list_portfolio_calendar_events(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    channel_id: UUID | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    limit: int = Query(default=250, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """List the owner's calendar across channels for a unified portfolio view."""
    set_owner_context(db, user.id)
    if starts_at is not None and starts_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="starts_at must include a timezone offset")
    if ends_at is not None and ends_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="ends_at must include a timezone offset")
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        raise HTTPException(status_code=422, detail="ends_at must be later than starts_at")

    statement = (
        select(CalendarEventRecord, Channel.display_name)
        .join(Channel, Channel.id == CalendarEventRecord.channel_id)
        .where(
            CalendarEventRecord.owner_id == user.id,
            Channel.owner_id == user.id,
            CalendarEventRecord.status != "cancelled",
        )
    )
    if channel_id is not None:
        statement = statement.where(CalendarEventRecord.channel_id == channel_id)
    if starts_at is not None:
        statement = statement.where(CalendarEventRecord.scheduled_at >= starts_at)
    if ends_at is not None:
        statement = statement.where(CalendarEventRecord.scheduled_at < ends_at)

    rows = db.execute(
        statement.order_by(CalendarEventRecord.scheduled_at, Channel.display_name)
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        {**CalendarEventResponse.model_validate(event).model_dump(), "channel_name": channel_name}
        for event, channel_name in rows
    ]


class CalendarBulkEventCreate(BaseModel):
    channel_id: UUID
    scheduled_at: datetime
    timezone: str = Field(min_length=1, max_length=64)
    working_title: str = Field(min_length=1, max_length=200)
    pillar: str = Field(default="General", max_length=120)
    format: str = Field(min_length=1, max_length=24)


class CalendarBulkCreate(BaseModel):
    events: list[CalendarBulkEventCreate] = Field(min_length=1, max_length=500)


@portfolio_calendar_router.post("/events/bulk", response_model=list[PortfolioCalendarEventResponse], status_code=201)
def create_portfolio_calendar_events(
    payload: CalendarBulkCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[dict]:
    """Atomically save a multi-channel editorial batch; never creates publish jobs."""
    set_owner_context(db, user.id)
    channel_ids = {item.channel_id for item in payload.events}
    channels = list(db.scalars(
        select(Channel).where(Channel.id.in_(channel_ids), Channel.owner_id == user.id)
    ))
    channel_names = {channel.id: channel.display_name for channel in channels}
    if set(channel_names) != channel_ids:
        raise HTTPException(status_code=404, detail="One or more channels were not found")

    seen: set[tuple[UUID, datetime]] = set()
    records: list[CalendarEventRecord] = []
    for item in payload.events:
        _validate_event_fields(item.scheduled_at, item.timezone, item.format)
        key = (item.channel_id, item.scheduled_at)
        if key in seen:
            raise HTTPException(status_code=422, detail="The batch contains duplicate channel/time slots")
        seen.add(key)
        title = item.working_title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="working_title cannot be empty")
        records.append(CalendarEventRecord(
            owner_id=user.id,
            channel_id=item.channel_id,
            scheduled_at=item.scheduled_at,
            timezone=item.timezone,
            working_title=title,
            pillar=item.pillar.strip() or "General",
            format=item.format,
            status="planned",
        ))

    try:
        db.add_all(records)
        db.flush()
        db.add_all([
            AuditEvent(
                owner_id=user.id,
                channel_id=event.channel_id,
                actor_id=str(user.id),
                action="calendar_event.created",
                resource_type="calendar_event",
                resource_id=str(event.id),
                details_json={"scheduled_at": event.scheduled_at.isoformat(), "format": event.format, "batch": True},
            )
            for event in records
        ])
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A channel already has an event at one of the requested times") from None

    return [
        {**CalendarEventResponse.model_validate(event).model_dump(), "channel_name": channel_names[event.channel_id]}
        for event in records
    ]

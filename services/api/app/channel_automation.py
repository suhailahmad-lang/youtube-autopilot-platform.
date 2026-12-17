"""Owner-controlled recurring editorial automation settings."""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import AuditEvent, Channel, ChannelAutomationSchedule
from app.db.session import get_db_session, set_owner_context

router = APIRouter(prefix="/channels", tags=["channel automation"])


class AutomationUpdate(BaseModel):
    enabled: bool
    interval_days: int = Field(default=7, ge=1, le=30)


class AutomationResponse(BaseModel):
    channel_id: UUID
    enabled: bool
    interval_days: int
    next_run_at: datetime
    last_run_at: datetime | None
    last_error: str | None
    action_notice: str


def _channel(db: Session, owner_id: UUID, channel_id: UUID) -> Channel:
    set_owner_context(db, owner_id)
    channel = db.scalar(select(Channel).where(
        Channel.id == channel_id, Channel.owner_id == owner_id
    ))
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    return channel


@router.get("/{channel_id}/automation", response_model=AutomationResponse)
def get_automation(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> AutomationResponse:
    _channel(db, user.id, channel_id)
    schedule = db.scalar(select(ChannelAutomationSchedule).where(
        ChannelAutomationSchedule.channel_id == channel_id,
        ChannelAutomationSchedule.owner_id == user.id,
    ))
    if schedule is None:
        return AutomationResponse(
            channel_id=channel_id, enabled=False, interval_days=7,
            next_run_at=datetime.now(timezone.utc), last_run_at=None,
            last_error=None,
            action_notice="Automation is off. Enable it to generate recurring review-only content plans.",
        )
    return AutomationResponse(
        channel_id=channel_id, enabled=schedule.enabled,
        interval_days=schedule.interval_days, next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at, last_error=schedule.last_error,
        action_notice="Automation creates editorial plans only. It never approves, renders, or publishes videos.",
    )


@router.put("/{channel_id}/automation", response_model=AutomationResponse)
def update_automation(
    channel_id: UUID,
    payload: AutomationUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> AutomationResponse:
    _channel(db, user.id, channel_id)
    now = datetime.now(timezone.utc)
    schedule = db.scalar(select(ChannelAutomationSchedule).where(
        ChannelAutomationSchedule.channel_id == channel_id,
        ChannelAutomationSchedule.owner_id == user.id,
    ))
    if schedule is None:
        schedule = ChannelAutomationSchedule(
            owner_id=user.id, channel_id=channel_id, enabled=payload.enabled,
            interval_days=payload.interval_days, next_run_at=now,
        )
        db.add(schedule)
    else:
        schedule.enabled = payload.enabled
        schedule.interval_days = payload.interval_days
        schedule.next_run_at = now if payload.enabled else now + timedelta(days=payload.interval_days)
        # Preserve an active worker lease. Clearing it here could let another
        # worker claim the same schedule while the current worker is researching.
        schedule.last_error = None
    db.flush()
    db.add(AuditEvent(
        owner_id=user.id, channel_id=channel_id, actor_id=str(user.id),
        action="channel.automation.updated", resource_type="channel_automation",
        resource_id=str(schedule.id),
        details_json={"enabled": payload.enabled, "interval_days": payload.interval_days},
    ))
    db.commit()
    db.refresh(schedule)
    return AutomationResponse(
        channel_id=channel_id, enabled=schedule.enabled,
        interval_days=schedule.interval_days, next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at, last_error=schedule.last_error,
        action_notice="Only editorial plans are automated. Every video still requires your explicit review and approval.",
    )

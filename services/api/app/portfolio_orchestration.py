"""Owner-scoped portfolio orchestration endpoints.

The first portfolio action creates deterministic editorial briefs for every
configured channel in one transaction. It does not call external providers,
approve scripts, enqueue renders, or publish videos.
"""
from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import AuditEvent, Channel, ChannelProfile, ContentPlanRecord
from app.db.session import get_db_session
from app.workflows.content_planning import ChannelStrategy, build_content_briefs

router = APIRouter(prefix="/portfolio", tags=["portfolio orchestration"])


class PortfolioChannelPlan(BaseModel):
    channel_id: UUID
    channel_name: str
    plan_id: UUID
    briefs: list[dict]


class PortfolioPlanResponse(BaseModel):
    planned_channels: int
    skipped_channels: list[dict]
    total_briefs: int
    plans: list[PortfolioChannelPlan]


@router.post("/content-plans", response_model=PortfolioPlanResponse)
def create_portfolio_content_plans(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    count: int = Query(default=7, ge=1, le=21),
) -> PortfolioPlanResponse:
    """Create and persist one editorial slate for every configured owned channel."""
    rows = db.execute(
        select(Channel, ChannelProfile)
        .outerjoin(ChannelProfile, ChannelProfile.channel_id == Channel.id)
        .where(Channel.owner_id == user.id)
        .order_by(Channel.created_at, Channel.id)
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail="No channels are connected to this account")

    configured = [(channel, profile) for channel, profile in rows if profile is not None]
    skipped = [
        {"channel_id": str(channel.id), "channel_name": channel.display_name,
         "reason": "Channel strategy is not configured"}
        for channel, profile in rows if profile is None
    ]
    if not configured:
        raise HTTPException(
            status_code=409,
            detail="Configure a niche and channel strategy for at least one channel first",
        )

    plans: list[PortfolioChannelPlan] = []
    total_briefs = 0
    try:
        for channel, profile in configured:
            strategy = ChannelStrategy(
                niche=profile.niche,
                target_audience=profile.target_audience,
                primary_language=profile.primary_language,
                content_pillars=tuple(profile.content_pillars or []),
                brand_voice=profile.brand_voice,
                default_video_format=profile.default_video_format,
            )
            briefs = [
                {
                    "sequence": item.sequence,
                    "pillar": item.pillar,
                    "working_title": item.working_title,
                    "format": item.format,
                    "audience_promise": item.audience_promise,
                    "hook_direction": item.hook_direction,
                    "narrative_beats": list(item.narrative_beats),
                    "call_to_action": item.call_to_action,
                    "research_checks": list(item.research_checks),
                }
                for item in build_content_briefs(strategy, count=count)
            ]
            record = ContentPlanRecord(
                owner_id=user.id,
                channel_id=channel.id,
                items_json=briefs,
            )
            db.add(record)
            db.flush()
            db.add(AuditEvent(
                owner_id=user.id,
                channel_id=channel.id,
                actor_id=str(user.id),
                action="portfolio.content_plan.generated",
                resource_type="content_plan",
                resource_id=str(record.id),
                details_json={"count": len(briefs), "source": "portfolio_orchestration"},
            ))
            plans.append(PortfolioChannelPlan(
                channel_id=channel.id,
                channel_name=channel.display_name,
                plan_id=record.id,
                briefs=briefs,
            ))
            total_briefs += len(briefs)
        db.commit()
    except Exception:
        db.rollback()
        raise

    return PortfolioPlanResponse(
        planned_channels=len(plans),
        skipped_channels=skipped,
        total_briefs=total_briefs,
        plans=plans,
    )

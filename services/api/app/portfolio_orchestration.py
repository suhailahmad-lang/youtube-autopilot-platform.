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


class PortfolioScriptDraftItem(BaseModel):
    channel_id: UUID
    channel_name: str
    draft_id: UUID
    status: str
    title: str


class PortfolioScriptDraftFailure(BaseModel):
    channel_id: UUID
    channel_name: str
    reason: str


class PortfolioScriptDraftResponse(BaseModel):
    planned_channels: int
    created_drafts: int
    skipped_channels: list[dict]
    failures: list[PortfolioScriptDraftFailure]
    drafts: list[PortfolioScriptDraftItem]


@router.post("/script-drafts", response_model=PortfolioScriptDraftResponse)
def create_portfolio_script_drafts(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    count: int = Query(default=1, ge=1, le=7),
) -> PortfolioScriptDraftResponse:
    """Generate review-only drafts across configured channels with bounded concurrency.

    Provider failures are isolated per channel. Database writes happen on the
    request thread only; external generation runs concurrently in a bounded pool.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    import httpx

    from app.config import get_settings
    from app.db.models import ScriptDraftRecord
    from app.workflows.script_generation import ScriptGenerationError, generate_video_script

    settings = get_settings()
    if not (settings.ai_provider_base_url and settings.ai_provider_api_key and settings.ai_provider_model):
        raise HTTPException(status_code=503, detail="AI script provider is not configured on the server")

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
        raise HTTPException(status_code=409, detail="Configure a niche and channel strategy for at least one channel first")

    tasks: list[dict] = []
    drafts: list[PortfolioScriptDraftItem] = []
    failures: list[PortfolioScriptDraftFailure] = []
    try:
        for channel, profile in configured:
            strategy_model = ChannelStrategy(
                niche=profile.niche,
                target_audience=profile.target_audience,
                primary_language=profile.primary_language,
                content_pillars=tuple(profile.content_pillars or []),
                brand_voice=profile.brand_voice,
                default_video_format=profile.default_video_format,
            )
            briefs = build_content_briefs(strategy_model, count=count)
            brief = briefs[0]
            brief_json = {
                "sequence": brief.sequence, "pillar": brief.pillar,
                "working_title": brief.working_title, "format": brief.format,
                "audience_promise": brief.audience_promise,
                "hook_direction": brief.hook_direction,
                "narrative_beats": list(brief.narrative_beats),
                "call_to_action": brief.call_to_action,
                "research_checks": list(brief.research_checks),
            }
            all_briefs = [
                {
                    "sequence": item.sequence, "pillar": item.pillar,
                    "working_title": item.working_title, "format": item.format,
                    "audience_promise": item.audience_promise,
                    "hook_direction": item.hook_direction,
                    "narrative_beats": list(item.narrative_beats),
                    "call_to_action": item.call_to_action,
                    "research_checks": list(item.research_checks),
                }
                for item in briefs
            ]
            plan = ContentPlanRecord(owner_id=user.id, channel_id=channel.id, items_json=all_briefs)
            db.add(plan)
            db.flush()
            db.add(AuditEvent(
                owner_id=user.id, channel_id=channel.id, actor_id=str(user.id),
                action="portfolio.content_plan.generated", resource_type="content_plan",
                resource_id=str(plan.id),
                details_json={"count": len(all_briefs), "source": "portfolio_script_drafts"},
            ))
            tasks.append({
                "channel": channel, "profile": profile, "brief": brief_json,
                "format": brief.format,
                "strategy": {
                    "niche": profile.niche,
                    "target_audience": profile.target_audience,
                    "primary_language": profile.primary_language,
                    "content_pillars": profile.content_pillars or [],
                    "brand_voice": profile.brand_voice,
                },
            })

        def generate_one(task: dict) -> tuple[dict | None, bool]:
            try:
                with httpx.Client(timeout=100.0) as client:
                    script = generate_video_script(
                        client=client,
                        base_url=settings.ai_provider_base_url,
                        api_key=settings.ai_provider_api_key.get_secret_value(),
                        model=settings.ai_provider_model,
                        brief=task["brief"],
                        strategy=task["strategy"],
                    )
                return script, True
            except (ScriptGenerationError, ValueError, httpx.HTTPError):
                return None, False

        generated: dict[str, tuple[dict | None, bool]] = {}
        with ThreadPoolExecutor(max_workers=min(5, len(tasks))) as executor:
            future_to_task = {
                executor.submit(generate_one, task): task for task in tasks
            }
            for future in as_completed(future_to_task):
                task = future_to_task[future]
                generated[str(task["channel"].id)] = future.result()

        for task in tasks:
            channel = task["channel"]
            script, succeeded = generated[str(channel.id)]
            if not succeeded or script is None:
                failures.append(PortfolioScriptDraftFailure(
                    channel_id=channel.id, channel_name=channel.display_name,
                    reason="AI provider failed to generate a valid script",
                ))
                continue
            script["video_format"] = task["format"]
            draft = ScriptDraftRecord(
                owner_id=user.id, channel_id=channel.id, status="pending_review",
                brief_json=task["brief"], script_json=script,
            )
            db.add(draft)
            db.flush()
            db.add(AuditEvent(
                owner_id=user.id, channel_id=channel.id, actor_id=str(user.id),
                action="script_draft.generated", resource_type="script_draft",
                resource_id=str(draft.id),
                details_json={"status": "pending_review", "format": task["format"],
                              "source": "portfolio_orchestration"},
            ))
            drafts.append(PortfolioScriptDraftItem(
                channel_id=channel.id, channel_name=channel.display_name,
                draft_id=draft.id, status="pending_review", title=script["title"],
            ))
        db.commit()
    except Exception:
        db.rollback()
        raise

    return PortfolioScriptDraftResponse(
        planned_channels=len(configured),
        created_drafts=len(drafts),
        skipped_channels=skipped,
        failures=failures,
        drafts=drafts,
    )

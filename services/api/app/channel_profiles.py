from typing import Annotated, Literal
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import (
    AuditEvent,
    CandidateState,
    Channel,
    ChannelProfile,
    ContentPlanRecord,
    ProductionJobRecord,
    PublishJobRecord,
    PublishJobState,
    ReleaseApprovalRecord,
    ScriptDraftRecord,
    VideoCandidateRecord,
)
from app.db.session import get_db_session
from app.media_storage import MediaStorageError, delete_object, put_file
from app.workflows.content_planning import ChannelStrategy, build_content_briefs
from app.workflows.script_generation import ScriptGenerationError, generate_video_script, revise_video_script
from app.workflows.seo_generation import SeoGenerationError, generate_seo_package
from app.workflows.visual_generation import VisualGenerationError, generate_thumbnail_image

router = APIRouter(prefix="/channels", tags=["channel strategy"])


class ChannelProfileUpsert(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    niche: str = Field(min_length=2, max_length=160)
    target_audience: str = Field(default="", max_length=2000)
    primary_language: str = Field(default="English", min_length=2, max_length=64)
    content_pillars: list[str] = Field(default_factory=list, max_length=12)
    brand_voice: str = Field(default="Clear and engaging", min_length=2, max_length=120)
    default_video_format: Literal["short", "long_form", "both"] = "both"
    videos_per_week: int = Field(default=5, ge=1, le=21)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)

    @field_validator("content_pillars")
    @classmethod
    def clean_content_pillars(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > 100 for value in cleaned):
            raise ValueError("Each content pillar must be 100 characters or fewer")
        if len({value.casefold() for value in cleaned}) != len(cleaned):
            raise ValueError("Content pillars must be unique")
        return cleaned

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:
            raise ValueError("A valid IANA timezone is required") from None
        return value


class ChannelProfileResponse(ChannelProfileUpsert):
    channel_id: UUID


def _channel_or_404(db: Session, channel_id: UUID, owner_id: UUID) -> Channel:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == owner_id)
    )
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    return channel


def _response(profile: ChannelProfile) -> ChannelProfileResponse:
    return ChannelProfileResponse(
        channel_id=profile.channel_id,
        niche=profile.niche,
        target_audience=profile.target_audience,
        primary_language=profile.primary_language,
        content_pillars=profile.content_pillars,
        brand_voice=profile.brand_voice,
        default_video_format=profile.default_video_format,
        videos_per_week=profile.videos_per_week,
        timezone=profile.timezone,
    )


@router.get("/{channel_id}/profile", response_model=ChannelProfileResponse)
def get_channel_profile(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ChannelProfileResponse:
    _channel_or_404(db, channel_id, user.id)
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Channel strategy has not been configured")
    return _response(profile)


@router.put("/{channel_id}/profile", response_model=ChannelProfileResponse)
def save_channel_profile(
    channel_id: UUID,
    payload: ChannelProfileUpsert,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ChannelProfileResponse:
    channel = _channel_or_404(db, channel_id, user.id)
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        profile = ChannelProfile(channel_id=channel.id, **payload.model_dump())
        db.add(profile)
        action = "channel.profile_created"
    else:
        for key, value in payload.model_dump().items():
            setattr(profile, key, value)
        action = "channel.profile_updated"

    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel.id,
            actor_id=str(user.id),
            action=action,
            resource_type="channel_profile",
            resource_id=str(channel.id),
            details_json={
                "niche": payload.niche,
                "default_video_format": payload.default_video_format,
                "videos_per_week": payload.videos_per_week,
            },
        )
    )
    db.commit()
    db.refresh(profile)
    return _response(profile)


class ContentBriefResponse(BaseModel):
    sequence: int
    pillar: str
    working_title: str
    format: str
    audience_promise: str
    hook_direction: str
    narrative_beats: list[str]
    call_to_action: str
    research_checks: list[str]


@router.post("/{channel_id}/content-plan", response_model=list[ContentBriefResponse])
def create_channel_content_plan(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    count: int = 7,
) -> list[ContentBriefResponse]:
    """Build a strategy-based editorial slate without pretending it is live trend research."""
    if not 1 <= count <= 21:
        raise HTTPException(status_code=422, detail="count must be between 1 and 21")
    _channel_or_404(db, channel_id, user.id)
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(
            status_code=409,
            detail="Configure this channel's strategy before creating a content plan",
        )
    strategy = ChannelStrategy(
        niche=profile.niche,
        target_audience=profile.target_audience,
        primary_language=profile.primary_language,
        content_pillars=tuple(profile.content_pillars or []),
        brand_voice=profile.brand_voice,
        default_video_format=profile.default_video_format,
    )
    briefs = build_content_briefs(strategy, count=count)
    items = [
        ContentBriefResponse(
            sequence=brief.sequence,
            pillar=brief.pillar,
            working_title=brief.working_title,
            format=brief.format,
            audience_promise=brief.audience_promise,
            hook_direction=brief.hook_direction,
            narrative_beats=list(brief.narrative_beats),
            call_to_action=brief.call_to_action,
            research_checks=list(brief.research_checks),
        )
        for brief in briefs
    ]
    record = ContentPlanRecord(
        owner_id=user.id,
        channel_id=channel_id,
        items_json=[item.model_dump() for item in items],
    )
    db.add(record)
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel_id,
            actor_id=str(user.id),
            action="content_plan.generated",
            resource_type="content_plan",
            resource_id=str(record.id),
            details_json={"count": len(items)},
        )
    )
    db.commit()
    return items


@router.get("/{channel_id}/content-plan", response_model=list[ContentBriefResponse])
def get_channel_content_plan(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[ContentBriefResponse]:
    _channel_or_404(db, channel_id, user.id)
    record = db.scalar(
        select(ContentPlanRecord)
        .where(
            ContentPlanRecord.channel_id == channel_id,
            ContentPlanRecord.owner_id == user.id,
        )
        .order_by(ContentPlanRecord.created_at.desc())
    )
    if record is None:
        return []
    return [ContentBriefResponse.model_validate(item) for item in record.items_json]



class GeneratedScriptResponse(BaseModel):
    id: UUID
    status: str
    title: str
    description: str
    opening_hook: str
    narration: str
    scenes: list[dict]
    tags: list[str]
    fact_check_items: list[str]


class ScriptDraftReview(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    note: str | None = Field(default=None, max_length=5000)


class ScriptDraftListItem(BaseModel):
    id: UUID
    channel_id: UUID
    status: str
    script: dict
    review_note: str | None
    created_at: str


@router.post("/{channel_id}/generate-script", response_model=GeneratedScriptResponse)
def generate_channel_script(
    channel_id: UUID,
    brief: ContentBriefResponse,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> GeneratedScriptResponse:
    """Generate a script draft from a channel brief; approval and publishing remain separate."""
    _channel_or_404(db, channel_id, user.id)
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Configure this channel's strategy first")

    settings = get_settings()
    if not (
        settings.ai_provider_base_url
        and settings.ai_provider_api_key
        and settings.ai_provider_model
    ):
        raise HTTPException(
            status_code=503,
            detail="AI script provider is not configured on the server",
        )

    strategy = {
        "niche": profile.niche,
        "target_audience": profile.target_audience,
        "primary_language": profile.primary_language,
        "content_pillars": profile.content_pillars or [],
        "brand_voice": profile.brand_voice,
    }
    try:
        with httpx.Client() as client:
            script = generate_video_script(
                client=client,
                base_url=settings.ai_provider_base_url,
                api_key=settings.ai_provider_api_key.get_secret_value(),
                model=settings.ai_provider_model,
                brief=brief.model_dump(),
                strategy=strategy,
            )
    except ScriptGenerationError:
        raise HTTPException(
            status_code=502,
            detail="AI provider did not return a valid script; no draft was saved",
        ) from None
    script["video_format"] = brief.format
    draft = ScriptDraftRecord(
        owner_id=user.id,
        channel_id=channel_id,
        status="pending_review",
        brief_json=brief.model_dump(),
        script_json=script,
    )
    db.add(draft)
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel_id,
            actor_id=str(user.id),
            action="script_draft.generated",
            resource_type="script_draft",
            resource_id=str(draft.id),
            details_json={"status": "pending_review", "format": brief.format},
        )
    )
    db.commit()
    db.refresh(draft)
    return GeneratedScriptResponse(id=draft.id, status=draft.status, **script)


class SeoPackageResponse(BaseModel):
    seo_title: str
    seo_description: str
    tags: list[str]
    hashtags: list[str]
    thumbnail_concept: str
    thumbnail_prompt: str

@router.post("/{channel_id}/script-drafts/{draft_id}/generate-seo", response_model=SeoPackageResponse)
def generate_script_seo_package(channel_id: UUID, draft_id: UUID, user: CurrentUser, db: Annotated[Session, Depends(get_db_session)]) -> SeoPackageResponse:
    """Generate SEO metadata and a thumbnail brief for a pending script; never publish."""
    _channel_or_404(db, channel_id, user.id)
    draft = db.scalar(select(ScriptDraftRecord).where(ScriptDraftRecord.id == draft_id, ScriptDraftRecord.channel_id == channel_id, ScriptDraftRecord.owner_id == user.id).with_for_update())
    if draft is None:
        raise HTTPException(status_code=404, detail="Script draft not found")
    if draft.status != "pending_review":
        raise HTTPException(status_code=409, detail="SEO can only be generated for a pending script draft")
    profile = db.get(ChannelProfile, channel_id)
    settings = get_settings()
    if profile is None:
        raise HTTPException(status_code=409, detail="Configure this channel strategy first")
    if not (settings.ai_provider_base_url and settings.ai_provider_api_key and settings.ai_provider_model):
        raise HTTPException(status_code=503, detail="AI provider is not configured on the server")
    strategy = {"niche": profile.niche, "target_audience": profile.target_audience, "primary_language": profile.primary_language, "content_pillars": profile.content_pillars or [], "brand_voice": profile.brand_voice}
    try:
        with httpx.Client() as client:
            package = generate_seo_package(client=client, base_url=settings.ai_provider_base_url, api_key=settings.ai_provider_api_key.get_secret_value(), model=settings.ai_provider_model, script=draft.script_json, channel_strategy=strategy)
    except SeoGenerationError:
        raise HTTPException(status_code=502, detail="AI provider returned invalid SEO metadata; no changes were saved") from None
    updated_script = dict(draft.script_json)
    updated_script["seo"] = package
    draft.script_json = updated_script
    db.add(AuditEvent(owner_id=user.id, channel_id=channel_id, actor_id=str(user.id), action="script_seo.generated", resource_type="script_draft", resource_id=str(draft.id), details_json={"tag_count": len(package["tags"]), "has_thumbnail_brief": True}))
    db.commit()
    return SeoPackageResponse(**package)

@router.get("/{channel_id}/script-drafts", response_model=list[ScriptDraftListItem])
def list_script_drafts(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[ScriptDraftListItem]:
    _channel_or_404(db, channel_id, user.id)
    drafts = db.scalars(
        select(ScriptDraftRecord)
        .where(ScriptDraftRecord.channel_id == channel_id, ScriptDraftRecord.owner_id == user.id)
        .order_by(ScriptDraftRecord.created_at.desc())
    ).all()
    return [
        ScriptDraftListItem(
            id=draft.id,
            channel_id=draft.channel_id,
            status=draft.status,
            script=draft.script_json,
            review_note=draft.review_note,
            created_at=draft.created_at.isoformat(),
        )
        for draft in drafts
    ]


@router.post("/{channel_id}/script-drafts/{draft_id}/review", response_model=ScriptDraftListItem)
def review_script_draft(
    channel_id: UUID,
    draft_id: UUID,
    payload: ScriptDraftReview,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ScriptDraftListItem:
    _channel_or_404(db, channel_id, user.id)
    draft = db.scalar(
        select(ScriptDraftRecord).where(
            ScriptDraftRecord.id == draft_id,
            ScriptDraftRecord.channel_id == channel_id,
            ScriptDraftRecord.owner_id == user.id,
        ).with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=404, detail="Script draft not found")
    if draft.status != "pending_review":
        raise HTTPException(status_code=409, detail="Only pending script drafts can be reviewed")
    draft.status = payload.decision
    draft.review_note = payload.note
    if payload.decision == "approved":
        existing_job = db.scalar(
            select(ProductionJobRecord).where(
                ProductionJobRecord.script_draft_id == draft.id,
                ProductionJobRecord.owner_id == user.id,
            )
        )
        if existing_job is None:
            db.add(
                ProductionJobRecord(
                    owner_id=user.id,
                    channel_id=channel_id,
                    script_draft_id=draft.id,
                    status="queued",
                    script_snapshot_json=draft.script_json,
                )
            )
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel_id,
            actor_id=str(user.id),
            action=f"script_draft.{payload.decision}",
            resource_type="script_draft",
            resource_id=str(draft.id),
            details_json={"note": payload.note},
        )
    )
    db.commit()
    db.refresh(draft)
    return ScriptDraftListItem(
        id=draft.id,
        channel_id=draft.channel_id,
        status=draft.status,
        script=draft.script_json,
        review_note=draft.review_note,
        created_at=draft.created_at.isoformat(),
    )


class ProductionJobListItem(BaseModel):
    id: UUID
    script_draft_id: UUID
    channel_id: UUID
    status: str
    script_snapshot: dict
    media_available: bool
    error_message: str | None
    created_at: str
    publish_job_id: UUID | None = None


@router.get("/{channel_id}/production-jobs", response_model=list[ProductionJobListItem])
def list_production_jobs(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[ProductionJobListItem]:
    """List durable production hand-offs; rendering is performed by a separate worker."""
    _channel_or_404(db, channel_id, user.id)
    jobs = db.scalars(
        select(ProductionJobRecord)
        .where(
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == user.id,
        )
        .order_by(ProductionJobRecord.created_at.desc())
    ).all()
    return [
        ProductionJobListItem(
            id=job.id,
            script_draft_id=job.script_draft_id,
            channel_id=job.channel_id,
            status=job.status,
            script_snapshot=job.script_snapshot_json,
            media_available=bool(job.output_media_object_key),
            error_message=job.error_message,
            created_at=job.created_at.isoformat(),
        )
        for job in jobs
    ]


class ProductionVideoReview(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    note: str | None = Field(default=None, max_length=5000)


class ProductionVideoRevision(BaseModel):
    note: str = Field(min_length=5, max_length=5000)


@router.post("/{channel_id}/production-jobs/{job_id}/submit-video-review", response_model=ProductionJobListItem)
def submit_production_video_for_review(
    channel_id: UUID,
    job_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductionJobListItem:
    """Move a rendered output into the human video-review queue; never publish it."""
    _channel_or_404(db, channel_id, user.id)
    job = db.scalar(
        select(ProductionJobRecord).where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == user.id,
        ).with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Production job not found")
    if job.status != "render_ready" or not job.output_media_object_key:
        raise HTTPException(status_code=409, detail="Only a completed render can enter video review")
    job.status = "awaiting_video_review"
    db.add(AuditEvent(
        owner_id=user.id,
        channel_id=channel_id,
        actor_id=str(user.id),
        action="production_video.submitted_for_review",
        resource_type="production_job",
        resource_id=str(job.id),
        details_json={"output_media_object_key": job.output_media_object_key},
    ))
    db.commit()
    db.refresh(job)
    return ProductionJobListItem(
        id=job.id, script_draft_id=job.script_draft_id, channel_id=job.channel_id,
        status=job.status, script_snapshot=job.script_snapshot_json,
        media_available=bool(job.output_media_object_key),
        error_message=job.error_message, created_at=job.created_at.isoformat(),
    )


@router.post("/{channel_id}/production-jobs/{job_id}/video-review", response_model=ProductionJobListItem)
def review_production_video(
    channel_id: UUID,
    job_id: UUID,
    payload: ProductionVideoReview,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductionJobListItem:
    """Record final video review; explicit approval creates an integrity-bound publish job."""
    _channel_or_404(db, channel_id, user.id)
    job = db.scalar(
        select(ProductionJobRecord).where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == user.id,
        ).with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Production job not found")
    if job.status != "awaiting_video_review":
        raise HTTPException(status_code=409, detail="Only videos awaiting review can be reviewed")

    publish_job = None
    if payload.decision == "approved":
        if not job.output_media_object_key:
            raise HTTPException(status_code=409, detail="Rendered video is missing")
        from app.media_api import _safe_media_path

        try:
            media_path = _safe_media_path(job.output_media_object_key)
        except HTTPException:
            raise
        media_digest = hashlib.sha256()
        with media_path.open("rb") as media_file:
            for chunk in iter(lambda: media_file.read(8 * 1024 * 1024), b""):
                media_digest.update(chunk)
        media_sha256 = media_digest.hexdigest()

        snapshot = job.script_snapshot_json or {}
        seo = snapshot.get("seo") if isinstance(snapshot.get("seo"), dict) else {}
        title = str(seo.get("seo_title") or snapshot.get("title") or "").strip()[:100]
        if not title:
            raise HTTPException(status_code=409, detail="Approved script has no valid YouTube title")
        description = str(seo.get("seo_description") or snapshot.get("description") or "").strip()[:5000]
        video_format = snapshot.get("video_format") or snapshot.get("format") or "short"
        if video_format not in {"short", "long_form"}:
            raise HTTPException(status_code=409, detail="Approved script has an unsupported video format")
        raw_tags = seo.get("tags") or snapshot.get("tags") or []
        if not isinstance(raw_tags, list) or not all(isinstance(tag, str) for tag in raw_tags):
            raise HTTPException(status_code=409, detail="Approved script contains invalid YouTube tags")
        metadata_json = {
            "media_sha256": media_sha256,
            "tags": raw_tags[:500],
            "privacy_status": "private",
            "category_id": "22",
        }
        canonical = json.dumps(
            {
                "video_format": video_format,
                "title": title,
                "description": description,
                "media_object_key": job.output_media_object_key,
                "metadata_json": metadata_json,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        content_sha256 = hashlib.sha256(canonical).hexdigest()
        candidate = VideoCandidateRecord(
            channel_id=channel_id,
            candidate_key=f"production-{job.id}",
            version=1,
            video_format=video_format,
            state=CandidateState.APPROVED,
            title=title,
            description=description,
            media_object_key=job.output_media_object_key,
            metadata_json=metadata_json,
            content_sha256=content_sha256,
        )
        db.add(candidate)
        db.flush()
        db.add(ReleaseApprovalRecord(
            candidate_id=candidate.id,
            candidate_version=candidate.version,
            content_sha256=candidate.content_sha256,
            reviewer_owner_id=user.id,
            decision="approved",
            note=payload.note,
        ))
        idempotency_key = hashlib.sha256(
            f"{candidate.id}:{candidate.version}:{candidate.content_sha256}".encode("utf-8")
        ).hexdigest()
        publish_job = PublishJobRecord(
            owner_id=user.id,
            channel_id=channel_id,
            candidate_id=candidate.id,
            candidate_version=candidate.version,
            content_sha256=candidate.content_sha256,
            idempotency_key=idempotency_key,
            state=PublishJobState.QUEUED,
        )
        db.add(publish_job)
        db.flush()
        next_status = "video_approved"
        job.error_message = None
    elif payload.decision == "changes_requested":
        next_status = "revision_requested"
        job.error_message = payload.note or "Changes requested during final video review"
    else:
        next_status = "failed"
        job.error_message = payload.note or "Video rejected during final review"

    job.status = next_status
    db.add(AuditEvent(
        owner_id=user.id,
        channel_id=channel_id,
        actor_id=str(user.id),
        action=f"production_video.{payload.decision}",
        resource_type="production_job",
        resource_id=str(job.id),
        details_json={
            "note": payload.note,
            "status": next_status,
            "candidate_id": str(candidate.id) if payload.decision == "approved" else None,
            "publish_job_id": str(publish_job.id) if publish_job else None,
            "media_sha256": media_sha256 if payload.decision == "approved" else None,
        },
    ))
    db.commit()
    db.refresh(job)
    return ProductionJobListItem(
        id=job.id,
        script_draft_id=job.script_draft_id,
        channel_id=job.channel_id,
        status=job.status,
        script_snapshot=job.script_snapshot_json,
        media_available=bool(job.output_media_object_key),
        error_message=job.error_message,
        created_at=job.created_at.isoformat(),
        publish_job_id=publish_job.id if publish_job else None,
    )



@router.post("/{channel_id}/production-jobs/{job_id}/revise-video", response_model=ProductionJobListItem)
def revise_production_video(
    channel_id: UUID, job_id: UUID, payload: ProductionVideoRevision,
    user: CurrentUser, db: Annotated[Session, Depends(get_db_session)],
) -> ProductionJobListItem:
    """Generate a replacement script and enqueue a new render after review feedback."""
    _channel_or_404(db, channel_id, user.id)
    job = db.scalar(
        select(ProductionJobRecord).where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == user.id,
        ).with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Production job not found")
    if job.status != "revision_requested":
        raise HTTPException(status_code=409, detail="Only videos with requested changes can be revised")

    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Configure this channel strategy before revising the script")
    settings = get_settings()
    if not (settings.ai_provider_base_url and settings.ai_provider_api_key and settings.ai_provider_model):
        raise HTTPException(status_code=503, detail="AI script provider is not configured on the server")

    previous_script = dict(job.script_snapshot_json or {})
    draft = db.get(ScriptDraftRecord, job.script_draft_id)
    brief = dict(draft.brief_json or {}) if draft is not None else {}
    video_format = previous_script.get("video_format") or previous_script.get("format") or brief.get("format") or "short"
    brief["format"] = video_format
    strategy = {
        "niche": profile.niche, "target_audience": profile.target_audience,
        "primary_language": profile.primary_language,
        "content_pillars": profile.content_pillars or [], "brand_voice": profile.brand_voice,
    }
    try:
        with httpx.Client(timeout=120.0) as client:
            revised_script = revise_video_script(
                client=client, base_url=settings.ai_provider_base_url,
                api_key=settings.ai_provider_api_key.get_secret_value(),
                model=settings.ai_provider_model, brief=brief, strategy=strategy,
                previous_script=previous_script, revision_request=payload.note,
            )
    except (ScriptGenerationError, ValueError):
        raise HTTPException(
            status_code=502,
            detail="AI provider could not create a valid script revision; the existing review state was preserved",
        ) from None

    revised_script["video_format"] = video_format
    revised_script["revision_note"] = payload.note
    old_media_key = job.output_media_object_key
    job.script_snapshot_json = revised_script
    job.status = "queued"
    job.output_media_object_key = None
    job.error_message = None
    job.render_attempt_count = 0
    job.retry_after = None
    db.add(AuditEvent(
        owner_id=user.id, channel_id=channel_id, actor_id=str(user.id),
        action="production_video.revision_generated", resource_type="production_job",
        resource_id=str(job.id),
        details_json={"review_note": payload.note, "render_requeued": True},
    ))
    db.commit()
    db.refresh(job)

    if old_media_key:
        try:
            from app.media_api import _safe_media_path
            _safe_media_path(old_media_key).unlink(missing_ok=True)
        except HTTPException:
            pass

    return ProductionJobListItem(
        id=job.id, script_draft_id=job.script_draft_id, channel_id=job.channel_id,
        status=job.status, script_snapshot=job.script_snapshot_json,
        media_available=False, error_message=job.error_message,
        created_at=job.created_at.isoformat(),
    )


class ThumbnailGenerationResponse(BaseModel):
    generated: bool
    preview_url: str


@router.post("/{channel_id}/script-drafts/{draft_id}/generate-thumbnail", response_model=ThumbnailGenerationResponse)
def generate_script_thumbnail(
    channel_id: UUID,
    draft_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ThumbnailGenerationResponse:
    """Generate private landscape thumbnail artwork for a script awaiting human review."""
    channel = _channel_or_404(db, channel_id, user.id)
    draft = db.scalar(
        select(ScriptDraftRecord).where(
            ScriptDraftRecord.id == draft_id,
            ScriptDraftRecord.channel_id == channel_id,
            ScriptDraftRecord.owner_id == user.id,
        ).with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=404, detail="Script draft not found")
    if draft.status != "pending_review":
        raise HTTPException(status_code=409, detail="Thumbnail generation is only available for pending script drafts")
    seo = (draft.script_json or {}).get("seo") or {}
    prompt = seo.get("thumbnail_prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise HTTPException(status_code=409, detail="Generate the SEO and thumbnail brief first")
    settings = get_settings()
    if not (settings.visual_provider_base_url and settings.visual_provider_api_key and settings.visual_provider_model):
        raise HTTPException(status_code=503, detail="Visual generation provider is not configured on the server")

    root = Path(settings.media_storage_root).resolve()
    channel_dir = root / str(channel.id)
    channel_dir.mkdir(parents=True, exist_ok=True)
    safe_dir = channel_dir.resolve(strict=True)
    try:
        safe_dir.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=500, detail="Media storage path is not safe") from None
    object_name = f"thumbnail-{draft.id}-{uuid4().hex}.png"
    destination = safe_dir / object_name
    temporary = safe_dir / f".{object_name}.part"
    try:
        with httpx.Client(timeout=120.0) as client:
            generate_thumbnail_image(
                client=client,
                base_url=settings.visual_provider_base_url,
                api_key=settings.visual_provider_api_key.get_secret_value(),
                model=settings.visual_provider_model,
                prompt=prompt,
                destination=temporary,
            )
        object_key = f"{channel.id}/{object_name}"
        put_file(temporary, object_key, content_type="image/png")
        temporary.unlink(missing_ok=True)
    except (OSError, ValueError, httpx.HTTPError, VisualGenerationError, MediaStorageError):
        temporary.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail="Thumbnail provider failed; no thumbnail was saved") from None

    updated_script = dict(draft.script_json)
    updated_seo = dict(seo)
    updated_seo["thumbnail_object_key"] = object_key
    updated_script["seo"] = updated_seo
    draft.script_json = updated_script
    db.add(AuditEvent(
        owner_id=user.id,
        channel_id=channel.id,
        actor_id=str(user.id),
        action="script_thumbnail.generated",
        resource_type="script_draft",
        resource_id=str(draft.id),
        details_json={"content_type": "image/png", "private_storage": True},
    ))
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            delete_object(object_key)
        except MediaStorageError:
            pass
        raise
    return ThumbnailGenerationResponse(
        generated=True,
        preview_url=f"/channels/{channel_id}/script-drafts/{draft.id}/thumbnail-url",
    )

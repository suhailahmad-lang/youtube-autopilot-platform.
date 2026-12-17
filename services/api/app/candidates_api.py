import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import (
    AuditEvent,
    CalendarEventRecord,
    CandidateState,
    Channel,
    PublishJobRecord,
    PublishJobState,
    ReleaseApprovalRecord,
    VideoCandidateRecord,
)
from app.db.session import get_db_session
from app.workflows.candidates import CandidateStatus
from app.workflows.transitions import InvalidCandidateTransition, transition_candidate

router = APIRouter(tags=["video candidates"])


class CandidateCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    video_format: Literal["short", "long_form"]
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5000)
    media_object_key: str = Field(min_length=1, max_length=1024)
    metadata_json: dict[str, object] = Field(default_factory=dict)

    @field_validator("media_object_key")
    @classmethod
    def validate_media_object_key(cls, value: str) -> str:
        if "://" in value or value.startswith("/") or "\\" in value:
            raise ValueError("media_object_key must be a relative object-storage key")
        if any(part == ".." for part in value.split("/")):
            raise ValueError("media_object_key cannot contain parent-directory segments")
        return value


class CandidateReview(BaseModel):
    decision: Literal["approved", "rejected", "changes_requested"]
    note: str | None = Field(default=None, max_length=5000)
    calendar_event_id: UUID | None = None


class CandidateResponse(BaseModel):
    id: UUID
    channel_id: UUID
    version: int
    video_format: str
    state: str
    title: str
    description: str
    media_object_key: str
    content_sha256: str
    publish_job_id: UUID | None = None


class PublishReconciliation(BaseModel):
    decision: Literal["confirmed_uploaded", "confirmed_not_uploaded"]
    note: str = Field(min_length=5, max_length=2000)
    youtube_video_id: str | None = Field(default=None, min_length=6, max_length=64)

    @field_validator("youtube_video_id")
    @classmethod
    def validate_video_id(cls, value: str | None) -> str | None:
        if value is not None and not all(
            char.isalnum() or char in {"_", "-"} for char in value
        ):
            raise ValueError("youtube_video_id must be a YouTube video ID")
        return value



class PublishJobResponse(BaseModel):
    id: UUID
    candidate_id: UUID
    channel_id: UUID
    channel_name: str
    candidate_version: int
    state: str
    scheduled_at: datetime
    attempt_count: int
    youtube_video_id: str | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


def _content_hash(
    *,
    video_format: str,
    title: str,
    description: str,
    media_object_key: str,
    metadata_json: dict[str, object],
) -> str:
    canonical = json.dumps(
        {
            "video_format": video_format,
            "title": title,
            "description": description,
            "media_object_key": media_object_key,
            "metadata_json": metadata_json,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _response(candidate: VideoCandidateRecord) -> CandidateResponse:
    return CandidateResponse(
        id=candidate.id,
        channel_id=candidate.channel_id,
        version=candidate.version,
        video_format=candidate.video_format,
        state=candidate.state.value,
        title=candidate.title,
        description=candidate.description,
        media_object_key=candidate.media_object_key,
        content_sha256=candidate.content_sha256,
    )


def _owned_candidate(
    db: Session, candidate_id: UUID, owner_id: UUID, *, for_update: bool = False
) -> VideoCandidateRecord:
    query = (
        select(VideoCandidateRecord)
        .join(Channel, VideoCandidateRecord.channel_id == Channel.id)
        .where(VideoCandidateRecord.id == candidate_id, Channel.owner_id == owner_id)
    )
    if for_update:
        query = query.with_for_update()
    candidate = db.scalar(query)
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found")
    return candidate


@router.post(
    "/channels/{channel_id}/candidates",
    response_model=CandidateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_candidate(
    channel_id: UUID,
    payload: CandidateCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CandidateResponse:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    candidate = VideoCandidateRecord(
        channel_id=channel.id,
        candidate_key=str(uuid4()),
        version=1,
        video_format=payload.video_format,
        state=CandidateState.DRAFT,
        title=payload.title,
        description=payload.description,
        media_object_key=payload.media_object_key,
        metadata_json=payload.metadata_json,
        content_sha256=_content_hash(
            video_format=payload.video_format,
            title=payload.title,
            description=payload.description,
            media_object_key=payload.media_object_key,
            metadata_json=payload.metadata_json,
        ),
    )
    db.add(candidate)
    db.flush()
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel.id,
            actor_id=str(user.id),
            action="candidate.created",
            resource_type="video_candidate",
            resource_id=str(candidate.id),
            details_json={"state": CandidateState.DRAFT.value, "version": 1},
        )
    )
    db.commit()
    db.refresh(candidate)
    return _response(candidate)


@router.get("/channels/{channel_id}/candidates", response_model=list[CandidateResponse])
def list_channel_candidates(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[CandidateResponse]:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    candidates = db.scalars(
        select(VideoCandidateRecord)
        .where(VideoCandidateRecord.channel_id == channel.id)
        .order_by(VideoCandidateRecord.created_at.desc())
    ).all()
    return [_response(candidate) for candidate in candidates]



@router.get("/candidates/{candidate_id}", response_model=CandidateResponse)
def get_candidate(
    candidate_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CandidateResponse:
    return _response(_owned_candidate(db, candidate_id, user.id))



@router.post(
    "/candidates/{candidate_id}/revisions",
    response_model=CandidateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_candidate_revision(
    candidate_id: UUID,
    payload: CandidateCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CandidateResponse:
    previous = _owned_candidate(db, candidate_id, user.id, for_update=True)
    if previous.state not in {CandidateState.CHANGES_REQUESTED, CandidateState.REJECTED}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A revision can only be created after changes were requested or a rejection",
        )

    candidate = VideoCandidateRecord(
        channel_id=previous.channel_id,
        candidate_key=previous.candidate_key,
        version=previous.version + 1,
        video_format=payload.video_format,
        state=CandidateState.DRAFT,
        title=payload.title,
        description=payload.description,
        media_object_key=payload.media_object_key,
        metadata_json=payload.metadata_json,
        content_sha256=_content_hash(
            video_format=payload.video_format,
            title=payload.title,
            description=payload.description,
            media_object_key=payload.media_object_key,
            metadata_json=payload.metadata_json,
        ),
    )
    db.add(candidate)
    db.flush()
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=previous.channel_id,
            actor_id=str(user.id),
            action="candidate.revised",
            resource_type="video_candidate",
            resource_id=str(candidate.id),
            details_json={
                "previous_candidate_id": str(previous.id),
                "version": candidate.version,
                "content_sha256": candidate.content_sha256,
            },
        )
    )
    db.commit()
    db.refresh(candidate)
    return _response(candidate)


@router.post("/candidates/{candidate_id}/submit", response_model=CandidateResponse)
def submit_candidate_for_review(
    candidate_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CandidateResponse:
    candidate = _owned_candidate(db, candidate_id, user.id, for_update=True)
    try:
        target = transition_candidate(
            CandidateStatus(candidate.state.value), CandidateStatus.IN_REVIEW
        )
    except InvalidCandidateTransition:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Candidate cannot be submitted from its current state",
        ) from None
    candidate.state = CandidateState(target.value)
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=candidate.channel_id,
            actor_id=str(user.id),
            action="candidate.submitted_for_review",
            resource_type="video_candidate",
            resource_id=str(candidate.id),
            details_json={"version": candidate.version, "content_sha256": candidate.content_sha256},
        )
    )
    db.commit()
    db.refresh(candidate)
    return _response(candidate)


@router.post("/candidates/{candidate_id}/review", response_model=CandidateResponse)
def review_candidate(
    candidate_id: UUID,
    payload: CandidateReview,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> CandidateResponse:
    candidate = _owned_candidate(db, candidate_id, user.id, for_update=True)
    decision = CandidateStatus(payload.decision)
    try:
        target = transition_candidate(CandidateStatus(candidate.state.value), decision)
    except InvalidCandidateTransition:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only candidates in review can receive a review decision",
        ) from None

    calendar_event = None
    if payload.calendar_event_id is not None:
        if decision is not CandidateStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A calendar event can only be linked when approving a release",
            )
        calendar_event = db.scalar(
            select(CalendarEventRecord)
            .where(
                CalendarEventRecord.id == payload.calendar_event_id,
                CalendarEventRecord.channel_id == candidate.channel_id,
                CalendarEventRecord.owner_id == user.id,
                CalendarEventRecord.status == "planned",
                CalendarEventRecord.publish_job_id.is_(None),
            )
            .with_for_update()
        )
        if calendar_event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Available calendar event not found for this channel",
            )
        event_time = calendar_event.scheduled_at
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=ZoneInfo(calendar_event.timezone))
        if event_time <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The selected calendar event is in the past",
            )

    candidate.state = CandidateState(target.value)
    db.add(
        ReleaseApprovalRecord(
            candidate_id=candidate.id,
            candidate_version=candidate.version,
            content_sha256=candidate.content_sha256,
            reviewer_owner_id=user.id,
            decision=payload.decision,
            note=payload.note,
        )
    )
    publish_job = None
    if decision is CandidateStatus.APPROVED:
        idempotency_key = hashlib.sha256(
            f"{candidate.id}:{candidate.version}:{candidate.content_sha256}".encode("utf-8")
        ).hexdigest()
        publish_job = db.scalar(
            select(PublishJobRecord).where(PublishJobRecord.idempotency_key == idempotency_key)
        )
        if publish_job is None:
            publish_job = PublishJobRecord(
                owner_id=user.id,
                channel_id=candidate.channel_id,
                candidate_id=candidate.id,
                candidate_version=candidate.version,
                content_sha256=candidate.content_sha256,
                idempotency_key=idempotency_key,
                state=PublishJobState.QUEUED,
                **({"scheduled_at": calendar_event.scheduled_at} if calendar_event else {}),
            )
            db.add(publish_job)
            db.flush()

    if calendar_event is not None and publish_job is not None:
        calendar_event.status = "scheduled"
        calendar_event.publish_job_id = publish_job.id
        db.add(AuditEvent(
            owner_id=user.id,
            channel_id=candidate.channel_id,
            actor_id=str(user.id),
            action="calendar_event.linked_to_publish_job",
            resource_type="calendar_event",
            resource_id=str(calendar_event.id),
            details_json={"publish_job_id": str(publish_job.id), "scheduled_at": calendar_event.scheduled_at.isoformat()},
        ))

    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=candidate.channel_id,
            actor_id=str(user.id),
            action=f"candidate.{payload.decision}",
            resource_type="video_candidate",
            resource_id=str(candidate.id),
            details_json={
                "version": candidate.version,
                "content_sha256": candidate.content_sha256,
                "publish_job_id": str(publish_job.id) if publish_job else None,
                "calendar_event_id": str(calendar_event.id) if calendar_event else None,
            },
        )
    )
    db.commit()
    db.refresh(candidate)
    response = _response(candidate)
    if publish_job is not None:
        response.publish_job_id = publish_job.id
    return response



@router.get("/publish-jobs", response_model=list[PublishJobResponse])
def list_publish_jobs(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[PublishJobResponse]:
    rows = db.execute(
        select(PublishJobRecord, Channel.display_name)
        .join(Channel, Channel.id == PublishJobRecord.channel_id)
        .where(
            PublishJobRecord.owner_id == user.id,
            Channel.owner_id == user.id,
        )
        .order_by(PublishJobRecord.created_at.desc())
    ).all()
    return [
        PublishJobResponse(
            id=job.id,
            candidate_id=job.candidate_id,
            channel_id=job.channel_id,
            channel_name=channel_name,
            candidate_version=job.candidate_version,
            state=job.state.value,
            scheduled_at=job.scheduled_at,
            attempt_count=job.attempt_count,
            youtube_video_id=job.youtube_video_id,
            last_error=job.last_error,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
        for job, channel_name in rows
    ]


@router.get("/publish-jobs/{job_id}", response_model=PublishJobResponse)
def get_publish_job(
    job_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> PublishJobResponse:
    job = db.scalar(
        select(PublishJobRecord).where(
            PublishJobRecord.id == job_id,
            PublishJobRecord.owner_id == user.id,
        )
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Publish job not found")
    channel = db.scalar(
        select(Channel).where(Channel.id == job.channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Publish job not found")
    return PublishJobResponse(
        id=job.id,
        candidate_id=job.candidate_id,
        channel_id=job.channel_id,
        channel_name=channel.display_name,
        candidate_version=job.candidate_version,
        state=job.state.value,
        scheduled_at=job.scheduled_at,
        attempt_count=job.attempt_count,
        youtube_video_id=job.youtube_video_id,
        last_error=job.last_error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.post("/publish-jobs/{job_id}/reconcile", response_model=PublishJobResponse)
def reconcile_publish_job(
    job_id: UUID,
    payload: PublishReconciliation,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> PublishJobResponse:
    job = db.scalar(
        select(PublishJobRecord)
        .where(
            PublishJobRecord.id == job_id,
            PublishJobRecord.owner_id == user.id,
        )
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Publish job not found")
    if job.state is not PublishJobState.RECONCILIATION_REQUIRED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only jobs requiring reconciliation can be resolved",
        )

    previous_attempt_count = job.attempt_count
    if payload.decision == "confirmed_uploaded":
        if not payload.youtube_video_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A YouTube video ID is required when confirming an upload",
            )
        job.state = PublishJobState.SUCCEEDED
        job.youtube_video_id = payload.youtube_video_id
        job.last_error = None
        job.upload_session_ciphertext = None
        job.upload_session_key_version = None
        job.upload_offset = 0
        job.upload_total_bytes = None
        candidate = db.scalar(
            select(VideoCandidateRecord)
            .where(
                VideoCandidateRecord.id == job.candidate_id,
                VideoCandidateRecord.channel_id == job.channel_id,
            )
            .with_for_update()
        )
        if candidate is not None and candidate.version == job.candidate_version:
            candidate.state = CandidateState.PUBLISHED
        action = "publish_job.reconciled_uploaded"
    else:
        if payload.youtube_video_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Do not provide a video ID when confirming that no upload occurred",
            )
        job.state = PublishJobState.QUEUED
        job.youtube_video_id = None
        job.last_error = None
        job.attempt_count = 0
        job.scheduled_at = datetime.now(timezone.utc)
        job.upload_session_ciphertext = None
        job.upload_session_key_version = None
        job.upload_offset = 0
        job.upload_total_bytes = None
        action = "publish_job.reconciled_not_uploaded"

    job.locked_by = None
    job.lease_expires_at = None
    channel = db.scalar(
        select(Channel).where(
            Channel.id == job.channel_id,
            Channel.owner_id == user.id,
        )
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Publish job not found")
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=job.channel_id,
            actor_id=str(user.id),
            action=action,
            resource_type="publish_job",
            resource_id=str(job.id),
            details_json={
                "decision": payload.decision,
                "note": payload.note,
                "youtube_video_id": payload.youtube_video_id,
                "previous_attempt_count": previous_attempt_count,
                "explicit_operator_confirmation": True,
            },
        )
    )
    db.commit()
    db.refresh(job)
    return PublishJobResponse(
        id=job.id,
        candidate_id=job.candidate_id,
        channel_id=job.channel_id,
        channel_name=channel.display_name,
        candidate_version=job.candidate_version,
        state=job.state.value,
        scheduled_at=job.scheduled_at,
        attempt_count=job.attempt_count,
        youtube_video_id=job.youtube_video_id,
        last_error=job.last_error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )

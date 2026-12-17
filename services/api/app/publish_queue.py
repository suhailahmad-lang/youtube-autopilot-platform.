from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.db.models import (
    CandidateState,
    Channel,
    PublishJobRecord,
    PublishJobState,
    ReleaseApprovalRecord,
    VideoCandidateRecord,
)


def _set_owner_context(db: Session, owner_id: UUID) -> None:
    # Lazy import avoids creating the API engine just by importing worker helpers.
    from app.db.session import set_owner_context

    set_owner_context(db, owner_id)


class PublishJobNotReadyError(RuntimeError):
    """Raised when a claimed job no longer matches an approved release."""


@dataclass(frozen=True, slots=True)
class ClaimedPublishJob:
    id: UUID
    owner_id: UUID
    channel_id: UUID
    candidate_id: UUID
    candidate_version: int
    content_sha256: str
    idempotency_key: str
    locked_by: str
    lease_expires_at: datetime
    attempt_count: int


@dataclass(frozen=True, slots=True)
class ApprovedPublishContext:
    job: PublishJobRecord
    candidate: VideoCandidateRecord
    channel: Channel
    approval: ReleaseApprovalRecord


def claim_next_publish_job(
    db: Session, *, worker_id: str, lease_seconds: int = 300
) -> ClaimedPublishJob | None:
    """Atomically claim one due job using the restricted PostgreSQL queue function."""
    result = db.execute(
        text(
            "SELECT * FROM public.claim_next_publish_job"
            "(:worker_id, :lease_seconds)"
        ),
        {"worker_id": worker_id, "lease_seconds": lease_seconds},
    ).mappings().one_or_none()
    if result is None:
        return None
    return ClaimedPublishJob(
        id=result["id"],
        owner_id=result["owner_id"],
        channel_id=result["channel_id"],
        candidate_id=result["candidate_id"],
        candidate_version=result["candidate_version"],
        content_sha256=result["content_sha256"],
        idempotency_key=result["idempotency_key"],
        locked_by=result["locked_by"],
        lease_expires_at=result["lease_expires_at"],
        attempt_count=result["attempt_count"],
    )


def load_approved_publish_context(
    db: Session, *, claimed_job: ClaimedPublishJob, worker_id: str
) -> ApprovedPublishContext:
    """Re-check tenant, lease, channel, and exact approval before any upload."""
    now = datetime.now(timezone.utc)
    if claimed_job.locked_by != worker_id:
        raise PublishJobNotReadyError("Publish job is leased to a different worker")
    if claimed_job.lease_expires_at <= now:
        raise PublishJobNotReadyError("Publish job lease has expired")

    _set_owner_context(db, claimed_job.owner_id)
    job = db.scalar(
        select(PublishJobRecord).where(
            PublishJobRecord.id == claimed_job.id,
            PublishJobRecord.owner_id == claimed_job.owner_id,
            PublishJobRecord.state == PublishJobState.PROCESSING,
            PublishJobRecord.locked_by == worker_id,
            PublishJobRecord.lease_expires_at > now,
        )
    )
    if job is None:
        raise PublishJobNotReadyError("Publish job lease is no longer valid")

    candidate = db.scalar(
        select(VideoCandidateRecord).where(
            VideoCandidateRecord.id == claimed_job.candidate_id,
            VideoCandidateRecord.channel_id == claimed_job.channel_id,
        )
    )
    if (
        candidate is None
        or candidate.state is not CandidateState.APPROVED
        or candidate.version != claimed_job.candidate_version
        or candidate.content_sha256 != claimed_job.content_sha256
    ):
        raise PublishJobNotReadyError("Candidate no longer matches the approved release snapshot")

    approval = db.scalar(
        select(ReleaseApprovalRecord).where(
            ReleaseApprovalRecord.candidate_id == candidate.id,
            ReleaseApprovalRecord.candidate_version == claimed_job.candidate_version,
            ReleaseApprovalRecord.content_sha256 == claimed_job.content_sha256,
            ReleaseApprovalRecord.reviewer_owner_id == claimed_job.owner_id,
            ReleaseApprovalRecord.decision == "approved",
        )
    )
    if approval is None:
        raise PublishJobNotReadyError("Explicit owner approval for this exact snapshot is missing")

    channel = db.scalar(
        select(Channel).where(
            Channel.id == claimed_job.channel_id,
            Channel.owner_id == claimed_job.owner_id,
        )
    )
    if (
        channel is None
        or channel.status != "connected"
        or not channel.oauth_refresh_token_ciphertext
        or not channel.oauth_key_version
    ):
        raise PublishJobNotReadyError("YouTube channel authorization is not available")

    return ApprovedPublishContext(
        job=job,
        candidate=candidate,
        channel=channel,
        approval=approval,
    )


def renew_publish_job_lease(
    db: Session,
    *,
    job_id: UUID,
    owner_id: UUID,
    worker_id: str,
    lease_seconds: int = 300,
) -> bool:
    """Extend an active worker lease without allowing a stale worker to revive it."""
    if lease_seconds < 30 or lease_seconds > 1800:
        raise ValueError("lease duration must be between 30 and 1800 seconds")
    now = datetime.now(timezone.utc)
    _set_owner_context(db, owner_id)
    result = db.execute(
        update(PublishJobRecord)
        .where(
            PublishJobRecord.id == job_id,
            PublishJobRecord.owner_id == owner_id,
            PublishJobRecord.state == PublishJobState.PROCESSING,
            PublishJobRecord.locked_by == worker_id,
            PublishJobRecord.lease_expires_at > now,
        )
        .values(lease_expires_at=now + timedelta(seconds=lease_seconds))
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1

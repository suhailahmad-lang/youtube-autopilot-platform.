from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    CandidateState,
    Channel,
    PublishJobRecord,
    PublishJobState,
    ReleaseApprovalRecord,
    VideoCandidateRecord,
)
from app.publish_queue import (
    ClaimedPublishJob,
    PublishJobNotReadyError,
    load_approved_publish_context,
)


def test_publish_worker_guard_requires_exact_approval_and_connected_channel(monkeypatch) -> None:
    import app.publish_queue as queue

    monkeypatch.setattr(queue, "_set_owner_context", lambda session, owner_id: None)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Channel.__table__.create(engine)
    VideoCandidateRecord.__table__.create(engine)
    ReleaseApprovalRecord.__table__.create(engine)
    PublishJobRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)

    owner_id = uuid4()
    now = datetime.now(timezone.utc)
    with factory() as session:
        channel = Channel(
            owner_id=owner_id,
            youtube_channel_id="UC-worker-test",
            display_name="Worker Test",
            status="connected",
            oauth_refresh_token_ciphertext="encrypted-refresh-token",
            oauth_key_version="v1",
        )
        session.add(channel)
        session.flush()
        candidate = VideoCandidateRecord(
            channel_id=channel.id,
            candidate_key="candidate-worker-test",
            version=1,
            video_format="short",
            state=CandidateState.APPROVED,
            title="Approved title",
            description="Approved description",
            media_object_key="media/worker/approved.mp4",
            metadata_json={"language": "en"},
            content_sha256="a" * 64,
        )
        session.add(candidate)
        session.flush()
        session.add(
            ReleaseApprovalRecord(
                candidate_id=candidate.id,
                candidate_version=1,
                content_sha256="a" * 64,
                reviewer_owner_id=owner_id,
                decision="approved",
            )
        )
        job = PublishJobRecord(
            owner_id=owner_id,
            channel_id=channel.id,
            candidate_id=candidate.id,
            candidate_version=1,
            content_sha256="a" * 64,
            idempotency_key="b" * 64,
            state=PublishJobState.PROCESSING,
            attempt_count=1,
            locked_by="worker-1",
            lease_expires_at=now + timedelta(minutes=5),
        )
        session.add(job)
        session.commit()
        claimed = ClaimedPublishJob(
            id=job.id,
            owner_id=owner_id,
            channel_id=channel.id,
            candidate_id=candidate.id,
            candidate_version=1,
            content_sha256="a" * 64,
            idempotency_key="b" * 64,
            locked_by="worker-1",
            lease_expires_at=now + timedelta(minutes=5),
            attempt_count=1,
        )

        context = load_approved_publish_context(
            session, claimed_job=claimed, worker_id="worker-1"
        )
        assert context.candidate.id == candidate.id
        assert context.approval.decision == "approved"
        assert context.channel.status == "connected"

        with pytest.raises(PublishJobNotReadyError, match="different worker"):
            load_approved_publish_context(
                session, claimed_job=claimed, worker_id="worker-2"
            )

        expired = replace(claimed, lease_expires_at=now - timedelta(seconds=1))
        with pytest.raises(PublishJobNotReadyError, match="lease has expired"):
            load_approved_publish_context(
                session, claimed_job=expired, worker_id="worker-1"
            )

        tampered = replace(claimed, content_sha256="c" * 64)
        with pytest.raises(PublishJobNotReadyError, match="approved release snapshot"):
            load_approved_publish_context(
                session, claimed_job=tampered, worker_id="worker-1"
            )

    engine.dispose()

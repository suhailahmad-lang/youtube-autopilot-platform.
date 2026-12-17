import hashlib
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    AuditEvent,
    CandidateState,
    Channel,
    PublishJobRecord,
    PublishJobState,
    VideoCandidateRecord,
)
from app.publish_queue import PublishJobNotReadyError
from app.worker import (
    _record_outcome_unknown,
    resolve_media_path,
    retry_delay_seconds,
    verify_media_integrity,
)


def test_resolve_media_path_stays_inside_storage_root(tmp_path: Path) -> None:
    media = tmp_path / "channel-a" / "video.mp4"
    media.parent.mkdir()
    media.write_bytes(b"video")
    assert resolve_media_path(tmp_path, "channel-a/video.mp4") == media.resolve()


def test_resolve_media_path_rejects_parent_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.mp4"
    outside.write_bytes(b"video")
    with pytest.raises(ValueError, match="unsafe"):
        resolve_media_path(tmp_path, "../outside.mp4")


def test_resolve_media_path_rejects_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-link.mp4"
    outside.write_bytes(b"video")
    link = tmp_path / "escape.mp4"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="outside"):
        resolve_media_path(tmp_path, "escape.mp4")


def test_retry_delay_is_exponential_and_bounded() -> None:
    assert retry_delay_seconds(1) == 30
    assert retry_delay_seconds(2) == 60
    assert retry_delay_seconds(4) == 240
    assert retry_delay_seconds(99) == 3600


def test_retry_delay_rejects_zero_attempts() -> None:
    with pytest.raises(ValueError):
        retry_delay_seconds(0)


def test_verify_media_integrity_matches_approved_digest(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"approved video bytes")
    candidate = SimpleNamespace(
        metadata_json={"media_sha256": hashlib.sha256(media.read_bytes()).hexdigest()}
    )
    verify_media_integrity(media, candidate)


def test_verify_media_integrity_rejects_changed_bytes(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"changed video bytes")
    candidate = SimpleNamespace(metadata_json={"media_sha256": "0" * 64})
    with pytest.raises(PublishJobNotReadyError, match="do not match"):
        verify_media_integrity(media, candidate)


def test_verify_media_integrity_requires_digest(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"video")
    candidate = SimpleNamespace(metadata_json={})
    with pytest.raises(PublishJobNotReadyError, match="missing"):
        verify_media_integrity(media, candidate)


def test_ambiguous_upload_is_paused_for_reconciliation(monkeypatch) -> None:
    import app.db.session as db_session
    import app.worker as worker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Channel.__table__.create(engine)
    VideoCandidateRecord.__table__.create(engine)
    PublishJobRecord.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    monkeypatch.setattr(worker, "_session_factory", lambda: factory())
    monkeypatch.setattr(db_session, "set_owner_context", lambda session, owner_id: None)

    owner_id = uuid4()
    channel_id = uuid4()
    candidate_id = uuid4()
    job_id = uuid4()
    with factory() as session:
        channel = Channel(
            id=channel_id,
            owner_id=owner_id,
            youtube_channel_id="UC-reconcile-test",
            display_name="Reconcile Test",
            status="connected",
        )
        candidate = VideoCandidateRecord(
            id=candidate_id,
            channel_id=channel_id,
            candidate_key="reconcile-test",
            version=1,
            video_format="short",
            state=CandidateState.APPROVED,
            title="Approved video",
            description="",
            media_object_key="media/reconcile.mp4",
            metadata_json={},
            content_sha256="a" * 64,
        )
        job = PublishJobRecord(
            id=job_id,
            owner_id=owner_id,
            channel_id=channel_id,
            candidate_id=candidate_id,
            candidate_version=1,
            content_sha256="a" * 64,
            idempotency_key="b" * 64,
            state=PublishJobState.PROCESSING,
            attempt_count=1,
            locked_by="worker-reconcile",
        )
        session.add_all([channel, candidate, job])
        session.commit()

    _record_outcome_unknown(
        job_id=job_id,
        owner_id=owner_id,
        worker_id="worker-reconcile",
        channel_id=channel_id,
        message="Upload response was lost",
    )

    with factory() as session:
        job = session.get(PublishJobRecord, job_id)
        assert job.state == PublishJobState.RECONCILIATION_REQUIRED
        assert job.locked_by is None
        assert job.lease_expires_at is None
        assert job.last_error == "Upload response was lost"
        event = session.scalar(
            select(AuditEvent).where(AuditEvent.resource_id == str(job_id))
        )
        assert event.action == "publish_job.reconciliation_required"
        assert event.details_json["automatic_retry_paused"] is True

    engine.dispose()

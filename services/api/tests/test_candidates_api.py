from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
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


def test_candidate_review_is_owner_scoped_and_approval_binds_exact_snapshot(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    get_settings.cache_clear()

    from app import auth, content_calendar_api, main
    from app.db.session import get_db_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Channel.__table__.create(engine)
    VideoCandidateRecord.__table__.create(engine)
    ReleaseApprovalRecord.__table__.create(engine)
    PublishJobRecord.__table__.create(engine)
    CalendarEventRecord.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id = uuid4()
    other_owner_id = uuid4()
    owner = SimpleNamespace(id=owner_id)

    with factory() as session:
        channel = Channel(
            owner_id=owner_id,
            youtube_channel_id="UC-owner",
            display_name="Owner Channel",
        )
        other_channel = Channel(
            owner_id=other_owner_id,
            youtube_channel_id="UC-other",
            display_name="Other Channel",
        )
        session.add_all([channel, other_channel])
        session.commit()
        channel_id = channel.id
        other_channel_id = other_channel.id

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: owner
    monkeypatch.setattr(content_calendar_api, "set_owner_context", lambda _db, _owner: None)
    try:
        with TestClient(main.app) as client:
            created = client.post(
                f"/channels/{channel_id}/candidates",
                json={
                    "video_format": "short",
                    "title": "A reviewed video",
                    "description": "A test description",
                    "media_object_key": "media/owner/video-001.mp4",
                    "metadata_json": {"language": "en", "tags": ["test"]},
                },
            )
            assert created.status_code == 201
            candidate = created.json()
            assert candidate["state"] == CandidateState.DRAFT.value
            assert len(candidate["content_sha256"]) == 64

            listed = client.get(f"/channels/{channel_id}/candidates")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [candidate["id"]]

            submitted = client.post(f"/candidates/{candidate['id']}/submit")
            assert submitted.status_code == 200
            assert submitted.json()["state"] == CandidateState.IN_REVIEW.value

            changes_requested = client.post(
                f"/candidates/{candidate['id']}/review",
                json={"decision": "changes_requested", "note": "Please revise the opening"},
            )
            assert changes_requested.status_code == 200
            assert changes_requested.json()["state"] == CandidateState.CHANGES_REQUESTED.value

            revision = client.post(
                f"/candidates/{candidate['id']}/revisions",
                json={
                    "video_format": "short",
                    "title": "A revised video",
                    "description": "Updated description",
                    "media_object_key": "media/owner/video-002.mp4",
                    "metadata_json": {"language": "en", "tags": ["revised"]},
                },
            )
            assert revision.status_code == 201
            revised_candidate = revision.json()
            assert revised_candidate["version"] == 2
            assert revised_candidate["state"] == CandidateState.DRAFT.value
            assert revised_candidate["content_sha256"] != candidate["content_sha256"]

            submitted_revision = client.post(
                f"/candidates/{revised_candidate['id']}/submit"
            )
            assert submitted_revision.status_code == 200
            scheduled_at = datetime.now(timezone.utc) + timedelta(days=2)
            with factory() as session:
                calendar_event = CalendarEventRecord(
                    owner_id=owner_id,
                    channel_id=channel_id,
                    scheduled_at=scheduled_at,
                    timezone="UTC",
                    working_title="Approved video slot",
                    pillar="Science",
                    format="short",
                    status="planned",
                )
                session.add(calendar_event)
                session.commit()
                calendar_event_id = calendar_event.id

            reviewed = client.post(
                f"/candidates/{revised_candidate['id']}/review",
                json={
                    "decision": "approved",
                    "note": "Reviewed and approved",
                    "calendar_event_id": str(calendar_event_id),
                },
            )
            assert reviewed.status_code == 200
            assert reviewed.json()["state"] == CandidateState.APPROVED.value
            assert reviewed.json()["publish_job_id"]
            publish_jobs = client.get("/publish-jobs")
            assert publish_jobs.status_code == 200
            assert len(publish_jobs.json()) == 1
            publish_job_id = reviewed.json()["publish_job_id"]
            listed_job = publish_jobs.json()[0]
            assert listed_job["channel_name"] == "Owner Channel"
            assert listed_job["attempt_count"] == 0
            assert listed_job["last_error"] is None
            assert listed_job["created_at"]
            assert listed_job["updated_at"]
            job_detail = client.get(f"/publish-jobs/{publish_job_id}")
            assert job_detail.status_code == 200
            assert job_detail.json()["state"] == PublishJobState.QUEUED.value
            assert job_detail.json()["channel_name"] == "Owner Channel"
            assert client.get(f"/publish-jobs/{uuid4()}").status_code == 404

            rescheduled_at = scheduled_at + timedelta(days=1)
            rescheduled = client.patch(
                f"/channels/{channel_id}/calendar/events/{calendar_event_id}",
                json={"scheduled_at": rescheduled_at.isoformat()},
            )
            assert rescheduled.status_code == 200
            assert rescheduled.json()["status"] == "scheduled"
            updated_job = client.get(f"/publish-jobs/{publish_job_id}")
            assert updated_job.status_code == 200
            assert datetime.fromisoformat(updated_job.json()["scheduled_at"]).replace(tzinfo=timezone.utc) == rescheduled_at

            cancelled_event = client.delete(
                f"/channels/{channel_id}/calendar/events/{calendar_event_id}"
            )
            assert cancelled_event.status_code == 200
            assert cancelled_event.json()["status"] == "cancelled"
            cancelled_job = client.get(f"/publish-jobs/{publish_job_id}")
            assert cancelled_job.json()["state"] == PublishJobState.CANCELLED.value

            with factory() as session:
                approval = session.scalar(
                    select(ReleaseApprovalRecord).where(ReleaseApprovalRecord.decision == "approved")
                )
                publish_job = session.scalar(select(PublishJobRecord))
                assert publish_job is not None
                assert publish_job.state is PublishJobState.CANCELLED
                assert str(publish_job.candidate_id) == revised_candidate["id"]
                assert publish_job.candidate_version == revised_candidate["version"]
                assert publish_job.content_sha256 == revised_candidate["content_sha256"]
                assert publish_job.scheduled_at.replace(tzinfo=timezone.utc) == rescheduled_at
                linked_event = session.get(CalendarEventRecord, calendar_event_id)
                assert linked_event is not None
                assert linked_event.status == "cancelled"
                assert str(linked_event.publish_job_id) == str(publish_job.id)
                assert approval is not None
                assert approval.candidate_version == revised_candidate["version"]
                assert approval.content_sha256 == revised_candidate["content_sha256"]
                assert approval.reviewer_owner_id == owner_id
                assert approval.decision == "approved"
                assert session.scalar(
                    select(AuditEvent).where(AuditEvent.action == "candidate.approved")
                ) is not None

            duplicate_review = client.post(
                f"/candidates/{revised_candidate['id']}/review",
                json={"decision": "approved"},
            )
            assert duplicate_review.status_code == 409

            foreign_channel = client.post(
                f"/channels/{other_channel_id}/candidates",
                json={
                    "video_format": "long_form",
                    "title": "Not yours",
                    "media_object_key": "media/other/video.mp4",
                },
            )
            assert foreign_channel.status_code == 404

            foreign_candidate = client.get(f"/candidates/{uuid4()}")
            assert foreign_candidate.status_code == 404

            invalid_media_key = client.post(
                f"/channels/{channel_id}/candidates",
                json={
                    "video_format": "short",
                    "title": "Unsafe object key",
                    "media_object_key": "../outside/video.mp4",
                },
            )
            assert invalid_media_key.status_code == 422

            with factory() as session:
                uncertain_job = session.get(PublishJobRecord, UUID(publish_job_id))
                uncertain_job.state = PublishJobState.RECONCILIATION_REQUIRED
                uncertain_job.attempt_count = 3
                uncertain_job.last_error = "Upload response was lost"
                session.commit()

            requeued = client.post(
                f"/publish-jobs/{publish_job_id}/reconcile",
                json={
                    "decision": "confirmed_not_uploaded",
                    "note": "Checked the channel in YouTube Studio; video is absent.",
                },
            )
            assert requeued.status_code == 200
            assert requeued.json()["state"] == PublishJobState.QUEUED.value
            assert requeued.json()["attempt_count"] == 0
            assert requeued.json()["youtube_video_id"] is None

            with factory() as session:
                uncertain_job = session.get(PublishJobRecord, UUID(publish_job_id))
                uncertain_job.state = PublishJobState.RECONCILIATION_REQUIRED
                uncertain_job.attempt_count = 2
                session.commit()

            missing_video_id = client.post(
                f"/publish-jobs/{publish_job_id}/reconcile",
                json={
                    "decision": "confirmed_uploaded",
                    "note": "The video was verified but no ID was supplied.",
                },
            )
            assert missing_video_id.status_code == 422

            confirmed = client.post(
                f"/publish-jobs/{publish_job_id}/reconcile",
                json={
                    "decision": "confirmed_uploaded",
                    "youtube_video_id": "AbCdEfGh123",
                    "note": "Verified the video exists in the correct channel.",
                },
            )
            assert confirmed.status_code == 200
            assert confirmed.json()["state"] == PublishJobState.SUCCEEDED.value
            assert confirmed.json()["youtube_video_id"] == "AbCdEfGh123"

            with factory() as session:
                reconciled_job = session.get(PublishJobRecord, UUID(publish_job_id))
                reconciled_candidate = session.get(VideoCandidateRecord, UUID(revised_candidate["id"]))
                assert reconciled_job.state is PublishJobState.SUCCEEDED
                assert reconciled_candidate.state is CandidateState.PUBLISHED
                actions = session.scalars(
                    select(AuditEvent.action).where(
                        AuditEvent.resource_id == str(publish_job_id)
                    )
                ).all()
                assert "publish_job.reconciled_not_uploaded" in actions
                assert "publish_job.reconciled_uploaded" in actions

            duplicate_reconciliation = client.post(
                f"/publish-jobs/{publish_job_id}/reconcile",
                json={
                    "decision": "confirmed_uploaded",
                    "youtube_video_id": "AbCdEfGh123",
                    "note": "Attempt to reconcile twice.",
                },
            )
            assert duplicate_reconciliation.status_code == 409

    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import (
    AuditEvent,
    Channel,
    ChannelProfile,
    ProductionJobRecord,
    PublishJobRecord,
    ReleaseApprovalRecord,
    ScriptDraftRecord,
    VideoCandidateRecord,
)


SCRIPT = {
    "title": "A clear explainer",
    "description": "An original educational description.",
    "opening_hook": "Have you wondered how this works?",
    "narration": "First, learn the principle. Then see an example.",
    "scenes": [{
        "scene": 1,
        "visual_direction": "Show a simple animation.",
        "on_screen_text": "The principle",
        "narration_segment": "First, learn the principle.",
    }],
    "tags": ["education", "explainer"],
    "fact_check_items": ["Verify the cited scientific principle."],
}


def test_generated_script_is_persisted_and_review_is_owner_scoped(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("MEDIA_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")
    monkeypatch.setenv("AI_PROVIDER_BASE_URL", "https://ai.example/v1")
    monkeypatch.setenv("AI_PROVIDER_API_KEY", "test-key")
    monkeypatch.setenv("AI_PROVIDER_MODEL", "test-model")
    get_settings.cache_clear()

    from app import auth, main
    from app.db.session import get_db_session
    from app import channel_profiles

    monkeypatch.setattr(channel_profiles, "generate_video_script", lambda **kwargs: SCRIPT)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Channel.__table__.create(engine)
    ChannelProfile.__table__.create(engine)
    ScriptDraftRecord.__table__.create(engine)
    ProductionJobRecord.__table__.create(engine)
    VideoCandidateRecord.__table__.create(engine)
    ReleaseApprovalRecord.__table__.create(engine)
    PublishJobRecord.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id, other_owner_id = uuid4(), uuid4()
    channel_id, other_channel_id = uuid4(), uuid4()

    with factory() as session:
        session.add_all([
            Channel(id=channel_id, owner_id=owner_id, youtube_channel_id="UC-owned", display_name="Owned"),
            Channel(id=other_channel_id, owner_id=other_owner_id, youtube_channel_id="UC-other", display_name="Other"),
        ])
        session.add(ChannelProfile(channel_id=channel_id, niche="Education"))
        session.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(id=owner_id)
    brief = {
        "sequence": 1,
        "pillar": "Science",
        "working_title": "How it works",
        "format": "short",
        "audience_promise": "Understand one useful idea.",
        "hook_direction": "Open with a question.",
        "narrative_beats": ["Question", "Explanation", "Example"],
        "call_to_action": "Follow for more.",
        "research_checks": ["Verify claims."],
    }
    try:
        with TestClient(main.app) as client:
            generated = client.post(f"/channels/{channel_id}/generate-script", json=brief)
            assert generated.status_code == 200
            body = generated.json()
            assert body["status"] == "pending_review"
            assert body["title"] == SCRIPT["title"]

            listed = client.get(f"/channels/{channel_id}/script-drafts")
            assert listed.status_code == 200
            assert len(listed.json()) == 1
            assert listed.json()[0]["id"] == body["id"]

            approved = client.post(
                f"/channels/{channel_id}/script-drafts/{body['id']}/review",
                json={"decision": "approved", "note": "Script checked"},
            )
            assert approved.status_code == 200
            assert approved.json()["status"] == "approved"
            production = client.get(f"/channels/{channel_id}/production-jobs")
            assert production.status_code == 200
            assert len(production.json()) == 1
            assert production.json()[0]["status"] == "queued"
            assert production.json()[0]["script_snapshot"] == SCRIPT

            production_id = production.json()[0]["id"]
            with factory() as session:
                job = session.get(ProductionJobRecord, __import__("uuid").UUID(production_id))
                job.status = "render_ready"
                job.output_media_object_key = "renders/channel/final.mp4"
                session.commit()
            render_path = tmp_path / "renders" / "channel" / "final.mp4"
            render_path.parent.mkdir(parents=True)
            render_path.write_bytes(b"test-video-content")

            submitted = client.post(
                f"/channels/{channel_id}/production-jobs/{production_id}/submit-video-review"
            )
            assert submitted.status_code == 200
            assert submitted.json()["status"] == "awaiting_video_review"
            assert submitted.json()["media_available"] is True
            assert "output_media_object_key" not in submitted.json()
            preview = client.get(f"/channels/{channel_id}/production-jobs/{production_id}/media-url")
            assert preview.status_code == 200
            assert "signature=" in preview.json()["url"]

            video_approved = client.post(
                f"/channels/{channel_id}/production-jobs/{production_id}/video-review",
                json={"decision": "approved", "note": "Final video checked"},
            )
            assert video_approved.status_code == 200
            assert video_approved.json()["status"] == "video_approved"
            assert video_approved.json()["publish_job_id"]
            publish_jobs = client.get("/publish-jobs")
            assert publish_jobs.status_code == 200
            assert len(publish_jobs.json()) == 1
            queued_publish = publish_jobs.json()[0]
            assert queued_publish["state"] == "queued"
            assert queued_publish["candidate_id"]
            with factory() as session:
                candidate = session.get(VideoCandidateRecord, __import__("uuid").UUID(queued_publish["candidate_id"]))
                assert candidate is not None
                assert candidate.state.value == "approved"
                assert candidate.metadata_json["privacy_status"] == "private"
                assert len(candidate.metadata_json["media_sha256"]) == 64
                approval = session.query(ReleaseApprovalRecord).filter_by(
                    candidate_id=candidate.id,
                    decision="approved",
                    reviewer_owner_id=owner_id,
                ).one()
                assert approval.content_sha256 == candidate.content_sha256

            duplicate = client.post(
                f"/channels/{channel_id}/script-drafts/{body['id']}/review",
                json={"decision": "rejected"},
            )
            assert duplicate.status_code == 409

            foreign = client.get(f"/channels/{other_channel_id}/script-drafts")
            assert foreign.status_code == 404
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

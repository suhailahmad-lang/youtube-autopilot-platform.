from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import AuditEvent, Channel, ChannelProfile, ContentPlanRecord, ProductionJobRecord, ScriptDraftRecord


def test_channel_strategy_profile_is_owner_scoped(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("AI_PROVIDER_BASE_URL", "https://ai.example.test/v1")
    monkeypatch.setenv("AI_PROVIDER_API_KEY", "test-ai-provider-key")
    monkeypatch.setenv("AI_PROVIDER_MODEL", "test-model")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    get_settings.cache_clear()

    from app import auth, main
    from app.db.session import get_db_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Channel.__table__.create(engine)
    ChannelProfile.__table__.create(engine)
    ContentPlanRecord.__table__.create(engine)
    ScriptDraftRecord.__table__.create(engine)
    ProductionJobRecord.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id = uuid4()
    other_owner_id = uuid4()
    channel_id = uuid4()
    other_channel_id = uuid4()
    with factory() as session:
        session.add_all([
            Channel(id=channel_id, owner_id=owner_id, youtube_channel_id="UC-owned", display_name="Owned"),
            Channel(id=other_channel_id, owner_id=other_owner_id, youtube_channel_id="UC-other", display_name="Other"),
        ])
        session.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(id=owner_id)
    try:
        with TestClient(main.app) as client:
            payload = {
                "niche": "Educational science",
                "target_audience": "Curious learners aged 16+",
                "primary_language": "English",
                "content_pillars": ["Space", "Everyday physics", "Science history"],
                "brand_voice": "Friendly, precise, story-led",
                "default_video_format": "both",
                "videos_per_week": 5,
                "timezone": "Asia/Kolkata",
            }
            unconfigured_plan = client.post(f"/channels/{channel_id}/content-plan")
            assert unconfigured_plan.status_code == 409

            saved = client.put(f"/channels/{channel_id}/profile", json=payload)
            assert saved.status_code == 200
            assert saved.json()["niche"] == payload["niche"]
            assert saved.json()["content_pillars"] == payload["content_pillars"]

            plan = client.post(f"/channels/{channel_id}/content-plan?count=4")
            assert plan.status_code == 200
            briefs = plan.json()
            assert len(briefs) == 4
            assert briefs[0]["pillar"] == "Space"
            assert briefs[0]["format"] == "short"
            assert briefs[1]["format"] == "long_form"
            assert all(brief["research_checks"] for brief in briefs)

            persisted_plan = client.get(f"/channels/{channel_id}/content-plan")
            assert persisted_plan.status_code == 200
            assert persisted_plan.json() == briefs

            invalid_count = client.post(f"/channels/{channel_id}/content-plan?count=22")
            assert invalid_count.status_code == 422

            loaded = client.get(f"/channels/{channel_id}/profile")
            assert loaded.status_code == 200
            assert loaded.json()["videos_per_week"] == 5

            invalid = {**payload, "timezone": "Not/A_Real_Zone"}
            rejected = client.put(f"/channels/{channel_id}/profile", json=invalid)
            assert rejected.status_code == 422


            # Script approval atomically hands an immutable snapshot to the production queue.
            script_payload = {
                "title": "Why the Moon has phases",
                "description": "A general-audience science explainer.",
                "opening_hook": "The Moon changes shape — or does it?",
                "narration": "The Moon's appearance changes as it orbits Earth.",
                "scenes": [{"narration_segment": "The Moon orbits Earth."}],
                "tags": ["science", "space"],
                "fact_check_items": ["Verify lunar phase terminology"],
            }
            draft = ScriptDraftRecord(
                owner_id=owner_id,
                channel_id=channel_id,
                status="pending_review",
                brief_json={"working_title": "Moon phases"},
                script_json=script_payload,
            )
            with factory() as session:
                session.add(draft)
                session.commit()
                draft_id = draft.id

            approved = client.post(
                f"/channels/{channel_id}/script-drafts/{draft_id}/review",
                json={"decision": "approved", "note": "Reviewed"},
            )
            assert approved.status_code == 200
            jobs = client.get(f"/channels/{channel_id}/production-jobs")
            assert jobs.status_code == 200
            assert len(jobs.json()) == 1
            assert jobs.json()[0]["status"] == "queued"
            assert jobs.json()[0]["script_snapshot"] == script_payload

            # A final-video change request must not return the unchanged render to review.
            with factory() as session:
                production = session.query(ProductionJobRecord).filter_by(channel_id=channel_id).one()
                production.status = "awaiting_video_review"
                production.output_media_object_key = "missing-old-render.mp4"
                production.render_attempt_count = 2
                session.commit()
                production_id = production.id
            change_requested = client.post(
                f"/channels/{channel_id}/production-jobs/{production_id}/video-review",
                json={"decision": "changes_requested", "note": "Clarify the lunar phase explanation."},
            )
            assert change_requested.status_code == 200
            assert change_requested.json()["status"] == "revision_requested"
            with factory() as session:
                production = session.get(ProductionJobRecord, production_id)
                assert production is not None
                assert production.status == "revision_requested"
                assert production.output_media_object_key == "missing-old-render.mp4"

            from app import channel_profiles
            revision_calls = []
            revised_script = {
                **script_payload,
                "title": "Revised: Why the Moon has phases",
                "video_format": "short",
            }
            def fake_revision(**kwargs):
                revision_calls.append(kwargs)
                return revised_script
            monkeypatch.setattr(channel_profiles, "revise_video_script", fake_revision)
            regenerated = client.post(
                f"/channels/{channel_id}/production-jobs/{production_id}/revise-video",
                json={"note": "Clarify the lunar phase explanation."},
            )
            assert regenerated.status_code == 200
            assert regenerated.json()["status"] == "queued"
            assert revision_calls[0]["revision_request"] == "Clarify the lunar phase explanation."
            assert revision_calls[0]["previous_script"]["title"] == script_payload["title"]
            with factory() as session:
                production = session.get(ProductionJobRecord, production_id)
                assert production is not None
                assert production.status == "queued"
                assert production.script_snapshot_json["title"] == revised_script["title"]
                assert production.output_media_object_key is None
                assert production.render_attempt_count == 0

            duplicate_review = client.post(
                f"/channels/{channel_id}/script-drafts/{draft_id}/review",
                json={"decision": "approved"},
            )
            assert duplicate_review.status_code == 409
            assert len(client.get(f"/channels/{channel_id}/production-jobs").json()) == 1

            hidden = client.get(f"/channels/{other_channel_id}/profile")
            assert hidden.status_code == 404
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

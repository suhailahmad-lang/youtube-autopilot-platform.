from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import AuditEvent, Channel, ChannelProfile, ContentPlanRecord, ScriptDraftRecord


def test_portfolio_content_plans_are_atomic_owner_scoped_and_skip_unconfigured_channels(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")
    monkeypatch.setenv("AI_PROVIDER_BASE_URL", "https://ai.example/v1")
    monkeypatch.setenv("AI_PROVIDER_API_KEY", "test-key")
    monkeypatch.setenv("AI_PROVIDER_MODEL", "test-model")
    from app import auth, main
    from app.workflows import script_generation
    from app.config import get_settings
    from app.db.session import get_db_session

    get_settings.cache_clear()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    for model in (Channel, ChannelProfile, ContentPlanRecord, ScriptDraftRecord, AuditEvent):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id, other_owner_id = uuid4(), uuid4()
    channel_a, channel_b, foreign_channel = uuid4(), uuid4(), uuid4()
    with factory() as db:
        db.add_all([
            Channel(id=channel_a, owner_id=owner_id, youtube_channel_id="UC-A", display_name="Alpha"),
            Channel(id=channel_b, owner_id=owner_id, youtube_channel_id="UC-B", display_name="Beta"),
            Channel(id=foreign_channel, owner_id=other_owner_id, youtube_channel_id="UC-X", display_name="Foreign"),
        ])
        db.add_all([
            ChannelProfile(channel_id=channel_a, niche="Science", content_pillars=["Space"]),
            ChannelProfile(channel_id=foreign_channel, niche="Gaming", content_pillars=["Games"]),
        ])
        db.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as db:
            yield db

    monkeypatch.setattr(script_generation, "generate_video_script", lambda **kwargs: {
        "title": "A safe science explainer",
        "description": "An original educational overview.",
        "opening_hook": "Have you wondered how this works?",
        "narration": "Learn the principle with a simple example.",
        "scenes": [{"scene": 1, "visual_direction": "Show a diagram.",
                    "on_screen_text": "The principle",
                    "narration_segment": "Learn the principle."}],
        "tags": ["science"], "fact_check_items": ["Verify the key claim."],
    })
    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(id=owner_id)
    try:
        with TestClient(main.app) as client:
            response = client.post("/portfolio/content-plans?count=3")
            assert response.status_code == 200
            body = response.json()
            assert body["planned_channels"] == 1
            assert body["total_briefs"] == 3
            assert body["plans"][0]["channel_id"] == str(channel_a)
            assert len(body["plans"][0]["briefs"]) == 3
            assert body["skipped_channels"] == [{
                "channel_id": str(channel_b),
                "channel_name": "Beta",
                "reason": "Channel strategy is not configured",
            }]
            with factory() as db:
                saved = db.scalars(
                    select(ContentPlanRecord).where(ContentPlanRecord.owner_id == owner_id)
                ).all()
                assert len(saved) == 1
                assert saved[0].channel_id == channel_a
                audit = db.scalars(
                    select(AuditEvent).where(
                        AuditEvent.owner_id == owner_id,
                        AuditEvent.action == "portfolio.content_plan.generated",
                    )
                ).all()
                assert len(audit) == 1

            invalid = client.post("/portfolio/content-plans?count=22")
            assert invalid.status_code == 422
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

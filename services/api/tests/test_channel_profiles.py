from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import AuditEvent, Channel, ChannelProfile


def test_channel_strategy_profile_is_owner_scoped(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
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
            saved = client.put(f"/channels/{channel_id}/profile", json=payload)
            assert saved.status_code == 200
            assert saved.json()["niche"] == payload["niche"]
            assert saved.json()["content_pillars"] == payload["content_pillars"]

            loaded = client.get(f"/channels/{channel_id}/profile")
            assert loaded.status_code == 200
            assert loaded.json()["videos_per_week"] == 5

            invalid = {**payload, "timezone": "Not/A_Real_Zone"}
            rejected = client.put(f"/channels/{channel_id}/profile", json=invalid)
            assert rejected.status_code == 422

            hidden = client.get(f"/channels/{other_channel_id}/profile")
            assert hidden.status_code == 404
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

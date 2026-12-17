from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import AuditEvent, Channel, ChannelAutomationSchedule


def test_channel_automation_is_owner_scoped_and_never_approves_or_publishes(monkeypatch):
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")
    get_settings.cache_clear()
    from app import auth, channel_automation, main
    from app.db.session import get_db_session

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Channel.__table__.create(engine)
    ChannelAutomationSchedule.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id, other_owner_id = uuid4(), uuid4()
    channel_id, foreign_id = uuid4(), uuid4()
    with factory() as db:
        db.add_all([
            Channel(id=channel_id, owner_id=owner_id, youtube_channel_id="UC-AUTO", display_name="Auto"),
            Channel(id=foreign_id, owner_id=other_owner_id, youtube_channel_id="UC-FOREIGN", display_name="Foreign"),
        ])
        db.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as db:
            yield db

    monkeypatch.setattr(channel_automation, "set_owner_context", lambda _db, _owner: None)
    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(id=owner_id)
    try:
        with TestClient(main.app) as client:
            initial = client.get(f"/channels/{channel_id}/automation")
            assert initial.status_code == 200
            assert initial.json()["enabled"] is False

            enabled = client.put(
                f"/channels/{channel_id}/automation",
                json={"enabled": True, "interval_days": 3},
            )
            assert enabled.status_code == 200
            assert enabled.json()["enabled"] is True
            assert enabled.json()["interval_days"] == 3
            assert "explicit review and approval" in enabled.json()["action_notice"]

            current = client.get(f"/channels/{channel_id}/automation")
            assert current.status_code == 200
            assert current.json()["enabled"] is True

            invalid = client.put(
                f"/channels/{channel_id}/automation",
                json={"enabled": True, "interval_days": 0},
            )
            assert invalid.status_code == 422

            foreign = client.get(f"/channels/{foreign_id}/automation")
            assert foreign.status_code == 404

            active_lease = datetime.now(timezone.utc) + timedelta(minutes=5)
            with factory() as db:
                schedule = db.scalar(select(ChannelAutomationSchedule).where(
                    ChannelAutomationSchedule.channel_id == channel_id
                ))
                schedule.lease_expires_at = active_lease
                db.commit()

            disabled = client.put(
                f"/channels/{channel_id}/automation",
                json={"enabled": False, "interval_days": 3},
            )
            assert disabled.status_code == 200
            assert disabled.json()["enabled"] is False

            with factory() as db:
                schedules = db.scalars(select(ChannelAutomationSchedule)).all()
                actions = db.scalars(select(AuditEvent.action)).all()
                assert schedules[0].lease_expires_at.replace(tzinfo=timezone.utc) == active_lease
            assert len(schedules) == 1
            assert set(actions) == {"channel.automation.updated"}
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

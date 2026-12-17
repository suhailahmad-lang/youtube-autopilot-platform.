from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import AuditEvent, CalendarEventRecord, Channel


def test_calendar_event_crud_is_owner_scoped_and_never_creates_publish_jobs(monkeypatch):
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")
    get_settings.cache_clear()

    from app import auth, content_calendar_api, main
    from app.db.session import get_db_session

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Channel.__table__.create(engine)
    CalendarEventRecord.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id, other_owner_id = uuid4(), uuid4()
    channel_id, other_channel_id, second_channel_id = uuid4(), uuid4(), uuid4()
    with factory() as session:
        session.add_all([
            Channel(id=channel_id, owner_id=owner_id, youtube_channel_id="UC-calendar", display_name="Calendar"),
            Channel(id=other_channel_id, owner_id=other_owner_id, youtube_channel_id="UC-private", display_name="Private"),
            Channel(id=second_channel_id, owner_id=owner_id, youtube_channel_id="UC-calendar-2", display_name="Second channel"),
        ])
        session.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(id=owner_id)
    monkeypatch.setattr(content_calendar_api, "set_owner_context", lambda _db, _owner: None)
    try:
        with TestClient(main.app) as client:
            payload = {
                "scheduled_at": "2026-12-20T17:00:00+05:30",
                "timezone": "Asia/Kolkata",
                "working_title": "Science explainer",
                "pillar": "Space",
                "format": "short",
            }
            created = client.post(f"/channels/{channel_id}/calendar/events", json=payload)
            assert created.status_code == 201
            event = created.json()
            event_id = event["id"]
            assert event["status"] == "planned"

            listed = client.get(f"/channels/{channel_id}/calendar/events")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [event_id]

            duplicate = client.post(f"/channels/{channel_id}/calendar/events", json=payload)
            assert duplicate.status_code == 409

            updated = client.patch(
                f"/channels/{channel_id}/calendar/events/{event_id}",
                json={"scheduled_at": "2026-12-21T18:00:00+05:30", "working_title": "Updated explainer"},
            )
            assert updated.status_code == 200
            assert updated.json()["working_title"] == "Updated explainer"

            naive = client.post(
                f"/channels/{channel_id}/calendar/events",
                json={**payload, "scheduled_at": "2026-12-20T17:00:00"},
            )
            assert naive.status_code == 422
            mismatched_timezone = client.post(
                f"/channels/{channel_id}/calendar/events",
                json={**payload, "scheduled_at": "2026-12-20T17:00:00+00:00"},
            )
            assert mismatched_timezone.status_code == 422

            private = client.get(f"/channels/{other_channel_id}/calendar/events")
            assert private.status_code == 404

            cancelled = client.delete(f"/channels/{channel_id}/calendar/events/{event_id}")
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "cancelled"
            hidden_after_cancel = client.patch(
                f"/channels/{channel_id}/calendar/events/{event_id}",
                json={"working_title": "Should not update"},
            )
            assert hidden_after_cancel.status_code == 404

            reused = client.post(f"/channels/{channel_id}/calendar/events", json=payload)
            assert reused.status_code == 201
            assert reused.json()["status"] == "planned"

            with factory() as session:
                actions = session.query(AuditEvent.action).order_by(AuditEvent.created_at).all()
            assert {item[0] for item in actions} >= {
                "calendar_event.created", "calendar_event.updated", "calendar_event.cancelled"
            }

            portfolio = client.get("/calendar/events?limit=50")
            assert portfolio.status_code == 200
            portfolio_rows = portfolio.json()
            assert len(portfolio_rows) == 1
            assert portfolio_rows[0]["channel_name"] == "Calendar"
            assert portfolio_rows[0]["channel_id"] == str(channel_id)
            filtered = client.get(f"/calendar/events?channel_id={other_channel_id}")
            assert filtered.status_code == 200
            assert filtered.json() == []
            invalid_range = client.get(
                "/calendar/events?starts_at=2026-12-22T00:00:00%2B05:30&ends_at=2026-12-21T00:00:00%2B05:30"
            )
            assert invalid_range.status_code == 422


            bulk = client.post("/calendar/events/bulk", json={"events": [
                {
                    "channel_id": str(channel_id),
                    "scheduled_at": "2026-12-22T17:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "First channel batch idea",
                    "pillar": "Space",
                    "format": "short",
                },
                {
                    "channel_id": str(second_channel_id),
                    "scheduled_at": "2026-12-22T18:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "Second channel batch idea",
                    "pillar": "Science",
                    "format": "long_form",
                },
            ]})
            assert bulk.status_code == 201
            assert len(bulk.json()) == 2
            assert {item["channel_name"] for item in bulk.json()} == {"Calendar", "Second channel"}
            assert all(item["status"] == "planned" and item["publish_job_id"] is None for item in bulk.json())

            forbidden_batch = client.post("/calendar/events/bulk", json={"events": [{
                "channel_id": str(other_channel_id),
                "scheduled_at": "2026-12-23T17:00:00+05:30",
                "timezone": "Asia/Kolkata",
                "working_title": "Not owned",
                "pillar": "General",
                "format": "short",
            }]})
            assert forbidden_batch.status_code == 404

            duplicate_batch = client.post("/calendar/events/bulk", json={"events": [
                {
                    "channel_id": str(second_channel_id),
                    "scheduled_at": "2026-12-24T17:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "Duplicate one",
                    "pillar": "General",
                    "format": "short",
                },
                {
                    "channel_id": str(second_channel_id),
                    "scheduled_at": "2026-12-24T17:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "Duplicate two",
                    "pillar": "General",
                    "format": "short",
                },
            ]})
            assert duplicate_batch.status_code == 422


            atomic_conflict = client.post("/calendar/events/bulk", json={"events": [
                {
                    "channel_id": str(second_channel_id),
                    "scheduled_at": "2026-12-26T17:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "Would otherwise be created",
                    "pillar": "General",
                    "format": "short",
                },
                {
                    "channel_id": str(channel_id),
                    "scheduled_at": "2026-12-20T17:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                    "working_title": "Conflicts with existing event",
                    "pillar": "General",
                    "format": "short",
                },
            ]})
            assert atomic_conflict.status_code == 409
            second_channel_events = client.get(f"/channels/{second_channel_id}/calendar/events")
            assert second_channel_events.status_code == 200
            assert all(item["working_title"] != "Would otherwise be created" for item in second_channel_events.json())

            # Calendar events never create publishing jobs; publishing is approval-gated elsewhere.
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

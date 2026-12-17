from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import Channel


def test_channel_management_is_scoped_to_authenticated_owner(monkeypatch) -> None:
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
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id = uuid4()
    other_owner_id = uuid4()
    active_owner = SimpleNamespace(id=owner_id)

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: active_owner
    try:
        with TestClient(main.app) as client:
            created = client.post(
                "/channels",
                json={"youtube_channel_id": "UC-example-1", "display_name": "Main Channel"},
            )
            assert created.status_code == 201
            channel = created.json()
            assert channel["display_name"] == "Main Channel"
            assert channel["status"] == "pending"

            duplicate = client.post(
                "/channels",
                json={"youtube_channel_id": "UC-example-1", "display_name": "Duplicate"},
            )
            assert duplicate.status_code == 409

            listed = client.get("/channels")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [channel["id"]]

            renamed = client.patch(
                f"/channels/{channel['id']}",
                json={"display_name": "Renamed Channel"},
            )
            assert renamed.status_code == 200
            assert renamed.json()["display_name"] == "Renamed Channel"

            missing = client.get(f"/channels/{uuid4()}")
            assert missing.status_code == 404

            # A channel belonging to another owner must not be visible.
            with factory() as session:
                session.add(
                    Channel(
                        owner_id=other_owner_id,
                        youtube_channel_id="UC-private",
                        display_name="Private Channel",
                    )
                )
                session.commit()
            assert client.get("/channels").json() == [renamed.json()]
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

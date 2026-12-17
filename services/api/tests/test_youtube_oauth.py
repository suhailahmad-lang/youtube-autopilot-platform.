from collections.abc import Generator
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import AuditEvent, Channel, YoutubeOAuthState


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


class FakeGoogleClient:
    def __init__(self, *args, **kwargs):
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url: str, data: dict):
        self.requests.append(("post", url, data))
        return FakeResponse(
            {"access_token": "short-lived-access-token", "refresh_token": "long-lived-refresh-token"}
        )

    def get(self, url: str, params: dict, headers: dict):
        self.requests.append(("get", url, params, headers))
        return FakeResponse(
            {
                "items": [
                    {
                        "id": "UC-test-channel",
                        "snippet": {"title": "Test Channel"},
                    }
                ]
            }
        )


def test_youtube_oauth_connect_consumes_state_and_encrypts_refresh_token(monkeypatch) -> None:
    import base64

    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://localhost:8000/integrations/youtube/callback",
    )
    monkeypatch.setenv(
        "YOUTUBE_TOKEN_ENCRYPTION_KEY",
        base64.urlsafe_b64encode(b"e" * 32).decode("ascii"),
    )
    monkeypatch.setenv("YOUTUBE_TOKEN_KEY_VERSION", "test-v1")
    get_settings.cache_clear()

    from app import auth, main, youtube_oauth
    from app.db.session import get_db_session

    monkeypatch.setattr(
        youtube_oauth,
        "httpx",
        SimpleNamespace(Client=FakeGoogleClient, HTTPError=httpx.HTTPError),
    )
    monkeypatch.setattr(youtube_oauth, "set_owner_context", lambda session, owner_id: None)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    YoutubeOAuthState.__table__.create(engine)
    Channel.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner = SimpleNamespace(id=uuid4())

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = lambda: owner
    try:
        with TestClient(main.app) as client:
            start = client.post("/integrations/youtube/connect")
            assert start.status_code == 200
            authorization_url = start.json()["authorization_url"]
            query = parse_qs(urlparse(authorization_url).query)
            assert query["access_type"] == ["offline"]
            assert "youtube.upload" in query["scope"][0]
            state = query["state"][0]

            callback = client.get(
                "/integrations/youtube/callback",
                params={"code": "one-time-code", "state": state},
            )
            assert callback.status_code == 200
            result = callback.json()
            assert result["status"] == "connected"
            assert result["channels"][0]["youtube_channel_id"] == "UC-test-channel"

            with factory() as session:
                channel = session.query(Channel).one()
                assert channel.oauth_refresh_token_ciphertext != "long-lived-refresh-token"
                assert channel.oauth_key_version == "test-v1"
                channel_id = str(channel.id)

            disconnected = client.post(f"/integrations/youtube/channels/{channel_id}/disconnect")
            assert disconnected.status_code == 200
            assert disconnected.json()["status"] == "disconnected"
            with factory() as session:
                channel = session.query(Channel).one()
                assert channel.oauth_refresh_token_ciphertext is None
                assert channel.oauth_key_version is None
                assert channel.status == "disconnected"
                assert session.query(AuditEvent).count() == 1

            replay = client.get(
                "/integrations/youtube/callback",
                params={"code": "one-time-code", "state": state},
            )
            assert replay.status_code == 400
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

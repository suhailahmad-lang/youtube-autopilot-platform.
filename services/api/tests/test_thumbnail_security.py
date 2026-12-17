from collections.abc import Generator
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import Channel, ScriptDraftRecord


def test_thumbnail_preview_is_owner_scoped_and_expires(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    monkeypatch.setenv("MEDIA_STORAGE_ROOT", str(tmp_path))
    get_settings.cache_clear()

    from app import auth, main
    from app.db.session import get_db_session
    import app.db.session as db_session_module

    # PostgreSQL RLS context is intentionally a no-op in this SQLite integration test.
    monkeypatch.setattr(db_session_module, "set_owner_context", lambda _db, _owner: None)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Channel.__table__.create(engine)
    ScriptDraftRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)

    owner_id = uuid4()
    other_owner_id = uuid4()
    channel_id = uuid4()
    other_channel_id = uuid4()
    draft_id = uuid4()
    thumbnail_key = f"{channel_id}/thumbnail-test.png"
    thumbnail_path = tmp_path / thumbnail_key
    thumbnail_path.parent.mkdir(parents=True)
    thumbnail_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"test-image-data")

    with factory() as session:
        session.add_all(
            [
                Channel(
                    id=channel_id,
                    owner_id=owner_id,
                    youtube_channel_id="UC-thumbnail-owner",
                    display_name="Owner channel",
                ),
                Channel(
                    id=other_channel_id,
                    owner_id=other_owner_id,
                    youtube_channel_id="UC-thumbnail-other",
                    display_name="Other channel",
                ),
                ScriptDraftRecord(
                    id=draft_id,
                    owner_id=owner_id,
                    channel_id=channel_id,
                    status="pending_review",
                    brief_json={},
                    script_json={"seo": {"thumbnail_object_key": thumbnail_key}},
                ),
            ]
        )
        session.commit()

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    main.app.dependency_overrides[get_db_session] = override_db
    main.app.dependency_overrides[auth.get_current_user] = (
        lambda: SimpleNamespace(id=owner_id)
    )
    try:
        with TestClient(main.app) as client:
            url_response = client.get(
                f"/channels/{channel_id}/script-drafts/{draft_id}/thumbnail-url"
            )
            assert url_response.status_code == 200
            preview_url = url_response.json()["url"]
            parsed = urlparse(preview_url)
            params = parse_qs(parsed.query)

            preview = client.get(preview_url)
            assert preview.status_code == 200
            assert preview.content.startswith(b"\x89PNG\r\n\x1a\n")
            assert preview.headers["cache-control"] == "private, no-store"
            assert preview.headers["x-content-type-options"] == "nosniff"

            # A valid signature cannot be replayed against a different channel path.
            cross_channel = client.get(
                f"/channels/{other_channel_id}/script-drafts/{draft_id}/thumbnail",
                params={key: value[0] for key, value in params.items()},
            )
            assert cross_channel.status_code == 404

            expired_params = {
                key: value[0] for key, value in params.items()
            }
            expired_params["expires"] = "1"
            expired = client.get(parsed.path, params=expired_params)
            assert expired.status_code == 403

            # A different owner cannot mint a preview URL for this draft.
            main.app.dependency_overrides[auth.get_current_user] = (
                lambda: SimpleNamespace(id=other_owner_id)
            )
            hidden = client.get(
                f"/channels/{channel_id}/script-drafts/{draft_id}/thumbnail-url"
            )
            assert hidden.status_code == 404
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

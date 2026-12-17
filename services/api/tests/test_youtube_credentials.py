import base64
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from app.config import get_settings
from app.youtube_credentials import (
    decrypt_youtube_refresh_token,
    decrypt_youtube_upload_session,
    encrypt_youtube_refresh_token,
    encrypt_youtube_upload_session,
)


def test_youtube_refresh_token_is_encrypted_and_bound_to_channel(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    monkeypatch.setenv(
        "YOUTUBE_TOKEN_ENCRYPTION_KEY",
        base64.urlsafe_b64encode(b"t" * 32).decode("ascii"),
    )
    monkeypatch.setenv("YOUTUBE_TOKEN_KEY_VERSION", "test-v1")
    get_settings.cache_clear()
    try:
        channel_id = uuid4()
        encrypted, version = encrypt_youtube_refresh_token("sensitive-refresh-token", channel_id)
        assert "sensitive-refresh-token" not in encrypted
        assert version == "test-v1"
        assert decrypt_youtube_refresh_token(encrypted, channel_id, version) == "sensitive-refresh-token"

        with pytest.raises(InvalidTag):
            decrypt_youtube_refresh_token(encrypted, uuid4(), version)
    finally:
        get_settings.cache_clear()


def test_youtube_token_encryption_requires_configured_key(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    monkeypatch.delenv("YOUTUBE_TOKEN_ENCRYPTION_KEY", raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="not configured"):
            encrypt_youtube_refresh_token("sensitive-refresh-token", uuid4())
    finally:
        get_settings.cache_clear()


def test_upload_session_url_is_encrypted_and_bound_to_publish_job(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    monkeypatch.setenv(
        "YOUTUBE_TOKEN_ENCRYPTION_KEY",
        base64.urlsafe_b64encode(b"u" * 32).decode("ascii"),
    )
    monkeypatch.setenv("YOUTUBE_TOKEN_KEY_VERSION", "test-v1")
    get_settings.cache_clear()
    try:
        job_id = uuid4()
        upload_url = "https://www.googleapis.com/upload/session/private-capability"
        encrypted, version = encrypt_youtube_upload_session(upload_url, job_id)
        assert upload_url not in encrypted
        assert version == "test-v1"
        assert decrypt_youtube_upload_session(encrypted, job_id, version) == upload_url

        with pytest.raises(InvalidTag):
            decrypt_youtube_upload_session(encrypted, uuid4(), version)
    finally:
        get_settings.cache_clear()

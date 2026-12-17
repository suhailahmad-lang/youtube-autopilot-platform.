from uuid import uuid4

import jwt
import pytest

from app.security import create_access_token, decode_access_token, hash_password, verify_password


def test_password_hash_is_not_the_plaintext_and_verifies() -> None:
    password = "a-long-test-password-123"
    encoded = hash_password(password)
    assert encoded != password
    assert verify_password(password, encoded)
    assert not verify_password("incorrect-password", encoded)


def test_password_hash_rejects_short_passwords() -> None:
    with pytest.raises(ValueError):
        hash_password("short")


def test_access_token_round_trip(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    from app.config import get_settings

    get_settings.cache_clear()
    owner_id = uuid4()
    assert decode_access_token(create_access_token(owner_id)) == owner_id


def test_access_token_rejects_tampering(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    from app.config import get_settings

    get_settings.cache_clear()
    token = create_access_token(uuid4())
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token + "tampered")

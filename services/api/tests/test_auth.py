from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import LoginAttemptBucket, User


def test_register_login_and_authenticated_profile(monkeypatch) -> None:
    # Configure settings before importing the DB session module, which creates
    # its engine at import time.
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
    User.__table__.create(engine)
    LoginAttemptBucket.__table__.create(engine)
    test_session_factory = sessionmaker(bind=engine, class_=Session)

    def override_db() -> Generator[Session, None, None]:
        with test_session_factory() as session:
            yield session

    monkeypatch.setattr(auth, "set_owner_context", lambda session, owner_id: None)
    main.app.dependency_overrides[get_db_session] = override_db
    try:
        with TestClient(main.app) as client:
            registration = client.post(
                "/auth/register",
                json={"email": "Owner@Example.com", "password": "a-secure-test-password"},
            )
            assert registration.status_code == 201
            account = registration.json()
            assert account["email"] == "owner@example.com"
            assert "password" not in account

            duplicate = client.post(
                "/auth/register",
                json={"email": "owner@example.com", "password": "a-secure-test-password"},
            )
            assert duplicate.status_code == 409

            # Registration attempts are limited across different email addresses
            # from the same client IP, preventing easy account-creation abuse.
            for index in range(3):
                allowed_registration = client.post(
                    "/auth/register",
                    json={
                        "email": f"new-owner-{index}@example.com",
                        "password": "a-secure-test-password",
                    },
                )
                assert allowed_registration.status_code == 201

            blocked_registration = client.post(
                "/auth/register",
                json={"email": "extra-owner@example.com", "password": "a-secure-test-password"},
            )
            assert blocked_registration.status_code == 429
            assert blocked_registration.headers["Retry-After"] == "3600"

            login = client.post(
                "/auth/login",
                json={"email": "OWNER@example.com", "password": "a-secure-test-password"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]

            profile = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
            assert profile.status_code == 200
            assert profile.json() == account

            unknown_account = client.post(
                "/auth/login",
                json={"email": "unknown@example.com", "password": "a-secure-test-password"},
            )
            assert unknown_account.status_code == 401
            assert unknown_account.json()["detail"] == "Invalid authentication credentials"

            for _ in range(9):
                repeated_failure = client.post(
                    "/auth/login",
                    json={"email": "unknown@example.com", "password": "a-secure-test-password"},
                )
                assert repeated_failure.status_code == 401

            throttled = client.post(
                "/auth/login",
                json={"email": "unknown@example.com", "password": "a-secure-test-password"},
            )
            assert throttled.status_code == 429
            assert throttled.headers["Retry-After"] == "900"

            # Different email addresses still share a per-client-IP ceiling.
            for index in range(18):
                ip_window_failure = client.post(
                    "/auth/login",
                    json={
                        "email": f"ip-test-{index}@example.com",
                        "password": "a-secure-test-password",
                    },
                )
                assert ip_window_failure.status_code == 401

            ip_throttled = client.post(
                "/auth/login",
                json={"email": "another-ip-test@example.com", "password": "a-secure-test-password"},
            )
            assert ip_throttled.status_code == 429
            assert ip_throttled.headers["Retry-After"] == "900"

            unauthenticated = client.get("/auth/me")
            assert unauthenticated.status_code == 401
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

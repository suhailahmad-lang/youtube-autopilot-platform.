from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db.models import EmailVerificationToken, LoginAttemptBucket, PasswordResetToken, User


def test_register_login_and_authenticated_profile(monkeypatch) -> None:
    # Configure settings before importing the DB session module, which creates
    # its engine at import time.
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("WEB_APP_URL", "https://app.example.test")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "no-reply@example.test")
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
    PasswordResetToken.__table__.create(engine)
    EmailVerificationToken.__table__.create(engine)
    test_session_factory = sessionmaker(bind=engine, class_=Session)

    def override_db() -> Generator[Session, None, None]:
        with test_session_factory() as session:
            yield session

    verification_tokens: list[tuple[str, str]] = []
    from app import email_delivery
    monkeypatch.setattr(email_delivery, "send_email_verification_email", lambda recipient, token: verification_tokens.append((recipient, token)))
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

            assert len(verification_tokens) == 1
            assert verification_tokens[0][0] == "owner@example.com"
            unverified_login = client.post("/auth/login", json={"email": "owner@example.com", "password": "a-secure-test-password"})
            assert unverified_login.status_code == 403
            verified = client.post("/auth/email-verification/confirm", json={"token": verification_tokens[0][1]})
            assert verified.status_code == 200
            replayed_verification = client.post("/auth/email-verification/confirm", json={"token": verification_tokens[0][1]})
            assert replayed_verification.status_code == 400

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

            # Password reset responses do not disclose whether an email exists.
            from app import email_delivery

            delivered_tokens: list[tuple[str, str]] = []
            monkeypatch.setattr(
                email_delivery,
                "send_password_reset_email",
                lambda recipient, token: delivered_tokens.append((recipient, token)),
            )
            reset_known = client.post(
                "/auth/password-reset/request",
                json={"email": "owner@example.com"},
            )
            reset_unknown = client.post(
                "/auth/password-reset/request",
                json={"email": "not-registered@example.com"},
            )
            assert reset_known.status_code == reset_unknown.status_code == 200
            assert reset_known.json() == reset_unknown.json()
            assert len(delivered_tokens) == 1
            recipient, reset_token = delivered_tokens[0]
            assert recipient == "owner@example.com"

            with test_session_factory() as session:
                stored_reset = session.query(PasswordResetToken).one()
                assert stored_reset.token_hash != reset_token
                assert len(stored_reset.token_hash) == 64

            reset_confirmed = client.post(
                "/auth/password-reset/confirm",
                json={"token": reset_token, "new_password": "a-new-secure-password"},
            )
            assert reset_confirmed.status_code == 200
            revoked_session = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert revoked_session.status_code == 401
            replayed_reset = client.post(
                "/auth/password-reset/confirm",
                json={"token": reset_token, "new_password": "another-secure-password"},
            )
            assert replayed_reset.status_code == 400
            # Earlier login-abuse assertions exhausted this test client's IP bucket.
            with test_session_factory() as session:
                session.query(LoginAttemptBucket).delete()
                session.commit()
            old_password_login = client.post(
                "/auth/login",
                json={"email": "owner@example.com", "password": "a-secure-test-password"},
            )
            assert old_password_login.status_code == 401
            new_password_login = client.post(
                "/auth/login",
                json={"email": "owner@example.com", "password": "a-new-secure-password"},
            )
            assert new_password_login.status_code == 200

            unauthenticated = client.get("/auth/me")
            assert unauthenticated.status_code == 401
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()
        get_settings.cache_clear()

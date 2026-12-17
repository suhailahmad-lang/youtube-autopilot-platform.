from typing import Annotated
from uuid import UUID
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.client_ip import get_client_ip
from app.db.models import EmailVerificationToken, PasswordResetToken, User
from app.db.session import get_db_session, set_owner_context
from app.security import create_access_token, decode_access_token_claims, hash_password, verify_password
from app.login_throttle import (
    MAX_LOGIN_ATTEMPTS,
    MAX_LOGIN_ATTEMPTS_PER_IP,
    MAX_REGISTRATION_ATTEMPTS_PER_IP,
    clear_login_attempts,
    consume_login_attempt,
    consume_registration_attempt,
    consume_password_reset_attempt,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
logger = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)
# Match the password-hash cost for unknown and inactive accounts so login
# failures do not immediately reveal whether an email address is registered.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


class Credentials(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.lower()
        if normalized.count("@") != 1 or "." not in normalized.rsplit("@", 1)[1]:
            raise ValueError("A valid email address is required")
        return normalized


class EmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized.count("@") != 1 or "." not in normalized.rsplit("@", 1)[1]:
            raise ValueError("A valid email address is required")
        return normalized


class PasswordResetConfirmation(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=1024)


class MessageResponse(BaseModel):
    message: str


class UserResponse(BaseModel):
    id: UUID
    email: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: Credentials, request: Request, background_tasks: BackgroundTasks, db: Annotated[Session, Depends(get_db_session)]):
    from app.config import get_settings

    settings = get_settings()
    if not all((settings.smtp_host, settings.smtp_from_email, settings.web_app_url)):
        raise HTTPException(status_code=503, detail="Account email verification is not configured")
    client_ip = get_client_ip(request, settings.trusted_proxy_ips)
    registration_attempts = consume_registration_attempt(db, client_ip)
    if registration_attempts > MAX_REGISTRATION_ATTEMPTS_PER_IP:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please try again in one hour.",
            headers={"Retry-After": "3600"},
        )
    if len(payload.password) < 12:
        raise HTTPException(status_code=422, detail="Password must contain at least 12 characters")
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=payload.email, password_hash=hash_password(payload.password), is_email_verified=False)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists",
        ) from None
    db.refresh(user)
    now = datetime.now(timezone.utc)
    raw_token = secrets.token_urlsafe(32)
    db.add(EmailVerificationToken(
        user_id=user.id,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        expires_at=now + timedelta(minutes=settings.email_verification_ttl_minutes),
    ))
    db.commit()
    background_tasks.add_task(_deliver_email_verification, user.email, raw_token)
    return UserResponse(id=user.id, email=user.email)


@router.post("/login", response_model=TokenResponse)
def login(payload: Credentials, request: Request, db: Annotated[Session, Depends(get_db_session)]):
    from app.config import get_settings

    settings = get_settings()
    client_ip = get_client_ip(request, settings.trusted_proxy_ips)
    email_attempts, ip_attempts = consume_login_attempt(db, payload.email, client_ip)
    if email_attempts > MAX_LOGIN_ATTEMPTS or ip_attempts > MAX_LOGIN_ATTEMPTS_PER_IP:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again in 15 minutes.",
            headers={"Retry-After": "900"},
        )
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_valid = verify_password(payload.password, password_hash)
    if user is None or not user.is_active or not password_valid:
        raise _unauthorized()
    if not user.is_email_verified:
        raise HTTPException(status_code=403, detail="Verify your email address before signing in")
    clear_login_attempts(db, payload.email)
    ttl = settings.auth_token_ttl_minutes * 60
    return TokenResponse(access_token=create_access_token(user.id, user.token_version), expires_in=ttl)



def _deliver_password_reset_email(recipient: str, token: str) -> None:
    from app.email_delivery import send_password_reset_email

    try:
        send_password_reset_email(recipient, token)
    except Exception as exc:
        # Do not log the address, reset token, or provider response.
        logger.warning("Password-reset email delivery failed (%s)", type(exc).__name__)


@router.post("/password-reset/request", response_model=MessageResponse)
def request_password_reset(
    payload: EmailRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db_session)],
) -> MessageResponse:
    from app.config import get_settings

    settings = get_settings()
    client_ip = get_client_ip(request, settings.trusted_proxy_ips)
    attempts = consume_password_reset_attempt(db, client_ip)
    if attempts > 5:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password-reset requests. Please try again in one hour.",
            headers={"Retry-After": "3600"},
        )

    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    email_ready = all((settings.smtp_host, settings.smtp_from_email, settings.web_app_url))
    if user is not None and user.is_active and email_ready:
        now = datetime.now(timezone.utc)
        db.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
            .values(used_at=now)
        )
        raw_token = secrets.token_urlsafe(32)
        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            expires_at=now + timedelta(minutes=settings.password_reset_ttl_minutes),
        )
        db.add(reset_record)
        db.commit()
        background_tasks.add_task(_deliver_password_reset_email, user.email, raw_token)

    return MessageResponse(
        message="If an account matches that email address, password-reset instructions will be sent."
    )


@router.post("/password-reset/confirm", response_model=MessageResponse)
def confirm_password_reset(
    payload: PasswordResetConfirmation,
    db: Annotated[Session, Depends(get_db_session)],
) -> MessageResponse:
    now = datetime.now(timezone.utc)
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    user_id = db.scalar(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(PasswordResetToken.user_id)
    )
    if user_id is None:
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or expired password-reset token")

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or expired password-reset token")

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()
    return MessageResponse(message="Password updated. You can now sign in with your new password.")


def _deliver_email_verification(recipient: str, token: str) -> None:
    from app.email_delivery import send_email_verification_email
    try:
        send_email_verification_email(recipient, token)
    except Exception as exc:
        logger.warning("Email-verification delivery failed (%s)", type(exc).__name__)


class EmailVerificationConfirmation(BaseModel):
    token: str = Field(min_length=32, max_length=256)


@router.post("/email-verification/confirm", response_model=MessageResponse)
def confirm_email_verification(payload: EmailVerificationConfirmation, db: Annotated[Session, Depends(get_db_session)]) -> MessageResponse:
    now = datetime.now(timezone.utc)
    digest = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    user_id = db.scalar(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.token_hash == digest, EmailVerificationToken.used_at.is_(None), EmailVerificationToken.expires_at > now)
        .values(used_at=now)
        .returning(EmailVerificationToken.user_id)
    )
    if user_id is None:
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or expired email-verification token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        db.rollback()
        raise HTTPException(status_code=400, detail="Invalid or expired email-verification token")
    user.is_email_verified = True
    db.execute(update(EmailVerificationToken).where(EmailVerificationToken.user_id == user_id, EmailVerificationToken.used_at.is_(None)).values(used_at=now))
    db.commit()
    return MessageResponse(message="Email verified. You can now sign in.")


@router.post("/email-verification/resend", response_model=MessageResponse)
def resend_email_verification(payload: EmailRequest, request: Request, background_tasks: BackgroundTasks, db: Annotated[Session, Depends(get_db_session)]) -> MessageResponse:
    from app.config import get_settings
    settings = get_settings()
    client_ip = get_client_ip(request, settings.trusted_proxy_ips)
    if consume_password_reset_attempt(db, client_ip) > 5:
        raise HTTPException(status_code=429, detail="Too many requests. Try again later.", headers={"Retry-After": "3600"})
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if user is not None and user.is_active and not user.is_email_verified and settings.smtp_host and settings.smtp_from_email and settings.web_app_url:
        now = datetime.now(timezone.utc)
        db.execute(update(EmailVerificationToken).where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None)).values(used_at=now))
        raw_token = secrets.token_urlsafe(32)
        db.add(EmailVerificationToken(user_id=user.id, token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(), expires_at=now + timedelta(minutes=settings.email_verification_ttl_minutes)))
        db.commit()
        background_tasks.add_task(_deliver_email_verification, user.email, raw_token)
    return MessageResponse(message="If the account needs verification, instructions will be sent.")


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db_session)],
) -> User:
    if credentials is None:
        raise _unauthorized()
    try:
        owner_id, token_version = decode_access_token_claims(credentials.credentials)
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        raise _unauthorized() from None
    user = db.get(User, owner_id)
    if user is None or not user.is_active or user.token_version != token_version:
        raise _unauthorized()
    set_owner_context(db, owner_id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/me", response_model=UserResponse)
def get_me(user: CurrentUser) -> UserResponse:
    return UserResponse(id=user.id, email=user.email)

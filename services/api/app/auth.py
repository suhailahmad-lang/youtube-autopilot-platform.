from typing import Annotated
from uuid import UUID
import secrets

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.client_ip import get_client_ip
from app.db.models import User
from app.db.session import get_db_session, set_owner_context
from app.security import create_access_token, decode_access_token, hash_password, verify_password
from app.login_throttle import (
    MAX_LOGIN_ATTEMPTS,
    MAX_LOGIN_ATTEMPTS_PER_IP,
    MAX_REGISTRATION_ATTEMPTS_PER_IP,
    clear_login_attempts,
    consume_login_attempt,
    consume_registration_attempt,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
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
def register(payload: Credentials, request: Request, db: Annotated[Session, Depends(get_db_session)]):
    from app.config import get_settings

    client_ip = get_client_ip(request, get_settings().trusted_proxy_ips)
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
    user = User(email=payload.email, password_hash=hash_password(payload.password))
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
    clear_login_attempts(db, payload.email)
    ttl = settings.auth_token_ttl_minutes * 60
    return TokenResponse(access_token=create_access_token(user.id), expires_in=ttl)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db_session)],
) -> User:
    if credentials is None:
        raise _unauthorized()
    try:
        owner_id = decode_access_token(credentials.credentials)
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        raise _unauthorized() from None
    user = db.get(User, owner_id)
    if user is None or not user.is_active:
        raise _unauthorized()
    set_owner_context(db, owner_id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/me", response_model=UserResponse)
def get_me(user: CurrentUser) -> UserResponse:
    return UserResponse(id=user.id, email=user.email)

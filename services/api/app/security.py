from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from pwdlib import PasswordHash

from app.config import get_settings

_password_hash = PasswordHash.recommended()
_ISSUER = "youtube-autopilot-platform"


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    if len(password) > 1024:
        raise ValueError("Password is too long")
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except (ValueError, TypeError):
        return False


def create_access_token(owner_id: UUID, token_version: int = 0) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(owner_id),
        "ver": token_version,
        "iss": _ISSUER,
        "iat": now,
        "exp": now + timedelta(minutes=settings.auth_token_ttl_minutes),
    }
    return jwt.encode(payload, settings.app_secret_key.get_secret_value(), algorithm="HS256")


def decode_access_token_claims(token: str) -> tuple[UUID, int]:
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.app_secret_key.get_secret_value(),
        algorithms=["HS256"],
        issuer=_ISSUER,
        options={"require": ["sub", "iss", "iat", "exp", "ver"]},
    )
    version = payload["ver"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise jwt.InvalidTokenError("Invalid session version")
    return UUID(payload["sub"]), version


def decode_access_token(token: str) -> UUID:
    owner_id, _ = decode_access_token_claims(token)
    return owner_id

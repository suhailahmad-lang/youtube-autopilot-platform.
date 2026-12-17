"""Database-backed login throttling with hashed identifiers.

The bucket key is an HMAC of the normalized email address, so raw email
addresses are never stored in the throttle table.
"""
import hashlib
import hmac
from datetime import datetime, timezone

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LoginAttemptBucket

MAX_LOGIN_ATTEMPTS = 10


def _bucket_key(email: str) -> str:
    secret = get_settings().app_secret_key.get_secret_value().encode("utf-8")
    return hmac.new(secret, email.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()


def consume_login_attempt(session: Session, email: str) -> int:
    """Atomically consume one attempt and return the active-window count."""
    table = LoginAttemptBucket.__table__
    dialect = session.get_bind().dialect.name
    now = func.now()
    if dialect == "postgresql":
        insert = pg_insert(LoginAttemptBucket)
        cutoff = func.now() - __import__("sqlalchemy").text("INTERVAL '15 minutes'")
    elif dialect == "sqlite":
        insert = sqlite_insert(LoginAttemptBucket)
        cutoff = func.datetime("now", "-15 minutes")
    else:
        raise RuntimeError("Login throttling requires PostgreSQL or SQLite")

    statement = insert.values(
        key_hash=_bucket_key(email),
        window_started_at=now,
        attempts=1,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.key_hash],
        set_={
            "window_started_at": case(
                (table.c.window_started_at <= cutoff, now),
                else_=table.c.window_started_at,
            ),
            "attempts": case(
                (table.c.window_started_at <= cutoff, 1),
                else_=table.c.attempts + 1,
            ),
        },
    ).returning(table.c.attempts)
    attempts = session.scalar(statement)
    # Bound storage growth from one-off addresses without retaining raw identifiers.
    if dialect == "postgresql":
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.now() - __import__("sqlalchemy").text("INTERVAL '1 day'")
            )
        )
    else:
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.datetime("now", "-1 day")
            )
        )
    session.commit()
    return int(attempts or 0)


def clear_login_attempts(session: Session, email: str) -> None:
    session.execute(
        delete(LoginAttemptBucket).where(
            LoginAttemptBucket.key_hash == _bucket_key(email)
        )
    )
    session.commit()

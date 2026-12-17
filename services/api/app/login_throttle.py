"""Database-backed login throttling with hashed identifiers.

The bucket key is an HMAC of the normalized email address, so raw email
addresses are never stored in the throttle table.
"""
import hashlib
import hmac
from sqlalchemy import case, delete, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LoginAttemptBucket

MAX_LOGIN_ATTEMPTS = 10
MAX_LOGIN_ATTEMPTS_PER_IP = 30

MAX_REGISTRATION_ATTEMPTS_PER_IP = 5



def consume_password_reset_attempt(session: Session, client_ip: str | None) -> int:
    """Consume a separate one-hour password-reset request bucket per client IP."""
    if not client_ip:
        return 0
    table = LoginAttemptBucket.__table__
    dialect = session.get_bind().dialect.name
    now = func.now()
    if dialect == "postgresql":
        insert = pg_insert(LoginAttemptBucket)
        cutoff = func.now() - text("INTERVAL '1 hour'")
    elif dialect == "sqlite":
        insert = sqlite_insert(LoginAttemptBucket)
        cutoff = func.datetime("now", "-1 hour")
    else:
        raise RuntimeError("Password-reset throttling requires PostgreSQL or SQLite")
    statement = insert.values(
        key_hash=_bucket_key("password-reset:ip:" + client_ip),
        window_started_at=now,
        attempts=1,
    ).on_conflict_do_update(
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
    attempts = int(session.scalar(statement) or 0)
    if dialect == "postgresql":
        session.execute(delete(LoginAttemptBucket).where(
            table.c.window_started_at < func.now() - text("INTERVAL '1 day'")
        ))
    else:
        session.execute(delete(LoginAttemptBucket).where(
            table.c.window_started_at < func.datetime("now", "-1 day")
        ))
    session.commit()
    return attempts


def consume_registration_attempt(session: Session, client_ip: str | None) -> int:
    """Consume a one-hour registration bucket for a known client IP."""
    if not client_ip:
        return 0
    table = LoginAttemptBucket.__table__
    dialect = session.get_bind().dialect.name
    now = func.now()
    if dialect == "postgresql":
        insert = pg_insert(LoginAttemptBucket)
        cutoff = func.now() - text("INTERVAL '1 hour'")
    elif dialect == "sqlite":
        insert = sqlite_insert(LoginAttemptBucket)
        cutoff = func.datetime("now", "-1 hour")
    else:
        raise RuntimeError("Registration throttling requires PostgreSQL or SQLite")

    statement = insert.values(
        key_hash=_bucket_key("register:ip:" + client_ip),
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
    attempts = int(session.scalar(statement) or 0)
    if dialect == "postgresql":
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.now() - text("INTERVAL '1 day'")
            )
        )
    else:
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.datetime("now", "-1 day")
            )
        )
    session.commit()
    return attempts



def _bucket_key(identifier: str) -> str:
    secret = get_settings().app_secret_key.get_secret_value().encode("utf-8")
    return hmac.new(secret, identifier.encode("utf-8"), hashlib.sha256).hexdigest()


def consume_login_attempt(session: Session, email: str, client_ip: str | None = None) -> tuple[int, int]:
    """Atomically consume email and (when available) client-IP windows."""
    table = LoginAttemptBucket.__table__
    dialect = session.get_bind().dialect.name
    now = func.now()
    if dialect == "postgresql":
        insert = pg_insert(LoginAttemptBucket)
        cutoff = func.now() - text("INTERVAL '15 minutes'")
    elif dialect == "sqlite":
        insert = sqlite_insert(LoginAttemptBucket)
        cutoff = func.datetime("now", "-15 minutes")
    else:
        raise RuntimeError("Login throttling requires PostgreSQL or SQLite")

    identifiers = [("email:", email.strip().lower())]
    if client_ip:
        identifiers.append(("ip:", client_ip))
    counts = []
    for prefix, identifier in identifiers:
        statement = insert.values(
            key_hash=_bucket_key(prefix + identifier),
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
        counts.append(int(session.scalar(statement) or 0))
    # Bound storage growth from one-off addresses without retaining raw identifiers.
    if dialect == "postgresql":
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.now() - text("INTERVAL '1 day'")
            )
        )
    else:
        session.execute(
            delete(LoginAttemptBucket).where(
                table.c.window_started_at < func.datetime("now", "-1 day")
            )
        )
    session.commit()
    return counts[0], counts[1] if len(counts) > 1 else 0


def clear_login_attempts(session: Session, email: str) -> None:
    session.execute(
        delete(LoginAttemptBucket).where(
            LoginAttemptBucket.key_hash == _bucket_key("email:" + email.strip().lower())
        )
    )
    session.commit()

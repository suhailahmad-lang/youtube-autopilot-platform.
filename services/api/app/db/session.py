from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

settings = get_settings()
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=1800,
)
SessionFactory = sessionmaker(bind=engine, class_=Session, autoflush=False, expire_on_commit=False)


def set_owner_context(session: Session, owner_id: UUID) -> None:
    """Set PostgreSQL RLS identity for the current transaction only.

    Call only after authenticating the owner on the server. The transaction-local
    setting is reset automatically by PostgreSQL at transaction end.
    """
    session.execute(
        text("SELECT set_config('app.owner_id', :owner_id, true)"),
        {"owner_id": str(owner_id)},
    )


def get_db_session():
    with SessionFactory() as session:
        yield session


def database_is_ready() -> bool:
    """Check the database dependency without leaking connection details."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False

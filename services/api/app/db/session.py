from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

settings = get_settings()
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=1800,
)
SessionFactory = sessionmaker(bind=engine, class_=Session, autoflush=False, expire_on_commit=False)


def get_db_session():
    with SessionFactory() as session:
        yield session

"""SQLAlchemy engine and session lifecycle management."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def build_engine(database_url: str, *, pool_pre_ping: bool = True, echo: bool = False) -> Engine:
    """Create a configured SQLAlchemy engine for PostgreSQL or SQLite test URLs."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    return create_engine(
        database_url,
        pool_pre_ping=pool_pre_ping,
        echo=echo,
        connect_args=connect_args,
    )


@lru_cache
def get_engine() -> Engine:
    """Return the cached singleton SQLAlchemy engine from runtime settings."""
    settings = get_settings()
    return build_engine(
        settings.DATABASE_URL,
        pool_pre_ping=settings.DB_POOL_PRE_PING,
        echo=settings.DB_ECHO,
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    """Return the cached sessionmaker bound to the singleton engine."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(db: Session) -> bool:
    """Execute a lightweight query to verify database connectivity."""
    db.execute(text("SELECT 1"))
    return True

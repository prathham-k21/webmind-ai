"""Pytest fixtures for WebMind AI 2.0 backend tests."""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

# Ensure module-level settings load safely during test collection without relying on host .env
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_bootstrap.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-key-0123456789")

from app.api.deps import get_qdrant_store  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.security import ask_rate_limiter, auth_rate_limiter  # noqa: E402
from app.db.session import build_engine, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.vector_store.qdrant_store import QdrantStore  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-jwt-secret-key-0123456789"


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    """Keep auth and ask rate-limiter state isolated across tests."""
    auth_rate_limiter.reset()
    ask_rate_limiter.reset()


@pytest.fixture()
def temp_db_url(tmp_path: Path) -> str:
    """Provide an isolated database URL (PostgreSQL if TEST_DATABASE_URL set, else SQLite)."""
    pg_url = os.getenv("TEST_DATABASE_URL")
    if pg_url:
        return pg_url
    db_path = tmp_path / "webmind_test.db"
    return f"sqlite:///{db_path.as_posix()}"


@pytest.fixture()
def migrated_db_url(temp_db_url: str) -> str:
    """Run Alembic upgrade head against a clean isolated test database."""
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", temp_db_url)

    if temp_db_url.startswith("postgresql"):
        # Ensure clean PostgreSQL test state before running migrations
        command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    yield temp_db_url

    if temp_db_url.startswith("postgresql"):
        command.downgrade(alembic_cfg, "base")


@pytest.fixture()
def test_settings(migrated_db_url: str) -> Settings:
    """Create isolated Settings bound to the migrated test database."""
    return Settings(
        _env_file=None,
        ENVIRONMENT="test",
        DATABASE_URL=migrated_db_url,
        JWT_SECRET_KEY=TEST_JWT_SECRET,
        CORS_ORIGINS=["http://localhost:5173"],
    )


@pytest.fixture()
def client(test_settings: Settings) -> TestClient:
    """Return a FastAPI TestClient wired to an isolated migrated database."""
    engine = build_engine(test_settings.DATABASE_URL)
    testing_session_local = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    app = create_app(settings=test_settings)

    def override_get_db():
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    live_qdrant_url = os.getenv("TEST_QDRANT_URL")
    if live_qdrant_url:
        qdrant_store = QdrantStore(
            url=live_qdrant_url,
            collection_name=test_settings.QDRANT_COLLECTION_NAME,
            embedding_model=test_settings.EMBEDDING_MODEL,
            embedding_dimension=test_settings.EMBEDDING_DIMENSION,
        )
    else:
        mem_qdrant = QdrantClient(":memory:")
        qdrant_store = QdrantStore(
            url=":memory:",
            collection_name=test_settings.QDRANT_COLLECTION_NAME,
            embedding_model=test_settings.EMBEDDING_MODEL,
            embedding_dimension=test_settings.EMBEDDING_DIMENSION,
            client=mem_qdrant,
        )
    app.dependency_overrides[get_qdrant_store] = lambda: qdrant_store

    with TestClient(app) as test_client:
        yield test_client

    engine.dispose()

"""Focused database audit tests covering session lifecycle, rollbacks, FKs, constraints, and deletions."""

from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_qdrant_store
from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import build_engine, get_db, get_engine, get_session_factory
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.system_probe import SystemProbe
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.services.url_utils import compute_url_hash

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_get_db_closes_and_rolls_back_uncommitted_session(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
):
    engine = build_engine(migrated_db_url)
    factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    monkeypatch.setattr("app.db.session.get_session_factory", lambda: factory)

    gen = get_db()
    session = next(gen)
    session.add(SystemProbe(label="uncommitted-probe", status="pending"))
    session.flush()
    gen.close()

    with factory() as verify_db:
        found = verify_db.scalar(
            select(SystemProbe).where(SystemProbe.label == "uncommitted-probe")
        )
        assert found is None

    engine.dispose()


def test_foreign_key_and_unique_constraint_integrity(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        # Orphan workspace pointing to missing owner_id must fail
        db.add(Workspace(name="Orphan WS", owner_id=uuid.uuid4()))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Valid user + workspace + member
        user = User(email="fk@webmind.test", password_hash=hash_password("Secret123!"))
        db.add(user)
        db.flush()

        ws = Workspace(name="FK Workspace", owner_id=user.id)
        db.add(ws)
        db.flush()

        db.add(
            WorkspaceMember(
                workspace_id=ws.id, user_id=user.id, role=WorkspaceRole.OWNER.value
            )
        )
        db.commit()

        # Duplicate (workspace_id, user_id) membership rejected by unique constraint
        db.add(
            WorkspaceMember(
                workspace_id=ws.id, user_id=user.id, role=WorkspaceRole.ADMIN.value
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # RESTRICT prevents deleting a user who still owns a workspace
        db.delete(user)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Orphan project pointing to nonexistent workspace rejected
        db.add(Project(workspace_id=uuid.uuid4(), name="Bad Project", description=""))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Valid hierarchy + cascade delete check
        proj = Project(workspace_id=ws.id, name="Valid Project", description="")
        db.add(proj)
        db.flush()
        src = DataSource(
            project_id=proj.id,
            url="https://example.com",
            canonical_url="https://example.com/",
            url_hash=compute_url_hash("https://example.com/"),
            domain="example.com",
            status="pending",
        )
        db.add(src)
        db.flush()
        doc = Document(
            data_source_id=src.id,
            project_id=proj.id,
            workspace_id=ws.id,
            canonical_url="https://example.com/",
            url_hash=compute_url_hash("https://example.com/"),
            status="registered",
        )
        db.add(doc)
        db.commit()
        ws_id, proj_id, src_id, doc_id = ws.id, proj.id, src.id, doc.id

        db.delete(ws)
        db.commit()

        assert db.scalar(select(Workspace).where(Workspace.id == ws_id)) is None
        assert db.scalar(select(Project).where(Project.id == proj_id)) is None
        assert db.scalar(select(DataSource).where(DataSource.id == src_id)) is None
        assert db.scalar(select(Document).where(Document.id == doc_id)) is None

    engine.dispose()


def test_alembic_incremental_upgrade_0001_to_0002_preserves_data(temp_db_url: str):
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", temp_db_url)

    if temp_db_url.startswith("postgresql"):
        command.downgrade(alembic_cfg, "base")

    command.upgrade(alembic_cfg, "0001_initial_system_probes")
    engine = build_engine(temp_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as db:
        db.add(SystemProbe(label="pre-m2-upgrade", status="ok"))
        db.commit()
    engine.dispose()

    command.upgrade(alembic_cfg, "head")
    engine = build_engine(temp_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as db:
        preserved = db.scalar(
            select(SystemProbe).where(SystemProbe.label == "pre-m2-upgrade")
        )
        assert preserved is not None
    engine.dispose()


def test_source_deletion_succeeds_even_if_qdrant_cleanup_raises(
    client: TestClient, test_settings: Settings
):
    client.post(
        "/api/v1/auth/register",
        json={"email": "cleanup@webmind.test", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": "cleanup@webmind.test", "password": "StrongPassword123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    ws = client.post("/api/v1/workspaces", json={"name": "WS"}, headers=headers).json()
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws["id"], "name": "Proj", "description": ""},
        headers=headers,
    ).json()
    src = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": "https://example.org/docs"},
        headers=headers,
    ).json()

    class BrokenQdrant:
        def delete_by_filter(self, **_kwargs):
            raise RuntimeError("qdrant temporarily unreachable")

    app = client.app
    previous_override = app.dependency_overrides.get(get_qdrant_store)
    app.dependency_overrides[get_qdrant_store] = lambda: BrokenQdrant()
    try:
        del_resp = client.delete(f"/api/v1/sources/{src['id']}", headers=headers)
        assert del_resp.status_code == 204
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_qdrant_store] = previous_override

    assert client.get(f"/api/v1/sources/{src['id']}", headers=headers).status_code == 404

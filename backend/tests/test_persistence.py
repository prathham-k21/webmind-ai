"""Tests for Alembic migrations and database persistence across sessions."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import sessionmaker

from app.db.session import build_engine
from app.models.system_probe import SystemProbe

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_alembic_upgrade_and_downgrade(temp_db_url: str):
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", temp_db_url)

    if temp_db_url.startswith("postgresql"):
        command.downgrade(alembic_cfg, "base")

    command.upgrade(alembic_cfg, "head")
    engine = build_engine(temp_db_url)
    tables = set(inspect(engine).get_table_names())
    assert {
        "system_probes",
        "users",
        "workspaces",
        "workspace_members",
        "projects",
        "data_sources",
        "documents",
        "crawl_jobs",
        "document_versions",
        "document_chunks",
        "vector_cleanup_outbox",
    }.issubset(tables)
    engine.dispose()

    command.downgrade(alembic_cfg, "base")
    engine = build_engine(temp_db_url)
    tables_after = set(inspect(engine).get_table_names())
    assert "system_probes" not in tables_after
    assert "users" not in tables_after
    assert "workspaces" not in tables_after
    engine.dispose()


def test_system_probe_persists_across_engine_recreation(migrated_db_url: str):
    engine_1 = build_engine(migrated_db_url)
    Session1 = sessionmaker(bind=engine_1, expire_on_commit=False)
    with Session1() as db:
        probe = SystemProbe(label="m1-persistence-check", status="ok")
        db.add(probe)
        db.commit()
        saved_id = probe.id
    engine_1.dispose()

    engine_2 = build_engine(migrated_db_url)
    Session2 = sessionmaker(bind=engine_2, expire_on_commit=False)
    with Session2() as db:
        loaded = db.scalar(select(SystemProbe).where(SystemProbe.id == saved_id))
        assert loaded is not None
        assert loaded.label == "m1-persistence-check"
        assert loaded.status == "ok"
    engine_2.dispose()


def test_probe_api_endpoints_create_and_list(client: TestClient):
    create_resp = client.post(
        "/api/v1/system/probes",
        json={"label": "api-probe", "status": "ok"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["label"] == "api-probe"
    assert created["status"] == "ok"

    list_resp = client.get("/api/v1/system/probes")
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert any(item["id"] == created["id"] and item["label"] == "api-probe" for item in items)

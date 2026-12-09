"""Tests for Workspaces, Projects, Sources, Documents, role checks, and isolation."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from app.models.user import User
from app.models.workspace import WorkspaceMember, WorkspaceRole


def _register_and_login(client: TestClient, email: str, password: str = "SecretPass123!") -> dict:
    reg = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    data = login.json()
    return {
        "user": data["user"],
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
    }


def test_unauthenticated_requests_rejected(client: TestClient):
    for method, path in (
        ("GET", "/api/v1/workspaces"),
        ("POST", "/api/v1/workspaces"),
        ("GET", "/api/v1/projects"),
        ("GET", "/api/v1/sources"),
        ("GET", "/api/v1/documents"),
    ):
        resp = client.request(method, path)
        assert resp.status_code == 401


def test_workspace_project_source_document_crud_and_isolation(client: TestClient):
    alice = _register_and_login(client, "alice@webmind.test")
    bob = _register_and_login(client, "bob@webmind.test")

    # Alice creates workspace
    ws_resp = client.post(
        "/api/v1/workspaces",
        json={"name": "Alice Research Lab"},
        headers=alice["headers"],
    )
    assert ws_resp.status_code == 201
    ws = ws_resp.json()
    assert ws["owner_id"] == alice["user"]["id"]
    assert ws["role"] == "owner"

    # Bob cannot see or access Alice's workspace
    assert client.get("/api/v1/workspaces", headers=bob["headers"]).json() == []
    assert client.get(f"/api/v1/workspaces/{ws['id']}", headers=bob["headers"]).status_code == 403
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws['id']}",
            json={"name": "Hijacked"},
            headers=bob["headers"],
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/workspaces/{ws['id']}", headers=bob["headers"]).status_code == 403

    # Alice updates her workspace
    ws_upd = client.patch(
        f"/api/v1/workspaces/{ws['id']}",
        json={"name": "Alice AI Lab"},
        headers=alice["headers"],
    )
    assert ws_upd.status_code == 200
    assert ws_upd.json()["name"] == "Alice AI Lab"

    # Nonexistent workspace returns 404
    assert client.get(f"/api/v1/workspaces/{uuid.uuid4()}", headers=alice["headers"]).status_code == 404

    # Alice creates a project; Bob cannot create/read/update/delete it
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "workspace_id": ws["id"],
            "name": "RAG Benchmarks",
            "description": "Comparing local models",
        },
        headers=alice["headers"],
    )
    assert proj_resp.status_code == 201
    proj = proj_resp.json()

    assert (
        client.post(
            "/api/v1/projects",
            json={"workspace_id": ws["id"], "name": "Bob Project"},
            headers=bob["headers"],
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/projects/{proj['id']}", headers=bob["headers"]).status_code == 403
    assert client.get("/api/v1/projects", headers=bob["headers"]).json() == []

    proj_upd = client.patch(
        f"/api/v1/projects/{proj['id']}",
        json={"description": "Updated benchmark scope"},
        headers=alice["headers"],
    )
    assert proj_upd.status_code == 200
    assert proj_upd.json()["description"] == "Updated benchmark scope"

    # Invalid URL rejected
    bad_src = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": "ftp://invalid.example.com/file"},
        headers=alice["headers"],
    )
    assert bad_src.status_code == 422

    # Alice registers a source (auto-creates Document metadata)
    src_resp = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": "https://Docs.Python.Org/3/#fragment"},
        headers=alice["headers"],
    )
    assert src_resp.status_code == 201
    src = src_resp.json()
    assert src["canonical_url"] == "https://docs.python.org/3"
    assert src["domain"] == "docs.python.org"
    assert src["status"] == "pending"

    # Duplicate canonical URL in same project rejected
    dup_src = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": "https://docs.python.org/3/"},
        headers=alice["headers"],
    )
    assert dup_src.status_code == 409

    # Bob cannot access Alice's sources or documents
    assert client.get("/api/v1/sources", headers=bob["headers"]).json() == []
    assert client.get(f"/api/v1/sources/{src['id']}", headers=bob["headers"]).status_code == 403
    assert client.delete(f"/api/v1/sources/{src['id']}", headers=bob["headers"]).status_code == 403
    assert client.get("/api/v1/documents", headers=bob["headers"]).json() == []

    docs_resp = client.get(f"/api/v1/documents?project_id={proj['id']}", headers=alice["headers"])
    assert docs_resp.status_code == 200
    docs = docs_resp.json()
    assert len(docs) == 1
    assert docs[0]["data_source_id"] == src["id"]
    assert docs[0]["canonical_url"] == "https://docs.python.org/3"
    assert client.get(f"/api/v1/documents/{docs[0]['id']}", headers=bob["headers"]).status_code == 403
    assert client.get(f"/api/v1/documents/{docs[0]['id']}", headers=alice["headers"]).status_code == 200

    # Alice deletes source, project, and workspace cleanly
    assert client.delete(f"/api/v1/sources/{src['id']}", headers=alice["headers"]).status_code == 204
    assert client.get(f"/api/v1/sources/{src['id']}", headers=alice["headers"]).status_code == 404
    assert client.delete(f"/api/v1/projects/{proj['id']}", headers=alice["headers"]).status_code == 204
    assert client.delete(f"/api/v1/workspaces/{ws['id']}", headers=alice["headers"]).status_code == 204


def test_viewer_role_cannot_mutate_workspace_or_projects(
    client: TestClient, test_settings: Settings
):
    owner = _register_and_login(client, "owner@webmind.test")
    viewer = _register_and_login(client, "viewer@webmind.test")

    ws = client.post(
        "/api/v1/workspaces",
        json={"name": "Shared Workspace"},
        headers=owner["headers"],
    ).json()

    # Grant viewer membership directly in DB to verify role enforcement
    engine = build_engine(test_settings.DATABASE_URL)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        viewer_user = db.query(User).filter(User.email == "viewer@webmind.test").one()
        db.add(
            WorkspaceMember(
                workspace_id=uuid.UUID(ws["id"]),
                user_id=viewer_user.id,
                role=WorkspaceRole.VIEWER.value,
            )
        )
        db.commit()
    engine.dispose()

    # Viewer can read workspace, cannot rename/delete or create projects
    read_ws = client.get(f"/api/v1/workspaces/{ws['id']}", headers=viewer["headers"])
    assert read_ws.status_code == 200
    assert read_ws.json()["role"] == "viewer"

    assert (
        client.patch(
            f"/api/v1/workspaces/{ws['id']}",
            json={"name": "Viewer Rename"},
            headers=viewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/projects",
            json={"workspace_id": ws["id"], "name": "Viewer Project"},
            headers=viewer["headers"],
        ).status_code
        == 403
    )

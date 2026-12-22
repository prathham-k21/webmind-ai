"""API tests for crawl jobs, source crawl triggers, document versions/chunks, and outbox isolation."""

import socket
import uuid

from fastapi.testclient import TestClient
import pytest


_REAL_GETADDRINFO = socket.getaddrinfo


def _public_dns_lookup(host: str, port: int, *args, **kwargs):
    if host in ("localhost", "127.0.0.1"):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    if str(host).endswith("example.com"):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
    return _REAL_GETADDRINFO(host, port, *args, **kwargs)


def _auth_user(client: TestClient, email: str) -> dict:
    client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPassword123!"})
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_crawl_job_lifecycle_isolation_and_diagnostics(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    from app.api.routes.crawl_jobs import get_crawl_dispatcher

    monkeypatch.setattr("socket.getaddrinfo", _public_dns_lookup)

    dispatched: list[uuid.UUID] = []
    app = client.app
    app.dependency_overrides[get_crawl_dispatcher] = lambda: (
        lambda job_id: (dispatched.append(job_id) or f"mock-task-{job_id}")
    )

    try:
        alice_headers = _auth_user(client, "alice.crawl@webmind.test")
        bob_headers = _auth_user(client, "bob.crawl@webmind.test")

        ws = client.post("/api/v1/workspaces", json={"name": "Crawl WS"}, headers=alice_headers).json()
        proj = client.post(
            "/api/v1/projects",
            json={"workspace_id": ws["id"], "name": "Crawl Proj", "description": ""},
            headers=alice_headers,
        ).json()
        src = client.post(
            "/api/v1/sources",
            json={"project_id": proj["id"], "url": "https://example.com/docs"},
            headers=alice_headers,
        ).json()

        # Trigger crawl via source endpoint
        trig_resp = client.post(
            f"/api/v1/sources/{src['id']}/crawl",
            json={"crawl_mode": "single", "max_depth": 0, "max_pages": 1},
            headers=alice_headers,
        )
        assert trig_resp.status_code == 202
        job = trig_resp.json()
        assert job["status"] == "queued"
        assert len(dispatched) == 1

        # Concurrent active job for same source rejected cleanly
        dup_resp = client.post(
            "/api/v1/crawl-jobs",
            json={"source_id": src["id"]},
            headers=alice_headers,
        )
        assert dup_resp.status_code == 409

        # Cross-workspace isolation for Bob
        assert client.get("/api/v1/crawl-jobs", headers=bob_headers).json() == []
        assert client.get(f"/api/v1/crawl-jobs/{job['id']}", headers=bob_headers).status_code == 403
        assert (
            client.post(f"/api/v1/crawl-jobs/{job['id']}/cancel", headers=bob_headers).status_code
            == 403
        )
        assert (
            client.post(f"/api/v1/sources/{src['id']}/crawl", headers=bob_headers).status_code
            == 403
        )

        # Document versions & chunks isolation
        docs = client.get(f"/api/v1/documents?project_id={proj['id']}", headers=alice_headers).json()
        doc_id = docs[0]["id"]
        assert client.get(f"/api/v1/documents/{doc_id}/versions", headers=alice_headers).status_code == 200
        assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=alice_headers).status_code == 200
        assert client.get(f"/api/v1/documents/{doc_id}/versions", headers=bob_headers).status_code == 403

        # Outbox listing isolation
        assert client.get("/api/v1/system/outbox", headers=alice_headers).status_code == 200
        assert (
            client.get(
                f"/api/v1/system/outbox?workspace_id={ws['id']}", headers=bob_headers
            ).status_code
            == 403
        )

        # Cancel job
        cancel_resp = client.post(f"/api/v1/crawl-jobs/{job['id']}/cancel", headers=alice_headers)
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] == "cancelled"

        # Cancelling terminal job returns 409
        assert (
            client.post(f"/api/v1/crawl-jobs/{job['id']}/cancel", headers=alice_headers).status_code
            == 409
        )

        # Diagnostic endpoints respond cleanly
        assert client.get("/api/v1/system/storage-health").status_code == 200
    finally:
        app.dependency_overrides.pop(get_crawl_dispatcher, None)


def test_long_utf8_url_deduplication_and_ssrf_rejection_on_crawl(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("socket.getaddrinfo", _public_dns_lookup)
    headers = _auth_user(client, "longurl@webmind.test")
    ws = client.post("/api/v1/workspaces", json={"name": "Long URL WS"}, headers=headers).json()
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws["id"], "name": "Long URL Proj", "description": ""},
        headers=headers,
    ).json()

    # >1200-char UTF-8 URL exceeds PostgreSQL 2704-byte B-tree limit without url_hash
    long_path = "研究/" * 410
    long_url = f"https://example.com/{long_path}"
    assert len(long_url.encode("utf-8")) > 2800
    assert len(long_url) < 2048

    src_resp = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": long_url},
        headers=headers,
    )
    assert src_resp.status_code == 201
    assert len(src_resp.json()["url_hash"]) == 64

    # Register localhost source then verify crawl trigger rejects SSRF cleanly
    local_src = client.post(
        "/api/v1/sources",
        json={"project_id": proj["id"], "url": "http://127.0.0.1:8000/secret"},
        headers=headers,
    ).json()
    ssrf_crawl = client.post(
        f"/api/v1/sources/{local_src['id']}/crawl",
        headers=headers,
    )
    assert ssrf_crawl.status_code == 422
    assert ssrf_crawl.json()["error"]["code"] == "ssrf_blocked_ip"

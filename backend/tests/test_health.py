"""Tests for FastAPI health endpoints, CORS, and uniform error handling."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.exceptions import AppError
from app.db.session import get_db
from app.main import create_app


def test_root_health_returns_ok(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "ok",
        "service": "WebMind AI 2.0 API",
        "version": "2.0.0-m2",
        "environment": "test",
        "database": "connected",
    }
    assert "X-Request-ID" in response.headers


def test_v1_health_returns_ok(client: TestClient):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["database"] == "connected"


def test_cors_allows_local_vite_origin(client: TestClient):
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_health_reports_degraded_when_database_unavailable(test_settings: Settings):
    app = create_app(settings=test_settings)

    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def override_broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db
    with TestClient(app) as broken_client:
        response = broken_client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unavailable"


def test_consistent_error_handling_format(test_settings: Settings):
    app = create_app(settings=test_settings)

    @app.get("/boom-app-error")
    def boom_app_error():
        raise AppError("Controlled error", code="controlled_error", status_code=400)

    with TestClient(app) as err_client:
        response = err_client.get("/boom-app-error")

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "controlled_error"
    assert body["error"]["message"] == "Controlled error"
    assert "request_id" in body["error"]


def test_validation_error_uses_standard_envelope(client: TestClient):
    response = client.post("/api/v1/system/probes", json={"label": ""})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["message"] == "Request validation failed."

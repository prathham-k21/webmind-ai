"""Tests for registration, login, Argon2id hashing, JWT validation, and auth rate limiting."""

from datetime import timedelta

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hashing_and_verification():
    raw = "StrongPass!2026"
    hashed = hash_password(raw)
    assert hashed != raw
    assert hashed.startswith("$argon2id$")
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPass!2026", hashed) is False


def test_jwt_creation_and_expiration(test_settings: Settings):
    token, expires_in = create_access_token(subject="user-123", settings=test_settings)
    assert expires_in == test_settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60
    decoded = decode_access_token(token, test_settings)
    assert decoded["sub"] == "user-123"

    expired_token, _ = create_access_token(
        subject="user-123",
        settings=test_settings,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(AppError) as exc_info:
        decode_access_token(expired_token, test_settings)
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "token_expired"


def test_register_login_and_me_flow(client: TestClient):
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "Alice@Example.com", "password": "StrongPassword123!"},
    )
    assert reg_resp.status_code == 201
    user_data = reg_resp.json()
    assert user_data["email"] == "alice@example.com"
    assert "password_hash" not in user_data
    assert "password" not in user_data

    dup_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert dup_resp.status_code == 409

    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token_payload = login_resp.json()
    assert token_payload["token_type"] == "bearer"
    assert token_payload["access_token"]
    assert "password_hash" not in token_payload["user"]

    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_payload['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "alice@example.com"


def test_me_rejects_missing_or_invalid_token(client: TestClient):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer not-a-valid-jwt"},
        ).status_code
        == 401
    )


def test_auth_rate_limiting(client: TestClient, test_settings: Settings):
    test_settings.AUTH_RATE_LIMIT_MAX_REQUESTS = 2
    for _ in range(2):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "bad"},
        )
        assert resp.status_code == 401

    throttled = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "bad"},
    )
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "rate_limit_exceeded"

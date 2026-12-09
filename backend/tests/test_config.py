"""Tests for Pydantic settings validation and configuration parsing."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

TEST_JWT = "test-only-jwt-secret-key-0123456789"


def test_settings_parses_comma_separated_cors_origins():
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/webmind",
        JWT_SECRET_KEY=TEST_JWT,
        CORS_ORIGINS="http://localhost:5173, http://127.0.0.1:5173",
    )
    assert settings.CORS_ORIGINS == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_settings_rejects_invalid_database_url():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DATABASE_URL="not-a-valid-uri", JWT_SECRET_KEY=TEST_JWT)


def test_settings_rejects_invalid_environment():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite:///./test.db",
            JWT_SECRET_KEY=TEST_JWT,
            ENVIRONMENT="invalid-env",
        )


def test_settings_requires_strong_jwt_secret():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DATABASE_URL="sqlite:///./test.db", JWT_SECRET_KEY="short")

"""Environment-driven application configuration with Pydantic validation."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings for the WebMind AI 2.0 backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = "WebMind AI 2.0 API"
    APP_VERSION: str = "2.0.0-m2"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = Field(
        ...,
        min_length=1,
        description="SQLAlchemy database connection URI.",
    )
    DB_POOL_PRE_PING: bool = True
    DB_ECHO: bool = False

    # Authentication & rate limiting (secrets must come from environment)
    JWT_SECRET_KEY: str = Field(
        ...,
        min_length=16,
        description="Secret key used to sign JWT access tokens.",
    )
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=1, le=10080)
    AUTH_RATE_LIMIT_MAX_REQUESTS: int = Field(default=30, ge=1)
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1)

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    # Zero-paid-dependency local-first LLM & retrieval configuration
    LLM_PROVIDER: Literal["ollama"] = "ollama"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    LLM_MODEL: str = "llama3.2:latest"
    LLM_TEMPERATURE: float = Field(default=0.2, ge=0.0, le=2.0)
    LLM_TOP_P: float = Field(default=0.9, gt=0.0, le=1.0)
    LLM_MAX_TOKENS: int = Field(default=1024, ge=1, le=32768)
    LLM_CONTEXT_WINDOW: int = Field(default=8192, ge=512, le=131072)
    LLM_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0.0, le=600.0)

    # Persistent Qdrant & local embedding defaults
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_COLLECTION_NAME: str = "webmind_chunks"
    EMBEDDING_PROVIDER: Literal["sentence_transformers"] = "sentence_transformers"
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    EMBEDDING_DIMENSION: int = Field(default=384, ge=1)
    EMBEDDING_DEVICE: Literal["auto", "cpu", "cuda"] = "auto"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Support comma-separated CORS_ORIGINS strings or JSON/list inputs."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or list of origins.")

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Ensure DATABASE_URL includes a valid SQLAlchemy scheme."""
        if "://" not in value:
            raise ValueError("DATABASE_URL must be a valid connection URI containing '://'.")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings loaded from the environment."""
    return Settings()

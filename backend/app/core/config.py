"""Environment-driven application configuration with Pydantic validation."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings for the WebMind AI 2.0 backend and workers."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = "WebMind AI 2.0 API"
    APP_VERSION: str = "2.0.0-m3"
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
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0, le=200)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60, le=86400)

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
    EMBEDDING_BATCH_SIZE: int = Field(default=32, ge=1, le=512)
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Redis & Celery background worker configuration
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    CELERY_WORKER_CONCURRENCY: int = Field(default=2, ge=1, le=32)
    CELERY_TASK_SOFT_TIME_LIMIT: int = Field(default=300, ge=10, le=3600)
    CELERY_TASK_TIME_LIMIT: int = Field(default=360, ge=15, le=3900)

    # Crawler policy & SSRF security boundaries
    CRAWL_MAX_DEPTH: int = Field(default=2, ge=0, le=10)
    CRAWL_MAX_PAGES: int = Field(default=25, ge=1, le=500)
    CRAWL_CONCURRENCY: int = Field(default=3, ge=1, le=16)
    CRAWL_REQUEST_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0.0, le=120.0)
    CRAWL_PLAYWRIGHT_TIMEOUT_MS: int = Field(default=20000, ge=1000, le=120000)
    CRAWL_MAX_RESPONSE_BYTES: int = Field(default=5_242_880, ge=1024, le=52_428_800)
    CRAWL_MAX_REDIRECTS: int = Field(default=5, ge=0, le=10)
    CRAWL_DOMAIN_DELAY_SECONDS: float = Field(default=0.5, ge=0.0, le=30.0)
    CRAWL_RESPECT_ROBOTS: bool = True
    CRAWL_ALLOW_PRIVATE_NETWORKS: bool = False
    CRAWL_USER_AGENT: str = "WebMindAI-Crawler/2.0 (+https://github.com/prathham-k21/webmind-ai)"

    # Structure-aware chunking
    CHUNK_SIZE_TOKENS: int = Field(default=350, ge=50, le=4096)
    CHUNK_OVERLAP_TOKENS: int = Field(default=50, ge=0, le=1024)

    # S3-compatible object storage (MinIO locally)
    S3_ENDPOINT_URL: str | None = None
    S3_ACCESS_KEY: str | None = None
    S3_SECRET_KEY: str | None = None
    S3_BUCKET_NAME: str = "webmind-raw-snapshots"
    S3_REGION: str = "us-east-1"

    # Outbox processing
    OUTBOX_BATCH_SIZE: int = Field(default=50, ge=1, le=500)
    OUTBOX_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    OUTBOX_PROCESSING_TIMEOUT_SECONDS: int = Field(default=300, ge=30, le=3600)

    @property
    def resolved_celery_broker_url(self) -> str:
        """Return configured Celery broker URL, defaulting to REDIS_URL."""
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @property
    def resolved_celery_result_backend(self) -> str:
        """Return configured Celery result backend, defaulting to REDIS_URL."""
        return self.CELERY_RESULT_BACKEND or self.REDIS_URL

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

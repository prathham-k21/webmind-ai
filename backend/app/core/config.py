"""Environment-driven application configuration with Pydantic validation."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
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

    # M4.1 Retrieval foundation configuration
    RETRIEVAL_DENSE_TOP_K: int = Field(default=20, ge=1, le=200)
    RETRIEVAL_SPARSE_TOP_K: int = Field(default=20, ge=1, le=200)
    BM25_K1: float = Field(default=1.5, ge=0.1, le=5.0)
    BM25_B: float = Field(default=0.75, ge=0.0, le=1.0)

    # M4.2 Hybrid retrieval fusion (RRF) configuration
    RETRIEVAL_RRF_K: int = Field(default=60, ge=1, le=1000)
    RETRIEVAL_DENSE_WEIGHT: float = Field(default=1.0, ge=0.0, le=100.0)
    RETRIEVAL_SPARSE_WEIGHT: float = Field(default=1.0, ge=0.0, le=100.0)
    RETRIEVAL_RERANK_CANDIDATE_LIMIT: int = Field(default=20, ge=1, le=200)

    # M4.3 Local Cross-Encoder reranking configuration (optional; disabled by default)
    RERANKER_ENABLED: bool = False
    RERANKER_DEVICE: Literal["auto", "cpu", "cuda"] = "auto"
    RERANKER_BATCH_SIZE: int = Field(default=16, ge=1, le=256)
    RERANKER_TOP_K: int = Field(default=5, ge=1, le=100)
    RERANKER_FALLBACK_ON_ERROR: bool = True

    # M4.4 Grounded RAG generation & citation validation configuration
    RAG_MAX_CONTEXT_PASSAGES: int = Field(default=5, ge=1, le=20)
    RAG_MAX_CONTEXT_CHARS: int = Field(default=6000, ge=500, le=32000)
    RAG_MIN_TOP_RRF_SCORE: float | None = Field(default=None, ge=0.0, le=10.0)
    RAG_INSUFFICIENT_EVIDENCE_ENABLED: bool = True

    # M4.5 / Post-M6 Follow-up conversation context & request limits
    RAG_MAX_HISTORY_TURNS: int = Field(default=6, ge=1, le=20)
    RAG_MAX_HISTORY_CHARS: int = Field(default=1600, ge=200, le=8000)
    ASK_RATE_LIMIT_PER_MINUTE: int = Field(default=60, ge=1, le=600)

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

    # PDF discovery, bounded download, and text extraction (M4.6)
    PDF_DOWNLOAD_ENABLED: bool = True
    PDF_MAX_DOWNLOAD_BYTES: int = Field(default=20_971_520, ge=1024, le=104_857_600)
    PDF_DOWNLOAD_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0.0, le=300.0)
    PDF_MAX_PAGES: int = Field(default=200, ge=1, le=2000)
    PDF_MAX_EXTRACTED_CHARS: int = Field(default=2_000_000, ge=1000, le=20_000_000)
    PDF_MAX_PER_CRAWL: int = Field(default=20, ge=0, le=200)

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

    @model_validator(mode="after")
    def validate_rrf_weights(self) -> "Settings":
        """Ensure at least one hybrid retrieval signal weight is strictly positive."""
        if self.RETRIEVAL_DENSE_WEIGHT + self.RETRIEVAL_SPARSE_WEIGHT <= 0.0:
            raise ValueError(
                "At least one of RETRIEVAL_DENSE_WEIGHT or RETRIEVAL_SPARSE_WEIGHT must be > 0."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings loaded from the environment."""
    return Settings()

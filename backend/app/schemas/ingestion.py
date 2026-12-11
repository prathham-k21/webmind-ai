"""Schemas for crawl jobs, document versions, chunks, and outbox monitoring."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class SourceCrawlRequest(BaseModel):
    """Optional parameters when triggering a crawl on a registered source."""

    crawl_mode: Literal["single", "domain"] = "single"
    max_depth: int = Field(default=1, ge=0, le=10)
    max_pages: int = Field(default=10, ge=1, le=500)


class CrawlJobCreate(SourceCrawlRequest):
    """Payload to enqueue an asynchronous crawl job for a DataSource."""

    source_id: uuid.UUID


class CrawlJobRead(BaseModel):
    """Persistent crawl job representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    project_id: uuid.UUID
    workspace_id: uuid.UUID
    requested_by: uuid.UUID | None
    celery_task_id: str | None
    crawl_mode: str
    max_depth: int
    max_pages: int
    status: str
    progress: int
    total_pages: int
    processed_pages: int
    failed_pages: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DocumentVersionRead(BaseModel):
    """Immutable document version metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    content_hash: str
    title: str | None
    content_type: str
    storage_key: str | None
    extraction_metadata: dict[str, Any]
    created_at: datetime


class DocumentChunkRead(BaseModel):
    """Structure-aware chunk metadata and text."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    document_version_id: uuid.UUID
    chunk_index: int
    text: str
    token_count: int
    content_hash: str
    chunk_metadata: dict[str, Any]
    vector_point_id: uuid.UUID | None
    created_at: datetime


class OutboxEventRead(BaseModel):
    """Transactional outbox record for PostgreSQL-to-Qdrant sync."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_type: str
    workspace_id: uuid.UUID
    project_id: uuid.UUID | None
    source_id: uuid.UUID | None
    document_id: uuid.UUID | None
    document_version_id: uuid.UUID | None
    status: str
    attempts: int
    max_attempts: int
    next_retry_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None

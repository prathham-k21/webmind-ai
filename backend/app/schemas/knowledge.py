"""DataSource and Document metadata schemas."""

from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field


class DataSourceCreate(BaseModel):
    """Payload for registering a URL data source in a project."""

    project_id: uuid.UUID
    url: str = Field(..., min_length=4, max_length=2048)


class DataSourceRead(BaseModel):
    """DataSource metadata representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    url: str
    canonical_url: str
    url_hash: str
    domain: str
    status: str
    created_at: datetime
    updated_at: datetime


class DocumentRead(BaseModel):
    """Document metadata representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_source_id: uuid.UUID
    project_id: uuid.UUID
    workspace_id: uuid.UUID
    canonical_url: str
    url_hash: str
    title: str | None
    content_hash: str | None
    active_version_id: uuid.UUID | None
    status: str
    last_crawled_at: datetime | None
    error_message: str | None
    active_content_type: str | None = None
    active_page_count: int | None = None
    active_extraction_status: str | None = None
    active_truncated_pages: bool = False
    created_at: datetime
    updated_at: datetime

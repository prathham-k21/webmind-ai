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
    domain: str
    status: str
    created_at: datetime
    updated_at: datetime


class DocumentRead(BaseModel):
    """Document metadata representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_source_id: uuid.UUID
    canonical_url: str
    title: str | None
    content_hash: str | None
    status: str
    created_at: datetime
    updated_at: datetime

"""Workspace and workspace membership schemas."""

from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceCreate(BaseModel):
    """Payload for creating a new workspace."""

    name: str = Field(..., min_length=1, max_length=120)


class WorkspaceUpdate(BaseModel):
    """Payload for updating a workspace."""

    name: str = Field(..., min_length=1, max_length=120)


class WorkspaceRead(BaseModel):
    """Workspace metadata returned to authorized members."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    owner_id: uuid.UUID
    role: str | None = None
    created_at: datetime
    updated_at: datetime

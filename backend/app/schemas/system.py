"""Schemas for health checks and M1 persistence probes."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    database: Literal["connected", "unavailable"]


class SystemProbeCreate(BaseModel):
    """Request payload to create an M1 persistence probe record."""

    label: str = Field(..., min_length=1, max_length=120)
    status: str = Field(default="ok", min_length=1, max_length=32)


class SystemProbeRead(BaseModel):
    """Response schema representing a persisted system probe record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    status: str
    created_at: datetime

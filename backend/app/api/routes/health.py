"""Health check and M1 persistence verification endpoints."""

import logging

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_qdrant_store
from app.core.config import Settings, get_settings
from app.db.session import check_database_connection, get_db
from app.llm.base import ProviderHealth
from app.llm.factory import create_llm_provider
from app.llm.hardware import HardwareProfile, detect_hardware
from app.models.system_probe import SystemProbe
from app.schemas.system import HealthResponse, SystemProbeCreate, SystemProbeRead
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.health")

health_router = APIRouter(tags=["health"])
system_router = APIRouter(prefix="/system", tags=["system"])


@health_router.get("/health", response_model=HealthResponse, summary="Service and database health check")
def health_check(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Return service metadata and live database connectivity status."""
    try:
        check_database_connection(db)
        db_status = "connected"
        app_status = "ok"
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        db_status = "unavailable"
        app_status = "degraded"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status=app_status,
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        database=db_status,
    )


@system_router.post(
    "/probes",
    response_model=SystemProbeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an M1 persistence verification probe",
)
def create_system_probe(
    payload: SystemProbeCreate,
    db: Session = Depends(get_db),
) -> SystemProbeRead:
    """Insert a persistence probe row into PostgreSQL."""
    probe = SystemProbe(label=payload.label, status=payload.status)
    db.add(probe)
    db.commit()
    db.refresh(probe)
    return SystemProbeRead.model_validate(probe)


@system_router.get(
    "/probes",
    response_model=list[SystemProbeRead],
    summary="List M1 persistence verification probes",
)
def list_system_probes(
    limit: int = 20,
    db: Session = Depends(get_db),
) -> list[SystemProbeRead]:
    """Return recent persistence probe records ordered newest first."""
    bounded_limit = max(1, min(limit, 100))
    rows = db.scalars(
        select(SystemProbe).order_by(SystemProbe.id.desc()).limit(bounded_limit)
    ).all()
    return [SystemProbeRead.model_validate(row) for row in rows]


@system_router.get(
    "/llm-health",
    response_model=ProviderHealth,
    summary="Check configured local/free LLM provider health",
)
def llm_health_check(settings: Settings = Depends(get_settings)) -> ProviderHealth:
    """Inspect configured LLM provider reachability and model availability."""
    provider = create_llm_provider(settings)
    return provider.health_check()


@system_router.get(
    "/hardware",
    response_model=HardwareProfile,
    summary="Inspect detected CPU/CUDA hardware profile",
)
def hardware_profile() -> HardwareProfile:
    """Return compute capability detection with safe CPU fallback."""
    return detect_hardware()


@system_router.get(
    "/qdrant-health",
    summary="Check persistent Qdrant vector store health",
)
def qdrant_health_check(
    qdrant: QdrantStore = Depends(get_qdrant_store),
) -> dict[str, object]:
    """Inspect persistent Qdrant connectivity and configured embedding metadata."""
    return qdrant.health_check()

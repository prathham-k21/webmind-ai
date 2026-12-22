"""Health check and M1 persistence verification endpoints."""

import logging
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import (
    ADMIN_ROLES,
    get_current_user,
    get_optional_object_storage,
    get_qdrant_store,
    get_workspace_with_member,
)
from app.core.config import Settings, get_settings
from app.db.session import check_database_connection, get_db
from app.embeddings.sentence_transformers_provider import create_embedding_provider
from app.llm.base import ProviderHealth
from app.llm.factory import create_llm_provider
from app.llm.hardware import HardwareProfile, detect_hardware
from app.models.ingestion import OutboxStatus, VectorCleanupOutbox
from app.models.system_probe import SystemProbe
from app.models.user import User
from app.models.workspace import WorkspaceMember, WorkspaceRole
from app.schemas.ingestion import OutboxEventRead
from app.schemas.system import HealthResponse, SystemProbeCreate, SystemProbeRead
from app.services.outbox_service import reconcile_pending_outbox
from app.storage.s3 import ObjectStorageError, create_object_storage
from app.vector_store.qdrant_store import QdrantStore
from app.workers.celery_app import check_celery_worker_health, check_redis_health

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


@system_router.get(
    "/redis-health",
    summary="Check Redis broker connectivity",
)
def redis_health_check(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """Ping Redis broker configured for Celery."""
    return check_redis_health(settings.REDIS_URL)


@system_router.get(
    "/worker-health",
    summary="Check Celery worker availability",
)
def worker_health_check() -> dict[str, object]:
    """Inspect active Celery background worker availability."""
    return check_celery_worker_health()


@system_router.get(
    "/storage-health",
    summary="Check S3-compatible raw snapshot object storage health",
)
def storage_health_check(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """Inspect MinIO / S3-compatible bucket readiness."""
    try:
        storage = create_object_storage(settings)
    except ObjectStorageError as exc:
        return {"status": "not_configured", "detail": exc.message}
    return storage.health_check()


@system_router.get(
    "/ingestion-health",
    summary="Check overall asynchronous ingestion pipeline health",
)
def ingestion_health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    qdrant: QdrantStore = Depends(get_qdrant_store),
) -> dict[str, object]:
    """Aggregate PostgreSQL, Redis, Celery worker, Qdrant, Storage, and Embedding readiness."""
    try:
        check_database_connection(db)
        db_status = "ok"
    except SQLAlchemyError:
        db_status = "unavailable"

    redis_info = check_redis_health(settings.REDIS_URL)
    worker_info = check_celery_worker_health()
    qdrant_info = qdrant.health_check()
    storage_info = storage_health_check(settings)
    embed_info = create_embedding_provider(settings).health_check()

    overall_ok = (
        db_status == "ok"
        and redis_info.get("status") == "ok"
        and qdrant_info.get("status") == "ok"
        and storage_info.get("status") == "ok"
    )
    return {
        "status": "ok" if overall_ok else "degraded",
        "database": db_status,
        "redis": redis_info,
        "worker": worker_info,
        "qdrant": qdrant_info,
        "storage": storage_info,
        "embeddings": embed_info,
    }


@system_router.get(
    "/outbox",
    response_model=list[OutboxEventRead],
    summary="List workspace-scoped PostgreSQL-to-Qdrant outbox events",
)
def list_outbox_events(
    workspace_id: uuid.UUID | None = Query(default=None),
    outbox_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[OutboxEventRead]:
    """List pending/failed/completed outbox events scoped by workspace membership."""
    if workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        stmt = select(VectorCleanupOutbox).where(
            VectorCleanupOutbox.workspace_id == workspace_id
        )
    else:
        stmt = (
            select(VectorCleanupOutbox)
            .join(
                WorkspaceMember,
                WorkspaceMember.workspace_id == VectorCleanupOutbox.workspace_id,
            )
            .where(WorkspaceMember.user_id == current_user.id)
        )

    if outbox_status is not None:
        stmt = stmt.where(VectorCleanupOutbox.status == outbox_status)

    rows = db.scalars(
        stmt.order_by(VectorCleanupOutbox.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return [OutboxEventRead.model_validate(row) for row in rows]


@system_router.post(
    "/outbox/reconcile",
    summary="Reconcile pending or failed outbox events for a workspace",
)
def reconcile_workspace_outbox(
    workspace_id: uuid.UUID = Query(...),
    include_failed: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    qdrant: QdrantStore = Depends(get_qdrant_store),
    storage=Depends(get_optional_object_storage),
) -> dict[str, int]:
    """Retry pending/failed outbox sync events for an authorized workspace admin/owner."""
    get_workspace_with_member(
        workspace_id=workspace_id,
        db=db,
        user=current_user,
        allowed_roles=ADMIN_ROLES,
    )
    has_upserts = (
        db.scalar(
            select(VectorCleanupOutbox.id)
            .where(
                VectorCleanupOutbox.workspace_id == workspace_id,
                VectorCleanupOutbox.operation_type == "upsert",
                VectorCleanupOutbox.status.in_(
                    [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]
                ),
            )
            .limit(1)
        )
        is not None
    )
    embedder = create_embedding_provider(settings) if has_upserts else None
    result = reconcile_pending_outbox(
        db,
        qdrant=qdrant,
        embedder=embedder,
        storage=storage,
        limit=settings.OUTBOX_BATCH_SIZE,
        workspace_id=workspace_id,
        include_failed=include_failed,
        stale_processing_seconds=settings.OUTBOX_PROCESSING_TIMEOUT_SECONDS,
    )
    db.commit()
    return result

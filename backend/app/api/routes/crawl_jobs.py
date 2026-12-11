"""Asynchronous crawl job creation, listing, inspection, and cancellation routes."""

from collections.abc import Callable
from datetime import UTC, datetime
import logging
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    WRITE_ROLES,
    get_crawl_job_with_member,
    get_current_user,
    get_project_with_member,
    get_source_with_member,
    get_workspace_with_member,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.db.session import get_db
from app.ingestion.crawler_policy import validate_safe_url
from app.models.ingestion import CrawlJob, CrawlJobStatus
from app.models.knowledge import DataSource
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.ingestion import CrawlJobCreate, CrawlJobRead
from app.workers.celery_app import celery_app
from app.workers.crawl_tasks import run_crawl_job_task

logger = logging.getLogger("webmind.api.crawl_jobs")

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])

ACTIVE_CRAWL_STATUSES = (
    CrawlJobStatus.PENDING.value,
    CrawlJobStatus.QUEUED.value,
    CrawlJobStatus.CRAWLING.value,
    CrawlJobStatus.PROCESSING.value,
    CrawlJobStatus.INDEXING.value,
)
TERMINAL_CRAWL_STATUSES = {
    CrawlJobStatus.COMPLETED.value,
    CrawlJobStatus.FAILED.value,
    CrawlJobStatus.CANCELLED.value,
}


def get_crawl_dispatcher() -> Callable[[uuid.UUID], str]:
    """Return callable dispatching a CrawlJob ID to Celery and returning task_id."""

    def _dispatch(job_id: uuid.UUID) -> str:
        task_id = f"crawl-{job_id}"
        run_crawl_job_task.apply_async(args=[str(job_id)], task_id=task_id)
        return task_id

    return _dispatch


def enqueue_crawl_job_for_source(
    *,
    db: Session,
    source: DataSource,
    project: Project,
    user: User,
    crawl_mode: str,
    max_depth: int,
    max_pages: int,
    settings: Settings,
    dispatch_fn: Callable[[uuid.UUID], str],
) -> CrawlJob:
    """Validate SSRF safety, prevent concurrent duplicate jobs, persist, and dispatch."""
    validate_safe_url(
        source.url,
        allow_private_networks=settings.CRAWL_ALLOW_PRIVATE_NETWORKS,
    )

    active_job = db.scalar(
        select(CrawlJob).where(
            CrawlJob.source_id == source.id,
            CrawlJob.status.in_(ACTIVE_CRAWL_STATUSES),
        )
    )
    if active_job is not None:
        raise AppError(
            "An active crawl job is already running or queued for this source.",
            code="crawl_job_already_active",
            status_code=status.HTTP_409_CONFLICT,
            details={"active_job_id": str(active_job.id)},
        )

    job = CrawlJob(
        source_id=source.id,
        project_id=project.id,
        workspace_id=project.workspace_id,
        requested_by=user.id,
        crawl_mode=crawl_mode,
        max_depth=min(max_depth, settings.CRAWL_MAX_DEPTH),
        max_pages=min(max_pages, settings.CRAWL_MAX_PAGES),
        status=CrawlJobStatus.QUEUED.value,
        progress=0,
    )
    db.add(job)
    db.flush()
    job.celery_task_id = f"crawl-{job.id}"
    source.status = "queued"
    db.commit()
    db.refresh(job)

    try:
        task_id = dispatch_fn(job.id)
        if task_id and task_id != job.celery_task_id:
            job.celery_task_id = task_id
            db.commit()
            db.refresh(job)
    except Exception as exc:
        logger.exception("Failed to enqueue Celery crawl task", extra={"job_id": str(job.id)})
        job.status = CrawlJobStatus.FAILED.value
        job.error_message = f"Failed to enqueue crawl task: {exc}"
        job.completed_at = datetime.now(UTC)
        source.status = "failed"
        db.commit()
        raise AppError(
            "Task broker unavailable; crawl job could not be queued.",
            code="crawl_dispatch_failed",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc

    return job


@router.post(
    "",
    response_model=CrawlJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a source for asynchronous crawling",
)
def create_crawl_job(
    payload: CrawlJobCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    dispatch_fn: Callable[[uuid.UUID], str] = Depends(get_crawl_dispatcher),
) -> CrawlJobRead:
    """Create a persistent CrawlJob and dispatch it asynchronously."""
    source, project, _ = get_source_with_member(
        source_id=payload.source_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    job = enqueue_crawl_job_for_source(
        db=db,
        source=source,
        project=project,
        user=current_user,
        crawl_mode=payload.crawl_mode,
        max_depth=payload.max_depth,
        max_pages=payload.max_pages,
        settings=settings,
        dispatch_fn=dispatch_fn,
    )
    return CrawlJobRead.model_validate(job)


@router.get("", response_model=list[CrawlJobRead], summary="List accessible crawl jobs")
def list_crawl_jobs(
    workspace_id: uuid.UUID | None = Query(default=None),
    project_id: uuid.UUID | None = Query(default=None),
    source_id: uuid.UUID | None = Query(default=None),
    job_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[CrawlJobRead]:
    """List crawl jobs with workspace isolation and pagination."""
    if source_id is not None:
        get_source_with_member(source_id=source_id, db=db, user=current_user)
        stmt = select(CrawlJob).where(CrawlJob.source_id == source_id)
    elif project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        stmt = select(CrawlJob).where(CrawlJob.project_id == project_id)
    elif workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        stmt = select(CrawlJob).where(CrawlJob.workspace_id == workspace_id)
    else:
        stmt = (
            select(CrawlJob)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == CrawlJob.workspace_id)
            .where(WorkspaceMember.user_id == current_user.id)
        )

    if job_status is not None:
        stmt = stmt.where(CrawlJob.status == job_status)

    rows = db.scalars(
        stmt.order_by(CrawlJob.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return [CrawlJobRead.model_validate(row) for row in rows]


@router.get("/{job_id}", response_model=CrawlJobRead, summary="Get crawl job status by ID")
def get_crawl_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CrawlJobRead:
    """Return crawl job status and progress if user belongs to its workspace."""
    job, _ = get_crawl_job_with_member(job_id=job_id, db=db, user=current_user)
    return CrawlJobRead.model_validate(job)


@router.post(
    "/{job_id}/cancel",
    response_model=CrawlJobRead,
    summary="Cancel an active or queued crawl job",
)
def cancel_crawl_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CrawlJobRead:
    """Mark a crawl job cancelled and best-effort revoke its Celery task."""
    job, _ = get_crawl_job_with_member(
        job_id=job_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    if job.status in TERMINAL_CRAWL_STATUSES:
        raise AppError(
            f"Cannot cancel crawl job in terminal status '{job.status}'.",
            code="crawl_job_already_terminal",
            status_code=status.HTTP_409_CONFLICT,
        )

    job.status = CrawlJobStatus.CANCELLED.value
    job.completed_at = datetime.now(UTC)
    db.commit()
    db.refresh(job)

    if job.celery_task_id:
        try:
            celery_app.control.revoke(job.celery_task_id, terminate=False)
        except Exception as exc:
            logger.warning(
                "Failed to revoke Celery task on cancel",
                extra={"job_id": str(job.id), "error": str(exc)},
            )

    return CrawlJobRead.model_validate(job)

"""Knowledge base DataSource registration and management endpoints."""

import logging
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    WRITE_ROLES,
    get_current_user,
    get_project_with_member,
    get_qdrant_store,
    get_source_with_member,
    get_workspace_with_member,
)
from app.core.exceptions import AppError
from app.db.session import get_db
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.knowledge import DataSourceCreate, DataSourceRead
from app.services.url_utils import normalize_and_validate_url
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.sources")

router = APIRouter(prefix="/sources", tags=["sources"])


@router.post(
    "",
    response_model=DataSourceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a website URL data source in a project",
)
def create_source(
    payload: DataSourceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DataSourceRead:
    """Validate and register a DataSource and its initial Document metadata record."""
    get_project_with_member(
        project_id=payload.project_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )

    clean_url, canonical_url, domain = normalize_and_validate_url(payload.url)

    existing = db.scalar(
        select(DataSource).where(
            DataSource.project_id == payload.project_id,
            DataSource.canonical_url == canonical_url,
        )
    )
    if existing is not None:
        raise AppError(
            "This URL is already registered in the selected project.",
            code="duplicate_data_source",
            status_code=status.HTTP_409_CONFLICT,
        )

    source = DataSource(
        project_id=payload.project_id,
        url=clean_url,
        canonical_url=canonical_url,
        domain=domain,
        status="pending",
    )
    db.add(source)
    db.flush()

    initial_document = Document(
        data_source_id=source.id,
        canonical_url=canonical_url,
        title=None,
        content_hash=None,
        status="registered",
    )
    db.add(initial_document)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            "This URL is already registered in the selected project.",
            code="duplicate_data_source",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    db.refresh(source)
    return DataSourceRead.model_validate(source)


@router.get("", response_model=list[DataSourceRead], summary="List accessible data sources")
def list_sources(
    project_id: uuid.UUID | None = Query(default=None),
    workspace_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DataSourceRead]:
    """List data sources filtered by project or workspace, strictly scoped by membership."""
    if project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        rows = db.scalars(
            select(DataSource)
            .where(DataSource.project_id == project_id)
            .order_by(DataSource.created_at.desc())
        ).all()
        return [DataSourceRead.model_validate(row) for row in rows]

    if workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        rows = db.scalars(
            select(DataSource)
            .join(Project, Project.id == DataSource.project_id)
            .where(Project.workspace_id == workspace_id)
            .order_by(DataSource.created_at.desc())
        ).all()
        return [DataSourceRead.model_validate(row) for row in rows]

    rows = db.scalars(
        select(DataSource)
        .join(Project, Project.id == DataSource.project_id)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Project.workspace_id)
        .where(WorkspaceMember.user_id == current_user.id)
        .order_by(DataSource.created_at.desc())
    ).all()
    return [DataSourceRead.model_validate(row) for row in rows]


@router.get("/{source_id}", response_model=DataSourceRead, summary="Get data source by ID")
def get_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DataSourceRead:
    """Return a single DataSource if the user belongs to its workspace."""
    source, _, _ = get_source_with_member(source_id=source_id, db=db, user=current_user)
    return DataSourceRead.model_validate(source)


@router.delete(
    "/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a data source",
)
def delete_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    qdrant: QdrantStore = Depends(get_qdrant_store),
) -> Response:
    """Delete a DataSource (write role required) and remove any scoped Qdrant vectors."""
    source, project, _ = get_source_with_member(
        source_id=source_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    workspace_id = project.workspace_id
    db.delete(source)
    db.commit()

    try:
        qdrant.delete_by_filter(workspace_id=workspace_id, source_id=source_id)
    except Exception as exc:
        logger.warning(
            "Qdrant cleanup failed during source deletion",
            extra={"source_id": str(source_id), "error": str(exc)},
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""Project CRUD endpoints scoped strictly to authorized workspaces."""

import logging
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    ADMIN_ROLES,
    WRITE_ROLES,
    get_current_user,
    get_optional_object_storage,
    get_project_with_member,
    get_qdrant_store,
    get_workspace_with_member,
)
from app.db.session import get_db
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.services.outbox_service import (
    collect_snapshot_keys_for_scope,
    enqueue_delete_outbox_event,
    process_outbox_event,
)
from app.storage.base import ObjectStorage
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.projects")

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project inside a workspace",
)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectRead:
    """Create a project after verifying write permission in the target workspace."""
    get_workspace_with_member(
        workspace_id=payload.workspace_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    project = Project(
        workspace_id=payload.workspace_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectRead.model_validate(project)


@router.get("", response_model=list[ProjectRead], summary="List accessible projects")
def list_projects(
    workspace_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ProjectRead]:
    """List projects in a specific workspace or across all workspaces user belongs to."""
    if workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        rows = db.scalars(
            select(Project)
            .where(Project.workspace_id == workspace_id)
            .order_by(Project.created_at.desc())
        ).all()
        return [ProjectRead.model_validate(row) for row in rows]

    rows = db.scalars(
        select(Project)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Project.workspace_id)
        .where(WorkspaceMember.user_id == current_user.id)
        .order_by(Project.created_at.desc())
    ).all()
    return [ProjectRead.model_validate(row) for row in rows]


@router.get("/{project_id}", response_model=ProjectRead, summary="Get project by ID")
def get_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectRead:
    """Return project metadata if user belongs to its workspace."""
    project, _ = get_project_with_member(project_id=project_id, db=db, user=current_user)
    return ProjectRead.model_validate(project)


@router.patch("/{project_id}", response_model=ProjectRead, summary="Update project metadata")
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectRead:
    """Update a project (owner, admin, or editor role required)."""
    project, _ = get_project_with_member(
        project_id=project_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    if payload.name is not None:
        project.name = payload.name.strip()
    if payload.description is not None:
        project.description = payload.description.strip()

    db.commit()
    db.refresh(project)
    return ProjectRead.model_validate(project)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
)
def delete_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    qdrant: QdrantStore = Depends(get_qdrant_store),
    storage: ObjectStorage | None = Depends(get_optional_object_storage),
) -> Response:
    """Delete a project (owner or admin role required) and enqueue/process vector + snapshot cleanup."""
    project, _ = get_project_with_member(
        project_id=project_id,
        db=db,
        user=current_user,
        allowed_roles=ADMIN_ROLES,
    )
    workspace_id = project.workspace_id
    storage_keys = collect_snapshot_keys_for_scope(
        db,
        workspace_id=workspace_id,
        project_id=project_id,
    )
    outbox = enqueue_delete_outbox_event(
        db,
        workspace_id=workspace_id,
        project_id=project_id,
        storage_keys=storage_keys,
        scope="project_delete",
    )
    db.delete(project)
    db.commit()

    process_outbox_event(db, outbox.id, qdrant=qdrant, storage=storage)
    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)

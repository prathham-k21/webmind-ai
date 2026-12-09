"""Workspace CRUD endpoints with ownership, membership, and role authorization."""

import logging
import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    ADMIN_ROLES,
    get_current_user,
    get_qdrant_store,
    get_workspace_with_member,
)
from app.db.session import get_db
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.schemas.workspace import WorkspaceCreate, WorkspaceRead, WorkspaceUpdate
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.workspaces")

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _to_workspace_read(workspace: Workspace, role: str) -> WorkspaceRead:
    return WorkspaceRead(
        id=workspace.id,
        name=workspace.name,
        owner_id=workspace.owner_id,
        role=role,
        created_at=workspace.created_at,
        updated_at=workspace.updated_at,
    )


@router.post(
    "",
    response_model=WorkspaceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new workspace",
)
def create_workspace(
    payload: WorkspaceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkspaceRead:
    """Create a workspace and assign the creator as owner member atomically."""
    workspace = Workspace(name=payload.name.strip(), owner_id=current_user.id)
    db.add(workspace)
    db.flush()

    membership = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=current_user.id,
        role=WorkspaceRole.OWNER.value,
    )
    db.add(membership)
    db.commit()
    db.refresh(workspace)
    return _to_workspace_read(workspace, membership.role)


@router.get("", response_model=list[WorkspaceRead], summary="List user's workspaces")
def list_workspaces(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[WorkspaceRead]:
    """Return workspaces where the authenticated user holds membership."""
    rows = db.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == current_user.id)
        .order_by(Workspace.created_at.desc())
    ).all()
    return [_to_workspace_read(ws, role) for ws, role in rows]


@router.get(
    "/{workspace_id}",
    response_model=WorkspaceRead,
    summary="Get workspace by ID",
)
def get_workspace(
    workspace_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkspaceRead:
    """Retrieve a workspace if the user is a member."""
    workspace, member = get_workspace_with_member(
        workspace_id=workspace_id, db=db, user=current_user
    )
    return _to_workspace_read(workspace, member.role)


@router.patch(
    "/{workspace_id}",
    response_model=WorkspaceRead,
    summary="Update workspace metadata",
)
def update_workspace(
    workspace_id: uuid.UUID,
    payload: WorkspaceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkspaceRead:
    """Update workspace name (owner or admin role required)."""
    workspace, member = get_workspace_with_member(
        workspace_id=workspace_id,
        db=db,
        user=current_user,
        allowed_roles=ADMIN_ROLES,
    )
    workspace.name = payload.name.strip()
    db.commit()
    db.refresh(workspace)
    return _to_workspace_read(workspace, member.role)


@router.delete(
    "/{workspace_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a workspace",
)
def delete_workspace(
    workspace_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    qdrant: QdrantStore = Depends(get_qdrant_store),
) -> Response:
    """Delete a workspace (owner role required) and clean up scoped Qdrant vectors."""
    workspace, _ = get_workspace_with_member(
        workspace_id=workspace_id,
        db=db,
        user=current_user,
        allowed_roles={WorkspaceRole.OWNER},
    )
    db.delete(workspace)
    db.commit()

    try:
        qdrant.delete_by_filter(workspace_id=workspace_id)
    except Exception as exc:
        logger.warning(
            "Qdrant cleanup failed during workspace deletion",
            extra={"workspace_id": str(workspace_id), "error": str(exc)},
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)

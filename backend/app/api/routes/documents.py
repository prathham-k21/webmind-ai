"""Knowledge base Document metadata retrieval endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_document_with_member,
    get_project_with_member,
    get_source_with_member,
    get_workspace_with_member,
)
from app.db.session import get_db
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.knowledge import DocumentRead

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("", response_model=list[DocumentRead], summary="List accessible document metadata")
def list_documents(
    source_id: uuid.UUID | None = Query(default=None),
    project_id: uuid.UUID | None = Query(default=None),
    workspace_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DocumentRead]:
    """List documents filtered by source, project, or workspace with tenant isolation."""
    if source_id is not None:
        get_source_with_member(source_id=source_id, db=db, user=current_user)
        rows = db.scalars(
            select(Document)
            .where(Document.data_source_id == source_id)
            .order_by(Document.created_at.desc())
        ).all()
        return [DocumentRead.model_validate(row) for row in rows]

    if project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        rows = db.scalars(
            select(Document)
            .join(DataSource, DataSource.id == Document.data_source_id)
            .where(DataSource.project_id == project_id)
            .order_by(Document.created_at.desc())
        ).all()
        return [DocumentRead.model_validate(row) for row in rows]

    if workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        rows = db.scalars(
            select(Document)
            .join(DataSource, DataSource.id == Document.data_source_id)
            .join(Project, Project.id == DataSource.project_id)
            .where(Project.workspace_id == workspace_id)
            .order_by(Document.created_at.desc())
        ).all()
        return [DocumentRead.model_validate(row) for row in rows]

    rows = db.scalars(
        select(Document)
        .join(DataSource, DataSource.id == Document.data_source_id)
        .join(Project, Project.id == DataSource.project_id)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Project.workspace_id)
        .where(WorkspaceMember.user_id == current_user.id)
        .order_by(Document.created_at.desc())
    ).all()
    return [DocumentRead.model_validate(row) for row in rows]


@router.get("/{document_id}", response_model=DocumentRead, summary="Get document metadata by ID")
def get_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DocumentRead:
    """Retrieve a single Document metadata record if authorized."""
    document, _, _, _ = get_document_with_member(
        document_id=document_id, db=db, user=current_user
    )
    return DocumentRead.model_validate(document)

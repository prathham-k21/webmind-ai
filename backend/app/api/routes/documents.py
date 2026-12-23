"""Knowledge base Document metadata, version, and chunk retrieval endpoints."""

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
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.ingestion import DocumentChunkRead, DocumentVersionRead
from app.schemas.knowledge import DocumentRead

router = APIRouter(prefix="/documents", tags=["documents"])


def _serialize_documents_with_active_metadata(
    db: Session, rows: list[Document]
) -> list[DocumentRead]:
    """Attach active DocumentVersion content_type and PDF page_count without N+1 queries."""
    active_ids = [row.active_version_id for row in rows if row.active_version_id is not None]
    versions_by_id: dict[uuid.UUID, DocumentVersion] = {}
    if active_ids:
        versions = db.scalars(
            select(DocumentVersion).where(DocumentVersion.id.in_(active_ids))
        ).all()
        versions_by_id = {ver.id: ver for ver in versions}

    items: list[DocumentRead] = []
    for row in rows:
        item = DocumentRead.model_validate(row)
        ver = versions_by_id.get(row.active_version_id) if row.active_version_id else None
        if ver is not None:
            meta = ver.extraction_metadata if isinstance(ver.extraction_metadata, dict) else {}
            raw_pages = meta.get("page_count")
            page_count = (
                raw_pages
                if isinstance(raw_pages, int) and not isinstance(raw_pages, bool) and raw_pages > 0
                else None
            )
            raw_ext_status = meta.get("extraction_status")
            item = item.model_copy(
                update={
                    "active_content_type": ver.content_type,
                    "active_page_count": page_count,
                    "active_extraction_status": (
                        str(raw_ext_status) if raw_ext_status is not None else None
                    ),
                    "active_truncated_pages": bool(meta.get("truncated_pages")),
                }
            )
        items.append(item)
    return items


@router.get("", response_model=list[DocumentRead], summary="List accessible document metadata")
def list_documents(
    source_id: uuid.UUID | None = Query(default=None),
    project_id: uuid.UUID | None = Query(default=None),
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DocumentRead]:
    """List documents filtered by source, project, or workspace with tenant isolation."""
    if source_id is not None:
        get_source_with_member(source_id=source_id, db=db, user=current_user)
        stmt = select(Document).where(Document.data_source_id == source_id)
    elif project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        stmt = select(Document).where(Document.project_id == project_id)
    elif workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        stmt = select(Document).where(Document.workspace_id == workspace_id)
    else:
        stmt = (
            select(Document)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Document.workspace_id)
            .where(WorkspaceMember.user_id == current_user.id)
        )

    rows = db.scalars(
        stmt.order_by(Document.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return _serialize_documents_with_active_metadata(db, list(rows))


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
    return _serialize_documents_with_active_metadata(db, [document])[0]


@router.get(
    "/{document_id}/versions",
    response_model=list[DocumentVersionRead],
    summary="List historical versions of a document",
)
def list_document_versions(
    document_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DocumentVersionRead]:
    """List immutable historical DocumentVersion snapshots newest first."""
    get_document_with_member(document_id=document_id, db=db, user=current_user)
    rows = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [DocumentVersionRead.model_validate(row) for row in rows]


@router.get(
    "/{document_id}/chunks",
    response_model=list[DocumentChunkRead],
    summary="List chunks for a document's active or specified version",
)
def list_document_chunks(
    document_id: uuid.UUID,
    version_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DocumentChunkRead]:
    """Return ordered chunks for the requested or active DocumentVersion."""
    document, _, _, _ = get_document_with_member(
        document_id=document_id, db=db, user=current_user
    )
    target_version_id = version_id or document.active_version_id
    if target_version_id is None:
        latest = db.scalar(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        target_version_id = latest.id if latest is not None else None

    if target_version_id is None:
        return []

    rows = db.scalars(
        select(DocumentChunk)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .where(
            DocumentVersion.document_id == document_id,
            DocumentChunk.document_version_id == target_version_id,
        )
        .order_by(DocumentChunk.chunk_index.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [DocumentChunkRead.model_validate(row) for row in rows]

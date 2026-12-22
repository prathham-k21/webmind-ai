"""Workspace scope validation and active-version chunk hydration."""

from collections.abc import Sequence
import logging
import uuid

from fastapi import status
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.retrieval.types import RetrievalScope, RetrievedPassage

logger = logging.getLogger("webmind.retrieval.hydration")


def validate_retrieval_scope(db: Session, scope: RetrievalScope) -> None:
    """Validate that optional project_id and source_ids belong to scope.workspace_id."""
    if not scope.workspace_id:
        raise AppError(
            "workspace_id is mandatory for retrieval.",
            code="missing_workspace_filter",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if scope.project_id is not None:
        project = db.scalar(select(Project).where(Project.id == scope.project_id))
        if project is None:
            raise AppError(
                "Project not found.",
                code="project_not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if project.workspace_id != scope.workspace_id:
            raise AppError(
                "Project does not belong to the requested workspace.",
                code="workspace_forbidden",
                status_code=status.HTTP_403_FORBIDDEN,
            )

    if scope.source_ids:
        rows = db.execute(
            select(DataSource.id, DataSource.project_id, Project.workspace_id)
            .join(Project, DataSource.project_id == Project.id)
            .where(DataSource.id.in_(scope.source_ids))
        ).all()
        found_by_id = {row.id: row for row in rows}
        for source_id in scope.source_ids:
            row = found_by_id.get(source_id)
            if row is None:
                raise AppError(
                    "One or more requested sources were not found.",
                    code="source_not_found",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if row.workspace_id != scope.workspace_id:
                raise AppError(
                    "Requested source does not belong to the workspace.",
                    code="workspace_forbidden",
                    status_code=status.HTTP_403_FORBIDDEN,
                )
            if scope.project_id is not None and row.project_id != scope.project_id:
                raise AppError(
                    "Requested source does not belong to the requested project.",
                    code="source_project_mismatch",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )


def active_scope_filters(scope: RetrievalScope) -> list[object]:
    """Return SQLAlchemy predicates enforcing workspace and active document version."""
    filters: list[object] = [
        Document.workspace_id == scope.workspace_id,
        DocumentChunk.document_version_id == Document.active_version_id,
    ]
    if scope.project_id is not None:
        filters.append(Document.project_id == scope.project_id)
    if scope.source_ids is not None:
        filters.append(Document.data_source_id.in_(scope.source_ids))
    return filters


def hydrate_active_chunks(
    db: Session,
    *,
    scope: RetrievalScope,
    chunk_scores: Sequence[tuple[uuid.UUID, float]],
    retriever: str,
    strict_scope: bool = True,
) -> list[RetrievedPassage]:
    """Hydrate ranked chunk IDs against PostgreSQL/SQLite enforcing active versions.

    Any candidate chunk whose version is no longer Document.active_version_id or
    falls outside the validated tenant/project/source scope is dropped.
    """
    if strict_scope:
        validate_retrieval_scope(db, scope)

    if scope.source_ids is not None and len(scope.source_ids) == 0:
        return []
    if not chunk_scores:
        return []

    deduped_scores: dict[uuid.UUID, float] = {}
    ordered_ids: list[uuid.UUID] = []
    for chunk_id, score in chunk_scores:
        if chunk_id not in deduped_scores:
            deduped_scores[chunk_id] = float(score)
            ordered_ids.append(chunk_id)

    stmt = (
        select(
            DocumentChunk,
            DocumentVersion.version_number,
            DocumentVersion.title.label("version_title"),
            Document.id.label("doc_id"),
            Document.data_source_id,
            Document.project_id,
            Document.workspace_id,
            Document.canonical_url,
            Document.title.label("doc_title"),
        )
        .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
        .join(Document, Document.active_version_id == DocumentChunk.document_version_id)
        .where(
            and_(
                DocumentChunk.id.in_(ordered_ids),
                *active_scope_filters(scope),
            )
        )
    )

    rows = db.execute(stmt).all()
    rows_by_chunk_id = {row.DocumentChunk.id: row for row in rows}

    dropped_count = len(ordered_ids) - len(rows_by_chunk_id)
    if dropped_count > 0:
        logger.debug(
            "Filtered stale or out-of-scope candidate chunks during hydration",
            extra={
                "retriever": retriever,
                "workspace_id": str(scope.workspace_id),
                "requested_count": len(ordered_ids),
                "hydrated_count": len(rows_by_chunk_id),
                "dropped_count": dropped_count,
            },
        )

    passages: list[RetrievedPassage] = []
    for chunk_id in ordered_ids:
        row = rows_by_chunk_id.get(chunk_id)
        if row is None:
            continue
        chunk: DocumentChunk = row.DocumentChunk
        metadata = dict(chunk.chunk_metadata or {})
        raw_heading = metadata.get("section_heading") or metadata.get("heading")
        section_heading = str(raw_heading) if raw_heading else None
        score = deduped_scores[chunk_id]

        passages.append(
            RetrievedPassage(
                chunk_id=chunk.id,
                document_id=row.doc_id,
                document_version_id=chunk.document_version_id,
                version_number=row.version_number,
                source_id=row.data_source_id,
                project_id=row.project_id,
                workspace_id=row.workspace_id,
                canonical_url=row.canonical_url,
                title=row.version_title or row.doc_title,
                section_heading=section_heading,
                chunk_index=chunk.chunk_index,
                text=chunk.text,
                token_count=chunk.token_count,
                content_hash=chunk.content_hash,
                chunk_metadata=metadata,
                score=score,
                dense_score=score if retriever == "dense" else None,
                sparse_score=score if retriever == "sparse" else None,
                bm25_score=score if retriever == "sparse" else None,
                retriever=retriever,
            )
        )
    return passages

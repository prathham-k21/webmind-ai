"""Transactional outbox processor and reconciliation for PostgreSQL-Qdrant sync."""

from datetime import UTC, datetime, timedelta
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.embeddings.base import EmbeddingProvider
from app.models.ingestion import (
    DocumentChunk,
    DocumentVersion,
    OutboxStatus,
    VectorCleanupOutbox,
)
from app.models.knowledge import Document
from app.storage.base import ObjectStorage
from app.vector_store.qdrant_store import QdrantStore, VectorChunkRecord

logger = logging.getLogger("webmind.services.outbox")


def _to_utc(dt: datetime) -> datetime:
    """Normalize naive or offset-aware datetimes into UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def collect_snapshot_keys_for_scope(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
) -> list[str]:
    """Collect distinct ObjectStorage keys belonging to resources about to be deleted."""
    stmt = (
        select(DocumentVersion.storage_key)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            Document.workspace_id == workspace_id,
            DocumentVersion.storage_key.is_not(None),
        )
    )
    if project_id is not None:
        stmt = stmt.where(Document.project_id == project_id)
    if source_id is not None:
        stmt = stmt.where(Document.data_source_id == source_id)
    keys = {str(row) for row in db.scalars(stmt).all() if row}
    return sorted(keys)


def enqueue_delete_outbox_event(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    document_version_id: uuid.UUID | None = None,
    storage_keys: list[str] | None = None,
    scope: str = "resource_delete",
    max_attempts: int = 5,
) -> VectorCleanupOutbox:
    """Create a pending Qdrant + snapshot delete event inside the PostgreSQL transaction."""
    event = VectorCleanupOutbox(
        operation_type="delete",
        workspace_id=workspace_id,
        project_id=project_id,
        source_id=source_id,
        document_id=document_id,
        document_version_id=document_version_id,
        payload={"scope": scope, "storage_keys": list(storage_keys or [])},
        status=OutboxStatus.PENDING.value,
        max_attempts=max_attempts,
    )
    db.add(event)
    db.flush()
    return event


def _execute_outbox_operation(
    db: Session,
    event: VectorCleanupOutbox,
    *,
    qdrant: QdrantStore,
    embedder: EmbeddingProvider | None,
    storage: ObjectStorage | None = None,
) -> None:
    if event.operation_type == "delete":
        qdrant.delete_by_filter(
            workspace_id=event.workspace_id,
            project_id=event.project_id,
            source_id=event.source_id,
            document_id=event.document_id,
            document_version_id=event.document_version_id,
        )
        storage_keys = event.payload.get("storage_keys") if isinstance(event.payload, dict) else None
        if storage is not None and isinstance(storage_keys, list):
            for key in storage_keys:
                if isinstance(key, str) and key:
                    storage.delete_object(key)
        return

    if event.operation_type == "upsert":
        if event.document_version_id is None or event.document_id is None:
            raise ValueError("Upsert outbox event missing document_id or document_version_id.")
        if embedder is None:
            raise RuntimeError("EmbeddingProvider is required to process upsert outbox events.")

        chunks = db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_version_id == event.document_version_id)
            .order_by(DocumentChunk.chunk_index.asc())
        ).all()

        doc = db.scalar(select(Document).where(Document.id == event.document_id))
        if doc is None:
            # Document was deleted after outbox creation; nothing to index.
            return

        if chunks:
            vectors = embedder.embed_texts([c.text for c in chunks])
            canonical_url = str(event.payload.get("canonical_url") or doc.canonical_url)
            records: list[VectorChunkRecord] = []
            for chunk, vector in zip(chunks, vectors, strict=True):
                chunk.vector_point_id = uuid.UUID(
                    QdrantStore.build_chunk_point_id(chunk.id, embedder.model_name)
                )
                records.append(
                    VectorChunkRecord(
                        workspace_id=event.workspace_id,
                        project_id=event.project_id or doc.project_id,
                        source_id=event.source_id or doc.data_source_id,
                        document_id=doc.id,
                        document_version_id=event.document_version_id,
                        chunk_id=chunk.id,
                        canonical_url=canonical_url,
                        chunk_index=chunk.chunk_index,
                        vector=vector,
                        text_preview=chunk.text[:300],
                    )
                )
            qdrant.upsert_chunks(records)

        if doc.active_version_id == event.document_version_id:
            doc.status = "indexed"
        return

    raise ValueError(f"Unsupported outbox operation_type '{event.operation_type}'.")


def process_outbox_event(
    db: Session,
    event_id: uuid.UUID,
    *,
    qdrant: QdrantStore,
    embedder: EmbeddingProvider | None = None,
    storage: ObjectStorage | None = None,
    include_failed: bool = False,
) -> VectorCleanupOutbox | None:
    """Claim and process one outbox event with row locking and bounded backoff retries."""
    event = db.scalar(
        select(VectorCleanupOutbox)
        .where(VectorCleanupOutbox.id == event_id)
        .with_for_update()
    )
    if event is None or event.status == OutboxStatus.COMPLETED.value:
        return event
    if event.status == OutboxStatus.PROCESSING.value:
        return event
    if event.status == OutboxStatus.FAILED.value:
        if not include_failed:
            return event
        event.attempts = 0
        event.status = OutboxStatus.PENDING.value

    now = datetime.now(UTC)
    event.status = OutboxStatus.PROCESSING.value
    db.flush()

    try:
        _execute_outbox_operation(db, event, qdrant=qdrant, embedder=embedder, storage=storage)
    except Exception as exc:
        event.attempts += 1
        event.last_error = str(exc)
        if event.attempts >= event.max_attempts:
            event.status = OutboxStatus.FAILED.value
            event.next_retry_at = None
            logger.error(
                "Outbox event permanently failed after max attempts",
                extra={"event_id": str(event.id), "attempts": event.attempts, "error": str(exc)},
            )
        else:
            backoff_seconds = min(300, (2 ** event.attempts) * 5)
            event.status = OutboxStatus.PENDING.value
            event.next_retry_at = now + timedelta(seconds=backoff_seconds)
            logger.warning(
                "Outbox event failed; scheduled retry",
                extra={
                    "event_id": str(event.id),
                    "attempts": event.attempts,
                    "backoff_seconds": backoff_seconds,
                    "error": str(exc),
                },
            )
        db.flush()
        return event

    event.status = OutboxStatus.COMPLETED.value
    event.last_error = None
    event.next_retry_at = None
    event.processed_at = now
    db.flush()
    return event


def reconcile_pending_outbox(
    db: Session,
    *,
    qdrant: QdrantStore,
    embedder: EmbeddingProvider | None = None,
    storage: ObjectStorage | None = None,
    limit: int = 50,
    workspace_id: uuid.UUID | None = None,
    include_failed: bool = False,
) -> dict[str, int]:
    """Reconcile due pending (and optionally failed) outbox events."""
    now = datetime.now(UTC)
    allowed_statuses = [OutboxStatus.PENDING.value]
    if include_failed:
        allowed_statuses.append(OutboxStatus.FAILED.value)

    stmt = (
        select(VectorCleanupOutbox)
        .where(VectorCleanupOutbox.status.in_(allowed_statuses))
        .order_by(VectorCleanupOutbox.created_at.asc())
        .limit(limit)
    )
    if workspace_id is not None:
        stmt = stmt.where(VectorCleanupOutbox.workspace_id == workspace_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    events = db.scalars(stmt).all()
    counts = {"processed": 0, "completed": 0, "retrying": 0, "failed": 0}

    for event in events:
        if (
            not include_failed
            and event.next_retry_at is not None
            and _to_utc(event.next_retry_at) > now
        ):
            continue

        counts["processed"] += 1
        updated = process_outbox_event(
            db,
            event.id,
            qdrant=qdrant,
            embedder=embedder,
            storage=storage,
            include_failed=include_failed,
        )
        if updated is None:
            continue
        if updated.status == OutboxStatus.COMPLETED.value:
            counts["completed"] += 1
        elif updated.status == OutboxStatus.FAILED.value:
            counts["failed"] += 1
        else:
            counts["retrying"] += 1

    return counts

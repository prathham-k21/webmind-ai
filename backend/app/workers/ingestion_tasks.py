"""Celery task helpers for post-crawl ingestion and outbox reconciliation."""

import uuid

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import session_scope
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformers_provider import create_embedding_provider
from app.services.outbox_service import reconcile_pending_outbox
from app.storage.base import ObjectStorage
from app.storage.s3 import create_object_storage
from app.vector_store.qdrant_store import QdrantStore, create_qdrant_store
from app.workers.celery_app import celery_app
from app.workers.vector_tasks import execute_outbox_event_by_id


@celery_app.task(name="webmind.ingestion.process_document_outbox")
def process_document_outbox_task(event_id: str) -> dict[str, str | None]:
    """Trigger immediate indexing for a newly created document outbox event."""
    status = execute_outbox_event_by_id(uuid.UUID(event_id))
    return {"event_id": event_id, "status": status}


def run_outbox_reconciliation(
    *,
    workspace_id: uuid.UUID | None = None,
    include_failed: bool = False,
    limit: int | None = None,
    session_factory: sessionmaker[Session] | None = None,
    qdrant: QdrantStore | None = None,
    embedder: EmbeddingProvider | None = None,
    storage: ObjectStorage | None = None,
) -> dict[str, int]:
    """Reconcile pending or failed outbox events inside an isolated session."""
    settings = get_settings()
    resolved_qdrant = qdrant or create_qdrant_store(settings)
    resolved_embedder = embedder or create_embedding_provider(settings)
    resolved_storage = storage
    if resolved_storage is None:
        try:
            resolved_storage = create_object_storage(settings)
        except Exception:
            resolved_storage = None

    with session_scope(session_factory) as db:
        return reconcile_pending_outbox(
            db,
            qdrant=resolved_qdrant,
            embedder=resolved_embedder,
            storage=resolved_storage,
            limit=limit or settings.OUTBOX_BATCH_SIZE,
            workspace_id=workspace_id,
            include_failed=include_failed,
            stale_processing_seconds=settings.OUTBOX_PROCESSING_TIMEOUT_SECONDS,
        )

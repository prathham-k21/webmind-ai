"""Celery tasks for indexing and outbox vector synchronization."""

import logging
import uuid

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import session_scope
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformers_provider import create_embedding_provider
from app.models.ingestion import OutboxStatus
from app.services.outbox_service import process_outbox_event
from app.storage.base import ObjectStorage
from app.storage.s3 import create_object_storage
from app.vector_store.qdrant_store import QdrantStore, create_qdrant_store
from app.workers.celery_app import celery_app

logger = logging.getLogger("webmind.workers.vector")


def execute_outbox_event_by_id(
    event_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session] | None = None,
    qdrant: QdrantStore | None = None,
    embedder: EmbeddingProvider | None = None,
    storage: ObjectStorage | None = None,
) -> str | None:
    """Process a single outbox event inside an isolated worker session."""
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
        updated = process_outbox_event(
            db,
            event_id,
            qdrant=resolved_qdrant,
            embedder=resolved_embedder,
            storage=resolved_storage,
        )
        return updated.status if updated is not None else None


@celery_app.task(
    name="webmind.vector.process_outbox_event",
    bind=True,
    max_retries=5,
)
def process_outbox_event_task(self, event_id: str) -> dict[str, str | None]:
    """Celery task executing a single PostgreSQL-to-Qdrant outbox operation."""
    parsed_id = uuid.UUID(event_id)
    result_status = execute_outbox_event_by_id(parsed_id)
    if result_status == OutboxStatus.PENDING.value:
        countdown = min(120, 2 ** max(1, self.request.retries) * 5)
        raise self.retry(
            exc=RuntimeError(f"Outbox event {event_id} scheduled for retry."),
            countdown=countdown,
        )
    return {"event_id": event_id, "status": result_status}

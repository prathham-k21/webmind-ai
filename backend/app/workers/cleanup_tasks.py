"""Celery cleanup and outbox reconciliation tasks."""

import uuid

from app.workers.celery_app import celery_app
from app.workers.ingestion_tasks import run_outbox_reconciliation


@celery_app.task(name="webmind.cleanup.reconcile_outbox")
def reconcile_outbox_task(
    workspace_id: str | None = None,
    include_failed: bool = False,
) -> dict[str, int]:
    """Reconcile pending/failed PostgreSQL-to-Qdrant outbox events."""
    parsed_ws = uuid.UUID(workspace_id) if workspace_id else None
    return run_outbox_reconciliation(
        workspace_id=parsed_ws,
        include_failed=include_failed,
    )

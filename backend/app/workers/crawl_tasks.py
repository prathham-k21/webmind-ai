"""Asynchronous Celery crawl job execution with strict worker-boundary validation."""

from datetime import UTC, datetime
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import session_scope
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformers_provider import create_embedding_provider
from app.ingestion.browser import PlaywrightBrowserFetcher
from app.ingestion.chunker import StructureAwareChunker
from app.ingestion.crawler import WebsiteCrawler
from app.ingestion.crawler_policy import CrawlPolicy, validate_safe_url
from app.ingestion.scraper import StaticPageFetcher
from app.models.ingestion import CrawlJob, CrawlJobStatus, OutboxStatus
from app.models.knowledge import DataSource
from app.models.project import Project
from app.services.ingestion_service import ingest_crawled_page
from app.services.outbox_service import process_outbox_event
from app.storage.base import ObjectStorage
from app.storage.s3 import create_object_storage
from app.vector_store.qdrant_store import QdrantStore, create_qdrant_store
from app.workers.celery_app import celery_app

logger = logging.getLogger("webmind.workers.crawl")

_ACTIVE_JOB_STATES = {
    CrawlJobStatus.CRAWLING.value,
    CrawlJobStatus.PROCESSING.value,
    CrawlJobStatus.INDEXING.value,
}
_TERMINAL_JOB_STATES = {
    CrawlJobStatus.COMPLETED.value,
    CrawlJobStatus.CANCELLED.value,
}


def execute_crawl_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session] | None = None,
    crawler: WebsiteCrawler | None = None,
    storage: ObjectStorage | None = None,
    chunker: StructureAwareChunker | None = None,
    embedder: EmbeddingProvider | None = None,
    qdrant: QdrantStore | None = None,
) -> str:
    """Execute a persistent CrawlJob safely inside independent worker DB sessions."""
    settings = get_settings()

    with session_scope(session_factory) as db:
        job = db.scalar(select(CrawlJob).where(CrawlJob.id == job_id).with_for_update())
        if job is None:
            logger.warning("CrawlJob missing; ignoring task", extra={"job_id": str(job_id)})
            return "missing"

        if job.status in _TERMINAL_JOB_STATES or job.status in _ACTIVE_JOB_STATES:
            logger.info(
                "Skipping duplicate or terminal CrawlJob delivery",
                extra={"job_id": str(job_id), "status": job.status},
            )
            return job.status

        source = db.scalar(select(DataSource).where(DataSource.id == job.source_id))
        project = db.scalar(select(Project).where(Project.id == job.project_id))
        if (
            source is None
            or project is None
            or source.project_id != project.id
            or project.workspace_id != job.workspace_id
        ):
            job.status = CrawlJobStatus.FAILED.value
            job.error_message = "Source/project/workspace authorization check failed at worker boundary."
            job.completed_at = datetime.now(UTC)
            return job.status

        source_url = source.url
        source_domain = source.domain
        crawl_mode = job.crawl_mode
        max_depth = job.max_depth
        max_pages = job.max_pages
        workspace_id = job.workspace_id
        project_id = job.project_id
        source_id = job.source_id

        # Re-validate SSRF rules at the worker boundary before crawling
        try:
            validate_safe_url(
                source_url,
                allow_private_networks=settings.CRAWL_ALLOW_PRIVATE_NETWORKS,
            )
        except Exception as exc:
            job.status = CrawlJobStatus.FAILED.value
            job.error_message = f"Unsafe source URL rejected by worker: {exc}"
            job.completed_at = datetime.now(UTC)
            source.status = "failed"
            return job.status

        job.status = CrawlJobStatus.CRAWLING.value
        job.started_at = datetime.now(UTC)
        job.error_message = None
        source.status = "crawling"

    resolved_storage = storage or create_object_storage(settings)
    resolved_chunker = chunker or StructureAwareChunker(
        chunk_size_tokens=settings.CHUNK_SIZE_TOKENS,
        overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
    )
    resolved_embedder = embedder or create_embedding_provider(settings)
    resolved_qdrant = qdrant or create_qdrant_store(settings)

    def _should_cancel() -> bool:
        with session_scope(session_factory) as check_db:
            current_status = check_db.scalar(
                select(CrawlJob.status).where(CrawlJob.id == job_id)
            )
            return current_status == CrawlJobStatus.CANCELLED.value

    def _on_progress(discovered: int, processed: int, failed: int) -> None:
        with session_scope(session_factory) as prog_db:
            prog_job = prog_db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
            if prog_job is None or prog_job.status == CrawlJobStatus.CANCELLED.value:
                return
            prog_job.total_pages = max(discovered, processed + failed)
            prog_job.processed_pages = processed
            prog_job.failed_pages = failed
            denom = 1 if crawl_mode == "single" else max(1, min(max_pages, discovered))
            prog_job.progress = min(70, int(((processed + failed) / denom) * 70))

    try:
        if crawler is not None:
            summary = crawler.crawl(
                source_url,
                crawl_mode=crawl_mode,
                should_cancel=_should_cancel,
                on_progress=_on_progress,
            )
        else:
            policy = CrawlPolicy(
                max_depth=max_depth,
                max_pages=max_pages,
                concurrency=settings.CRAWL_CONCURRENCY,
                request_timeout_seconds=settings.CRAWL_REQUEST_TIMEOUT_SECONDS,
                playwright_timeout_ms=settings.CRAWL_PLAYWRIGHT_TIMEOUT_MS,
                max_response_bytes=settings.CRAWL_MAX_RESPONSE_BYTES,
                max_redirects=settings.CRAWL_MAX_REDIRECTS,
                domain_delay_seconds=settings.CRAWL_DOMAIN_DELAY_SECONDS,
                respect_robots=settings.CRAWL_RESPECT_ROBOTS,
                allow_private_networks=settings.CRAWL_ALLOW_PRIVATE_NETWORKS,
                user_agent=settings.CRAWL_USER_AGENT,
                allowed_domains=frozenset({source_domain}),
                pdf_download_enabled=settings.PDF_DOWNLOAD_ENABLED,
                pdf_max_download_bytes=settings.PDF_MAX_DOWNLOAD_BYTES,
                pdf_download_timeout_seconds=settings.PDF_DOWNLOAD_TIMEOUT_SECONDS,
                pdf_max_pages=settings.PDF_MAX_PAGES,
                pdf_max_extracted_chars=settings.PDF_MAX_EXTRACTED_CHARS,
                pdf_max_per_crawl=settings.PDF_MAX_PER_CRAWL,
            )
            with (
                StaticPageFetcher(policy) as static_fetcher,
                PlaywrightBrowserFetcher(policy) as browser_fetcher,
            ):
                active_crawler = WebsiteCrawler(
                    policy=policy,
                    static_fetcher=static_fetcher,
                    browser_fetcher=browser_fetcher,
                )
                summary = active_crawler.crawl(
                    source_url,
                    crawl_mode=crawl_mode,
                    should_cancel=_should_cancel,
                    on_progress=_on_progress,
                )

        if summary.cancelled:
            with session_scope(session_factory) as cancel_db:
                cancel_job = cancel_db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
                if cancel_job is not None:
                    cancel_job.status = CrawlJobStatus.CANCELLED.value
                    cancel_job.completed_at = datetime.now(UTC)
            return CrawlJobStatus.CANCELLED.value

        outbox_ids: list[uuid.UUID] = []
        with session_scope(session_factory) as ingest_db:
            ingest_job = ingest_db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
            if ingest_job is None:
                return "missing"
            ingest_job.status = CrawlJobStatus.PROCESSING.value
            ingest_job.total_pages = max(summary.discovered_count, len(summary.pages) + len(summary.errors))
            ingest_job.processed_pages = len(summary.pages)
            ingest_job.failed_pages = len(summary.errors)
            ingest_job.progress = 80

            for page in summary.pages:
                outcome = ingest_crawled_page(
                    ingest_db,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    source_id=source_id,
                    crawled=page,
                    storage=resolved_storage,
                    chunker=resolved_chunker,
                    embedding_model=resolved_embedder.model_name,
                )
                if outcome.outbox_event_id is not None:
                    outbox_ids.append(outcome.outbox_event_id)
                if outcome.cleanup_outbox_event_id is not None:
                    outbox_ids.append(outcome.cleanup_outbox_event_id)

            ingest_job.status = CrawlJobStatus.INDEXING.value
            ingest_job.progress = 90

        # Process vector outbox events (failures remain recoverable in VectorCleanupOutbox)
        outbox_incomplete = False
        if outbox_ids:
            with session_scope(session_factory) as vec_db:
                for event_id in outbox_ids:
                    processed_ev = process_outbox_event(
                        vec_db,
                        event_id,
                        qdrant=resolved_qdrant,
                        embedder=resolved_embedder,
                    )
                    if (
                        processed_ev is not None
                        and processed_ev.status != OutboxStatus.COMPLETED.value
                    ):
                        outbox_incomplete = True

        with session_scope(session_factory) as done_db:
            done_job = done_db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
            done_source = done_db.scalar(select(DataSource).where(DataSource.id == source_id))
            if done_job is None:
                return "missing"

            if not summary.pages and summary.errors:
                done_job.status = CrawlJobStatus.FAILED.value
                done_job.error_message = "; ".join(
                    f"{u}: {msg}" for u, msg in list(summary.errors.items())[:5]
                )
                if done_source is not None:
                    done_source.status = "failed"
            else:
                done_job.status = CrawlJobStatus.COMPLETED.value
                done_job.progress = 95 if outbox_incomplete else 100
                if summary.errors:
                    done_job.error_message = "; ".join(
                        f"{u}: {msg}" for u, msg in list(summary.errors.items())[:5]
                    )
                elif outbox_incomplete:
                    done_job.error_message = (
                        "Crawled and stored snapshots; Qdrant vector indexing deferred to outbox retry."
                    )
                if done_source is not None:
                    done_source.status = "indexing" if outbox_incomplete else "indexed"
            done_job.completed_at = datetime.now(UTC)
            return done_job.status

    except Exception as exc:
        logger.exception("Crawl job failed unexpectedly", extra={"job_id": str(job_id)})
        with session_scope(session_factory) as err_db:
            err_job = err_db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
            err_source = err_db.scalar(select(DataSource).where(DataSource.id == source_id))
            if err_job is not None:
                err_job.status = CrawlJobStatus.FAILED.value
                err_job.error_message = str(exc)
                err_job.completed_at = datetime.now(UTC)
            if err_source is not None:
                err_source.status = "failed"
        raise


@celery_app.task(
    name="webmind.crawl.run_job",
    bind=True,
    max_retries=2,
)
def run_crawl_job_task(self, job_id: str) -> dict[str, str]:
    """Celery task wrapper for asynchronous CrawlJob execution."""
    parsed_id = uuid.UUID(job_id)
    try:
        final_status = execute_crawl_job(parsed_id)
        return {"job_id": job_id, "status": final_status}
    except Exception as exc:
        countdown = min(60, 2 ** max(1, self.request.retries) * 5)
        raise self.retry(exc=exc, countdown=countdown)

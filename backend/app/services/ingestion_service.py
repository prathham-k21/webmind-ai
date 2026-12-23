"""Document versioning, content-hash deduplication, chunking, and transactional outbox creation."""

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import logging
import os
import re
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppError
from app.embeddings.base import EmbeddingProvider
from app.ingestion.chunker import StructureAwareChunker
from app.ingestion.crawler import CrawledDocumentResult
from app.ingestion.pdf_extractor import parse_pdf_content
from app.ingestion.scraper import FetchedPage
from app.models.ingestion import (
    DocumentChunk,
    DocumentVersion,
    OutboxStatus,
    VectorCleanupOutbox,
)
from app.models.knowledge import DataSource, Document
from app.services.url_utils import compute_url_hash
from app.storage.base import ObjectStorage, build_snapshot_key
from app.storage.s3 import InMemoryObjectStorage
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.services.ingestion")


@dataclass(frozen=True)
class PageIngestionOutcome:
    """Result of persisting a single crawled page into PostgreSQL, S3, and the outbox."""

    document_id: uuid.UUID
    document_version_id: uuid.UUID
    outbox_event_id: uuid.UUID | None
    created_new_version: bool
    chunk_count: int
    cleanup_outbox_event_id: uuid.UUID | None = None


def compute_content_hash(text: str) -> str:
    """Compute SHA-256 hash of normalized extracted text for deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ingest_crawled_page(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    crawled: CrawledDocumentResult,
    storage: ObjectStorage,
    chunker: StructureAwareChunker,
    embedding_model: str,
) -> PageIngestionOutcome:
    """Persist crawled page with version deduplication, S3 snapshot, chunks, and outbox."""
    now = datetime.now(UTC)
    extracted_text = crawled.parsed.main_text or crawled.fetched.text
    content_hash = compute_content_hash(extracted_text)

    document = db.scalar(
        select(Document).where(
            Document.project_id == project_id,
            Document.url_hash == crawled.url_hash,
        )
    )

    if document is None:
        document = Document(
            data_source_id=source_id,
            project_id=project_id,
            workspace_id=workspace_id,
            canonical_url=crawled.canonical_url,
            url_hash=crawled.url_hash,
            title=crawled.parsed.title,
            content_hash=None,
            status="processing",
        )
        db.add(document)
        db.flush()
    else:
        document.data_source_id = source_id
        document.canonical_url = crawled.canonical_url
        document.error_message = None

    latest_version = db.scalar(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number.desc())
        .limit(1)
    )

    if latest_version is not None and latest_version.content_hash == content_hash:
        document.last_crawled_at = now
        document.title = crawled.parsed.title or document.title
        if document.active_version_id is None:
            document.active_version_id = latest_version.id
        if document.status == "registered":
            document.status = "indexed"
        db.flush()
        return PageIngestionOutcome(
            document_id=document.id,
            document_version_id=latest_version.id,
            outbox_event_id=None,
            created_new_version=False,
            chunk_count=0,
        )

    previous_version_id = document.active_version_id
    next_version_number = (
        (latest_version.version_number + 1)
        if latest_version is not None
        else int(
            db.scalar(
                select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
                    DocumentVersion.document_id == document.id
                )
            )
            or 0
        )
        + 1
    )

    # Upload raw HTML/PDF/text snapshot to S3-compatible object storage before committing DB row
    if "pdf" in crawled.fetched.content_type:
        ext = "pdf"
    elif "html" in crawled.fetched.content_type:
        ext = "html"
    else:
        ext = "txt"
    snapshot_key = build_snapshot_key(
        workspace_id=workspace_id,
        document_id=document.id,
        content_hash=content_hash,
        extension=ext,
    )
    storage.put_object(
        key=snapshot_key,
        data=crawled.fetched.raw_bytes,
        content_type=crawled.fetched.content_type,
    )

    new_version = DocumentVersion(
        document_id=document.id,
        version_number=next_version_number,
        content_hash=content_hash,
        title=crawled.parsed.title,
        content_type=crawled.fetched.content_type,
        storage_key=snapshot_key,
        extracted_text=extracted_text,
        extraction_metadata={
            **crawled.parsed.metadata,
            "headings": crawled.parsed.headings,
            "crawl_depth": crawled.depth,
        },
    )
    db.add(new_version)
    db.flush()

    drafts = chunker.chunk_parsed_page(
        crawled.parsed,
        document_id=document.id,
        document_version_id=new_version.id,
        version_number=next_version_number,
    )

    chunk_rows: list[DocumentChunk] = []
    for draft in drafts:
        chunk_id = uuid.uuid4()
        point_uuid = uuid.UUID(QdrantStore.build_chunk_point_id(chunk_id, embedding_model))
        chunk_rows.append(
            DocumentChunk(
                id=chunk_id,
                document_version_id=new_version.id,
                chunk_index=draft.chunk_index,
                text=draft.text,
                token_count=draft.token_count,
                content_hash=draft.content_hash,
                chunk_metadata=draft.metadata,
                vector_point_id=point_uuid,
            )
        )
    db.add_all(chunk_rows)
    db.flush()

    outbox_upsert = VectorCleanupOutbox(
        operation_type="upsert",
        workspace_id=workspace_id,
        project_id=project_id,
        source_id=source_id,
        document_id=document.id,
        document_version_id=new_version.id,
        payload={
            "canonical_url": crawled.canonical_url,
            "embedding_model": embedding_model,
            "chunk_count": len(chunk_rows),
        },
        status=OutboxStatus.PENDING.value,
    )
    db.add(outbox_upsert)

    cleanup_outbox_id: uuid.UUID | None = None
    if previous_version_id is not None and previous_version_id != new_version.id:
        cleanup_outbox = VectorCleanupOutbox(
            operation_type="delete",
            workspace_id=workspace_id,
            project_id=project_id,
            source_id=source_id,
            document_id=document.id,
            document_version_id=previous_version_id,
            payload={"scope": "superseded_version"},
            status=OutboxStatus.PENDING.value,
        )
        db.add(cleanup_outbox)
        db.flush()
        cleanup_outbox_id = cleanup_outbox.id

    document.active_version_id = new_version.id
    document.content_hash = content_hash
    document.title = crawled.parsed.title
    document.status = "indexing" if chunk_rows else "indexed"
    document.last_crawled_at = now
    db.flush()

    return PageIngestionOutcome(
        document_id=document.id,
        document_version_id=new_version.id,
        outbox_event_id=outbox_upsert.id,
        created_new_version=True,
        chunk_count=len(chunk_rows),
        cleanup_outbox_event_id=cleanup_outbox_id,
    )


def _sanitize_uploaded_filename(filename: str | None) -> str:
    raw_name = (filename or "").strip().replace("\\", "/")
    raw_base = os.path.basename(raw_name)
    if not raw_base or raw_base.lower() == ".pdf":
        return "uploaded-document.pdf"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_base).strip(".-")
    if not safe:
        return "uploaded-document.pdf"
    stem = safe[:-4] if safe.lower().endswith(".pdf") else safe
    stem = stem.strip(".-") or "uploaded-document"
    return f"{stem[:156]}.pdf"


def ingest_uploaded_pdf(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    filename: str | None,
    raw_bytes: bytes,
    settings: Settings,
    storage: ObjectStorage | None,
    embedder: EmbeddingProvider,
    qdrant: QdrantStore,
) -> Document:
    """Validate, extract, version, chunk, and index an explicitly uploaded local PDF."""
    from app.services.outbox_service import process_outbox_event

    if not settings.PDF_DOWNLOAD_ENABLED:
        raise AppError(
            "PDF ingestion is currently disabled by application settings.",
            code="pdf_downloads_disabled",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    if len(raw_bytes) > settings.PDF_MAX_DOWNLOAD_BYTES:
        raise AppError(
            f"Uploaded PDF exceeds maximum allowed size ({settings.PDF_MAX_DOWNLOAD_BYTES} bytes).",
            code="pdf_file_too_large",
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        )

    safe_filename = _sanitize_uploaded_filename(filename)
    canonical_url = f"upload://local/{safe_filename}"
    url_hash = compute_url_hash(canonical_url)

    parsed = parse_pdf_content(
        raw_bytes,
        source_url=canonical_url,
        max_pages=settings.PDF_MAX_PAGES,
        max_extracted_chars=settings.PDF_MAX_EXTRACTED_CHARS,
        extractor="pypdf_upload",
    )

    source = db.scalar(
        select(DataSource).where(
            DataSource.project_id == project_id,
            DataSource.url_hash == url_hash,
        )
    )
    if source is None:
        source = DataSource(
            project_id=project_id,
            url=canonical_url,
            canonical_url=canonical_url,
            url_hash=url_hash,
            domain="local-upload",
            status="indexing",
        )
        db.add(source)
        db.flush()
    else:
        source.status = "indexing"

    fetched = FetchedPage(
        requested_url=canonical_url,
        final_url=canonical_url,
        status_code=200,
        content_type="application/pdf",
        raw_bytes=raw_bytes,
        text="",
        extractor="pypdf_upload",
    )
    crawled = CrawledDocumentResult(
        url=canonical_url,
        canonical_url=canonical_url,
        url_hash=url_hash,
        domain="local-upload",
        depth=0,
        fetched=fetched,
        parsed=parsed,
    )
    chunker = StructureAwareChunker(
        chunk_size_tokens=settings.CHUNK_SIZE_TOKENS,
        overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
    )
    resolved_storage = storage or InMemoryObjectStorage()

    outcome = ingest_crawled_page(
        db,
        workspace_id=workspace_id,
        project_id=project_id,
        source_id=source.id,
        crawled=crawled,
        storage=resolved_storage,
        chunker=chunker,
        embedding_model=embedder.model_name,
    )
    db.commit()

    outbox_incomplete = False
    for event_id in (outcome.cleanup_outbox_event_id, outcome.outbox_event_id):
        if event_id is None:
            continue
        processed = process_outbox_event(
            db,
            event_id,
            qdrant=qdrant,
            embedder=embedder,
            storage=resolved_storage,
        )
        if processed is not None and processed.status != OutboxStatus.COMPLETED.value:
            outbox_incomplete = True

    source.status = "indexing" if outbox_incomplete else "indexed"
    db.commit()

    document = db.scalar(select(Document).where(Document.id == outcome.document_id))
    assert document is not None
    db.refresh(document)
    return document

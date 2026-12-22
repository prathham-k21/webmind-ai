"""Tests for worker sessions, chunking, versioning, storage, outbox, and Celery execution."""

import socket
import uuid

from qdrant_client import QdrantClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password
from app.db.session import build_engine, session_scope
from app.embeddings.base import EmbeddingProvider
from app.ingestion.chunker import StructureAwareChunker
from app.ingestion.crawler import CrawlExecutionSummary, CrawledDocumentResult
from app.ingestion.parser import parse_html_content
from app.ingestion.scraper import FetchedPage
from app.models.ingestion import (
    CrawlJob,
    CrawlJobStatus,
    DocumentChunk,
    DocumentVersion,
    OutboxStatus,
    VectorCleanupOutbox,
)
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace
from app.services.ingestion_service import ingest_crawled_page
from app.services.outbox_service import (
    collect_snapshot_keys_for_scope,
    enqueue_delete_outbox_event,
    process_outbox_event,
    reconcile_pending_outbox,
)
from app.services.url_utils import compute_url_hash
from app.storage.s3 import InMemoryObjectStorage
from app.vector_store.qdrant_store import QdrantStore
from app.workers.crawl_tasks import execute_crawl_job


class _DeterministicEmbedder(EmbeddingProvider):
    model_name = "sentence-transformers/all-MiniLM-L6-v2"
    dimension = 4

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for idx, text in enumerate(texts):
            seed = float((sum(ord(c) for c in text[:20]) + idx) % 10 + 1)
            vectors.append([seed / 10.0, 0.2, 0.3, 0.4])
        return vectors

    def health_check(self) -> dict[str, object]:
        return {"provider": "mock", "model": self.model_name, "dimension": self.dimension}


def _seed_project_and_source(SessionLocal):
    with session_scope(SessionLocal) as db:
        user = User(email=f"w-{uuid.uuid4().hex[:6]}@test.local", password_hash=hash_password("Pass1234!"))
        db.add(user)
        db.flush()
        ws = Workspace(name="Worker WS", owner_id=user.id)
        db.add(ws)
        db.flush()
        proj = Project(workspace_id=ws.id, name="Worker Proj", description="")
        db.add(proj)
        db.flush()
        url = "https://docs.example.com/guide"
        src = DataSource(
            project_id=proj.id,
            url=url,
            canonical_url=url,
            url_hash=compute_url_hash(url),
            domain="docs.example.com",
            status="pending",
        )
        db.add(src)
        db.flush()
        return user.id, ws.id, proj.id, src.id


def _make_crawled(
    html: str, url: str = "https://docs.example.com/guide"
) -> CrawledDocumentResult:
    parsed = parse_html_content(
        html, source_url=url, allowed_domains=frozenset({"docs.example.com"})
    )
    return CrawledDocumentResult(
        url=url,
        canonical_url=url,
        url_hash=compute_url_hash(url),
        domain="docs.example.com",
        depth=0,
        fetched=FetchedPage(
            requested_url=url,
            final_url=url,
            status_code=200,
            content_type="text/html",
            raw_bytes=html.encode("utf-8"),
            text=html,
            extractor="requests_bs4",
        ),
        parsed=parsed,
    )


def test_worker_session_scope_commit_and_rollback(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with pytest.raises(RuntimeError):
        with session_scope(SessionLocal) as db:
            db.add(User(email="rollback@test.local", password_hash="x"))
            raise RuntimeError("boom")

    with session_scope(SessionLocal) as db:
        assert db.scalar(select(User).where(User.email == "rollback@test.local")) is None

    engine.dispose()


def test_document_versioning_deduplication_outbox_and_reindexing(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    _, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    storage = InMemoryObjectStorage()
    chunker = StructureAwareChunker(chunk_size_tokens=60, overlap_tokens=10)
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url=":memory:",
        collection_name="m3_test",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )

    html_v1 = (
        "<html><head><title>Guide</title></head><body>"
        "<h1>Section One</h1><p>First sentence in version one. Second sentence in version one. "
        "Third sentence makes sure we span multiple chunks cleanly across this paragraph.</p>"
        "<h2>Section Two</h2><p>Another paragraph with additional details for chunking and indexing.</p>"
        "</body></html>"
    )
    html_v2 = (
        "<html><head><title>Guide Updated</title></head><body>"
        "<h1>Updated Section</h1><p>Brand new single short paragraph replacing previous longer text.</p>"
        "</body></html>"
    )

    # 1. Initial ingest creates v1 + chunks + pending upsert outbox
    with session_scope(SessionLocal) as db:
        out1 = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(html_v1),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        assert out1.created_new_version is True
        assert out1.chunk_count >= 2

    # 2. Unchanged content does NOT create v2
    with session_scope(SessionLocal) as db:
        out_dup = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(html_v1),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        assert out_dup.created_new_version is False
        assert out_dup.document_version_id == out1.document_version_id

    # Process outbox v1 into Qdrant
    with session_scope(SessionLocal) as db:
        stats = reconcile_pending_outbox(db, qdrant=qdrant, embedder=embedder)
        assert stats["completed"] == 1

    hits_v1 = qdrant.search(workspace_id=ws_id, query_vector=[0.5, 0.2, 0.3, 0.4], limit=10)
    assert len(hits_v1) == out1.chunk_count
    assert all(h.payload["document_version_id"] == str(out1.document_version_id) for h in hits_v1)

    # 3. Changed shorter content creates v2 + deletes stale v1 vectors
    with session_scope(SessionLocal) as db:
        out2 = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(html_v2),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        assert out2.created_new_version is True
        assert out2.chunk_count == 1

    with session_scope(SessionLocal) as db:
        stats2 = reconcile_pending_outbox(db, qdrant=qdrant, embedder=embedder)
        assert stats2["completed"] == 2  # upsert v2 + delete v1

    hits_v2 = qdrant.search(workspace_id=ws_id, query_vector=[0.5, 0.2, 0.3, 0.4], limit=10)
    assert len(hits_v2) == 1
    assert hits_v2[0].payload["document_version_id"] == str(out2.document_version_id)

    # Both historical versions preserved in PostgreSQL
    with session_scope(SessionLocal) as db:
        versions = db.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id == out1.document_id)
        ).all()
        assert [v.version_number for v in sorted(versions, key=lambda x: x.version_number)] == [1, 2]
        assert storage.exists(versions[0].storage_key)

    engine.dispose()


def test_outbox_retry_backoff_and_reconciliation_after_qdrant_outage(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    _, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    class _FlakyQdrant(QdrantStore):
        def delete_by_filter(self, **_kwargs):
            raise RuntimeError("Qdrant connection refused")

    flaky = _FlakyQdrant(
        url=":memory:",
        collection_name="flaky",
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        embedding_dimension=4,
        client=QdrantClient(":memory:"),
    )

    with session_scope(SessionLocal) as db:
        ev = VectorCleanupOutbox(
            operation_type="delete",
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            payload={"scope": "test"},
            status=OutboxStatus.PENDING.value,
            max_attempts=2,
        )
        db.add(ev)
        db.flush()
        ev_id = ev.id

    with session_scope(SessionLocal) as db:
        first = process_outbox_event(db, ev_id, qdrant=flaky)
        assert first.status == OutboxStatus.PENDING.value
        assert first.attempts == 1
        assert first.next_retry_at is not None

    with session_scope(SessionLocal) as db:
        second = process_outbox_event(db, ev_id, qdrant=flaky)
        assert second.status == OutboxStatus.FAILED.value
        assert second.attempts == 2

    # Recover via reconciliation once Qdrant returns
    healthy_qdrant = QdrantStore(
        url=":memory:",
        collection_name="flaky",
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        embedding_dimension=4,
        client=QdrantClient(":memory:"),
    )
    with session_scope(SessionLocal) as db:
        rec = reconcile_pending_outbox(
            db, qdrant=healthy_qdrant, workspace_id=ws_id, include_failed=True
        )
        assert rec["completed"] == 1

    engine.dispose()


def test_execute_crawl_job_end_to_end_and_idempotency(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
):
    real_getaddrinfo = socket.getaddrinfo

    def _dns_lookup(host: str, port: int, *args, **kwargs):
        if str(host).endswith("example.com"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("socket.getaddrinfo", _dns_lookup)
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    user_id, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    with session_scope(SessionLocal) as db:
        job = CrawlJob(
            source_id=src_id,
            project_id=proj_id,
            workspace_id=ws_id,
            requested_by=user_id,
            crawl_mode="single",
            max_depth=0,
            max_pages=1,
            status=CrawlJobStatus.QUEUED.value,
        )
        db.add(job)
        db.flush()
        job_id = job.id

    class _FakeCrawler:
        def __init__(self) -> None:
            self.calls = 0

        def crawl(self, seed_url: str, **_kwargs) -> CrawlExecutionSummary:
            self.calls += 1
            html = "<html><head><title>Worker Doc</title></head><body><h1>Intro</h1><p>Async worker text.</p></body></html>"
            parsed = parse_html_content(html, source_url=seed_url)
            return CrawlExecutionSummary(
                pages=[
                    CrawledDocumentResult(
                        url=seed_url,
                        canonical_url=seed_url,
                        url_hash=compute_url_hash(seed_url),
                        domain="docs.example.com",
                        depth=0,
                        fetched=FetchedPage(
                            requested_url=seed_url,
                            final_url=seed_url,
                            status_code=200,
                            content_type="text/html",
                            raw_bytes=html.encode("utf-8"),
                            text=html,
                            extractor="requests_bs4",
                        ),
                        parsed=parsed,
                    )
                ],
                errors={},
                discovered_count=1,
            )

    fake_crawler = _FakeCrawler()
    storage = InMemoryObjectStorage()
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url=":memory:",
        collection_name="worker_test",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )

    status1 = execute_crawl_job(
        job_id,
        session_factory=SessionLocal,
        crawler=fake_crawler,  # type: ignore[arg-type]
        storage=storage,
        chunker=StructureAwareChunker(chunk_size_tokens=100, overlap_tokens=20),
        embedder=embedder,
        qdrant=qdrant,
    )
    assert status1 == CrawlJobStatus.COMPLETED.value

    # Duplicate delivery on completed job must not re-crawl
    status2 = execute_crawl_job(
        job_id,
        session_factory=SessionLocal,
        crawler=fake_crawler,  # type: ignore[arg-type]
        storage=storage,
        embedder=embedder,
        qdrant=qdrant,
    )
    assert status2 == CrawlJobStatus.COMPLETED.value
    assert fake_crawler.calls == 1

    with session_scope(SessionLocal) as db:
        saved_job = db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
        assert saved_job.progress == 100
        assert saved_job.processed_pages == 1
        doc = db.scalar(select(Document).where(Document.project_id == proj_id))
        assert doc.status == "indexed"
        chunks = db.scalars(select(DocumentChunk)).all()
        assert len(chunks) == 1

    engine.dispose()


def test_active_version_cannot_point_to_other_document_and_cascade_deletes(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    _, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    storage = InMemoryObjectStorage()
    chunker = StructureAwareChunker(chunk_size_tokens=100, overlap_tokens=20)
    embedder = _DeterministicEmbedder()

    with session_scope(SessionLocal) as db:
        out_a = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(
                "<html><body><h1>Doc A</h1><p>Alpha content for document A.</p></body></html>",
                url="https://docs.example.com/a",
            ),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        out_b = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(
                "<html><body><h1>Doc B</h1><p>Beta content for document B.</p></body></html>",
                url="https://docs.example.com/b",
            ),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )

    # Attempting to point Document A's active_version_id to Document B's version must fail on commit
    with pytest.raises(IntegrityError):
        with session_scope(SessionLocal) as db:
            doc_a = db.scalar(select(Document).where(Document.id == out_a.document_id))
            doc_a.active_version_id = out_b.document_version_id

    # Deleting Document A (while active_version_id points to its own version) must succeed cleanly
    with session_scope(SessionLocal) as db:
        doc_a = db.scalar(select(Document).where(Document.id == out_a.document_id))
        db.delete(doc_a)

    with session_scope(SessionLocal) as db:
        assert db.scalar(select(Document).where(Document.id == out_a.document_id)) is None
        assert (
            db.scalar(
                select(DocumentVersion).where(DocumentVersion.id == out_a.document_version_id)
            )
            is None
        )

    engine.dispose()


def test_outbox_skips_in_flight_events_and_deletes_storage_keys(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    _, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    storage = InMemoryObjectStorage()
    chunker = StructureAwareChunker(chunk_size_tokens=100, overlap_tokens=20)
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url=":memory:",
        collection_name="delete_storage_test",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )

    with session_scope(SessionLocal) as db:
        out = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled("<html><body><h1>Clean</h1><p>Snapshot cleanup text.</p></body></html>"),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        ver = db.scalar(select(DocumentVersion).where(DocumentVersion.id == out.document_version_id))
        snap_key = ver.storage_key
        assert snap_key and storage.exists(snap_key)

    with session_scope(SessionLocal) as db:
        reconcile_pending_outbox(db, qdrant=qdrant, embedder=embedder, workspace_id=ws_id)

    # Create an already-in-flight PROCESSING event and ensure process_outbox_event skips it
    with session_scope(SessionLocal) as db:
        in_flight = VectorCleanupOutbox(
            operation_type="delete",
            workspace_id=ws_id,
            payload={"scope": "locked"},
            status=OutboxStatus.PROCESSING.value,
        )
        db.add(in_flight)
        db.flush()
        in_flight_id = in_flight.id

    with session_scope(SessionLocal) as db:
        res = process_outbox_event(db, in_flight_id, qdrant=qdrant, storage=storage)
        assert res.status == OutboxStatus.PROCESSING.value
        assert res.attempts == 0

    # Source delete collects snapshot keys and removes both Qdrant vectors and S3 snapshots
    with session_scope(SessionLocal) as db:
        keys = collect_snapshot_keys_for_scope(
            db, workspace_id=ws_id, project_id=proj_id, source_id=src_id
        )
        assert snap_key in keys
        del_ev = enqueue_delete_outbox_event(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            storage_keys=keys,
            scope="source_delete",
        )
        src = db.scalar(select(DataSource).where(DataSource.id == src_id))
        db.delete(src)
        del_ev_id = del_ev.id

    with session_scope(SessionLocal) as db:
        done_ev = process_outbox_event(db, del_ev_id, qdrant=qdrant, storage=storage)
        assert done_ev.status == OutboxStatus.COMPLETED.value

    assert not storage.exists(snap_key)
    assert qdrant.search(workspace_id=ws_id, query_vector=[0.1, 0.2, 0.3, 0.4], limit=5) == []

    engine.dispose()


def test_reconcile_recovers_abandoned_processing_outbox_and_stuck_indexing_jobs(
    migrated_db_url: str,
):
    from datetime import UTC, datetime, timedelta

    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    user_id, ws_id, proj_id, src_id = _seed_project_and_source(SessionLocal)

    storage = InMemoryObjectStorage()
    chunker = StructureAwareChunker(chunk_size_tokens=100, overlap_tokens=20)
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url=":memory:",
        collection_name="recovery_test",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )

    with session_scope(SessionLocal) as db:
        out = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=_make_crawled(
                "<html><body><h1>Recover</h1><p>Stale lease recovery content.</p></body></html>"
            ),
            storage=storage,
            chunker=chunker,
            embedding_model=embedder.model_name,
        )
        # Simulate worker claiming PROCESSING and crashing 10 minutes ago
        ev = db.scalar(
            select(VectorCleanupOutbox).where(VectorCleanupOutbox.id == out.outbox_event_id)
        )
        ev.status = OutboxStatus.PROCESSING.value
        ev.updated_at = datetime.now(UTC) - timedelta(minutes=10)

        # Simulate CrawlJob stuck in INDEXING for 10 minutes + DataSource in indexing
        stuck_job = CrawlJob(
            source_id=src_id,
            project_id=proj_id,
            workspace_id=ws_id,
            requested_by=user_id,
            crawl_mode="single",
            max_depth=0,
            max_pages=1,
            status=CrawlJobStatus.INDEXING.value,
            progress=90,
            total_pages=1,
            processed_pages=1,
            failed_pages=0,
            started_at=datetime.now(UTC) - timedelta(minutes=11),
            updated_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        src = db.scalar(select(DataSource).where(DataSource.id == src_id))
        src.status = "indexing"
        db.add(stuck_job)
        db.flush()
        stuck_job_id = stuck_job.id

    with session_scope(SessionLocal) as db:
        stats = reconcile_pending_outbox(
            db,
            qdrant=qdrant,
            embedder=embedder,
            storage=storage,
            workspace_id=ws_id,
            stale_processing_seconds=300,
            stale_job_seconds=300,
        )
        assert stats["processed"] == 1
        assert stats["completed"] == 1
        assert stats["finalized_jobs"] == 1

    with session_scope(SessionLocal) as db:
        healed_job = db.scalar(select(CrawlJob).where(CrawlJob.id == stuck_job_id))
        healed_src = db.scalar(select(DataSource).where(DataSource.id == src_id))
        healed_doc = db.scalar(select(Document).where(Document.id == out.document_id))
        assert healed_job.status == CrawlJobStatus.COMPLETED.value
        assert healed_job.progress == 100
        assert healed_job.completed_at is not None
        assert healed_src.status == "indexed"
        assert healed_doc.status == "indexed"

    engine.dispose()

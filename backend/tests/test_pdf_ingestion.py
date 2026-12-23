"""M4.6 tests: PDF discovery, SSRF-safe bounded download, extraction, versioning, and RAG citations."""

import io
import os
import socket
import uuid

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    TextStringObject,
)
import pytest
from qdrant_client import QdrantClient
import requests
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_rag_service
from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import build_engine, get_db, session_scope
from app.embeddings.base import EmbeddingProvider
from app.ingestion.chunker import StructureAwareChunker
from app.ingestion.crawler import WebsiteCrawler
from app.ingestion.crawler_policy import CrawlPolicy, SSRFSecurityError
from app.ingestion.pdf_extractor import PDFExtractionError, extract_pdf_pages, parse_pdf_content
from app.ingestion.scraper import StaticPageFetcher
from app.llm.base import (
    GenerationConfig,
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    ProviderHealth,
)
from app.main import app as fastapi_app
from app.rag.service import GroundedRAGService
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
from app.models.workspace import Workspace, WorkspaceMember
from app.retrieval.dense import DenseRetriever
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.sparse import SparseBM25Retriever
from app.services.ingestion_service import ingest_crawled_page
from app.services.outbox_service import (
    collect_snapshot_keys_for_scope,
    enqueue_delete_outbox_event,
    process_outbox_event,
)
from app.services.url_utils import compute_url_hash
from app.storage.s3 import InMemoryObjectStorage
from app.vector_store.qdrant_store import QdrantStore
from app.workers.crawl_tasks import execute_crawl_job


def _public_resolver(_host, port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf_bytes(
    pages_text: list[str | None],
    *,
    title: str | None = None,
    password: str | None = None,
) -> bytes:
    """Construct a valid deterministic in-memory PDF document using built-in Type1 Helvetica."""
    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)

    for page_body in pages_text:
        page = writer.add_blank_page(width=612, height=792)
        if page_body:
            lines = [line.strip() for line in page_body.split("\n") if line.strip()]
            commands = ["BT", "/F1 12 Tf", "50 740 Td"]
            for idx, line in enumerate(lines):
                if idx > 0:
                    commands.append("0 -18 Td")
                commands.append(f"({_pdf_escape(line)}) Tj")
            commands.append("ET")
            stream = DecodedStreamObject()
            stream.set_data("\n".join(commands).encode("latin-1", errors="replace"))
            content_ref = writer._add_object(stream)
            page[NameObject("/Contents")] = content_ref
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
            )

    if title is not None:
        writer.add_metadata({"/Title": TextStringObject(title)})
    if password is not None:
        writer.encrypt(password)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self._chunks = chunks if chunks is not None else [b"<html><body><p>Empty</p></body></html>"]
        self.encoding = "utf-8"

    def iter_content(self, chunk_size: int = 16384):
        yield from self._chunks

    def close(self):
        return None


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse | Exception]) -> None:
        self.routes = routes

    def get(self, url: str, **_kwargs):
        res = self.routes.get(url)
        if isinstance(res, Exception):
            raise res
        if res is None:
            return _FakeResponse(status_code=404)
        return res


class _DeterministicEmbedder(EmbeddingProvider):
    model_name = "sentence-transformers/all-MiniLM-L6-v2"
    dimension = 4

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            if "qdrant" in lowered or "vector" in lowered or "retrieval" in lowered:
                vectors.append([0.95, 0.25, 0.1, 0.1])
            elif "budget" in lowered or "telemetry" in lowered or "latency" in lowered:
                vectors.append([0.2, 0.95, 0.15, 0.1])
            else:
                vectors.append([0.4, 0.4, 0.7, 0.2])
        return vectors

    def health_check(self) -> dict[str, object]:
        return {"provider": "mock", "model": self.model_name, "dimension": self.dimension}


class _StubLLM(LLMProvider):
    provider_name = "ollama"
    model_name = "llama3.2:latest"

    def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
        return LLMResponse(
            content="Hybrid Qdrant retrieval uses reciprocal rank fusion [1]. Latency stays bounded [2].",
            model=self.model_name,
            provider=self.provider_name,
            latency_ms=8.5,
            prompt_tokens=90,
            completion_tokens=16,
            total_tokens=106,
        )

    def generate_stream(self, prompt: str, config: GenerationConfig | None = None):
        yield LLMStreamChunk(
            content="Hybrid Qdrant retrieval [1].",
            done=True,
            model=self.model_name,
            provider=self.provider_name,
        )

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider_name,
            status="ok",
            configured_model=self.model_name,
            model_available=True,
            available_models=[self.model_name],
        )

    def get_available_models(self) -> list[str]:
        return [self.model_name]


def test_pdf_settings_validation_rejects_invalid_limits():
    valid = Settings(
        PDF_DOWNLOAD_ENABLED=True,
        PDF_MAX_DOWNLOAD_BYTES=10_485_760,
        PDF_DOWNLOAD_TIMEOUT_SECONDS=25.0,
        PDF_MAX_PAGES=100,
        PDF_MAX_EXTRACTED_CHARS=500_000,
        PDF_MAX_PER_CRAWL=10,
    )
    assert valid.PDF_MAX_DOWNLOAD_BYTES == 10_485_760
    with pytest.raises(Exception):
        Settings(PDF_MAX_DOWNLOAD_BYTES=100)
    with pytest.raises(Exception):
        Settings(PDF_MAX_PAGES=0)


def test_pdf_extractor_preserves_page_numbers_skips_empty_and_truncates():
    pdf_bytes = _build_pdf_bytes(
        [
            "Introduction to WebMind hybrid RAG architecture.",
            None,
            "Latency budget and Qdrant vector telemetry notes.",
        ],
        title="WebMind Research Whitepaper",
    )
    extracted = extract_pdf_pages(
        pdf_bytes,
        source_url="https://docs.example.com/files/whitepaper.pdf",
        max_pages=20,
        max_extracted_chars=50_000,
    )
    assert extracted.title == "WebMind Research Whitepaper"
    assert extracted.page_count == 3
    assert extracted.extracted_page_count == 2
    assert extracted.empty_page_numbers == (2,)
    assert extracted.pages[0].page_number == 1
    assert "WebMind hybrid RAG" in extracted.pages[0].text
    assert extracted.pages[1].page_number == 3
    assert "Latency budget" in extracted.pages[1].text
    assert extracted.truncated_pages is False
    assert extracted.truncated_chars is False

    # Verify page count and char truncation bounds
    capped_pages = extract_pdf_pages(
        pdf_bytes,
        source_url="https://docs.example.com/files/whitepaper.pdf",
        max_pages=1,
    )
    assert capped_pages.truncated_pages is True
    assert len(capped_pages.pages) == 1

    capped_chars = extract_pdf_pages(
        pdf_bytes,
        source_url="https://docs.example.com/files/whitepaper.pdf",
        max_extracted_chars=25,
    )
    assert capped_chars.truncated_chars is True
    assert capped_chars.total_extracted_chars <= 25


def test_pdf_extractor_handles_encrypted_corrupted_disguised_html_and_scanned_pdfs():
    encrypted_bytes = _build_pdf_bytes(["Confidential text"], password="secret-password")
    with pytest.raises(PDFExtractionError) as exc_enc:
        extract_pdf_pages(encrypted_bytes, source_url="https://docs.example.com/locked.pdf")
    assert exc_enc.value.code == "pdf_encrypted"

    scanned_bytes = _build_pdf_bytes([None, ""])
    with pytest.raises(PDFExtractionError) as exc_scan:
        extract_pdf_pages(scanned_bytes, source_url="https://docs.example.com/scanned.pdf")
    assert exc_scan.value.code == "pdf_scanned_no_text"

    with pytest.raises(PDFExtractionError) as exc_html:
        extract_pdf_pages(
            b"<!DOCTYPE html><html><body><h1>Login Required</h1></body></html>",
            source_url="https://docs.example.com/report.pdf",
        )
    assert exc_html.value.code == "pdf_disguised_html"

    with pytest.raises(PDFExtractionError) as exc_sig:
        extract_pdf_pages(b"\x89PNG\r\n\x1a\nnotapdf", source_url="https://docs.example.com/bad.pdf")
    assert exc_sig.value.code == "invalid_pdf_signature"

    with pytest.raises(PDFExtractionError) as exc_corrupt:
        extract_pdf_pages(b"%PDF-1.7\ncorrupted-xref-table", source_url="https://docs.example.com/broken.pdf")
    assert exc_corrupt.value.code == "pdf_corrupted"


def test_pdf_security_guards_ssrf_redirects_size_caps_and_timeouts():
    valid_pdf = _build_pdf_bytes(["Valid PDF paragraph."])
    policy = CrawlPolicy(
        max_redirects=2,
        max_response_bytes=512,
        pdf_download_enabled=True,
        pdf_max_download_bytes=len(valid_pdf) - 10,
        pdf_download_timeout_seconds=1.0,
    )

    # 1. Redirect from .pdf URL to private IP blocked cleanly
    fetcher_ssrf = StaticPageFetcher(
        policy,
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "https://docs.example.com/redirect.pdf": _FakeResponse(
                    status_code=302,
                    headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                )
            }
        ),
        resolver=_public_resolver,
    )
    with pytest.raises(SSRFSecurityError):
        fetcher_ssrf.fetch("https://docs.example.com/redirect.pdf")

    # 2. Oversized PDF aborted during streaming before exceeding byte cap
    fetcher_big = StaticPageFetcher(
        policy,
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "https://docs.example.com/big.pdf": _FakeResponse(
                    headers={"Content-Type": "application/pdf"},
                    chunks=[valid_pdf[:200], valid_pdf[200:]],
                )
            }
        ),
        resolver=_public_resolver,
    )
    with pytest.raises(SSRFSecurityError) as exc_big:
        fetcher_big.fetch("https://docs.example.com/big.pdf")
    assert exc_big.value.code == "response_too_large"

    # 3. HTML disguised at application/pdf rejected early
    policy_large = CrawlPolicy(pdf_max_download_bytes=1_000_000)
    fetcher_disguised = StaticPageFetcher(
        policy_large,
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "https://docs.example.com/fake.pdf": _FakeResponse(
                    headers={"Content-Type": "application/pdf"},
                    chunks=[b"<html><body>Not actually a PDF</body></html>"],
                )
            }
        ),
        resolver=_public_resolver,
    )
    with pytest.raises(PDFExtractionError) as exc_disg:
        fetcher_disguised.fetch("https://docs.example.com/fake.pdf")
    assert exc_disg.value.code == "pdf_disguised_html"

    # 4. Timeout handled cleanly
    fetcher_timeout = StaticPageFetcher(
        policy_large,
        session=_FakeSession(  # type: ignore[arg-type]
            {"https://docs.example.com/slow.pdf": requests.Timeout("pdf timed out")}
        ),
        resolver=_public_resolver,
    )
    with pytest.raises(Exception) as exc_to:
        fetcher_timeout.fetch("https://docs.example.com/slow.pdf")
    assert getattr(exc_to.value, "code", None) == "crawl_timeout"

    # 5. Disabled PDF download rejects application/pdf
    fetcher_disabled = StaticPageFetcher(
        CrawlPolicy(pdf_download_enabled=False),
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "https://docs.example.com/disabled.pdf": _FakeResponse(
                    headers={"Content-Type": "application/pdf"},
                    chunks=[valid_pdf],
                )
            }
        ),
        resolver=_public_resolver,
    )
    with pytest.raises(SSRFSecurityError) as exc_dis:
        fetcher_disabled.fetch("https://docs.example.com/disabled.pdf")
    assert exc_dis.value.code == "unsupported_content_type"


def test_crawler_discovers_pdfs_by_extension_and_content_type_within_scope():
    whitepaper_pdf = _build_pdf_bytes(
        ["Page one covers WebMind ingestion.", "Page two covers Hybrid RRF retrieval."],
        title="Platform Spec",
    )
    query_pdf = _build_pdf_bytes(["Dynamic query parameter PDF report content."])
    scanned_pdf = _build_pdf_bytes([None])

    routes = {
        "https://docs.example.com/robots.txt": _FakeResponse(
            headers={"Content-Type": "text/plain"},
            chunks=[b"User-agent: *\nDisallow: /restricted.pdf\n"],
        ),
        "https://docs.example.com/": _FakeResponse(
            chunks=[
                b"<html><head><title>Portal</title></head><body><h1>Research Portal</h1>"
                b"<p>Explore WebMind architecture specifications and PDF research reports.</p>"
                b"<a href='/files/spec.pdf?utm_source=nav'>Platform Spec PDF</a>"
                b"<a href='/download?doc_id=42'>Download PDF by MIME</a>"
                b"<a href='/restricted.pdf'>Blocked PDF</a>"
                b"<a href='/scanned.pdf'>Scanned PDF</a>"
                b"<a href='https://external.other.com/out.pdf'>External PDF</a>"
                b"</body></html>"
            ]
        ),
        "https://docs.example.com/files/spec.pdf": _FakeResponse(
            headers={"Content-Type": "application/pdf"},
            chunks=[whitepaper_pdf],
        ),
        "https://docs.example.com/download?doc_id=42": _FakeResponse(
            headers={"Content-Type": "application/pdf"},
            chunks=[query_pdf],
        ),
        "https://docs.example.com/scanned.pdf": _FakeResponse(
            headers={"Content-Type": "application/pdf"},
            chunks=[scanned_pdf],
        ),
    }

    policy = CrawlPolicy(
        max_depth=1,
        max_pages=10,
        domain_delay_seconds=0.0,
        respect_robots=True,
        pdf_download_enabled=True,
        pdf_max_per_crawl=5,
    )
    fetcher = StaticPageFetcher(policy, session=_FakeSession(routes), resolver=_public_resolver)  # type: ignore[arg-type]
    crawler = WebsiteCrawler(policy=policy, static_fetcher=fetcher, enable_playwright_fallback=False)
    summary = crawler.crawl("https://docs.example.com/", crawl_mode="domain")

    by_url = {page.canonical_url: page for page in summary.pages}
    assert "https://docs.example.com/" in by_url
    assert "https://docs.example.com/files/spec.pdf" in by_url
    assert "https://docs.example.com/download?doc_id=42" in by_url
    assert "https://external.other.com/out.pdf" not in by_url
    assert "https://docs.example.com/restricted.pdf" in summary.errors
    assert "https://docs.example.com/scanned.pdf" in summary.errors

    spec_page = by_url["https://docs.example.com/files/spec.pdf"]
    assert spec_page.fetched.content_type == "application/pdf"
    assert spec_page.parsed.metadata["page_count"] == 2
    assert spec_page.parsed.sections[0].page_number == 1
    assert spec_page.parsed.sections[1].page_number == 2


def test_pdf_ingestion_versioning_dedup_chunks_snapshot_cleanup_and_rag_citations(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "app.workers.crawl_tasks.validate_safe_url",
        lambda url, **_kw: (url, "docs.example.com", "93.184.216.34"),
    )
    db_file = tmp_path / "m46_pdf_pipeline.db"
    engine = build_engine(f"sqlite:///{db_file}")
    from app.db.base import Base
    import app.models  # noqa: F401

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_scope(SessionLocal) as db:
        user = User(email="pdf-user@test.local", password_hash=hash_password("Pass1234!"))
        db.add(user)
        db.flush()
        ws = Workspace(name="PDF Workspace", owner_id=user.id)
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner"))
        proj = Project(workspace_id=ws.id, name="PDF Research", description="")
        db.add(proj)
        db.flush()
        seed_url = "https://docs.example.com/"
        src = DataSource(
            project_id=proj.id,
            url=seed_url,
            canonical_url=seed_url,
            url_hash=compute_url_hash(seed_url),
            domain="docs.example.com",
            status="pending",
        )
        db.add(src)
        db.flush()
        job = CrawlJob(
            source_id=src.id,
            project_id=proj.id,
            workspace_id=ws.id,
            requested_by=user.id,
            crawl_mode="domain",
            max_depth=1,
            max_pages=5,
            status=CrawlJobStatus.QUEUED.value,
        )
        db.add(job)
        db.flush()
        user_id, ws_id, proj_id, src_id, job_id = user.id, ws.id, proj.id, src.id, job.id

    pdf_v1 = _build_pdf_bytes(
        [
            "WebMind combines Qdrant dense vector retrieval with BM25 sparse fusion.",
            "System latency stays well below the local hardware budget.",
        ],
        title="WebMind Retrieval PDF",
    )
    routes_v1 = {
        "https://docs.example.com/": _FakeResponse(
            chunks=[
                b"<html><head><title>Overview</title></head><body>"
                b"<h1>Overview</h1><p>This HTML portal introduces WebMind workflows.</p>"
                b"<a href='/paper.pdf'>Retrieval Paper</a>"
                b"</body></html>"
            ]
        ),
        "https://docs.example.com/paper.pdf": _FakeResponse(
            headers={"Content-Type": "application/pdf"},
            chunks=[pdf_v1],
        ),
    }

    policy = CrawlPolicy(max_depth=1, max_pages=5, domain_delay_seconds=0.0, respect_robots=False)
    storage = InMemoryObjectStorage()
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url="http://localhost:6333",
        collection_name="test_m46_pdf_chunks",
        embedding_model=embedder.model_name,
        embedding_dimension=4,
        client=QdrantClient(":memory:"),
    )

    crawler_v1 = WebsiteCrawler(
        policy=policy,
        static_fetcher=StaticPageFetcher(policy, session=_FakeSession(routes_v1), resolver=_public_resolver),  # type: ignore[arg-type]
        enable_playwright_fallback=False,
    )
    status_v1 = execute_crawl_job(
        job_id,
        session_factory=SessionLocal,
        crawler=crawler_v1,
        storage=storage,
        chunker=StructureAwareChunker(chunk_size_tokens=200, overlap_tokens=25),
        embedder=embedder,
        qdrant=qdrant,
    )
    assert status_v1 == CrawlJobStatus.COMPLETED.value

    pdf_url_hash = compute_url_hash("https://docs.example.com/paper.pdf")
    with session_scope(SessionLocal) as db:
        pdf_doc = db.scalar(
            select(Document).where(Document.project_id == proj_id, Document.url_hash == pdf_url_hash)
        )
        assert pdf_doc is not None
        assert pdf_doc.status == "indexed"
        assert pdf_doc.title == "WebMind Retrieval PDF"
        ver1 = db.scalar(select(DocumentVersion).where(DocumentVersion.id == pdf_doc.active_version_id))
        assert ver1 is not None
        assert ver1.content_type == "application/pdf"
        assert ver1.storage_key is not None and ver1.storage_key.endswith(".pdf")
        assert storage.get_object(ver1.storage_key) == pdf_v1
        assert ver1.extraction_metadata["page_count"] == 2
        chunks_v1 = db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_version_id == ver1.id)
            .order_by(DocumentChunk.chunk_index.asc())
        ).all()
        assert len(chunks_v1) >= 2
        assert chunks_v1[0].chunk_metadata["page_number"] == 1
        assert chunks_v1[0].chunk_metadata["page_numbers"] == [1]
        assert chunks_v1[1].chunk_metadata["page_number"] == 2
        ver1_id, pdf_doc_id = ver1.id, pdf_doc.id

    # Query via POST /api/v1/ask and verify PDF citation page metadata
    def _override_db():
        with session_scope(SessionLocal) as ask_db:
            yield ask_db

    def _override_rag_service():
        retriever = HybridRetriever(
            dense_retriever=DenseRetriever(qdrant_store=qdrant, embedding_provider=embedder),
            sparse_retriever=SparseBM25Retriever(),
            reranker=None,
        )
        return GroundedRAGService(
            hybrid_retriever=retriever,
            llm_provider=_StubLLM(),
            settings=get_settings(),
        )

    fastapi_app.dependency_overrides[get_db] = _override_db
    fastapi_app.dependency_overrides[get_rag_service] = _override_rag_service
    try:
        token, _ = create_access_token(subject=str(user_id), settings=get_settings())
        with TestClient(fastapi_app) as client:
            resp = client.post(
                "/api/v1/ask",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "workspace_id": str(ws_id),
                    "project_id": str(proj_id),
                    "question": "How does Qdrant vector retrieval work?",
                },
            )
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        pdf_citations = [
            c for c in payload["citations"] if c["canonical_url"] == "https://docs.example.com/paper.pdf"
        ]
        assert pdf_citations
        assert pdf_citations[0]["page_number"] in (1, 2)
        assert pdf_citations[0]["page_numbers"] == [pdf_citations[0]["page_number"]]
        html_citations = [
            c for c in payload["citations"] if c["canonical_url"] == "https://docs.example.com/"
        ]
        for hc in html_citations:
            assert hc["page_number"] is None
            assert hc["page_numbers"] == []
    finally:
        fastapi_app.dependency_overrides.clear()

    # Re-crawl unchanged PDF -> deduplication skips version creation
    fetched_same = crawler_v1.crawl("https://docs.example.com/paper.pdf", crawl_mode="single").pages[0]
    with session_scope(SessionLocal) as db:
        unchanged = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=fetched_same,
            storage=storage,
            chunker=StructureAwareChunker(chunk_size_tokens=200, overlap_tokens=25),
            embedding_model=embedder.model_name,
        )
        assert unchanged.created_new_version is False
        assert unchanged.document_version_id == ver1_id

    # Re-crawl updated PDF -> creates v2, triggers superseded delete + upsert
    pdf_v2 = _build_pdf_bytes(["Updated v2 PDF paragraph discussing hybrid scoring."], title="WebMind Retrieval PDF v2")
    routes_v2 = {
        "https://docs.example.com/paper.pdf": _FakeResponse(
            headers={"Content-Type": "application/pdf"},
            chunks=[pdf_v2],
        )
    }
    crawler_v2 = WebsiteCrawler(
        policy=policy,
        static_fetcher=StaticPageFetcher(policy, session=_FakeSession(routes_v2), resolver=_public_resolver),  # type: ignore[arg-type]
        enable_playwright_fallback=False,
    )
    fetched_v2 = crawler_v2.crawl("https://docs.example.com/paper.pdf", crawl_mode="single").pages[0]
    with session_scope(SessionLocal) as db:
        updated = ingest_crawled_page(
            db,
            workspace_id=ws_id,
            project_id=proj_id,
            source_id=src_id,
            crawled=fetched_v2,
            storage=storage,
            chunker=StructureAwareChunker(chunk_size_tokens=200, overlap_tokens=25),
            embedding_model=embedder.model_name,
        )
        assert updated.created_new_version is True
        assert updated.document_version_id != ver1_id
        assert updated.cleanup_outbox_event_id is not None
        assert updated.outbox_event_id is not None
        process_outbox_event(db, updated.cleanup_outbox_event_id, qdrant=qdrant, storage=storage)
        process_outbox_event(db, updated.outbox_event_id, qdrant=qdrant, embedder=embedder, storage=storage)

    # Deletion lifecycle removes both MinIO .pdf snapshots and Qdrant vectors
    with session_scope(SessionLocal) as db:
        keys = collect_snapshot_keys_for_scope(db, workspace_id=ws_id, source_id=src_id)
        assert any(k.endswith(".pdf") for k in keys)
        del_event = enqueue_delete_outbox_event(
            db, workspace_id=ws_id, source_id=src_id, storage_keys=keys
        )
        src_row = db.scalar(select(DataSource).where(DataSource.id == src_id))
        assert src_row is not None
        db.delete(src_row)
        db.flush()
        process_outbox_event(db, del_event.id, qdrant=qdrant, storage=storage)
        assert del_event.status == OutboxStatus.COMPLETED.value
        for k in keys:
            assert storage.exists(k) is False
        assert db.scalar(select(Document).where(Document.id == pdf_doc_id)) is None
        assert qdrant.search(workspace_id=ws_id, query_vector=[0.95, 0.25, 0.1, 0.1], limit=5) == []
    engine.dispose()


@pytest.mark.skipif(
    not os.getenv("TEST_QDRANT_URL") or not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL and TEST_QDRANT_URL required for live PostgreSQL + Qdrant PDF test",
)
def test_live_postgres_qdrant_pdf_crawl_and_hybrid_retrieval(
    migrated_db_url: str, monkeypatch
):
    monkeypatch.setattr(
        "app.workers.crawl_tasks.validate_safe_url",
        lambda url, **_kw: (url, "pdf-live.example.com", "93.184.216.34"),
    )
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    collection = f"webmind_m46_test_{uuid.uuid4().hex[:8]}"
    qdrant_client = QdrantClient(url=os.environ["TEST_QDRANT_URL"])
    embedder = _DeterministicEmbedder()
    qdrant = QdrantStore(
        url=os.environ["TEST_QDRANT_URL"],
        collection_name=collection,
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )
    storage = InMemoryObjectStorage()

    ws_id = None
    try:
        with session_scope(SessionLocal) as db:
            user = User(email=f"m46-{uuid.uuid4().hex[:6]}@test.local", password_hash=hash_password("Pass1234!"))
            db.add(user)
            db.flush()
            ws = Workspace(name="Live PDF WS", owner_id=user.id)
            db.add(ws)
            db.flush()
            proj = Project(workspace_id=ws.id, name="Live PDF Proj", description="")
            db.add(proj)
            db.flush()
            src_url = "https://pdf-live.example.com/report.pdf"
            src = DataSource(
                project_id=proj.id,
                url=src_url,
                canonical_url=src_url,
                url_hash=compute_url_hash(src_url),
                domain="pdf-live.example.com",
                status="pending",
            )
            db.add(src)
            db.flush()
            job = CrawlJob(
                source_id=src.id,
                project_id=proj.id,
                workspace_id=ws.id,
                requested_by=user.id,
                crawl_mode="single",
                max_depth=0,
                max_pages=2,
                status=CrawlJobStatus.QUEUED.value,
            )
            db.add(job)
            db.flush()
            ws_id, proj_id, job_id, user_id = ws.id, proj.id, job.id, user.id

        pdf_bytes = _build_pdf_bytes(
            [
                "Qdrant dense vectors power workspace-scoped retrieval in WebMind 2.0.",
                "PDF telemetry preserves page numbers across chunk metadata and PostgreSQL TSVECTOR.",
            ],
            title="Live Qdrant PDF",
        )
        policy = CrawlPolicy(max_depth=0, max_pages=2, domain_delay_seconds=0.0, respect_robots=False)
        crawler = WebsiteCrawler(
            policy=policy,
            static_fetcher=StaticPageFetcher(
                policy,
                session=_FakeSession(  # type: ignore[arg-type]
                    {
                        "https://pdf-live.example.com/report.pdf": _FakeResponse(
                            headers={"Content-Type": "application/pdf"},
                            chunks=[pdf_bytes],
                        )
                    }
                ),
                resolver=_public_resolver,
            ),
            enable_playwright_fallback=False,
        )
        status_final = execute_crawl_job(
            job_id,
            session_factory=SessionLocal,
            crawler=crawler,
            storage=storage,
            chunker=StructureAwareChunker(chunk_size_tokens=200, overlap_tokens=25),
            embedder=embedder,
            qdrant=qdrant,
        )
        assert status_final == CrawlJobStatus.COMPLETED.value

        with session_scope(SessionLocal) as db:
            retriever = HybridRetriever(
                dense_retriever=DenseRetriever(qdrant_store=qdrant, embedding_provider=embedder),
                sparse_retriever=SparseBM25Retriever(),
                reranker=None,
            )
            from app.retrieval.types import RetrievalScope

            retrieval_res = retriever.retrieve_with_trace(
                db=db,
                scope=RetrievalScope(workspace_id=ws_id, project_id=proj_id),
                query="Qdrant dense vectors page numbers",
                top_k=5,
                use_reranker=False,
            )
            assert retrieval_res.trace.final_candidate_count >= 1
            assert any(
                p.chunk_metadata.get("page_number") in (1, 2) for p in retrieval_res.passages
            )
    finally:
        if ws_id is not None:
            with session_scope(SessionLocal) as db:
                ws_row = db.scalar(select(Workspace).where(Workspace.id == ws_id))
                if ws_row is not None:
                    db.delete(ws_row)
        try:
            qdrant_client.delete_collection(collection)
        except Exception:
            pass
        engine.dispose()


def test_local_pdf_upload_indexing_citations_truncation_and_error_handling(
    client, test_settings
):
    from pypdf import PdfWriter
    from qdrant_client import QdrantClient

    from app.api.deps import (
        get_embedding_provider,
        get_llm_provider,
        get_optional_object_storage,
        get_qdrant_store,
    )
    from app.core.security import create_access_token
    from app.embeddings.base import EmbeddingProvider
    from app.llm.base import GenerationConfig, LLMProvider, LLMResponse, LLMStreamChunk, ProviderHealth
    from app.storage.s3 import InMemoryObjectStorage
    from app.vector_store.qdrant_store import QdrantStore

    class _UploadEmbedder(EmbeddingProvider):
        model_name = "test/upload-pdf-3d"
        dimension = 3

        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            vecs: list[list[float]] = []
            for t in texts:
                low = t.lower()
                if "poirot" in low or "appointment" in low or "evidence" in low:
                    vecs.append([1.0, 0.0, 0.0])
                elif "qdrant" in low or "latency" in low:
                    vecs.append([0.0, 1.0, 0.0])
                else:
                    vecs.append([0.0, 0.0, 1.0])
            return vecs

        def health_check(self) -> dict[str, object]:
            return {"status": "ok"}

    class _UploadMockLLM(LLMProvider):
        provider_name = "mock-ollama"

        def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
            return LLMResponse(
                content="Poirot uncovered key timeline clues on page two [1].",
                model="llama3.2:latest",
                provider=self.provider_name,
                latency_ms=10.0,
            )

        def generate_stream(self, prompt: str, config: GenerationConfig | None = None):
            yield LLMStreamChunk(
                content="Poirot uncovered key timeline clues on page two [1].",
                done=True,
                model="llama3.2:latest",
                provider=self.provider_name,
            )

        def health_check(self) -> ProviderHealth:
            return ProviderHealth(provider=self.provider_name, status="ok", model_available=True)

        def get_available_models(self) -> list[str]:
            return ["llama3.2:latest"]

    embedder = _UploadEmbedder()
    storage = InMemoryObjectStorage()
    qdrant_store = QdrantStore(
        url=":memory:",
        collection_name=f"upload_pdf_{uuid.uuid4().hex[:8]}",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_optional_object_storage] = lambda: storage
    client.app.dependency_overrides[get_qdrant_store] = lambda: qdrant_store
    client.app.dependency_overrides[get_llm_provider] = lambda: _UploadMockLLM()

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pdf-upload@webmind.test", "password": "UploadPass123!"},
    )
    assert reg.status_code == 201
    tok, _ = create_access_token(subject=reg.json()["id"], settings=test_settings)
    alice = {"Authorization": f"Bearer {tok}"}

    other_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "pdf-upload-bob@webmind.test", "password": "UploadPass123!"},
    )
    bob_tok, _ = create_access_token(subject=other_reg.json()["id"], settings=test_settings)
    bob = {"Authorization": f"Bearer {bob_tok}"}

    ws_id = client.post("/api/v1/workspaces", json={"name": "Upload WS"}, headers=alice).json()["id"]
    proj_id = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws_id, "name": "Local Docs", "description": ""},
        headers=alice,
    ).json()["id"]

    # 1. Valid multi-page local PDF upload succeeds, indexes chunks, and answers Ask questions with page citations
    valid_pdf = _build_pdf_bytes(
        [
            "Page one introduces the authorized test manuscript and timeline evidence.",
            "Page two notes that Poirot verified key chronology facts cleanly.",
        ],
        title="Authorized Manuscript",
    )
    up_resp = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("Authorized_Manuscript.pdf", valid_pdf, "application/pdf")},
        headers=alice,
    )
    assert up_resp.status_code == 201
    doc_body = up_resp.json()
    assert doc_body["active_content_type"] == "application/pdf"
    assert doc_body["active_page_count"] == 2
    assert doc_body["active_truncated_pages"] is False
    assert doc_body["active_extraction_status"] == "extracted"
    assert doc_body["canonical_url"] == "upload://local/Authorized_Manuscript.pdf"

    ask_resp = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "question": "What timeline clues did Poirot verify?",
        },
        headers=alice,
    )
    assert ask_resp.status_code == 200
    ask_json = ask_resp.json()
    assert ask_json["insufficient_evidence"] is False
    assert ask_json["citations"]
    assert ask_json["citations"][0]["canonical_url"] == "upload://local/Authorized_Manuscript.pdf"
    assert any(p in (1, 2) for c in ask_json["citations"] for p in c["page_numbers"])

    # 2. Unauthorized user blocked from uploading to Alice's project
    deny_resp = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("hack.pdf", valid_pdf, "application/pdf")},
        headers=bob,
    )
    assert deny_resp.status_code == 403

    # 3. Scanned zero-text PDF, encrypted PDF, HTML disguise, and oversized upload fail cleanly
    scanned_resp = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("scanned.pdf", _build_pdf_bytes([None]), "application/pdf")},
        headers=alice,
    )
    assert scanned_resp.status_code == 422
    assert scanned_resp.json()["error"]["code"] == "pdf_scanned_no_text"

    enc_writer = PdfWriter()
    enc_writer.add_blank_page(width=400, height=400)
    enc_writer.encrypt("secret123")
    enc_buf = io.BytesIO()
    enc_writer.write(enc_buf)
    enc_resp = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("locked.pdf", enc_buf.getvalue(), "application/pdf")},
        headers=alice,
    )
    assert enc_resp.status_code == 422
    assert enc_resp.json()["error"]["code"] == "pdf_encrypted"

    html_resp = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("fake.pdf", b"<html><body>Not PDF</body></html>", "application/pdf")},
        headers=alice,
    )
    assert html_resp.status_code == 422
    assert html_resp.json()["error"]["code"] == "pdf_disguised_html"

    # 4. Page-cap truncation (> PDF_MAX_PAGES) sets active_truncated_pages=True visibly (Scenario C)
    original_max_pages = test_settings.PDF_MAX_PAGES
    test_settings.PDF_MAX_PAGES = 2
    try:
        long_pdf = _build_pdf_bytes(
            [
                "Page one text.",
                "Page two text.",
                "Page three secret ending beyond max_pages cap.",
            ]
        )
        trunc_resp = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("long_book.pdf", long_pdf, "application/pdf")},
            headers=alice,
        )
        assert trunc_resp.status_code == 201
        assert trunc_resp.json()["active_page_count"] == 3
        assert trunc_resp.json()["active_truncated_pages"] is True
    finally:
        test_settings.PDF_MAX_PAGES = original_max_pages


def test_large_pdf_batched_qdrant_upserts_later_batch_retrieval_and_200_page_truncation(
    client, test_settings
):
    from qdrant_client import QdrantClient

    from app.api.deps import (
        get_embedding_provider,
        get_llm_provider,
        get_optional_object_storage,
        get_qdrant_store,
    )
    from app.embeddings.base import EmbeddingProvider
    from app.llm.base import GenerationConfig, LLMProvider, LLMResponse, LLMStreamChunk, ProviderHealth
    from app.storage.s3 import InMemoryObjectStorage
    from app.vector_store.qdrant_store import QdrantStore

    class _LargePdfEmbedder(EmbeddingProvider):
        model_name = "test/large-pdf-4d"
        dimension = 4

        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            vecs: list[list[float]] = []
            for t in texts:
                low = t.lower()
                if "hyperion" in low or "9941" in low:
                    vecs.append([1.0, 0.0, 0.0, 0.0])
                elif "alpha-198" in low or "alpha198" in low:
                    vecs.append([0.0, 1.0, 0.0, 0.0])
                elif "omega-203" in low or "omega203" in low:
                    vecs.append([0.0, 0.0, 1.0, 0.0])
                else:
                    vecs.append([0.0, 0.0, 0.0, 1.0])
            return vecs

        def health_check(self) -> dict[str, object]:
            return {"status": "ok"}

    class _EchoCitedLLM(LLMProvider):
        provider_name = "mock-ollama"

        def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
            return LLMResponse(
                content="Verified fact from indexed PDF batch [1].",
                model="llama3.2:latest",
                provider=self.provider_name,
                latency_ms=8.0,
            )

        def generate_stream(self, prompt: str, config: GenerationConfig | None = None):
            yield LLMStreamChunk(
                content="Verified fact from indexed PDF batch [1].",
                done=True,
                model="llama3.2:latest",
                provider=self.provider_name,
            )

        def health_check(self) -> ProviderHealth:
            return ProviderHealth(provider=self.provider_name, status="ok", model_available=True)

        def get_available_models(self) -> list[str]:
            return ["llama3.2:latest"]

    embedder = _LargePdfEmbedder()
    storage = InMemoryObjectStorage()
    qdrant_client = QdrantClient(":memory:")
    upsert_batch_sizes: list[int] = []
    real_upsert = qdrant_client.upsert

    def _recording_upsert(*args, **kwargs):
        points = kwargs.get("points")
        if points is None and len(args) >= 2:
            points = args[1]
        upsert_batch_sizes.append(len(points))
        return real_upsert(*args, **kwargs)

    qdrant_client.upsert = _recording_upsert  # type: ignore[method-assign]
    qdrant_store = QdrantStore(
        url=":memory:",
        collection_name=f"large_pdf_{uuid.uuid4().hex[:8]}",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_optional_object_storage] = lambda: storage
    client.app.dependency_overrides[get_qdrant_store] = lambda: qdrant_store
    client.app.dependency_overrides[get_llm_provider] = lambda: _EchoCitedLLM()

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "large-pdf@webmind.test", "password": "LargePdfPass123!"},
    )
    assert reg.status_code == 201
    tok, _ = create_access_token(subject=reg.json()["id"], settings=test_settings)
    headers = {"Authorization": f"Bearer {tok}"}

    ws_id = client.post("/api/v1/workspaces", json={"name": "Large PDF WS"}, headers=headers).json()["id"]
    proj_id = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws_id, "name": "Large Book Ingestion", "description": ""},
        headers=headers,
    ).json()["id"]

    # 1. 130-page synthetic PDF -> 130 chunks (>100), batched Qdrant upserts [100, 30], later-batch retrieval
    pages_130 = [f"Background filler section number {i} without special beacons." for i in range(1, 131)]
    pages_130[124] = "Page 125 Hyperion-125 Vector Batch Beacon operates at 9941 Hz."
    pdf_130 = _build_pdf_bytes(pages_130, title="Large 130p Manual")

    up_130 = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("large_130p.pdf", pdf_130, "application/pdf")},
        headers=headers,
    )
    assert up_130.status_code == 201
    doc_130 = up_130.json()
    assert doc_130["active_page_count"] == 130
    assert doc_130["active_truncated_pages"] is False
    assert upsert_batch_sizes == [100, 30]
    assert sum(upsert_batch_sizes) == 130

    ask_125 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "question": "Hyperion-125 Vector Batch Beacon 9941",
        },
        headers=headers,
    )
    assert ask_125.status_code == 200
    body_125 = ask_125.json()
    assert body_125["insufficient_evidence"] is False
    assert body_125["citations"][0]["page_number"] == 125
    assert body_125["citations"][0]["page_numbers"] == [125]
    assert body_125["citations"][0]["dense_score"] is not None

    # 2. 205-page synthetic PDF exceeding default 200-page limit (PDF_MAX_PAGES=200)
    upsert_batch_sizes.clear()
    pages_205 = [f"Chapter page {i} standard archive content." for i in range(1, 206)]
    pages_205[197] = "Page 198 Alpha-198 telemetry token verified before cap."
    pages_205[202] = "Page 203 Omega-203 hidden epilogue past 200-page limit."
    pdf_205 = _build_pdf_bytes(pages_205, title="Massive 205p Book")

    up_205 = client.post(
        "/api/v1/sources/upload-pdf",
        data={"project_id": proj_id},
        files={"file": ("massive_205p.pdf", pdf_205, "application/pdf")},
        headers=headers,
    )
    assert up_205.status_code == 201
    doc_205 = up_205.json()
    assert test_settings.PDF_MAX_PAGES == 200
    assert doc_205["active_page_count"] == 205
    assert doc_205["active_truncated_pages"] is True
    assert upsert_batch_sizes == [100, 100]

    ask_198 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "question": "Alpha-198 telemetry token",
        },
        headers=headers,
    )
    assert ask_198.status_code == 200
    assert ask_198.json()["insufficient_evidence"] is False
    assert ask_198.json()["citations"][0]["page_numbers"] == [198]

    ask_203 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "question": "Omega-203 hidden epilogue",
        },
        headers=headers,
    )
    assert ask_203.status_code == 200
    body_203 = ask_203.json()
    assert all(
        "omega-203" not in c["excerpt"].lower() and all(p <= 200 for p in c["page_numbers"])
        for c in body_203["citations"]
    )
    # Confirm via DB + SparseBM25Retriever that zero indexed chunks come from pages > 200
    from app.retrieval.types import RetrievalScope

    engine = build_engine(test_settings.DATABASE_URL)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with session_scope(SessionLocal) as db:
            sparse_203 = SparseBM25Retriever().retrieve(
                db=db,
                scope=RetrievalScope(workspace_id=uuid.UUID(ws_id), project_id=uuid.UUID(proj_id)),
                query="Omega-203",
                top_k=5,
            )
            assert sparse_203 == []
    finally:
        engine.dispose()


def test_local_pdf_upload_security_sanitization_size_auth_cleanup_and_recovery(
    client, test_settings
):
    import tempfile
    from qdrant_client import QdrantClient

    from app.api.deps import (
        get_embedding_provider,
        get_optional_object_storage,
        get_qdrant_store,
    )
    from app.embeddings.base import EmbeddingProvider
    from app.services.ingestion_service import _sanitize_uploaded_filename
    from app.storage.s3 import InMemoryObjectStorage
    from app.vector_store.qdrant_store import QdrantStore

    # 1. Filename sanitization across traversal, Windows slashes, invalid chars, empties, and >160-char stems
    assert _sanitize_uploaded_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert _sanitize_uploaded_filename(r"C:\Users\Alice\..\secret file?.pdf") == "secret-file.pdf"
    assert _sanitize_uploaded_filename(None) == "uploaded-document.pdf"
    assert _sanitize_uploaded_filename("...") == "uploaded-document.pdf"
    assert _sanitize_uploaded_filename(".pdf") == "uploaded-document.pdf"
    long_safe = _sanitize_uploaded_filename(("x" * 220) + ".pdf")
    assert len(long_safe) <= 160 and long_safe.endswith(".pdf")

    class _Stub3dEmbedder(EmbeddingProvider):
        model_name = "test/sec-upload-3d"
        dimension = 3

        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            return [[0.5, 0.5, 0.5] for _ in texts]

        def health_check(self) -> dict[str, object]:
            return {"status": "ok"}

    embedder = _Stub3dEmbedder()
    storage = InMemoryObjectStorage()
    qdrant_client = QdrantClient(":memory:")
    qdrant_store = QdrantStore(
        url=":memory:",
        collection_name=f"sec_pdf_{uuid.uuid4().hex[:8]}",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_optional_object_storage] = lambda: storage
    client.app.dependency_overrides[get_qdrant_store] = lambda: qdrant_store

    alice_id = client.post(
        "/api/v1/auth/register",
        json={"email": "sec-alice@webmind.test", "password": "StrongPassword123!"},
    ).json()["id"]
    alice_tok, _ = create_access_token(subject=alice_id, settings=test_settings)
    alice = {"Authorization": f"Bearer {alice_tok}"}

    viewer_id = client.post(
        "/api/v1/auth/register",
        json={"email": "sec-viewer@webmind.test", "password": "StrongPassword123!"},
    ).json()["id"]
    viewer_tok, _ = create_access_token(subject=viewer_id, settings=test_settings)
    viewer = {"Authorization": f"Bearer {viewer_tok}"}

    outsider_id = client.post(
        "/api/v1/auth/register",
        json={"email": "sec-outsider@webmind.test", "password": "StrongPassword123!"},
    ).json()["id"]
    outsider_tok, _ = create_access_token(subject=outsider_id, settings=test_settings)
    outsider = {"Authorization": f"Bearer {outsider_tok}"}

    ws_id = client.post("/api/v1/workspaces", json={"name": "Sec WS"}, headers=alice).json()["id"]
    proj_id = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws_id, "name": "Sec Proj", "description": ""},
        headers=alice,
    ).json()["id"]

    # Add viewer member directly with read-only role
    engine = build_engine(test_settings.DATABASE_URL)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    valid_pdf = _build_pdf_bytes(["Baseline recoverable security verification PDF page one."])
    try:
        with session_scope(SessionLocal) as db:
            db.add(
                WorkspaceMember(
                    workspace_id=uuid.UUID(ws_id),
                    user_id=uuid.UUID(viewer_id),
                    role="viewer",
                )
            )

        # 2. Authentication & workspace/project/role authorization
        unauth = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("doc.pdf", valid_pdf, "application/pdf")},
        )
        assert unauth.status_code == 401

        viewer_deny = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("doc.pdf", valid_pdf, "application/pdf")},
            headers=viewer,
        )
        assert viewer_deny.status_code == 403

        outsider_deny = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("doc.pdf", valid_pdf, "application/pdf")},
            headers=outsider,
        )
        assert outsider_deny.status_code == 403

        # 3. Signature & invalid file rejection (empty, plain text, polyglot PNG+%PDF-, HTML)
        for bad_name, bad_bytes, expected_code in [
            ("empty.pdf", b"", "invalid_pdf_signature"),
            ("notes.txt", b"Plain text payload without signature", "invalid_pdf_signature"),
            ("polyglot.pdf", b"\x89PNG\r\n\x1a\n" + valid_pdf, "invalid_pdf_signature"),
            ("login.pdf", b"<html><body>Sign in</body></html>", "pdf_disguised_html"),
        ]:
            bad_resp = client.post(
                "/api/v1/sources/upload-pdf",
                data={"project_id": proj_id},
                files={"file": (bad_name, bad_bytes, "application/pdf")},
                headers=alice,
            )
            assert bad_resp.status_code == 422
            assert bad_resp.json()["error"]["code"] == expected_code

        # 4. File size enforcement (413) & OS temp-file cleanup (>1MB SpooledTemporaryFile spill)
        tmp_dir = tempfile.gettempdir()
        before_tmp = set(os.listdir(tmp_dir))
        orig_max_bytes = test_settings.PDF_MAX_DOWNLOAD_BYTES
        test_settings.PDF_MAX_DOWNLOAD_BYTES = 1_200_000
        try:
            oversized_payload = valid_pdf + (b"\n%padding" * 170_000)  # ~1.36 MB (>1MB spool)
            oversized_resp = client.post(
                "/api/v1/sources/upload-pdf",
                data={"project_id": proj_id},
                files={"file": ("oversized.pdf", oversized_payload, "application/pdf")},
                headers=alice,
            )
            assert oversized_resp.status_code == 413
            assert oversized_resp.json()["error"]["code"] == "pdf_file_too_large"
        finally:
            test_settings.PDF_MAX_DOWNLOAD_BYTES = orig_max_bytes
        after_tmp = set(os.listdir(tmp_dir))
        assert after_tmp - before_tmp == set()

        # 5. Failed-upload recovery:
        # 5a) Valid v1 remains intact after corrupted upload on same filename, and later valid v2 recovers cleanly
        v1_resp = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("recovery.pdf", valid_pdf, "application/pdf")},
            headers=alice,
        )
        assert v1_resp.status_code == 201
        v1_active_id = v1_resp.json()["active_version_id"]

        bad_reupload = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={"file": ("recovery.pdf", b"%PDF-1.7\nbroken", "application/pdf")},
            headers=alice,
        )
        assert bad_reupload.status_code == 422

        docs_after_bad = client.get(f"/api/v1/documents?project_id={proj_id}", headers=alice).json()
        assert len(docs_after_bad) == 1
        assert docs_after_bad[0]["active_version_id"] == v1_active_id
        assert docs_after_bad[0]["status"] == "indexed"

        # 5b) Transient Qdrant upsert failure leaves recoverable FAILED outbox + "indexing" status, then recovers
        real_upsert = qdrant_client.upsert

        def _failing_upsert(*args, **kwargs):
            raise RuntimeError("Simulated Qdrant outage")

        qdrant_client.upsert = _failing_upsert  # type: ignore[method-assign]
        try:
            outbox_fail_resp = client.post(
                "/api/v1/sources/upload-pdf",
                data={"project_id": proj_id},
                files={
                    "file": (
                        "outbox_recover.pdf",
                        _build_pdf_bytes(["Outbox transient failure recovery content."]),
                        "application/pdf",
                    )
                },
                headers=alice,
            )
            assert outbox_fail_resp.status_code == 201
            assert outbox_fail_resp.json()["status"] == "indexing"
        finally:
            qdrant_client.upsert = real_upsert  # type: ignore[method-assign]

        with session_scope(SessionLocal) as db:
            failed_ev = db.scalar(
                select(VectorCleanupOutbox).where(
                    VectorCleanupOutbox.document_id == uuid.UUID(outbox_fail_resp.json()["id"]),
                    VectorCleanupOutbox.operation_type == "upsert",
                )
            )
            assert failed_ev is not None
            assert failed_ev.status == OutboxStatus.PENDING.value
            assert failed_ev.attempts == 1
            assert "Simulated Qdrant outage" in (failed_ev.last_error or "")
            processed = process_outbox_event(
                db,
                failed_ev.id,
                qdrant=qdrant_store,
                embedder=embedder,
                storage=storage,
                include_failed=True,
            )
            assert processed is not None
            assert processed.status == OutboxStatus.COMPLETED.value

        # Successful follow-up re-upload sets source status back to "indexed"
        recovered_reupload = client.post(
            "/api/v1/sources/upload-pdf",
            data={"project_id": proj_id},
            files={
                "file": (
                    "outbox_recover.pdf",
                    _build_pdf_bytes(["Outbox transient failure recovery content."]),
                    "application/pdf",
                )
            },
            headers=alice,
        )
        assert recovered_reupload.status_code == 201
        sources_list = client.get(f"/api/v1/sources?project_id={proj_id}", headers=alice).json()
        rec_src = next(s for s in sources_list if s["canonical_url"] == "upload://local/outbox_recover.pdf")
        assert rec_src["status"] == "indexed"
    finally:
        engine.dispose()

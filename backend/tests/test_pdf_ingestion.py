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

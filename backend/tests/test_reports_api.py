
"""Backend tests for M5 structured research reports, PDF export, and document active metadata."""

import io
import json
import os
import uuid

from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_rag_service
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import build_engine, get_db, session_scope
from app.embeddings.base import EmbeddingProvider
from app.llm.base import (
    GenerationConfig,
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    ProviderHealth,
)
from app.main import app as fastapi_app
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.rag.service import GroundedRAGService
from app.retrieval.dense import DenseRetriever
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.sparse import SparseBM25Retriever
from app.services.url_utils import compute_url_hash
from app.vector_store.qdrant_store import QdrantStore, VectorChunkRecord


class _StubEmbedder(EmbeddingProvider):
    model_name = "sentence-transformers/all-MiniLM-L6-v2"
    dimension = 4

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.8, 0.2, 0.1, 0.1] for _ in texts]

    def health_check(self) -> dict[str, object]:
        return {"provider": "mock", "model": self.model_name, "dimension": self.dimension}


class _ReportStubLLM(LLMProvider):
    provider_name = "ollama"
    model_name = "llama3.2:latest"

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls = 0

    def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            content=self.content,
            model=self.model_name,
            provider=self.provider_name,
            latency_ms=14.2,
            prompt_tokens=150,
            completion_tokens=80,
            total_tokens=230,
        )

    def generate_stream(self, prompt: str, config: GenerationConfig | None = None):
        yield LLMStreamChunk(
            content=self.content,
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


def _seed_workspace_with_html_and_pdf(SessionLocal, qdrant: QdrantStore, embedder: EmbeddingProvider):
    with session_scope(SessionLocal) as db:
        alice = User(email="alice-rep@test.local", password_hash=hash_password("Pass1234!"))
        bob = User(email="bob-rep@test.local", password_hash=hash_password("Pass1234!"))
        db.add_all([alice, bob])
        db.flush()

        ws = Workspace(name="Reports WS", owner_id=alice.id)
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=alice.id, role="owner"))

        proj = Project(workspace_id=ws.id, name="Reports Project", description="Grounded research")
        other_proj = Project(workspace_id=ws.id, name="Empty Project", description="No docs")
        db.add_all([proj, other_proj])
        db.flush()

        html_url = "https://docs.example.com/overview"
        pdf_url = "https://docs.example.com/download?id=42&mode=pdf"
        html_src = DataSource(
            project_id=proj.id,
            url=html_url,
            canonical_url=html_url,
            url_hash=compute_url_hash(html_url),
            domain="docs.example.com",
            status="indexed",
        )
        pdf_src = DataSource(
            project_id=proj.id,
            url=pdf_url,
            canonical_url=pdf_url,
            url_hash=compute_url_hash(pdf_url),
            domain="docs.example.com",
            status="indexed",
        )
        db.add_all([html_src, pdf_src])
        db.flush()

        html_doc = Document(
            data_source_id=html_src.id,
            project_id=proj.id,
            workspace_id=ws.id,
            canonical_url=html_url,
            url_hash=compute_url_hash(html_url),
            title="WebMind Architecture Overview",
            status="indexed",
        )
        pdf_doc = Document(
            data_source_id=pdf_src.id,
            project_id=proj.id,
            workspace_id=ws.id,
            canonical_url=pdf_url,
            url_hash=compute_url_hash(pdf_url),
            title="Hybrid Retrieval Benchmark PDF",
            status="indexed",
        )
        db.add_all([html_doc, pdf_doc])
        db.flush()

        html_ver = DocumentVersion(
            document_id=html_doc.id,
            version_number=1,
            content_hash="h" * 64,
            title=html_doc.title,
            content_type="text/html",
            extracted_text="WebMind combines Qdrant dense search and PostgreSQL BM25.",
            extraction_metadata={"extractor": "requests_bs4", "extraction_status": "extracted"},
        )
        pdf_ver = DocumentVersion(
            document_id=pdf_doc.id,
            version_number=1,
            content_hash="p" * 64,
            title=pdf_doc.title,
            content_type="application/pdf",
            extracted_text="Benchmark page 3 shows Hybrid RRF achieves low latency under local Ollama.",
            extraction_metadata={
                "extractor": "pypdf",
                "extraction_status": "extracted",
                "page_count": 3,
                "source_pdf_url": pdf_url,
            },
        )
        db.add_all([html_ver, pdf_ver])
        db.flush()

        html_doc.active_version_id = html_ver.id
        pdf_doc.active_version_id = pdf_ver.id

        c1_id, c2_id = uuid.uuid4(), uuid.uuid4()
        c1 = DocumentChunk(
            id=c1_id,
            document_version_id=html_ver.id,
            chunk_index=0,
            text="WebMind combines Qdrant dense search and PostgreSQL BM25 with RRF.",
            token_count=12,
            content_hash="1" * 64,
            chunk_metadata={"section_heading": "Architecture"},
            vector_point_id=uuid.UUID(QdrantStore.build_chunk_point_id(c1_id, embedder.model_name)),
        )
        c2 = DocumentChunk(
            id=c2_id,
            document_version_id=pdf_ver.id,
            chunk_index=0,
            text="Page 3 benchmark shows Hybrid RRF achieves low latency under local Ollama inference.",
            token_count=14,
            content_hash="2" * 64,
            chunk_metadata={"section_heading": "Page 3", "page_number": 3, "page_numbers": [3]},
            vector_point_id=uuid.UUID(QdrantStore.build_chunk_point_id(c2_id, embedder.model_name)),
        )
        db.add_all([c1, c2])
        db.flush()

        vecs = embedder.embed_texts([c1.text, c2.text])
        qdrant.upsert_chunks(
            [
                VectorChunkRecord(
                    workspace_id=ws.id,
                    project_id=proj.id,
                    source_id=html_src.id,
                    document_id=html_doc.id,
                    document_version_id=html_ver.id,
                    chunk_id=c1_id,
                    canonical_url=html_url,
                    chunk_index=0,
                    vector=vecs[0],
                    text_preview=c1.text[:100],
                ),
                VectorChunkRecord(
                    workspace_id=ws.id,
                    project_id=proj.id,
                    source_id=pdf_src.id,
                    document_id=pdf_doc.id,
                    document_version_id=pdf_ver.id,
                    chunk_id=c2_id,
                    canonical_url=pdf_url,
                    chunk_index=0,
                    vector=vecs[1],
                    text_preview=c2.text[:100],
                ),
            ]
        )

        return {
            "alice_id": alice.id,
            "bob_id": bob.id,
            "ws_id": ws.id,
            "proj_id": proj.id,
            "empty_proj_id": other_proj.id,
            "html_src_id": html_src.id,
            "pdf_src_id": pdf_src.id,
        }


def test_reports_generation_pdf_export_authorization_and_document_metadata(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'm5_reports.db'}")
    from app.db.base import Base
    import app.models  # noqa: F401

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    embedder = _StubEmbedder()
    qdrant = QdrantStore(
        url="http://localhost:6333",
        collection_name="m5_reports_test",
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=QdrantClient(":memory:"),
    )
    ids = _seed_workspace_with_html_and_pdf(SessionLocal, qdrant, embedder)

    llm = _ReportStubLLM(
        json.dumps(
            {
                "title": "Hybrid RAG & Local Ollama Report",
                "executive_summary": "WebMind merges dense Qdrant retrieval with BM25 [1] and runs on Ollama [2][99].",
                "key_findings": [
                    {
                        "heading": "Hybrid Retrieval Pipeline",
                        "summary": "Qdrant dense vectors combine with PostgreSQL BM25 via RRF [1].",
                    },
                    {
                        "heading": "Local PDF Benchmark Results",
                        "summary": "Benchmark data confirms low latency on Page 3 [2].",
                    },
                ],
                "comparative_analysis": "HTML architecture docs [1] explain the pipeline while PDF benchmarks [2] measure runtime latency.",
                "limitations_and_gaps": ["Evaluated against 2 project sources only."],
                "conclusion": "Hybrid RRF delivers grounded citations across HTML and PDF sources [1][2].",
            }
        )
    )

    def _override_db():
        with session_scope(SessionLocal) as db:
            yield db

    def _override_rag():
        retriever = HybridRetriever(
            dense_retriever=DenseRetriever(qdrant_store=qdrant, embedding_provider=embedder),
            sparse_retriever=SparseBM25Retriever(),
            reranker=None,
        )
        return GroundedRAGService(
            hybrid_retriever=retriever,
            llm_provider=llm,
            settings=get_settings(),
        )

    fastapi_app.dependency_overrides[get_db] = _override_db
    fastapi_app.dependency_overrides[get_rag_service] = _override_rag
    try:
        alice_token, _ = create_access_token(subject=str(ids["alice_id"]), settings=get_settings())
        bob_token, _ = create_access_token(subject=str(ids["bob_id"]), settings=get_settings())

        with TestClient(fastapi_app) as client:
            # 1. Auth & validation checks
            unauth = client.post(
                "/api/v1/reports",
                json={
                    "workspace_id": str(ids["ws_id"]),
                    "project_id": str(ids["proj_id"]),
                    "research_objective": "Summarize retrieval",
                },
            )
            assert unauth.status_code == 401

            blank = client.post(
                "/api/v1/reports",
                headers={"Authorization": f"Bearer {alice_token}"},
                json={
                    "workspace_id": str(ids["ws_id"]),
                    "project_id": str(ids["proj_id"]),
                    "research_objective": "   ",
                },
            )
            assert blank.status_code == 422

            # 2. Documents endpoint exposes active HTML/PDF metadata
            docs_resp = client.get(
                f"/api/v1/documents?project_id={ids['proj_id']}",
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert docs_resp.status_code == 200
            docs_by_url = {d["canonical_url"]: d for d in docs_resp.json()}
            assert docs_by_url["https://docs.example.com/overview"]["active_content_type"] == "text/html"
            assert docs_by_url["https://docs.example.com/download?id=42&mode=pdf"]["active_content_type"] == "application/pdf"
            assert docs_by_url["https://docs.example.com/download?id=42&mode=pdf"]["active_page_count"] == 3

            # 3. Generate structured grounded report
            create_resp = client.post(
                "/api/v1/reports",
                headers={"Authorization": f"Bearer {alice_token}"},
                json={
                    "workspace_id": str(ids["ws_id"]),
                    "project_id": str(ids["proj_id"]),
                    "research_objective": "How does WebMind hybrid retrieval work with Ollama?",
                },
            )
            assert create_resp.status_code == 201, create_resp.text
            rep = create_resp.json()
            assert rep["title"] == "Hybrid RAG & Local Ollama Report"
            assert rep["insufficient_evidence"] is False
            # Fabricated [99] stripped cleanly
            assert "[99]" not in rep["executive_summary"]
            assert len(rep["sources_examined"]) == 2
            assert rep["comparative_analysis"] is not None
            pdf_refs = [r for r in rep["references"] if r["content_type"] == "application/pdf"]
            assert pdf_refs and pdf_refs[0]["page_label"] == "Page 3"

            # 4. Cross-tenant isolation enforced for Bob
            forbid_get = client.get(
                f"/api/v1/reports/{rep['id']}",
                headers={"Authorization": f"Bearer {bob_token}"},
            )
            assert forbid_get.status_code == 403
            forbid_pdf = client.get(
                f"/api/v1/reports/{rep['id']}/pdf",
                headers={"Authorization": f"Bearer {bob_token}"},
            )
            assert forbid_pdf.status_code == 403

            # 5. Export valid formatted PDF binary
            pdf_resp = client.get(
                f"/api/v1/reports/{rep['id']}/pdf",
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert pdf_resp.status_code == 200
            assert pdf_resp.headers["content-type"] == "application/pdf"
            assert "attachment;" in pdf_resp.headers.get("content-disposition", "")
            assert pdf_resp.content.startswith(b"%PDF-")

            reader = PdfReader(io.BytesIO(pdf_resp.content))
            extracted_pdf_text = "\n".join((p.extract_text() or "") for p in reader.pages)
            assert "Hybrid RAG & Local Ollama Report" in extracted_pdf_text
            assert "Page 3" in extracted_pdf_text
            assert "download?id=42&mode=pdf" in extracted_pdf_text

            # 6. Insufficient evidence report skips LLM cleanly
            calls_before = llm.calls
            empty_resp = client.post(
                "/api/v1/reports",
                headers={"Authorization": f"Bearer {alice_token}"},
                json={
                    "workspace_id": str(ids["ws_id"]),
                    "project_id": str(ids["empty_proj_id"]),
                    "research_objective": "Anything here?",
                },
            )
            assert empty_resp.status_code == 201
            empty_rep = empty_resp.json()
            assert empty_rep["insufficient_evidence"] is True
            assert empty_rep["references"] == []
            assert llm.calls == calls_before

            # 7. List reports returns both persisted reports
            list_resp = client.get(
                f"/api/v1/reports?workspace_id={ids['ws_id']}",
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert list_resp.status_code == 200
            assert len(list_resp.json()) == 2
    finally:
        fastapi_app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_QDRANT_URL"),
    reason="TEST_DATABASE_URL and TEST_QDRANT_URL required for live Postgres/Qdrant M5 test",
)
def test_live_postgres_qdrant_report_persistence_and_pdf_export(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    collection = f"webmind_m5_live_{uuid.uuid4().hex[:8]}"
    qdrant_client = QdrantClient(url=os.environ["TEST_QDRANT_URL"])
    embedder = _StubEmbedder()
    qdrant = QdrantStore(
        url=os.environ["TEST_QDRANT_URL"],
        collection_name=collection,
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )
    llm = _ReportStubLLM(
        json.dumps(
            {
                "title": "Live Postgres M5 Report",
                "executive_summary": "Live hybrid search works with PDF citations [2].",
                "key_findings": [
                    {
                        "heading": "Live Hybrid Retrieval",
                        "summary": "PostgreSQL BM25 pairs with Qdrant vectors [1][2].",
                    }
                ],
                "comparative_analysis": "HTML [1] and PDF [2] corroborate each other.",
                "limitations_and_gaps": ["Live smoke scope."],
                "conclusion": "Verified against live Postgres 0006 + Qdrant [1][2].",
            }
        )
    )

    ids = _seed_workspace_with_html_and_pdf(SessionLocal, qdrant, embedder)

    def _override_db():
        with session_scope(SessionLocal) as db:
            yield db

    def _override_rag():
        retriever = HybridRetriever(
            dense_retriever=DenseRetriever(qdrant_store=qdrant, embedding_provider=embedder),
            sparse_retriever=SparseBM25Retriever(),
            reranker=None,
        )
        return GroundedRAGService(
            hybrid_retriever=retriever,
            llm_provider=llm,
            settings=get_settings(),
        )

    fastapi_app.dependency_overrides[get_db] = _override_db
    fastapi_app.dependency_overrides[get_rag_service] = _override_rag
    try:
        token, _ = create_access_token(subject=str(ids["alice_id"]), settings=get_settings())
        with TestClient(fastapi_app) as client:
            resp = client.post(
                "/api/v1/reports",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "workspace_id": str(ids["ws_id"]),
                    "project_id": str(ids["proj_id"]),
                    "research_objective": "How does hybrid retrieval run against Qdrant and Ollama?",
                },
            )
            assert resp.status_code == 201, resp.text
            rep = resp.json()
            assert rep["title"] == "Live Postgres M5 Report"
            assert any(r["page_label"] == "Page 3" for r in rep["references"])

            pdf_resp = client.get(
                f"/api/v1/reports/{rep['id']}/pdf",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert pdf_resp.status_code == 200
            assert pdf_resp.content.startswith(b"%PDF-")
            reader = PdfReader(io.BytesIO(pdf_resp.content))
            assert "Live Postgres M5 Report" in (reader.pages[0].extract_text() or "")
    finally:
        fastapi_app.dependency_overrides.clear()
        with session_scope(SessionLocal) as db:
            ws_row = db.scalar(select(Workspace).where(Workspace.id == ids["ws_id"]))
            if ws_row is not None:
                db.delete(ws_row)
            db.flush()
            for user_id in (ids["alice_id"], ids["bob_id"]):
                user = db.scalar(select(User).where(User.id == user_id))
                if user is not None:
                    db.delete(user)
        try:
            qdrant_client.delete_collection(collection)
        except Exception:
            pass
        engine.dispose()

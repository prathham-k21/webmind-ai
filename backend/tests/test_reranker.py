"""Unit and live integration tests for M4.3 local Cross-Encoder reranking."""

from collections.abc import Sequence
import hashlib
import os
import sys
from types import ModuleType
import uuid

from qdrant_client import QdrantClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import build_engine
from app.embeddings.sentence_transformers_provider import SentenceTransformersEmbeddingProvider
from app.llm.hardware import HardwareProfile
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.retrieval import (
    BaseRetriever,
    DenseRetriever,
    HybridRetriever,
    LocalCrossEncoderReranker,
    RerankerError,
    RerankerProvider,
    RetrievalScope,
    RetrievedPassage,
    SparseBM25Retriever,
    create_reranker_provider,
)
import app.retrieval.reranker as reranker_mod
from app.vector_store.qdrant_store import QdrantStore, VectorChunkRecord


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _make_passage(
    *,
    chunk_id: uuid.UUID | None = None,
    ws_id: uuid.UUID | None = None,
    proj_id: uuid.UUID | None = None,
    src_id: uuid.UUID | None = None,
    doc_id: uuid.UUID | None = None,
    ver_id: uuid.UUID | None = None,
    score: float = 0.5,
    text: str = "Valid active passage text",
    retriever: str = "dense",
) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=chunk_id or uuid.uuid4(),
        document_id=doc_id or uuid.uuid4(),
        document_version_id=ver_id or uuid.uuid4(),
        version_number=1,
        source_id=src_id or uuid.uuid4(),
        project_id=proj_id or uuid.uuid4(),
        workspace_id=ws_id or uuid.uuid4(),
        canonical_url="https://docs.example.com/item",
        title="Doc Title",
        section_heading="Section",
        chunk_index=0,
        text=text,
        token_count=len(text.split()),
        content_hash="abc",
        score=score,
        dense_score=score if retriever == "dense" else None,
        sparse_score=score if retriever == "sparse" else None,
        bm25_score=score if retriever == "sparse" else None,
        retriever=retriever,
    )


def test_local_cross_encoder_lazy_loading_singleton_cache_and_batching(monkeypatch):
    reranker_mod._RERANKER_CACHE.clear()
    load_calls: list[tuple[str, str]] = []
    predict_calls: list[tuple[list[tuple[str, str]], int]] = []

    class _FakeCrossEncoder:
        def __init__(self, model_name: str, device: str = "cpu") -> None:
            load_calls.append((model_name, device))

        def predict(self, pairs, batch_size: int = 16, show_progress_bar: bool = False):
            predict_calls.append((list(pairs), batch_size))
            return [0.15 * (idx + 1) for idx in range(len(pairs))]

    fake_st = ModuleType("sentence_transformers")
    fake_st.CrossEncoder = _FakeCrossEncoder
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)
    monkeypatch.setattr(
        reranker_mod,
        "detect_hardware",
        lambda: HardwareProfile(
            cpu_count=4,
            torch_installed=True,
            cuda_available=False,
            cuda_device_count=0,
            recommended_device="cpu",
        ),
    )

    provider = LocalCrossEncoderReranker(
        model_name="cross-encoder/ms-marco-MiniLM-L-6-v2",
        device="auto",
        batch_size=2,
    )
    # Lazy loading: model must NOT load during instantiation or health_check
    assert load_calls == []
    assert provider.health_check()["model_loaded"] is False

    scores = provider.score_pairs("hybrid search", ["first passage", "second passage", "third passage"])
    assert len(load_calls) == 1
    assert load_calls[0] == ("cross-encoder/ms-marco-MiniLM-L-6-v2", "cpu")
    assert provider.health_check()["model_loaded"] is True
    assert predict_calls == [
        (
            [
                ("hybrid search", "first passage"),
                ("hybrid search", "second passage"),
                ("hybrid search", "third passage"),
            ],
            2,
        )
    ]
    assert scores == pytest.approx([0.15, 0.30, 0.45], rel=1e-9)

    # Second provider instance with same (model, device) reuses cached singleton
    provider2 = LocalCrossEncoderReranker(
        model_name="cross-encoder/ms-marco-MiniLM-L-6-v2",
        device="cpu",
        batch_size=4,
    )
    provider2.score_pairs("hybrid search", ["another"])
    assert len(load_calls) == 1


def test_reranker_device_selection_cpu_fallback_and_cuda_mock(monkeypatch):
    reranker_mod._RERANKER_CACHE.clear()

    monkeypatch.setattr(
        reranker_mod,
        "detect_hardware",
        lambda: HardwareProfile(
            cpu_count=4,
            torch_installed=True,
            cuda_available=False,
            cuda_device_count=0,
            recommended_device="cpu",
        ),
    )
    assert LocalCrossEncoderReranker(device="auto").device == "cpu"
    assert LocalCrossEncoderReranker(device="cuda").device == "cpu"

    monkeypatch.setattr(
        reranker_mod,
        "detect_hardware",
        lambda: HardwareProfile(
            cpu_count=4,
            torch_installed=True,
            cuda_available=True,
            cuda_device_count=1,
            recommended_device="cuda",
        ),
    )
    assert LocalCrossEncoderReranker(device="auto").device == "cuda"
    assert LocalCrossEncoderReranker(device="cuda").device == "cuda"
    assert LocalCrossEncoderReranker(device="cpu").device == "cpu"


def test_reranker_empty_candidates_blank_query_and_whitespace_passages(monkeypatch):
    reranker_mod._RERANKER_CACHE.clear()
    seen_pairs: list[tuple[str, str]] = []

    class _FakeCrossEncoder:
        def __init__(self, model_name: str, device: str = "cpu") -> None:
            pass

        def predict(self, pairs, batch_size: int = 16, show_progress_bar: bool = False):
            seen_pairs.extend(pairs)
            return [2.5 for _ in pairs]

    fake_st = ModuleType("sentence_transformers")
    fake_st.CrossEncoder = _FakeCrossEncoder
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)
    monkeypatch.setattr(
        reranker_mod,
        "detect_hardware",
        lambda: HardwareProfile(
            cpu_count=4,
            torch_installed=True,
            cuda_available=False,
            cuda_device_count=0,
            recommended_device="cpu",
        ),
    )

    provider = create_reranker_provider(Settings())
    assert provider.score_pairs("query", []) == []
    assert provider.score_pairs("   ", ["a", "b"]) == [0.0, 0.0]
    assert seen_pairs == []

    # Whitespace/empty passages stay finite low scores without crashing or invoking predict on blanks
    mixed = provider.score_pairs("oauth", ["   ", "real evidence passage", ""])
    assert seen_pairs == [("oauth", "real evidence passage")]
    assert mixed[1] == pytest.approx(2.5)
    assert mixed[0] < mixed[1]
    assert mixed[2] < mixed[1]


def test_reranker_handles_model_load_and_inference_failures(monkeypatch):
    reranker_mod._RERANKER_CACHE.clear()

    class _BrokenLoad:
        def __init__(self, model_name: str, device: str = "cpu") -> None:
            raise OSError("network offline and model missing locally")

    fake_st = ModuleType("sentence_transformers")
    fake_st.CrossEncoder = _BrokenLoad
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

    bad_provider = LocalCrossEncoderReranker(model_name="broken/model", device="cpu")
    with pytest.raises(RerankerError) as exc_info:
        bad_provider.score_pairs("query", ["text"])
    assert exc_info.value.code == "reranker_model_unavailable"

    class _BrokenPredict:
        def __init__(self, model_name: str, device: str = "cpu") -> None:
            pass

        def predict(self, pairs, batch_size: int = 16, show_progress_bar: bool = False):
            raise RuntimeError("CUDA OOM")

    fake_st.CrossEncoder = _BrokenPredict
    reranker_mod._RERANKER_CACHE.clear()
    err_provider = LocalCrossEncoderReranker(model_name="broken/predict", device="cpu")
    with pytest.raises(RerankerError) as pred_exc:
        err_provider.score_pairs("query", ["text"])
    assert pred_exc.value.code == "reranker_inference_failed"


def _seed_tenant(db, *, suffix: str):
    user = User(
        email=f"m43-{suffix}-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("RerankPass123!"),
        is_active=True,
    )
    db.add(user)
    db.flush()
    ws = Workspace(name=f"WS {suffix}", owner_id=user.id)
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=WorkspaceRole.OWNER))
    proj = Project(workspace_id=ws.id, name=f"Proj {suffix}", description="")
    db.add(proj)
    db.flush()
    url = f"https://{suffix}.example.com"
    src = DataSource(
        project_id=proj.id,
        url=url,
        canonical_url=url,
        url_hash=_sha256(url),
        domain=f"{suffix}.example.com",
        status="active",
    )
    db.add(src)
    db.flush()
    return user, ws, proj, src


def _add_doc_versions(db, *, ws_id, src: DataSource, slug: str, title: str, texts: list[str]):
    url = f"{src.canonical_url}/{slug}"
    doc = Document(
        data_source_id=src.id,
        project_id=src.project_id,
        workspace_id=ws_id,
        canonical_url=url,
        url_hash=_sha256(url),
        title=title,
        content_hash=_sha256(url),
        status="indexed",
    )
    db.add(doc)
    db.flush()
    created = []
    for ver_idx, body in enumerate(texts, start=1):
        ver = DocumentVersion(
            document_id=doc.id,
            version_number=ver_idx,
            content_hash=_sha256(f"{slug}:{ver_idx}:{body}"),
            title=title,
            extracted_text=body,
            content_type="text/html",
            storage_key=f"snaps/{doc.id}/v{ver_idx}.txt",
            extraction_metadata={},
        )
        db.add(ver)
        db.flush()
        chunk = DocumentChunk(
            document_version_id=ver.id,
            chunk_index=0,
            text=body,
            token_count=len(body.split()),
            content_hash=_sha256(body),
            chunk_metadata={"section_heading": f"V{ver_idx}"},
            vector_point_id=uuid.uuid4(),
        )
        db.add(chunk)
        db.flush()
        created.append((ver, chunk))
    doc.active_version_id = created[-1][0].id
    db.flush()
    return doc, created


def test_hybrid_reranker_reorders_preserves_rrf_tie_breaks_bypass_and_fallback(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    class _StubRetriever(BaseRetriever):
        def __init__(self, items: list[RetrievedPassage]) -> None:
            self._items = items

        def retrieve(self, *, db, query, scope, top_k=20):
            return list(self._items)[:top_k]

    class _RecordingReranker(RerankerProvider):
        model_name = "mock/cross-encoder"
        device = "cpu"
        batch_size = 8

        def __init__(self, score_map: dict[str, float], fail: bool = False) -> None:
            self.score_map = score_map
            self.fail = fail
            self.calls: list[tuple[str, list[str]]] = []

        def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]:
            self.calls.append((query, list(passages)))
            if self.fail:
                raise RerankerError("simulated load error", code="reranker_model_unavailable")
            return [self.score_map.get(txt, 0.0) for txt in passages]

        def health_check(self) -> dict[str, object]:
            return {"status": "ok"}

    try:
        with SessionLocal() as db:
            _, ws_a, proj_a, src_a = _seed_tenant(db, suffix="m43unit")
            _, ws_b, proj_b, src_b = _seed_tenant(db, suffix="m43other")

            # Seed 3 active docs in Workspace A + 1 stale v1 + 1 Workspace B doc
            d1, v1 = _add_doc_versions(
                db,
                ws_id=ws_a.id,
                src=src_a,
                slug="d1",
                title="RRF Top",
                texts=["stale v1 secret", "rrf winner but weak cross-encoder match"],
            )
            d2, v2 = _add_doc_versions(
                db,
                ws_id=ws_a.id,
                src=src_a,
                slug="d2",
                title="Best Answer",
                texts=["strong semantic explanation directly answering query"],
            )
            d3, v3 = _add_doc_versions(
                db,
                ws_id=ws_a.id,
                src=src_a,
                slug="d3",
                title="Tied Third",
                texts=["tied score third candidate outside pool if limit 2"],
            )
            db_other, vb = _add_doc_versions(
                db,
                ws_id=ws_b.id,
                src=src_b,
                slug="b1",
                title="WS B",
                texts=["workspace b secret never sent to reranker"],
            )
            db.commit()

            stale_c = v1[0][1]
            c1 = v1[1][1]
            c2 = v2[0][1]
            c3 = v3[0][1]
            cb = vb[0][1]

            # Dense returns stale + workspace B + c1 (#1 RRF active) + c2 (#2 RRF active) + c3 (#3)
            dense_stub = _StubRetriever(
                [
                    _make_passage(chunk_id=stale_c.id, ws_id=ws_a.id, proj_id=proj_a.id, src_id=src_a.id, doc_id=d1.id, ver_id=v1[0][0].id, score=0.99, text=stale_c.text),
                    _make_passage(chunk_id=cb.id, ws_id=ws_b.id, proj_id=proj_b.id, src_id=src_b.id, doc_id=db_other.id, ver_id=vb[0][0].id, score=0.98, text=cb.text),
                    _make_passage(chunk_id=c1.id, ws_id=ws_a.id, proj_id=proj_a.id, src_id=src_a.id, doc_id=d1.id, ver_id=v1[1][0].id, score=0.95, text=c1.text),
                    _make_passage(chunk_id=c2.id, ws_id=ws_a.id, proj_id=proj_a.id, src_id=src_a.id, doc_id=d2.id, ver_id=v2[0][0].id, score=0.80, text=c2.text),
                    _make_passage(chunk_id=c3.id, ws_id=ws_a.id, proj_id=proj_a.id, src_id=src_a.id, doc_id=d3.id, ver_id=v3[0][0].id, score=0.70, text=c3.text),
                ]
            )
            sparse_stub = _StubRetriever(
                [
                    _make_passage(chunk_id=c1.id, ws_id=ws_a.id, proj_id=proj_a.id, src_id=src_a.id, doc_id=d1.id, ver_id=v1[1][0].id, score=12.0, retriever="sparse", text=c1.text),
                ]
            )

            # Equal score tie between c1 & c2 when both score 1.0 -> RRF preserves c1 before c2;
            # here give c2 highest score (5.2) vs c1/c3 tied at (1.5) to test reordering + bounded pool
            rec_reranker = _RecordingReranker(
                score_map={c1.text: 1.5, c2.text: 5.2, c3.text: 1.5}
            )
            scope = RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a.id)
            hybrid = HybridRetriever(
                dense_retriever=dense_stub,
                sparse_retriever=sparse_stub,
                reranker=rec_reranker,
                rerank_candidate_limit=2,
            )

            # 0. Runtime Settings defaults keep Cross-Encoder disabled unless explicitly opted in
            assert Settings().RERANKER_ENABLED is False
            rec_reranker.calls.clear()
            default_settings_hybrid = HybridRetriever.from_settings(
                dense_retriever=dense_stub,
                sparse_retriever=sparse_stub,
                settings=Settings(),
                reranker=rec_reranker,
            )
            default_res = default_settings_hybrid.retrieve_with_trace(
                db=db, query="oauth question", scope=scope, top_k=2
            )
            assert rec_reranker.calls == []
            assert default_res.trace.reranker_status == "bypassed"
            assert default_res.trace.reranker_applied is False

            # 1. Reranking active with limit=2: only validated active top-2 [c1, c2] sent to reranker;
            # stale_c and cb were NEVER sent to Cross-Encoder! c2 rises above c1, RRF score preserved!
            res = hybrid.retrieve_with_trace(db=db, query="oauth question", scope=scope, top_k=2)
            assert len(rec_reranker.calls) == 1
            assert rec_reranker.calls[0][1] == [c1.text, c2.text]
            assert [p.chunk_id for p in res.passages] == [c2.id, c1.id]
            assert res.passages[0].rerank_score == pytest.approx(5.2)
            assert res.passages[0].reranked_rank == 1
            assert res.passages[0].rrf_score is not None and res.passages[0].rrf_score < 0.05
            assert res.passages[1].rerank_score == pytest.approx(1.5)
            assert res.passages[1].reranked_rank == 2
            assert res.trace.dropped_invalid_count == 2
            assert res.trace.reranker_applied is True
            assert res.trace.reranker_status == "applied"
            assert res.trace.rerank_candidate_count == 2

            # Equal Cross-Encoder scores tie-break deterministically by higher original RRF score
            tie_reranker = _RecordingReranker(score_map={c1.text: 3.0, c2.text: 3.0, c3.text: 3.0})
            tie_hybrid = HybridRetriever(
                dense_retriever=dense_stub,
                sparse_retriever=sparse_stub,
                reranker=tie_reranker,
                rerank_candidate_limit=3,
            )
            tie_res = tie_hybrid.retrieve_with_trace(db=db, query="tie", scope=scope, top_k=3)
            assert [p.chunk_id for p in tie_res.passages] == [c1.id, c2.id, c3.id]

            # 2. Bypass check: use_reranker=False must NOT invoke reranker and keeps original RRF order
            rec_reranker.calls.clear()
            bypass_res = hybrid.retrieve_with_trace(
                db=db, query="oauth question", scope=scope, top_k=2, use_reranker=False
            )
            assert rec_reranker.calls == []
            assert [p.chunk_id for p in bypass_res.passages] == [c1.id, c2.id]
            assert bypass_res.passages[0].rerank_score is None
            assert bypass_res.passages[0].reranked_rank is None
            assert bypass_res.trace.reranker_enabled is False
            assert bypass_res.trace.reranker_applied is False
            assert bypass_res.trace.reranker_status == "bypassed"

            # 3. Failure fallback: preserves RRF order cleanly and records failure in diagnostics
            failing_reranker = _RecordingReranker(score_map={}, fail=True)
            fallback_hybrid = HybridRetriever(
                dense_retriever=dense_stub,
                sparse_retriever=sparse_stub,
                reranker=failing_reranker,
                reranker_fallback_on_error=True,
            )
            fb_res = fallback_hybrid.retrieve_with_trace(db=db, query="fail", scope=scope, top_k=2)
            assert [p.chunk_id for p in fb_res.passages] == [c1.id, c2.id]
            assert fb_res.trace.reranker_enabled is True
            assert fb_res.trace.reranker_applied is False
            assert fb_res.trace.reranker_status == "fallback_rrf"
            assert "simulated load error" in (fb_res.trace.reranker_error or "")

            # Strict mode raises RerankerError when fallback disabled
            with pytest.raises(RerankerError):
                fallback_hybrid.retrieve_with_trace(
                    db=db,
                    query="fail",
                    scope=scope,
                    top_k=2,
                    reranker_fallback_on_error=False,
                )
    finally:
        engine.dispose()


def test_live_cross_encoder_reranking_smoke(migrated_db_url: str):
    live_qdrant_url = os.environ.get("TEST_QDRANT_URL")
    if not live_qdrant_url or not os.environ.get("RUN_REAL_RERANKER_TESTS"):
        pytest.skip(
            "Real Cross-Encoder smoke test requires TEST_QDRANT_URL and RUN_REAL_RERANKER_TESTS=1"
        )

    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    embedder = SentenceTransformersEmbeddingProvider(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        dimension=384,
        device="auto",
        batch_size=32,
    )
    reranker = LocalCrossEncoderReranker(
        model_name="cross-encoder/ms-marco-MiniLM-L-6-v2",
        device="auto",
        batch_size=16,
    )
    collection = f"webmind_m43_live_{uuid.uuid4().hex[:8]}"
    qdrant_client = QdrantClient(url=live_qdrant_url)
    store = QdrantStore(
        url=live_qdrant_url,
        collection_name=collection,
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )

    try:
        with SessionLocal() as db:
            _, ws_a, proj_a, src_a = _seed_tenant(db, suffix="m43livea")
            _, ws_b, proj_b, src_b = _seed_tenant(db, suffix="m43liveb")

            # Keyword-heavy non-answer distractor vs direct explanatory answer + stale v1 + WS B
            d_spam, v_spam = _add_doc_versions(
                db,
                ws_id=ws_a.id,
                src=src_a,
                slug="spam",
                title="Keyword Index",
                texts=[
                    "oauth2 token refresh expire oauth2 token refresh expire oauth2 changelog footer"
                ],
            )
            d_ans, v_ans = _add_doc_versions(
                db,
                ws_id=ws_a.id,
                src=src_a,
                slug="ans",
                title="OAuth2 Guide",
                texts=[
                    "stale v1 old authentication endpoint deprecated",
                    "To renew an expired OAuth2 access token, send a POST request with grant_type=refresh_token to /oauth/token.",
                ],
            )
            d_b, v_b = _add_doc_versions(
                db,
                ws_id=ws_b.id,
                src=src_b,
                slug="wsb",
                title="Workspace B Auth",
                texts=[
                    "To renew an expired OAuth2 access token, send a POST request with grant_type=refresh_token."
                ],
            )
            db.commit()

            items = [
                (d_spam, v_spam[0][0].id, v_spam[0][1], ws_a.id, proj_a.id, src_a.id),
                (d_ans, v_ans[0][0].id, v_ans[0][1], ws_a.id, proj_a.id, src_a.id),
                (d_ans, v_ans[1][0].id, v_ans[1][1], ws_a.id, proj_a.id, src_a.id),
                (d_b, v_b[0][0].id, v_b[0][1], ws_b.id, proj_b.id, src_b.id),
            ]
            vecs = embedder.embed_texts([it[2].text for it in items])
            store.upsert_chunks(
                [
                    VectorChunkRecord(
                        workspace_id=ws_i,
                        project_id=proj_i,
                        source_id=src_i,
                        document_id=doc_i.id,
                        document_version_id=ver_i,
                        chunk_id=chunk_i.id,
                        canonical_url=doc_i.canonical_url,
                        chunk_index=0,
                        vector=vec_i,
                        text_preview=chunk_i.text[:120],
                    )
                    for (doc_i, ver_i, chunk_i, ws_i, proj_i, src_i), vec_i in zip(items, vecs)
                ]
            )

            dense = DenseRetriever(embedding_provider=embedder, qdrant_store=store)
            sparse = SparseBM25Retriever(k1=1.5, b=0.75)
            hybrid = HybridRetriever.from_settings(
                dense_retriever=dense,
                sparse_retriever=sparse,
                settings=Settings(RERANKER_ENABLED=True),
                reranker=reranker,
            )

            scope = RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a.id)
            query = "How do I renew an expired OAuth2 access token?"

            res = hybrid.retrieve_with_trace(db=db, query=query, scope=scope, top_k=5)
            assert res.trace.reranker_applied is True
            assert res.trace.reranker_status == "applied"
            assert res.passages[0].chunk_id == v_ans[1][1].id
            assert res.passages[0].version_number == 2
            assert res.passages[0].reranked_rank == 1
            assert res.passages[0].rerank_score is not None
            assert res.passages[0].rrf_score is not None
            assert all(p.workspace_id == ws_a.id for p in res.passages)
            assert v_ans[0][1].id not in [p.chunk_id for p in res.passages]
            assert v_b[0][1].id not in [p.chunk_id for p in res.passages]
    finally:
        qdrant_client.delete_collection(collection_name=collection)
        engine.dispose()

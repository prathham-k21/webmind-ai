"""Unit and live integration tests for M4.2 Hybrid Retrieval Fusion (RRF)."""

from dataclasses import replace
import hashlib
import os
import uuid

from pydantic import ValidationError
from qdrant_client import QdrantClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.security import hash_password
from app.db.session import build_engine
from app.embeddings.base import EmbeddingProvider
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.retrieval import (
    BaseRetriever,
    DenseRetriever,
    HybridRetriever,
    RetrievalScope,
    RetrievedPassage,
    SparseBM25Retriever,
    reciprocal_rank_fusion,
)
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
    score: float = 0.0,
    retriever: str = "",
    title: str = "Doc Title",
    canonical_url: str = "https://docs.example.com/page",
    section_heading: str | None = "Overview",
    chunk_index: int = 0,
    text: str = "Sample passage text",
    chunk_metadata: dict | None = None,
) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=chunk_id or uuid.uuid4(),
        document_id=doc_id or uuid.uuid4(),
        document_version_id=ver_id or uuid.uuid4(),
        version_number=1,
        source_id=src_id or uuid.uuid4(),
        project_id=proj_id or uuid.uuid4(),
        workspace_id=ws_id or uuid.uuid4(),
        canonical_url=canonical_url,
        title=title,
        section_heading=section_heading,
        chunk_index=chunk_index,
        text=text,
        token_count=len(text.split()),
        content_hash="abc123",
        chunk_metadata=chunk_metadata or {},
        score=score,
        dense_score=score if retriever == "dense" else None,
        sparse_score=score if retriever == "sparse" else None,
        bm25_score=score if retriever == "sparse" else None,
        retriever=retriever,
    )


def test_rrf_basic_ranking_overlap_boost_and_non_mutation():
    id_a = uuid.UUID("00000000-0000-0000-0000-00000000000a")
    id_b = uuid.UUID("00000000-0000-0000-0000-00000000000b")
    id_c = uuid.UUID("00000000-0000-0000-0000-00000000000c")

    p_a_dense = _make_passage(chunk_id=id_a, score=0.95, retriever="dense")
    p_b_dense = _make_passage(chunk_id=id_b, score=0.80, retriever="dense")
    p_c_sparse = _make_passage(chunk_id=id_c, score=12.4, retriever="sparse")
    p_b_sparse = _make_passage(chunk_id=id_b, score=7.2, retriever="sparse")

    fused = reciprocal_rank_fusion(
        dense_passages=[p_a_dense, p_b_dense],
        sparse_passages=[p_c_sparse, p_b_sparse],
        k_rrf=60,
        dense_weight=1.0,
        sparse_weight=1.0,
    )

    # id_b appears at rank 2 in both lists: (1/62 + 1/62) > rank 1 single-list (1/61)
    assert [p.chunk_id for p in fused] == [id_b, id_a, id_c]
    assert fused[0].rrf_score == pytest.approx((1.0 / 62) + (1.0 / 62), rel=1e-12)
    assert fused[0].dense_rank == 2
    assert fused[0].sparse_rank == 2
    assert fused[0].dense_score == 0.80
    assert fused[0].bm25_score == 7.2
    assert fused[0].matched_in == "both"
    assert fused[0].retriever == "hybrid"

    assert fused[1].dense_rank == 1
    assert fused[1].sparse_rank is None
    assert fused[1].dense_score == 0.95
    assert fused[1].bm25_score is None
    assert fused[1].matched_in == "dense"

    assert fused[2].dense_rank is None
    assert fused[2].sparse_rank == 1
    assert fused[2].bm25_score == 12.4
    assert fused[2].matched_in == "sparse"

    # Original input objects remain untouched
    assert p_b_dense.retriever == "dense"
    assert p_b_dense.rrf_score is None


def test_rrf_ignores_raw_score_magnitudes_and_handles_empty_lists():
    id_dense = uuid.uuid4()
    id_sparse = uuid.uuid4()

    # Raw BM25 score is huge (9999.0) vs cosine (0.51), but sparse is rank 2 while dense is rank 1
    p1 = _make_passage(chunk_id=id_dense, score=0.51, retriever="dense")
    p_mid = _make_passage(chunk_id=uuid.uuid4(), score=10000.0, retriever="sparse")
    p2 = _make_passage(chunk_id=id_sparse, score=9999.0, retriever="sparse")

    fused = reciprocal_rank_fusion(dense_passages=[p1], sparse_passages=[p_mid, p2], k_rrf=60)
    assert fused[0].rrf_score == pytest.approx(1.0 / 61, rel=1e-12)
    assert fused[-1].chunk_id == id_sparse
    assert fused[-1].rrf_score == pytest.approx(1.0 / 62, rel=1e-12)

    assert reciprocal_rank_fusion(dense_passages=[], sparse_passages=[]) == []
    dense_only = reciprocal_rank_fusion(dense_passages=[p1], sparse_passages=[])
    assert [p.chunk_id for p in dense_only] == [id_dense]
    assert dense_only[0].matched_in == "dense"

    sparse_only = reciprocal_rank_fusion(dense_passages=[], sparse_passages=[p2])
    assert [p.chunk_id for p in sparse_only] == [id_sparse]
    assert sparse_only[0].matched_in == "sparse"


def test_rrf_deduplicates_duplicate_ids_and_merges_missing_metadata():
    dup_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    next_id = uuid.UUID("00000000-0000-0000-0000-000000000002")

    p1_first = _make_passage(
        chunk_id=dup_id,
        score=0.90,
        retriever="dense",
        title="",
        section_heading=None,
        chunk_metadata={"dense_only_key": "v_dense"},
    )
    p1_dup = _make_passage(chunk_id=dup_id, score=0.40, retriever="dense")
    p2_dense = _make_passage(chunk_id=next_id, score=0.70, retriever="dense")
    p1_sparse = _make_passage(
        chunk_id=dup_id,
        score=8.5,
        retriever="sparse",
        title="Recovered Title",
        section_heading="Recovered Heading",
        chunk_metadata={"sparse_only_key": "v_sparse"},
    )

    fused = reciprocal_rank_fusion(
        dense_passages=[p1_first, p1_dup, p2_dense],
        sparse_passages=[p1_sparse],
        k_rrf=60,
    )
    assert len(fused) == 2
    assert fused[0].chunk_id == dup_id
    # Dense rank of p2_dense is 2 (duplicate did not inflate rank), sparse score preserved
    assert fused[1].chunk_id == next_id
    assert fused[1].dense_rank == 2
    assert fused[0].title == "Recovered Title"
    assert fused[0].section_heading == "Recovered Heading"
    assert fused[0].chunk_metadata == {"sparse_only_key": "v_sparse", "dense_only_key": "v_dense"}
    assert fused[0].rrf_score == pytest.approx((1.0 / 61) + (1.0 / 61), rel=1e-12)


def test_rrf_custom_weights_k_and_deterministic_tie_breaking():
    low_uuid = uuid.UUID("00000000-0000-0000-0000-000000000010")
    high_uuid = uuid.UUID("00000000-0000-0000-0000-000000000020")

    # Equal RRF scores when dense ranks 1 (high_uuid) & sparse ranks 1 (low_uuid)
    d_list = [_make_passage(chunk_id=high_uuid, score=0.9, retriever="dense")]
    s_list = [_make_passage(chunk_id=low_uuid, score=5.0, retriever="sparse")]

    weighted_dense = reciprocal_rank_fusion(
        dense_passages=d_list,
        sparse_passages=s_list,
        k_rrf=10,
        dense_weight=2.0,
        sparse_weight=0.5,
    )
    assert weighted_dense[0].chunk_id == high_uuid
    assert weighted_dense[0].rrf_score == pytest.approx(2.0 / 11, rel=1e-12)
    assert weighted_dense[1].rrf_score == pytest.approx(0.5 / 11, rel=1e-12)

    # Equal weights + equal ranks: deterministic tie-break prefers dense_rank, then str(chunk_id)
    equal_weights = reciprocal_rank_fusion(
        dense_passages=d_list,
        sparse_passages=s_list,
        k_rrf=10,
        dense_weight=1.0,
        sparse_weight=1.0,
    )
    assert [p.chunk_id for p in equal_weights] == [high_uuid, low_uuid]

    # Single-list exact-tie fallback by chunk_id ordering regardless of input order?
    # Note: rank positions inside one list already differentiate rank 1 vs rank 2, whereas
    # opposite-weight symmetric pairs (dense rank 1 w=1 vs sparse rank 1 w=1) always tie cleanly.
    limited = reciprocal_rank_fusion(
        dense_passages=d_list,
        sparse_passages=s_list,
        top_k=1,
    )
    assert len(limited) == 1


def test_rrf_and_settings_reject_invalid_configuration():
    p = _make_passage(score=0.5, retriever="dense")
    for kwargs in (
        {"k_rrf": 0},
        {"k_rrf": -5},
        {"k_rrf": True},
        {"dense_weight": -0.1},
        {"sparse_weight": float("nan")},
        {"dense_weight": 0.0, "sparse_weight": 0.0},
        {"top_k": -1},
    ):
        with pytest.raises(AppError) as exc_info:
            reciprocal_rank_fusion(dense_passages=[p], sparse_passages=[], **kwargs)
        assert exc_info.value.code == "invalid_rrf_config"

    with pytest.raises(ValidationError):
        Settings(RETRIEVAL_DENSE_WEIGHT=0.0, RETRIEVAL_SPARSE_WEIGHT=0.0)


class _SemanticKeywordEmbedder(EmbeddingProvider):
    """3-axis topic embedder distinguishing semantic vector overlap from exact error codes."""

    model_name = "test/hybrid-3d"
    dimension = 3

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for txt in texts:
            low = txt.lower()
            if "semantic" in low or "distributed" in low or "consensus" in low:
                vectors.append([1.0, 0.0, 0.0])
            elif "backup" in low or "snapshot" in low:
                vectors.append([0.0, 1.0, 0.0])
            else:
                vectors.append([0.0, 0.0, 1.0])
        return vectors

    def health_check(self) -> dict[str, object]:
        return {"status": "ok"}


def _seed_tenant(db, *, suffix: str):
    user = User(
        email=f"m42-{suffix}-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("HybridPass123!"),
        is_active=True,
    )
    db.add(user)
    db.flush()

    ws = Workspace(name=f"Workspace {suffix}", owner_id=user.id)
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=WorkspaceRole.OWNER))

    proj = Project(workspace_id=ws.id, name=f"Project {suffix}", description="")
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


def _add_doc(db, *, ws_id, src: DataSource, slug: str, title: str, versions: list[tuple[int, str]]):
    url = f"{src.canonical_url}/{slug}"
    doc = Document(
        data_source_id=src.id,
        project_id=src.project_id,
        workspace_id=ws_id,
        canonical_url=url,
        url_hash=_sha256(url),
        title=title,
        content_hash=_sha256(f"{url}:{versions[-1][0]}"),
        status="indexed",
    )
    db.add(doc)
    db.flush()
    out = []
    for ver_num, chunk_text in versions:
        ver = DocumentVersion(
            document_id=doc.id,
            version_number=ver_num,
            content_hash=_sha256(f"{url}:{ver_num}:{chunk_text}"),
            title=title,
            extracted_text=chunk_text,
            content_type="text/html",
            storage_key=f"snaps/{doc.id}/v{ver_num}.txt",
            extraction_metadata={},
        )
        db.add(ver)
        db.flush()
        chunk = DocumentChunk(
            document_version_id=ver.id,
            chunk_index=0,
            text=chunk_text,
            token_count=len(chunk_text.split()),
            content_hash=_sha256(chunk_text),
            chunk_metadata={"section_heading": f"Section V{ver_num}"},
            vector_point_id=uuid.uuid4(),
        )
        db.add(chunk)
        db.flush()
        out.append((ver, chunk))
    doc.active_version_id = out[-1][0].id
    db.flush()
    return doc, out


def test_hybrid_retriever_live_pipeline_isolation_stale_and_trace(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    embedder = _SemanticKeywordEmbedder()

    live_qdrant_url = os.environ.get("TEST_QDRANT_URL")
    collection = f"webmind_m42_test_{uuid.uuid4().hex[:8]}"
    qdrant_client = QdrantClient(url=live_qdrant_url) if live_qdrant_url else QdrantClient(":memory:")
    store = QdrantStore(
        url=live_qdrant_url or ":memory:",
        collection_name=collection,
        embedding_model=embedder.model_name,
        embedding_dimension=embedder.dimension,
        client=qdrant_client,
    )

    try:
        with SessionLocal() as db:
            _, ws_a, proj_a1, src_a1 = _seed_tenant(db, suffix="m42a1")
            proj_a2 = Project(workspace_id=ws_a.id, name="Project A2", description="")
            db.add(proj_a2)
            db.flush()
            src_a2 = DataSource(
                project_id=proj_a1.id,
                url="https://m42a2.example.com",
                canonical_url="https://m42a2.example.com",
                url_hash=_sha256("https://m42a2.example.com"),
                domain="m42a2.example.com",
                status="active",
            )
            src_ap2 = DataSource(
                project_id=proj_a2.id,
                url="https://m42ap2.example.com",
                canonical_url="https://m42ap2.example.com",
                url_hash=_sha256("https://m42ap2.example.com"),
                domain="m42ap2.example.com",
                status="active",
            )
            db.add_all([src_a2, src_ap2])
            db.flush()

            _, ws_b, proj_b, src_b1 = _seed_tenant(db, suffix="m42b1")

            # Doc1: strong match in BOTH semantic vector AND exact lexical ERR_771 (with stale v1)
            doc_both, vers_both = _add_doc(
                db,
                ws_id=ws_a.id,
                src=src_a1,
                slug="both",
                title="Consensus Recovery",
                versions=[
                    (1, "stale v1 distributed consensus err_771 old notes"),
                    (2, "distributed consensus failure triggers err_771 recovery protocol"),
                ],
            )
            # Doc2: strong semantic only (maps to [1,0,0] via "semantic", zero "consensus"/"err_771" lexemes)
            doc_sem, vers_sem = _add_doc(
                db,
                ws_id=ws_a.id,
                src=src_a1,
                slug="semantic-only",
                title="Semantic Architecture",
                versions=[(1, "semantic replication ensures fault tolerance across nodes")],
            )
            # Doc3 in src_a2: lexical ERR_771 only (orthogonal vector)
            doc_lex, vers_lex = _add_doc(
                db,
                ws_id=ws_a.id,
                src=src_a2,
                slug="lexical-only",
                title="Error Catalog",
                versions=[(1, "err_771 err_771 backup snapshot verification code")],
            )
            # Doc in proj_a2 & Workspace B: must never leak across filters
            doc_p2, vers_p2 = _add_doc(
                db,
                ws_id=ws_a.id,
                src=src_ap2,
                slug="proj2",
                title="Other Project",
                versions=[(1, "distributed consensus err_771 project two")],
            )
            doc_b, vers_b = _add_doc(
                db,
                ws_id=ws_b.id,
                src=src_b1,
                slug="secret",
                title="Workspace B Secret",
                versions=[(1, "distributed consensus err_771 workspace b secret")],
            )
            db.commit()

            stale_v1_chunk = vers_both[0][1]
            active_both_chunk = vers_both[1][1]
            sem_chunk = vers_sem[0][1]
            lex_chunk = vers_lex[0][1]
            p2_chunk = vers_p2[0][1]
            b_chunk = vers_b[0][1]

            all_chunks = [
                (doc_both, vers_both[0][0].id, stale_v1_chunk, ws_a.id, proj_a1.id, src_a1.id),
                (doc_both, vers_both[1][0].id, active_both_chunk, ws_a.id, proj_a1.id, src_a1.id),
                (doc_sem, vers_sem[0][0].id, sem_chunk, ws_a.id, proj_a1.id, src_a1.id),
                (doc_lex, vers_lex[0][0].id, lex_chunk, ws_a.id, proj_a1.id, src_a2.id),
                (doc_p2, vers_p2[0][0].id, p2_chunk, ws_a.id, proj_a2.id, src_ap2.id),
                (doc_b, vers_b[0][0].id, b_chunk, ws_b.id, proj_b.id, src_b1.id),
            ]
            vecs = embedder.embed_texts([item[2].text for item in all_chunks])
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
                    for (doc_i, ver_i, chunk_i, ws_i, proj_i, src_i), vec_i in zip(all_chunks, vecs)
                ]
            )

            dense = DenseRetriever(embedding_provider=embedder, qdrant_store=store)
            sparse = SparseBM25Retriever(k1=1.5, b=0.75)
            hybrid = HybridRetriever.from_settings(
                dense_retriever=dense,
                sparse_retriever=sparse,
                settings=Settings(
                    RETRIEVAL_DENSE_TOP_K=2,
                    RETRIEVAL_SPARSE_TOP_K=10,
                    RETRIEVAL_RRF_K=60,
                    RETRIEVAL_DENSE_WEIGHT=1.0,
                    RETRIEVAL_SPARSE_WEIGHT=1.0,
                    RETRIEVAL_RERANK_CANDIDATE_LIMIT=10,
                ),
            )

            # Project A1 query: "consensus err_771" hits semantic [1,0,0] AND lexical consensus/err_771
            # so dense top-2 gets [both, sem] and sparse gets [both, lex], testing both/dense/sparse!
            res = hybrid.retrieve_with_trace(
                db=db,
                query="consensus err_771",
                scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a1.id),
                top_k=10,
            )
            returned_ids = [p.chunk_id for p in res.passages]
            assert returned_ids[0] == active_both_chunk.id
            assert set(returned_ids) == {active_both_chunk.id, sem_chunk.id, lex_chunk.id}
            assert stale_v1_chunk.id not in returned_ids
            assert p2_chunk.id not in returned_ids
            assert b_chunk.id not in returned_ids

            top = res.passages[0]
            assert top.matched_in == "both"
            assert top.dense_rank is not None
            assert top.sparse_rank is not None
            assert top.dense_score is not None
            assert top.bm25_score is not None
            assert top.rrf_score == pytest.approx(
                (1.0 / (60 + top.dense_rank)) + (1.0 / (60 + top.sparse_rank)),
                rel=1e-12,
            )
            matched_by_id = {p.chunk_id: p.matched_in for p in res.passages}
            assert matched_by_id[sem_chunk.id] == "dense"
            assert matched_by_id[lex_chunk.id] == "sparse"

            # Diagnostics checks
            assert res.trace.dense_candidate_count == 2
            assert res.trace.sparse_candidate_count == 2
            assert res.trace.unique_candidate_count == 3
            assert res.trace.final_candidate_count == 3
            assert res.trace.dropped_invalid_count == 0
            assert res.trace.total_latency_ms >= 0.0
            assert len(res.trace.candidates) == 3

            # Source filter restricts to src_a2 only
            src_res = hybrid.retrieve_with_trace(
                db=db,
                query="distributed consensus err_771",
                scope=RetrievalScope.build(
                    workspace_id=ws_a.id, project_id=proj_a1.id, source_ids=[src_a2.id]
                ),
            )
            assert [p.chunk_id for p in src_res.passages] == [lex_chunk.id]

            # Empty query returns empty cleanly
            empty_res = hybrid.retrieve_with_trace(
                db=db,
                query="   ",
                scope=RetrievalScope.build(workspace_id=ws_a.id),
            )
            assert empty_res.passages == []
            assert empty_res.trace.final_candidate_count == 0

            # Authoritative final DB hydration gate rejects poisoned stale/cross-tenant/deleted candidates
            class _PoisonedRetriever(BaseRetriever):
                def __init__(self, poisoned: list[RetrievedPassage]) -> None:
                    self._poisoned = poisoned

                def retrieve(self, *, db, query, scope, top_k=20):
                    return list(self._poisoned)[:top_k]

            deleted_fake = replace(active_both_chunk_as_passage := res.passages[0], chunk_id=uuid.uuid4())
            stale_passage = _make_passage(
                chunk_id=stale_v1_chunk.id,
                ws_id=ws_a.id,
                proj_id=proj_a1.id,
                src_id=src_a1.id,
                doc_id=doc_both.id,
                ver_id=vers_both[0][0].id,
                score=0.99,
                retriever="dense",
            )
            cross_ws_passage = _make_passage(
                chunk_id=b_chunk.id,
                ws_id=ws_b.id,
                proj_id=proj_b.id,
                src_id=src_b1.id,
                doc_id=doc_b.id,
                ver_id=vers_b[0][0].id,
                score=0.98,
                retriever="dense",
            )
            poisoned_dense = _PoisonedRetriever(
                [stale_passage, cross_ws_passage, deleted_fake, replace(active_both_chunk_as_passage, retriever="dense", score=0.91)]
            )
            guarded_hybrid = HybridRetriever(dense_retriever=poisoned_dense, sparse_retriever=sparse)
            guarded_res = guarded_hybrid.retrieve_with_trace(
                db=db,
                query="err_771",
                scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a1.id),
            )
            guarded_ids = [p.chunk_id for p in guarded_res.passages]
            assert stale_v1_chunk.id not in guarded_ids
            assert b_chunk.id not in guarded_ids
            assert deleted_fake.chunk_id not in guarded_ids
            assert active_both_chunk.id in guarded_ids
            assert guarded_res.trace.dropped_invalid_count == 3

            # Cross-workspace project/source ID raises 403
            with pytest.raises(AppError) as exc_info:
                hybrid.retrieve(
                    db=db,
                    query="consensus",
                    scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_b.id),
                )
            assert exc_info.value.status_code == 403
    finally:
        if live_qdrant_url:
            qdrant_client.delete_collection(collection_name=collection)
        engine.dispose()

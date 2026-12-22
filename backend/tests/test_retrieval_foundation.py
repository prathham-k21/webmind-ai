"""Unit and integration tests for M4.1 retrieval foundation (dense, sparse BM25, hydration)."""

import hashlib
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from qdrant_client import QdrantClient
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.db.session import build_engine
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformers_provider import SentenceTransformersEmbeddingProvider
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.retrieval import (
    DenseRetriever,
    RetrievalScope,
    SparseBM25Retriever,
    compute_idf,
    score_bm25_document,
    tokenize_for_bm25,
)
from app.vector_store.qdrant_store import QdrantStore, VectorChunkRecord

BACKEND_DIR = Path(__file__).resolve().parents[1]


class _DeterministicTopicEmbedder(EmbeddingProvider):
    """Lightweight 4-dim semantic stub mapping topics to orthogonal axes."""

    model_name = "test/deterministic-4d"
    dimension = 4

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for item in texts:
            low = item.lower()
            if "qdrant" in low or "vector" in low:
                vectors.append([1.0, 0.0, 0.0, 0.0])
            elif "postgres" in low or "alembic" in low:
                vectors.append([0.0, 1.0, 0.0, 0.0])
            elif "celery" in low or "redis" in low:
                vectors.append([0.0, 0.0, 1.0, 0.0])
            else:
                vectors.append([0.0, 0.0, 0.0, 1.0])
        return vectors

    def health_check(self) -> dict[str, object]:
        return {"status": "ok", "model": self.model_name, "dimension": self.dimension}


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _create_tenant_graph(db, *, suffix: str) -> tuple[User, Workspace, Project, DataSource]:
    user = User(
        email=f"m41-{suffix}-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("TestPass123!"),
        is_active=True,
    )
    db.add(user)
    db.flush()

    workspace = Workspace(name=f"Workspace {suffix}", owner_id=user.id)
    db.add(workspace)
    db.flush()

    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=WorkspaceRole.OWNER))
    project = Project(workspace_id=workspace.id, name=f"Project {suffix}", description="")
    db.add(project)
    db.flush()

    url = f"https://{suffix}.example.com"
    source = DataSource(
        project_id=project.id,
        url=url,
        canonical_url=url,
        url_hash=_sha256(url),
        domain=f"{suffix}.example.com",
        status="active",
    )
    db.add(source)
    db.flush()
    return user, workspace, project, source


def _add_document_with_chunks(
    db,
    *,
    workspace_id: uuid.UUID,
    source: DataSource,
    url_suffix: str,
    title: str,
    versions: list[tuple[int, list[tuple[str, str | None]]]],
    active_version_index: int = -1,
) -> tuple[Document, list[tuple[DocumentVersion, list[DocumentChunk]]]]:
    canonical_url = f"{source.canonical_url}/{url_suffix}"
    document = Document(
        data_source_id=source.id,
        project_id=source.project_id,
        workspace_id=workspace_id,
        canonical_url=canonical_url,
        url_hash=_sha256(canonical_url),
        title=title,
        content_hash=_sha256(f"{canonical_url}:{versions[active_version_index][0]}"),
        status="indexed",
    )
    db.add(document)
    db.flush()

    created_versions: list[tuple[DocumentVersion, list[DocumentChunk]]] = []
    for ver_num, chunk_specs in versions:
        joined = "\n".join(text_val for text_val, _ in chunk_specs)
        version = DocumentVersion(
            document_id=document.id,
            version_number=ver_num,
            content_hash=_sha256(f"{canonical_url}:{ver_num}:{joined}"),
            title=title,
            extracted_text=joined,
            content_type="text/html",
            storage_key=f"snapshots/{document.id}/v{ver_num}.txt",
            extraction_metadata={},
        )
        db.add(version)
        db.flush()

        chunks: list[DocumentChunk] = []
        for idx, (chunk_text, heading) in enumerate(chunk_specs):
            chunk = DocumentChunk(
                document_version_id=version.id,
                chunk_index=idx,
                text=chunk_text,
                token_count=len(tokenize_for_bm25(chunk_text)),
                content_hash=_sha256(chunk_text),
                chunk_metadata={"section_heading": heading} if heading else {},
                vector_point_id=uuid.uuid4(),
            )
            db.add(chunk)
            chunks.append(chunk)
        db.flush()
        created_versions.append((version, chunks))

    document.active_version_id = created_versions[active_version_index][0].id
    db.flush()
    return document, created_versions


def test_tokenize_for_bm25_technical_identifiers_and_punctuation():
    assert tokenize_for_bm25("") == []
    assert tokenize_for_bm25("   \t\n  ") == []
    assert tokenize_for_bm25("... --- !!! ???") == []
    assert tokenize_for_bm25("!!!ERR_422???") == ["err", "422"]
    assert tokenize_for_bm25("ERR_422: v1.13.4 HTTP/2 timeouts!") == [
        "err",
        "422",
        "v1",
        "13",
        "4",
        "http",
        "2",
        "timeouts",
    ]
    assert tokenize_for_bm25("Café naïve αβγ ß ﬁ") == ["caf", "na", "ve"]
    long_token = "a" * 300
    assert tokenize_for_bm25(f"prefix {long_token} suffix") == ["prefix", "a" * 256, "suffix"]
    assert tokenize_for_bm25("Redis Redis worker-queue") == [
        "redis",
        "redis",
        "worker",
        "queue",
    ]


def test_postgres_tsvector_and_avgdl_tokenizer_parity(migrated_db_url: str):
    if not migrated_db_url.startswith("postgresql"):
        pytest.skip("PostgreSQL tsvector/GIN parity check requires TEST_DATABASE_URL=postgresql...")

    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        cols = {col["name"] for col in inspect(engine).get_columns("document_chunks")}
        assert "search_vector" in cols
        indexes = {idx["name"] for idx in inspect(engine).get_indexes("document_chunks")}
        assert "ix_document_chunks_search_vector" in indexes

        sample_texts = [
            "",
            "   \t \n  ",
            "--- !!! ... ???",
            "!!!leading_and_trailing!!!",
            "ERR_422: v1.13.4 connection refused in http://internal!",
            "Café naïve αβγ ß ﬁ repeated redis redis queue",
            "prefix " + ("z" * 310) + " suffix",
            "SingleToken",
        ]
        with SessionLocal() as db:
            _, ws, _, src = _create_tenant_graph(db, suffix="pgparity")
            doc, created = _add_document_with_chunks(
                db,
                workspace_id=ws.id,
                source=src,
                url_suffix="parity",
                title="Parity Doc",
                versions=[(1, [(t, "Sec") for t in sample_texts])],
            )
            db.commit()

            rows = db.execute(
                text(
                    "SELECT id, text, ARRAY(SELECT lexeme FROM unnest(search_vector)) AS lexemes "
                    "FROM document_chunks WHERE document_version_id = :vid ORDER BY chunk_index"
                ),
                {"vid": created[0][0].id},
            ).all()

            for row in rows:
                py_tokens = set(tokenize_for_bm25(row.text))
                assert set(row.lexemes) == py_tokens

            # Verify empty/whitespace/punctuation strings contribute dl=0 (not 1 from empty split)
            dl_rows = db.execute(
                text(
                    "SELECT dc.chunk_index, "
                    "CASE "
                    "WHEN trim(regexp_replace(lower(dc.text), '[^a-z0-9]+', ' ', 'g')) = '' THEN 0 "
                    "ELSE array_length(regexp_split_to_array("
                    "trim(regexp_replace(lower(dc.text), '[^a-z0-9]+', ' ', 'g')), '\\s+'), 1) "
                    "END AS pg_dl "
                    "FROM document_chunks dc WHERE dc.document_version_id = :vid "
                    "ORDER BY dc.chunk_index"
                ),
                {"vid": created[0][0].id},
            ).all()
            assert [r.pg_dl for r in dl_rows] == [len(tokenize_for_bm25(t)) for t in sample_texts]

            stats = SparseBM25Retriever().compute_corpus_stats(
                db=db,
                query="err redis " + ("z" * 310),
                scope=RetrievalScope.build(workspace_id=ws.id),
            )
            expected_avgdl = sum(len(tokenize_for_bm25(t)) for t in sample_texts) / len(
                sample_texts
            )
            assert stats.total_docs == len(sample_texts)
            assert stats.avg_doc_length == pytest.approx(expected_avgdl, rel=1e-9, abs=1e-9)
            assert stats.doc_freq["err"] == 1
            assert stats.doc_freq["redis"] == 1
            assert stats.doc_freq["z" * 256] == 1

            long_hits = SparseBM25Retriever().retrieve(
                db=db,
                query="z" * 310,
                scope=RetrievalScope.build(workspace_id=ws.id),
                top_k=5,
            )
            assert len(long_hits) == 1
            assert long_hits[0].chunk_index == 6
            assert doc.id is not None
    finally:
        engine.dispose()


def test_sparse_df_correctness_and_query_edge_cases(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with SessionLocal() as db:
            _, ws, _, src = _create_tenant_graph(db, suffix="dfcheck")
            _, vers = _add_document_with_chunks(
                db,
                workspace_id=ws.id,
                source=src,
                url_suffix="df",
                title="DF Check",
                versions=[
                    (1, [("err_422 stale legacy_v1 err_422", "V1")]),
                    (
                        2,
                        [
                            ("err_422 err_422 err_422 err_422 v1.13.4", "Repeated"),
                            ("err_422 single occurrence", "Single"),
                            ("unrelated postgres indexing", "Other"),
                        ],
                    ),
                ],
                active_version_index=1,
            )
            db.commit()

            retriever = SparseBM25Retriever(k1=1.5, b=0.75)
            scope = RetrievalScope.build(workspace_id=ws.id)

            # df must count each active chunk at most once regardless of TF, ignoring stale v1
            stats = retriever.compute_corpus_stats(
                db=db,
                query="ERR_422 ERR_422 absent_term v1.13.4",
                scope=scope,
            )
            assert stats.total_docs == 3
            assert stats.doc_freq["err"] == 2
            assert stats.doc_freq["422"] == 2
            assert stats.doc_freq["v1"] == 1
            assert stats.doc_freq["13"] == 1
            assert stats.doc_freq["4"] == 1
            assert stats.doc_freq["absent"] == 0
            assert stats.doc_freq["term"] == 0

            # Punctuation-only & all-absent queries return empty cleanly
            assert retriever.retrieve(db=db, query="--- !!! ???", scope=scope, top_k=5) == []
            assert retriever.retrieve(db=db, query="absent_term", scope=scope, top_k=5) == []

            # Repeated query terms + absent terms still rank repeated-TF chunk first cleanly
            hits = retriever.retrieve(
                db=db,
                query="ERR_422 ERR_422 absent_term",
                scope=scope,
                top_k=5,
            )
            assert [h.chunk_id for h in hits] == [vers[1][1][0].id, vers[1][1][1].id]
    finally:
        engine.dispose()


def test_live_minilm_qdrant_dense_retrieval_smoke(migrated_db_url: str):
    live_qdrant_url = os.environ.get("TEST_QDRANT_URL")
    if not live_qdrant_url or not os.environ.get("RUN_REAL_EMBEDDING_TESTS"):
        pytest.skip(
            "Real 384-dim MiniLM + Qdrant smoke test requires TEST_QDRANT_URL and RUN_REAL_EMBEDDING_TESTS=1"
        )

    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    embedder = SentenceTransformersEmbeddingProvider(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        dimension=384,
        device="auto",
        batch_size=32,
    )
    collection = f"webmind_m41_minilm_{uuid.uuid4().hex[:8]}"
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
            _, ws_a, proj_a, src_a1 = _create_tenant_graph(db, suffix="minilm_a1")
            src_a2 = DataSource(
                project_id=proj_a.id,
                url="https://minilm-a2.example.com",
                canonical_url="https://minilm-a2.example.com",
                url_hash=_sha256("https://minilm-a2.example.com"),
                domain="minilm-a2.example.com",
                status="active",
            )
            db.add(src_a2)
            db.flush()
            _, ws_b, proj_b, src_b1 = _create_tenant_graph(db, suffix="minilm_b1")

            doc_a1, vers_a1 = _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a1,
                url_suffix="hybrid-rag",
                title="Hybrid RAG Guide",
                versions=[
                    (1, [("Obsolete version 1 hybrid retrieval architecture notes.", "Old V1")]),
                    (
                        2,
                        [
                            (
                                "Reciprocal rank fusion merges dense vector similarity with sparse BM25 lexical rankings.",
                                "Fusion Architecture",
                            )
                        ],
                    ),
                ],
                active_version_index=1,
            )
            doc_a2, vers_a2 = _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a2,
                url_suffix="cookies",
                title="Baking Cookies",
                versions=[(1, [("Chocolate chip cookies bake at 350 degrees Fahrenheit.", "Recipe")])],
            )
            doc_b1, vers_b1 = _add_document_with_chunks(
                db,
                workspace_id=ws_b.id,
                source=src_b1,
                url_suffix="wsb-rag",
                title="Workspace B RAG",
                versions=[
                    (
                        1,
                        [
                            (
                                "Reciprocal rank fusion merges dense vectors and BM25 rankings cleanly.",
                                "Secret",
                            )
                        ],
                    )
                ],
            )
            db.commit()

            v1_chunk = vers_a1[0][1][0]
            v2_chunk = vers_a1[1][1][0]
            a2_chunk = vers_a2[0][1][0]
            b1_chunk = vers_b1[0][1][0]

            vectors = embedder.embed_texts(
                [v1_chunk.text, v2_chunk.text, a2_chunk.text, b1_chunk.text]
            )
            assert len(vectors) == 4
            assert all(len(v) == 384 for v in vectors)

            store.upsert_chunks(
                [
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a1.id,
                        document_id=doc_a1.id,
                        document_version_id=vers_a1[0][0].id,
                        chunk_id=v1_chunk.id,
                        canonical_url=doc_a1.canonical_url,
                        chunk_index=0,
                        vector=vectors[0],
                        text_preview=v1_chunk.text[:160],
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a1.id,
                        document_id=doc_a1.id,
                        document_version_id=vers_a1[1][0].id,
                        chunk_id=v2_chunk.id,
                        canonical_url=doc_a1.canonical_url,
                        chunk_index=0,
                        vector=vectors[1],
                        text_preview=v2_chunk.text[:160],
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a2.id,
                        document_id=doc_a2.id,
                        document_version_id=vers_a2[0][0].id,
                        chunk_id=a2_chunk.id,
                        canonical_url=doc_a2.canonical_url,
                        chunk_index=0,
                        vector=vectors[2],
                        text_preview=a2_chunk.text[:160],
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_b.id,
                        project_id=proj_b.id,
                        source_id=src_b1.id,
                        document_id=doc_b1.id,
                        document_version_id=vers_b1[0][0].id,
                        chunk_id=b1_chunk.id,
                        canonical_url=doc_b1.canonical_url,
                        chunk_index=0,
                        vector=vectors[3],
                        text_preview=b1_chunk.text[:160],
                    ),
                ]
            )

            info = qdrant_client.get_collection(collection)
            assert int(info.config.params.vectors.size) == 384

            retriever = DenseRetriever(embedding_provider=embedder, qdrant_store=store)
            hits = retriever.retrieve(
                db=db,
                query="How does reciprocal rank fusion combine dense vectors and BM25?",
                scope=RetrievalScope.build(
                    workspace_id=ws_a.id, project_id=proj_a.id, source_ids=[src_a1.id]
                ),
                top_k=5,
            )
            assert len(hits) == 1
            assert hits[0].chunk_id == v2_chunk.id
            assert hits[0].version_number == 2
            assert hits[0].workspace_id == ws_a.id
            assert hits[0].source_id == src_a1.id
            assert hits[0].canonical_url == doc_a1.canonical_url
            assert hits[0].title == "Hybrid RAG Guide"
            assert hits[0].section_heading == "Fusion Architecture"
            assert hits[0].dense_score is not None and hits[0].dense_score > 0.4
    finally:
        qdrant_client.delete_collection(collection_name=collection)
        engine.dispose()


def test_bm25_uses_corpus_wide_stats_not_filtered_subset(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with SessionLocal() as db:
            _, ws, _, src = _create_tenant_graph(db, suffix="bm25stats")
            # 5 active chunks total; only 2 contain "err 422", plus 1 superseded v1 chunk
            _, doc1_vers = _add_document_with_chunks(
                db,
                workspace_id=ws.id,
                source=src,
                url_suffix="doc1",
                title="Errors Doc",
                versions=[
                    (1, [("err 422 legacy v1 secret", "Legacy")]),
                    (
                        2,
                        [
                            ("err 422 validation error payload", "Validation"),
                            ("err 422 retry rate limit", "Retries"),
                        ],
                    ),
                ],
                active_version_index=1,
            )
            _add_document_with_chunks(
                db,
                workspace_id=ws.id,
                source=src,
                url_suffix="doc2",
                title="Infra Doc",
                versions=[
                    (
                        1,
                        [
                            ("docker postgres qdrant storage", "Stack"),
                            ("celery redis worker queue", "Workers"),
                            ("minio s3 snapshot bucket", "Storage"),
                        ],
                    )
                ],
            )
            db.commit()

            retriever = SparseBM25Retriever(k1=1.5, b=0.75)
            scope = RetrievalScope.build(workspace_id=ws.id)
            stats = retriever.compute_corpus_stats(db=db, query="err 422", scope=scope)

            active_texts = [
                "err 422 validation error payload",
                "err 422 retry rate limit",
                "docker postgres qdrant storage",
                "celery redis worker queue",
                "minio s3 snapshot bucket",
            ]
            expected_avgdl = sum(len(tokenize_for_bm25(t)) for t in active_texts) / 5.0

            # Must reflect corpus-wide N=5 active chunks (NOT candidate subset size=2, NOT 6 with v1)
            assert stats.total_docs == 5
            assert stats.doc_freq == {"err": 2, "422": 2}
            assert stats.avg_doc_length == pytest.approx(expected_avgdl, rel=1e-9, abs=1e-9)

            results = retriever.retrieve(db=db, query="err 422", scope=scope, top_k=10)
            assert len(results) == 2
            returned_ids = {r.chunk_id for r in results}
            expected_ids = {doc1_vers[1][1][0].id, doc1_vers[1][1][1].id}
            assert returned_ids == expected_ids

            # Verify exact math matches score_bm25_document using corpus-wide N=5
            for r in results:
                expected_score = score_bm25_document(
                    doc_tokens=tokenize_for_bm25(r.text),
                    query_tokens=["err", "422"],
                    stats=stats,
                    k1=1.5,
                    b=0.75,
                )
                assert r.score == pytest.approx(expected_score, rel=1e-9)
                assert r.sparse_score == r.score
                assert r.dense_score is None
                assert r.retriever == "sparse"
                assert r.version_number == 2

            # Superseded v1 term must return zero results
            assert retriever.retrieve(db=db, query="legacy", scope=scope, top_k=5) == []
            # Sanity check IDF ordering
            assert compute_idf(5, 1) > compute_idf(5, 2) > compute_idf(5, 5) > 0.0
    finally:
        engine.dispose()


def test_sparse_retriever_workspace_project_source_isolation(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with SessionLocal() as db:
            _, ws_a, proj_a1, src_a1 = _create_tenant_graph(db, suffix="wsa1")
            proj_a2 = Project(workspace_id=ws_a.id, name="Project A2", description="")
            db.add(proj_a2)
            db.flush()
            src_a2 = DataSource(
                project_id=proj_a1.id,
                url="https://srca2.example.com",
                canonical_url="https://srca2.example.com",
                url_hash=_sha256("https://srca2.example.com"),
                domain="srca2.example.com",
                status="active",
            )
            src_a_proj2 = DataSource(
                project_id=proj_a2.id,
                url="https://srcaproj2.example.com",
                canonical_url="https://srcaproj2.example.com",
                url_hash=_sha256("https://srcaproj2.example.com"),
                domain="srcaproj2.example.com",
                status="active",
            )
            db.add_all([src_a2, src_a_proj2])
            db.flush()

            _, ws_b, proj_b1, src_b1 = _create_tenant_graph(db, suffix="wsb1")

            _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a1,
                url_suffix="a1",
                title="Source A1 Guide",
                versions=[(1, [("alembic migration guide err_422", "Migration")])],
            )
            _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a2,
                url_suffix="a2",
                title="Source A2 Guide",
                versions=[(1, [("alembic rollback notes err_422 err_422", "Rollback")])],
            )
            _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a_proj2,
                url_suffix="ap2",
                title="Project A2 Guide",
                versions=[(1, [("alembic project two err_422", "Proj2")])],
            )
            _add_document_with_chunks(
                db,
                workspace_id=ws_b.id,
                source=src_b1,
                url_suffix="b1",
                title="Workspace B Secret",
                versions=[(1, [("alembic workspace_b confidential err_422", "Secret")])],
            )
            db.commit()

            retriever = SparseBM25Retriever()

            # Workspace isolation
            ws_a_hits = retriever.retrieve(
                db=db,
                query="err_422",
                scope=RetrievalScope.build(workspace_id=ws_a.id),
            )
            assert len(ws_a_hits) == 3
            assert all(hit.workspace_id == ws_a.id for hit in ws_a_hits)
            assert all("confidential" not in hit.text for hit in ws_a_hits)

            # Project isolation
            proj_a1_hits = retriever.retrieve(
                db=db,
                query="err_422",
                scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a1.id),
            )
            assert len(proj_a1_hits) == 2
            assert all(hit.project_id == proj_a1.id for hit in proj_a1_hits)

            # Source isolation
            src_a1_hits = retriever.retrieve(
                db=db,
                query="err_422",
                scope=RetrievalScope.build(
                    workspace_id=ws_a.id, project_id=proj_a1.id, source_ids=[src_a1.id]
                ),
            )
            assert len(src_a1_hits) == 1
            assert src_a1_hits[0].source_id == src_a1.id
            assert src_a1_hits[0].section_heading == "Migration"

            # Explicit empty source_ids returns []
            assert (
                retriever.retrieve(
                    db=db,
                    query="err_422",
                    scope=RetrievalScope.build(workspace_id=ws_a.id, source_ids=[]),
                )
                == []
            )

            # Cross-workspace project_id or source_ids rejected cleanly
            with pytest.raises(AppError) as proj_exc:
                retriever.retrieve(
                    db=db,
                    query="err_422",
                    scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_b1.id),
                )
            assert proj_exc.value.status_code == 403

            with pytest.raises(AppError) as src_exc:
                retriever.retrieve(
                    db=db,
                    query="err_422",
                    scope=RetrievalScope.build(workspace_id=ws_a.id, source_ids=[src_b1.id]),
                )
            assert src_exc.value.status_code == 403
    finally:
        engine.dispose()


def test_dense_retriever_scoping_stale_vector_filtering_and_ordering(migrated_db_url: str):
    engine = build_engine(migrated_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    embedder = _DeterministicTopicEmbedder()

    live_qdrant_url = os.environ.get("TEST_QDRANT_URL")
    collection = f"webmind_m41_test_{uuid.uuid4().hex[:8]}"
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
            _, ws_a, proj_a, src_a1 = _create_tenant_graph(db, suffix="densea1")
            src_a2 = DataSource(
                project_id=proj_a.id,
                url="https://densea2.example.com",
                canonical_url="https://densea2.example.com",
                url_hash=_sha256("https://densea2.example.com"),
                domain="densea2.example.com",
                status="active",
            )
            db.add(src_a2)
            db.flush()
            _, ws_b, proj_b, src_b1 = _create_tenant_graph(db, suffix="denseb1")

            doc_a1, vers_a1 = _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a1,
                url_suffix="qdrant-guide",
                title="Qdrant Guide",
                versions=[
                    (1, [("qdrant stale v1 vector text", "Old V1")]),
                    (2, [("qdrant active v2 vector text", "Active V2")]),
                ],
                active_version_index=1,
            )
            doc_a2, vers_a2 = _add_document_with_chunks(
                db,
                workspace_id=ws_a.id,
                source=src_a2,
                url_suffix="postgres-guide",
                title="Postgres Guide",
                versions=[(1, [("postgres relational database storage", "Postgres")])],
            )
            doc_b1, vers_b1 = _add_document_with_chunks(
                db,
                workspace_id=ws_b.id,
                source=src_b1,
                url_suffix="secret-qdrant",
                title="Workspace B Qdrant",
                versions=[(1, [("qdrant workspace b confidential", "Secret")])],
            )
            db.commit()

            v1_chunk = vers_a1[0][1][0]
            v2_chunk = vers_a1[1][1][0]
            a2_chunk = vers_a2[0][1][0]
            b1_chunk = vers_b1[0][1][0]

            # Deliberately upsert stale v1 vector + active v2 vector + other source + workspace B
            store.upsert_chunks(
                [
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a1.id,
                        document_id=doc_a1.id,
                        document_version_id=vers_a1[0][0].id,
                        chunk_id=v1_chunk.id,
                        canonical_url=doc_a1.canonical_url,
                        chunk_index=0,
                        vector=[1.0, 0.0, 0.0, 0.0],
                        text_preview=v1_chunk.text,
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a1.id,
                        document_id=doc_a1.id,
                        document_version_id=vers_a1[1][0].id,
                        chunk_id=v2_chunk.id,
                        canonical_url=doc_a1.canonical_url,
                        chunk_index=0,
                        vector=[0.9, 0.1, 0.0, 0.0],
                        text_preview=v2_chunk.text,
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_a.id,
                        project_id=proj_a.id,
                        source_id=src_a2.id,
                        document_id=doc_a2.id,
                        document_version_id=vers_a2[0][0].id,
                        chunk_id=a2_chunk.id,
                        canonical_url=doc_a2.canonical_url,
                        chunk_index=0,
                        vector=[0.0, 1.0, 0.0, 0.0],
                        text_preview=a2_chunk.text,
                    ),
                    VectorChunkRecord(
                        workspace_id=ws_b.id,
                        project_id=proj_b.id,
                        source_id=src_b1.id,
                        document_id=doc_b1.id,
                        document_version_id=vers_b1[0][0].id,
                        chunk_id=b1_chunk.id,
                        canonical_url=doc_b1.canonical_url,
                        chunk_index=0,
                        vector=[1.0, 0.0, 0.0, 0.0],
                        text_preview=b1_chunk.text,
                    ),
                ]
            )

            retriever = DenseRetriever(embedding_provider=embedder, qdrant_store=store)

            # Query matching Qdrant: must exclude stale v1 chunk and Workspace B chunk
            hits = retriever.retrieve(
                db=db,
                query="qdrant vector retrieval",
                scope=RetrievalScope.build(workspace_id=ws_a.id, project_id=proj_a.id),
                top_k=5,
            )
            hit_ids = [h.chunk_id for h in hits]
            assert v1_chunk.id not in hit_ids
            assert b1_chunk.id not in hit_ids
            assert hits[0].chunk_id == v2_chunk.id
            assert hits[0].version_number == 2
            assert hits[0].section_heading == "Active V2"
            assert hits[0].retriever == "dense"
            assert hits[0].dense_score == hits[0].score
            assert hits[0].sparse_score is None

            # source_ids scoping excludes src_a1 when filtering to src_a2
            src_hits = retriever.retrieve(
                db=db,
                query="qdrant postgres",
                scope=RetrievalScope.build(
                    workspace_id=ws_a.id, project_id=proj_a.id, source_ids=[src_a2.id]
                ),
                top_k=5,
            )
            assert len(src_hits) == 1
            assert src_hits[0].chunk_id == a2_chunk.id

            # Empty query returns []
            assert (
                retriever.retrieve(
                    db=db,
                    query="   ",
                    scope=RetrievalScope.build(workspace_id=ws_a.id),
                    top_k=5,
                )
                == []
            )

            # Cross-workspace source rejected
            with pytest.raises(AppError) as exc_info:
                retriever.retrieve(
                    db=db,
                    query="qdrant",
                    scope=RetrievalScope.build(workspace_id=ws_a.id, source_ids=[src_b1.id]),
                    top_k=5,
                )
            assert exc_info.value.status_code == 403
    finally:
        if live_qdrant_url:
            qdrant_client.delete_collection(collection_name=collection)
        engine.dispose()


def test_0004_migration_preserves_existing_m3_chunks(temp_db_url: str):
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", temp_db_url)

    if temp_db_url.startswith("postgresql"):
        command.downgrade(alembic_cfg, "base")

    # Stop at 0003, insert M3 chunk data, then upgrade to 0004 head
    command.upgrade(alembic_cfg, "0003_m3_ingestion_pipeline")
    engine = build_engine(temp_db_url)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with SessionLocal() as db:
            _, ws, _, src = _create_tenant_graph(db, suffix="mig0004")
            _, created = _add_document_with_chunks(
                db,
                workspace_id=ws.id,
                source=src,
                url_suffix="m3-existing",
                title="Existing M3 Doc",
                versions=[(1, [("ERR_900 preserved chunk across migration", "M3")])],
            )
            saved_chunk_id = created[0][1][0].id
            ws_id = ws.id
            db.commit()
    finally:
        engine.dispose()

    command.upgrade(alembic_cfg, "head")
    engine2 = build_engine(temp_db_url)
    SessionLocal2 = sessionmaker(bind=engine2, expire_on_commit=False)
    try:
        with SessionLocal2() as db:
            hits = SparseBM25Retriever().retrieve(
                db=db,
                query="ERR_900",
                scope=RetrievalScope.build(workspace_id=ws_id),
                top_k=5,
            )
            assert len(hits) == 1
            assert hits[0].chunk_id == saved_chunk_id
    finally:
        engine2.dispose()
        if temp_db_url.startswith("postgresql"):
            command.downgrade(alembic_cfg, "base")

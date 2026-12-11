"""Tests for persistent QdrantStore foundation, workspace isolation, and metadata."""

import os
import uuid

import pytest
from qdrant_client import QdrantClient

from app.core.exceptions import AppError
from app.vector_store.qdrant_store import QdrantStore, VectorChunkRecord


def _unit_vector(dim: int, hot_index: int) -> list[float]:
    vec = [0.0] * dim
    vec[hot_index] = 1.0
    return vec


def test_qdrant_store_workspace_isolation_metadata_and_dimension_guard():
    mem_client = QdrantClient(":memory:")
    store = QdrantStore(
        url=":memory:",
        collection_name="webmind_test_chunks",
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        embedding_dimension=4,
        client=mem_client,
    )

    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    proj_a = uuid.uuid4()
    proj_b = uuid.uuid4()
    src_a = uuid.uuid4()
    src_b = uuid.uuid4()
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()

    # Dimension mismatch rejected cleanly
    with pytest.raises(AppError) as exc_info:
        store.upsert_chunks(
            [
                VectorChunkRecord(
                    workspace_id=ws_a,
                    project_id=proj_a,
                    source_id=src_a,
                    document_id=doc_a,
                    canonical_url="https://a.example.com",
                    chunk_index=0,
                    vector=[0.1, 0.2],  # Wrong dimension (2 != 4)
                    text_preview="bad dim",
                )
            ]
        )
    assert exc_info.value.code == "embedding_dimension_mismatch"

    point_ids = store.upsert_chunks(
        [
            VectorChunkRecord(
                workspace_id=ws_a,
                project_id=proj_a,
                source_id=src_a,
                document_id=doc_a,
                canonical_url="https://a.example.com",
                chunk_index=0,
                vector=_unit_vector(4, 0),
                text_preview="Workspace A evidence",
            ),
            VectorChunkRecord(
                workspace_id=ws_b,
                project_id=proj_b,
                source_id=src_b,
                document_id=doc_b,
                canonical_url="https://b.example.com",
                chunk_index=0,
                vector=_unit_vector(4, 0),
                text_preview="Workspace B evidence",
            ),
        ]
    )
    assert len(point_ids) == 2

    # Deterministic point IDs remain stable across calls and re-upserting does not duplicate
    expected_id = store.build_point_id(doc_a, 0, "sentence-transformers/all-MiniLM-L6-v2")
    assert expected_id == point_ids[0]
    dup_ids = store.upsert_chunks(
        [
            VectorChunkRecord(
                workspace_id=ws_a,
                project_id=proj_a,
                source_id=src_a,
                document_id=doc_a,
                canonical_url="https://a.example.com",
                chunk_index=0,
                vector=_unit_vector(4, 0),
                text_preview="Workspace A evidence updated",
            )
        ]
    )
    assert dup_ids == [expected_id]

    # Search in Workspace A never leaks Workspace B vectors and returns updated payload once
    hits_a = store.search(workspace_id=ws_a, query_vector=_unit_vector(4, 0), limit=5)
    assert len(hits_a) == 1
    assert hits_a[0].payload["text_preview"] == "Workspace A evidence updated"
    assert hits_a[0].payload["workspace_id"] == str(ws_a)
    assert hits_a[0].payload["embedding_model"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert hits_a[0].payload["embedding_dimension"] == 4

    # Deleting by document_id removes only targeted document points
    store.delete_by_filter(workspace_id=ws_a, document_id=doc_a)
    assert store.search(workspace_id=ws_a, query_vector=_unit_vector(4, 0), limit=5) == []

    # Re-upsert Workspace A then delete by source_id
    store.upsert_chunks(
        [
            VectorChunkRecord(
                workspace_id=ws_a,
                project_id=proj_a,
                source_id=src_a,
                document_id=doc_a,
                canonical_url="https://a.example.com",
                chunk_index=0,
                vector=_unit_vector(4, 0),
                text_preview="Workspace A restored",
            )
        ]
    )
    store.delete_by_filter(workspace_id=ws_a, source_id=src_a)
    assert store.search(workspace_id=ws_a, query_vector=_unit_vector(4, 0), limit=5) == []
    hits_b = store.search(workspace_id=ws_b, query_vector=_unit_vector(4, 0), limit=5)
    assert len(hits_b) == 1

    # Different embedding_model with same dimension does not collide in search
    other_model_store = QdrantStore(
        url=":memory:",
        collection_name="webmind_test_chunks",
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dimension=4,
        client=mem_client,
    )
    assert (
        other_model_store.search(workspace_id=ws_b, query_vector=_unit_vector(4, 0), limit=5)
        == []
    )


@pytest.mark.skipif(
    not os.getenv("TEST_QDRANT_URL"),
    reason="Set TEST_QDRANT_URL to run against live persistent Qdrant service.",
)
def test_live_qdrant_service_persistence():
    collection = f"webmind_m2_it_{uuid.uuid4().hex[:8]}"
    qdrant_url = os.environ["TEST_QDRANT_URL"]
    store = QdrantStore(
        url=qdrant_url,
        collection_name=collection,
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        embedding_dimension=4,
    )
    ws = uuid.uuid4()
    proj = uuid.uuid4()
    src = uuid.uuid4()
    doc = uuid.uuid4()

    try:
        store.upsert_chunks(
            [
                VectorChunkRecord(
                    workspace_id=ws,
                    project_id=proj,
                    source_id=src,
                    document_id=doc,
                    canonical_url="https://live.example.com",
                    chunk_index=0,
                    vector=_unit_vector(4, 1),
                    text_preview="Live persistent Qdrant vector",
                )
            ]
        )

        # Fresh client instance verifies persistence on the Qdrant server
        fresh_store = QdrantStore(
            url=qdrant_url,
            collection_name=collection,
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
            embedding_dimension=4,
        )
        hits = fresh_store.search(workspace_id=ws, query_vector=_unit_vector(4, 1), limit=1)
        assert len(hits) == 1
        assert hits[0].payload["document_id"] == str(doc)
    finally:
        QdrantClient(url=qdrant_url).delete_collection(collection_name=collection)

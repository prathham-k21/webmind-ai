"""Shared retrieval data structures and base interfaces for M4."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
import uuid

from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class RetrievalScope:
    """Tenant- and resource-scoped filter contract enforced by every retriever."""

    workspace_id: uuid.UUID
    project_id: uuid.UUID | None = None
    source_ids: tuple[uuid.UUID, ...] | None = None

    @classmethod
    def build(
        cls,
        *,
        workspace_id: uuid.UUID,
        project_id: uuid.UUID | None = None,
        source_ids: Sequence[uuid.UUID] | None = None,
    ) -> "RetrievalScope":
        """Construct a normalized retrieval scope preserving explicit empty source filters."""
        normalized_sources: tuple[uuid.UUID, ...] | None = None
        if source_ids is not None:
            normalized_sources = tuple(dict.fromkeys(source_ids))
        return cls(
            workspace_id=workspace_id,
            project_id=project_id,
            source_ids=normalized_sources,
        )


@dataclass(slots=True)
class RetrievedPassage:
    """Hydrated passage bound strictly to a document's active version."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    version_number: int
    source_id: uuid.UUID
    project_id: uuid.UUID
    workspace_id: uuid.UUID
    canonical_url: str
    title: str
    section_heading: str | None
    chunk_index: int
    text: str
    token_count: int
    content_hash: str
    chunk_metadata: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0
    dense_score: float | None = None
    sparse_score: float | None = None
    bm25_score: float | None = None
    dense_rank: int | None = None
    sparse_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    reranked_rank: int | None = None
    matched_in: Literal["dense", "sparse", "both", ""] = ""
    retriever: Literal["dense", "sparse", "hybrid", ""] = ""


@dataclass(frozen=True, slots=True)
class HybridCandidateTrace:
    """Non-sensitive candidate-level fusion and reranking diagnostics."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    source_id: uuid.UUID
    dense_rank: int | None
    sparse_rank: int | None
    dense_score: float | None
    bm25_score: float | None
    rrf_score: float
    matched_in: Literal["dense", "sparse", "both"]
    rerank_score: float | None = None
    reranked_rank: int | None = None


@dataclass(frozen=True, slots=True)
class HybridRetrievalTrace:
    """Pipeline-level counts and timing telemetry for hybrid RRF + reranking."""

    dense_candidate_count: int
    sparse_candidate_count: int
    unique_candidate_count: int
    final_candidate_count: int
    dropped_invalid_count: int
    dense_latency_ms: float
    sparse_latency_ms: float
    fusion_latency_ms: float
    hydration_latency_ms: float
    total_latency_ms: float
    candidates: tuple[HybridCandidateTrace, ...] = ()
    reranker_enabled: bool = False
    reranker_applied: bool = False
    reranker_status: Literal["applied", "bypassed", "fallback_rrf", "empty"] = "bypassed"
    reranker_model: str | None = None
    reranker_error: str | None = None
    rerank_candidate_count: int = 0
    rerank_latency_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class HybridRetrievalResult:
    """Combined hybrid retrieval output carrying hydrated passages and diagnostics."""

    passages: list[RetrievedPassage]
    trace: HybridRetrievalTrace


@dataclass(frozen=True, slots=True)
class SparseCorpusStats:
    """Corpus-wide BM25 statistics computed over the exact active retrieval scope."""

    total_docs: int
    avg_doc_length: float
    doc_freq: dict[str, int]


class BaseRetriever(ABC):
    """Provider-independent interface for dense and sparse passage retrievers."""

    @abstractmethod
    def retrieve(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
        top_k: int = 20,
    ) -> list[RetrievedPassage]:
        """Return ranked active-version passages scoped strictly to the workspace."""

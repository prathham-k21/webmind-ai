"""M4 retrieval foundation, hybrid RRF fusion, and local Cross-Encoder reranking package."""

from app.retrieval.dense import DenseRetriever
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.hydration import hydrate_active_chunks, validate_retrieval_scope
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.reranker import (
    LocalCrossEncoderReranker,
    RerankerError,
    RerankerProvider,
    create_reranker_provider,
)
from app.retrieval.sparse import (
    SparseBM25Retriever,
    compute_idf,
    score_bm25_document,
    tokenize_for_bm25,
)
from app.retrieval.types import (
    BaseRetriever,
    HybridCandidateTrace,
    HybridRetrievalResult,
    HybridRetrievalTrace,
    RetrievalScope,
    RetrievedPassage,
    SparseCorpusStats,
)

__all__ = [
    "BaseRetriever",
    "DenseRetriever",
    "HybridCandidateTrace",
    "HybridRetrievalResult",
    "HybridRetrievalTrace",
    "HybridRetriever",
    "LocalCrossEncoderReranker",
    "RerankerError",
    "RerankerProvider",
    "RetrievalScope",
    "RetrievedPassage",
    "SparseBM25Retriever",
    "SparseCorpusStats",
    "compute_idf",
    "create_reranker_provider",
    "hydrate_active_chunks",
    "reciprocal_rank_fusion",
    "score_bm25_document",
    "tokenize_for_bm25",
    "validate_retrieval_scope",
]

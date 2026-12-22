"""Hybrid retrieval orchestrator combining dense, sparse BM25, RRF fusion, and reranking."""

from dataclasses import replace
import logging
import time

from fastapi import status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppError
from app.retrieval.fusion import _validate_rrf_params, reciprocal_rank_fusion
from app.retrieval.hydration import hydrate_active_chunks, validate_retrieval_scope
from app.retrieval.reranker import RerankerError, RerankerProvider
from app.retrieval.types import (
    BaseRetriever,
    HybridCandidateTrace,
    HybridRetrievalResult,
    HybridRetrievalTrace,
    RetrievalScope,
    RetrievedPassage,
)

logger = logging.getLogger("webmind.retrieval.hybrid")


class HybridRetriever(BaseRetriever):
    """Execute dense + sparse retrieval, RRF fusion, active DB validation, and optional reranking."""

    def __init__(
        self,
        *,
        dense_retriever: BaseRetriever,
        sparse_retriever: BaseRetriever,
        dense_top_k: int = 20,
        sparse_top_k: int = 20,
        k_rrf: int = 60,
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        default_limit: int = 20,
        reranker: RerankerProvider | None = None,
        rerank_candidate_limit: int = 20,
        reranker_enabled: bool = True,
        reranker_fallback_on_error: bool = True,
    ) -> None:
        _validate_rrf_params(
            k_rrf=k_rrf,
            dense_weight=dense_weight,
            sparse_weight=sparse_weight,
            top_k=default_limit,
        )
        if rerank_candidate_limit < 1:
            raise AppError(
                "rerank_candidate_limit must be >= 1.",
                code="invalid_reranker_config",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        self.dense_retriever = dense_retriever
        self.sparse_retriever = sparse_retriever
        self.dense_top_k = max(1, dense_top_k)
        self.sparse_top_k = max(1, sparse_top_k)
        self.k_rrf = k_rrf
        self.dense_weight = dense_weight
        self.sparse_weight = sparse_weight
        self.default_limit = max(1, default_limit)
        self.reranker = reranker
        self.rerank_candidate_limit = rerank_candidate_limit
        self.reranker_enabled = reranker_enabled
        self.reranker_fallback_on_error = reranker_fallback_on_error

    @classmethod
    def from_settings(
        cls,
        *,
        dense_retriever: BaseRetriever,
        sparse_retriever: BaseRetriever,
        settings: Settings,
        reranker: RerankerProvider | None = None,
    ) -> "HybridRetriever":
        """Build a HybridRetriever configured from validated runtime Settings."""
        return cls(
            dense_retriever=dense_retriever,
            sparse_retriever=sparse_retriever,
            dense_top_k=settings.RETRIEVAL_DENSE_TOP_K,
            sparse_top_k=settings.RETRIEVAL_SPARSE_TOP_K,
            k_rrf=settings.RETRIEVAL_RRF_K,
            dense_weight=settings.RETRIEVAL_DENSE_WEIGHT,
            sparse_weight=settings.RETRIEVAL_SPARSE_WEIGHT,
            default_limit=(
                settings.RERANKER_TOP_K
                if (reranker is not None and settings.RERANKER_ENABLED)
                else settings.RETRIEVAL_RERANK_CANDIDATE_LIMIT
            ),
            reranker=reranker,
            rerank_candidate_limit=settings.RETRIEVAL_RERANK_CANDIDATE_LIMIT,
            reranker_enabled=settings.RERANKER_ENABLED,
            reranker_fallback_on_error=settings.RERANKER_FALLBACK_ON_ERROR,
        )

    def retrieve(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
        top_k: int = 20,
        use_reranker: bool | None = None,
    ) -> list[RetrievedPassage]:
        """Run hybrid retrieval (with optional Cross-Encoder reranking) and return active passages."""
        return self.retrieve_with_trace(
            db=db,
            query=query,
            scope=scope,
            top_k=top_k,
            use_reranker=use_reranker,
        ).passages

    def retrieve_with_trace(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
        top_k: int | None = None,
        dense_top_k: int | None = None,
        sparse_top_k: int | None = None,
        k_rrf: int | None = None,
        dense_weight: float | None = None,
        sparse_weight: float | None = None,
        use_reranker: bool | None = None,
        rerank_candidate_limit: int | None = None,
        reranker_fallback_on_error: bool | None = None,
    ) -> HybridRetrievalResult:
        """Execute hybrid RRF + optional bounded Cross-Encoder reranking with full trace."""
        t_start = time.perf_counter()

        resolved_top_k = self.default_limit if top_k is None else top_k
        resolved_dense_k = self.dense_top_k if dense_top_k is None else dense_top_k
        resolved_sparse_k = self.sparse_top_k if sparse_top_k is None else sparse_top_k
        resolved_k = self.k_rrf if k_rrf is None else k_rrf
        resolved_dw = self.dense_weight if dense_weight is None else dense_weight
        resolved_sw = self.sparse_weight if sparse_weight is None else sparse_weight
        resolved_rerank_limit = (
            self.rerank_candidate_limit
            if rerank_candidate_limit is None
            else rerank_candidate_limit
        )
        resolved_fallback = (
            self.reranker_fallback_on_error
            if reranker_fallback_on_error is None
            else reranker_fallback_on_error
        )

        _validate_rrf_params(
            k_rrf=resolved_k,
            dense_weight=resolved_dw,
            sparse_weight=resolved_sw,
            top_k=resolved_top_k,
        )
        if resolved_dense_k < 1 or resolved_sparse_k < 1:
            raise AppError(
                "dense_top_k and sparse_top_k must be >= 1.",
                code="invalid_rrf_config",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        if resolved_rerank_limit < 1:
            raise AppError(
                "rerank_candidate_limit must be >= 1.",
                code="invalid_reranker_config",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        validate_retrieval_scope(db, scope)

        should_rerank = (
            (self.reranker_enabled and self.reranker is not None)
            if use_reranker is None
            else use_reranker
        )
        reranker_model_name = self.reranker.model_name if self.reranker is not None else None

        cleaned_query = query.strip()
        if not cleaned_query or resolved_top_k == 0 or scope.source_ids == ():
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
            return HybridRetrievalResult(
                passages=[],
                trace=HybridRetrievalTrace(
                    dense_candidate_count=0,
                    sparse_candidate_count=0,
                    unique_candidate_count=0,
                    final_candidate_count=0,
                    dropped_invalid_count=0,
                    dense_latency_ms=0.0,
                    sparse_latency_ms=0.0,
                    fusion_latency_ms=0.0,
                    hydration_latency_ms=0.0,
                    total_latency_ms=total_ms,
                    candidates=(),
                    reranker_enabled=bool(should_rerank),
                    reranker_applied=False,
                    reranker_status="empty" if should_rerank else "bypassed",
                    reranker_model=reranker_model_name if should_rerank else None,
                    reranker_error=None,
                    rerank_candidate_count=0,
                    rerank_latency_ms=0.0,
                ),
            )

        t0 = time.perf_counter()
        dense_passages = self.dense_retriever.retrieve(
            db=db,
            query=cleaned_query,
            scope=scope,
            top_k=resolved_dense_k,
        )
        dense_latency_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        sparse_passages = self.sparse_retriever.retrieve(
            db=db,
            query=cleaned_query,
            scope=scope,
            top_k=resolved_sparse_k,
        )
        sparse_latency_ms = (time.perf_counter() - t1) * 1000.0

        t2 = time.perf_counter()
        fused_passages = reciprocal_rank_fusion(
            dense_passages=dense_passages,
            sparse_passages=sparse_passages,
            k_rrf=resolved_k,
            dense_weight=resolved_dw,
            sparse_weight=resolved_sw,
            top_k=None,
        )
        fusion_latency_ms = (time.perf_counter() - t2) * 1000.0

        # Authoritative PostgreSQL/DB hydration gate on the fused set ensures stale versions,
        # deleted documents, or cross-tenant records never reach reranking or final output.
        t3 = time.perf_counter()
        fused_by_id = {p.chunk_id: p for p in fused_passages}
        hydrated = hydrate_active_chunks(
            db,
            scope=scope,
            chunk_scores=[(p.chunk_id, float(p.rrf_score or 0.0)) for p in fused_passages],
            retriever="hybrid",
            strict_scope=False,
        )
        hydration_latency_ms = (time.perf_counter() - t3) * 1000.0
        dropped_invalid_count = len(fused_passages) - len(hydrated)

        validated_rrf_pool: list[RetrievedPassage] = []
        for db_passage in hydrated:
            fused = fused_by_id[db_passage.chunk_id]
            validated_rrf_pool.append(
                replace(
                    db_passage,
                    score=float(fused.rrf_score or 0.0),
                    dense_score=fused.dense_score,
                    sparse_score=fused.sparse_score,
                    bm25_score=fused.bm25_score,
                    dense_rank=fused.dense_rank,
                    sparse_rank=fused.sparse_rank,
                    rrf_score=fused.rrf_score,
                    rerank_score=None,
                    reranked_rank=None,
                    matched_in=fused.matched_in,
                    retriever="hybrid",
                )
            )

        reranker_applied = False
        reranker_status = "bypassed"
        reranker_error: str | None = None
        rerank_candidate_count = 0
        rerank_latency_ms = 0.0

        if not validated_rrf_pool:
            reranker_status = "empty"
            final_passages = []
        elif not should_rerank:
            reranker_status = "bypassed"
            final_passages = validated_rrf_pool[:resolved_top_k]
        else:
            rerank_pool = validated_rrf_pool[:resolved_rerank_limit]
            rerank_candidate_count = len(rerank_pool)
            t4 = time.perf_counter()
            try:
                if self.reranker is None:
                    raise RerankerError(
                        "Cross-Encoder reranker was requested but no provider is configured.",
                        code="reranker_not_configured",
                    )

                raw_scores = self.reranker.score_pairs(
                    cleaned_query,
                    [passage.text for passage in rerank_pool],
                )
                if len(raw_scores) != len(rerank_pool):
                    raise RerankerError(
                        f"Reranker returned {len(raw_scores)} scores for {len(rerank_pool)} passages.",
                        code="reranker_output_mismatch",
                    )

                paired = [
                    (passage, float(ce_score))
                    for passage, ce_score in zip(rerank_pool, raw_scores)
                ]
                # Deterministic tie-breaking: Cross-Encoder score, then original RRF score, then UUID
                paired.sort(
                    key=lambda item: (
                        -item[1],
                        -(item[0].rrf_score or 0.0),
                        str(item[0].chunk_id),
                    )
                )

                reranked: list[RetrievedPassage] = [
                    replace(
                        passage,
                        score=ce_score,
                        rrf_score=passage.rrf_score,
                        rerank_score=ce_score,
                        reranked_rank=rank,
                    )
                    for rank, (passage, ce_score) in enumerate(paired, start=1)
                ]
                if resolved_top_k > len(reranked):
                    reranked.extend(validated_rrf_pool[resolved_rerank_limit:resolved_top_k])

                final_passages = reranked[:resolved_top_k]
                reranker_applied = True
                reranker_status = "applied"
            except Exception as exc:
                reranker_error = str(exc)
                logger.warning(
                    "Reranker failed; applying fallback policy",
                    extra={
                        "fallback_on_error": resolved_fallback,
                        "model": reranker_model_name,
                        "error": reranker_error,
                    },
                )
                if not resolved_fallback:
                    if isinstance(exc, RerankerError):
                        raise
                    raise RerankerError(
                        f"Cross-Encoder reranking failed: {exc}",
                        code="reranker_inference_failed",
                    ) from exc
                reranker_status = "fallback_rrf"
                final_passages = validated_rrf_pool[:resolved_top_k]
            finally:
                rerank_latency_ms = (time.perf_counter() - t4) * 1000.0

        candidate_traces = tuple(
            HybridCandidateTrace(
                chunk_id=p.chunk_id,
                document_id=p.document_id,
                document_version_id=p.document_version_id,
                source_id=p.source_id,
                dense_rank=p.dense_rank,
                sparse_rank=p.sparse_rank,
                dense_score=p.dense_score,
                bm25_score=p.bm25_score,
                rrf_score=float(p.rrf_score or 0.0),
                matched_in=p.matched_in or "dense",
                rerank_score=p.rerank_score,
                reranked_rank=p.reranked_rank,
            )
            for p in final_passages
        )

        total_ms = (time.perf_counter() - t_start) * 1000.0
        trace = HybridRetrievalTrace(
            dense_candidate_count=len(dense_passages),
            sparse_candidate_count=len(sparse_passages),
            unique_candidate_count=len(fused_passages),
            final_candidate_count=len(final_passages),
            dropped_invalid_count=dropped_invalid_count,
            dense_latency_ms=round(dense_latency_ms, 3),
            sparse_latency_ms=round(sparse_latency_ms, 3),
            fusion_latency_ms=round(fusion_latency_ms, 3),
            hydration_latency_ms=round(hydration_latency_ms, 3),
            total_latency_ms=round(total_ms, 3),
            candidates=candidate_traces,
            reranker_enabled=bool(should_rerank),
            reranker_applied=reranker_applied,
            reranker_status=reranker_status,
            reranker_model=reranker_model_name if should_rerank else None,
            reranker_error=reranker_error,
            rerank_candidate_count=rerank_candidate_count,
            rerank_latency_ms=round(rerank_latency_ms, 3),
        )
        return HybridRetrievalResult(passages=final_passages, trace=trace)

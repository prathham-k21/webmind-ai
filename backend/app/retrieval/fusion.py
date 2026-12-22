"""Deterministic Reciprocal Rank Fusion (RRF) for combining dense and sparse rankings."""

from collections.abc import Sequence
from dataclasses import replace
import math
import uuid

from fastapi import status

from app.core.exceptions import AppError
from app.retrieval.types import RetrievedPassage


def _dedupe_ranked_passages(
    passages: Sequence[RetrievedPassage],
) -> list[tuple[int, RetrievedPassage]]:
    """Deduplicate by chunk_id while preserving first-seen rank order (1-based)."""
    seen: set[uuid.UUID] = set()
    ranked: list[tuple[int, RetrievedPassage]] = []
    for passage in passages:
        if passage.chunk_id in seen:
            continue
        seen.add(passage.chunk_id)
        ranked.append((len(ranked) + 1, passage))
    return ranked


def _validate_rrf_params(
    *,
    k_rrf: int,
    dense_weight: float,
    sparse_weight: float,
    top_k: int | None,
) -> None:
    if isinstance(k_rrf, bool) or not isinstance(k_rrf, int) or k_rrf < 1:
        raise AppError(
            "k_rrf must be an integer >= 1.",
            code="invalid_rrf_config",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    for label, weight in (("dense_weight", dense_weight), ("sparse_weight", sparse_weight)):
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(weight)
            or weight < 0.0
        ):
            raise AppError(
                f"{label} must be a finite number >= 0.0.",
                code="invalid_rrf_config",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
    if float(dense_weight) + float(sparse_weight) <= 0.0:
        raise AppError(
            "At least one of dense_weight or sparse_weight must be > 0.0.",
            code="invalid_rrf_config",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if top_k is not None and (isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0):
        raise AppError(
            "top_k must be an integer >= 0.",
            code="invalid_rrf_config",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )


def _merge_passages(
    *,
    dense_entry: tuple[int, RetrievedPassage] | None,
    sparse_entry: tuple[int, RetrievedPassage] | None,
    rrf_score: float,
) -> RetrievedPassage:
    """Merge metadata cleanly across retrievers without mutating input passage objects."""
    dense_rank = dense_entry[0] if dense_entry is not None else None
    dense_passage = dense_entry[1] if dense_entry is not None else None
    sparse_rank = sparse_entry[0] if sparse_entry is not None else None
    sparse_passage = sparse_entry[1] if sparse_entry is not None else None

    primary = dense_passage if dense_passage is not None else sparse_passage
    assert primary is not None
    secondary = sparse_passage if dense_passage is not None else None

    merged_metadata = dict(sparse_passage.chunk_metadata or {}) if sparse_passage else {}
    if dense_passage and dense_passage.chunk_metadata:
        merged_metadata.update(dense_passage.chunk_metadata)

    dense_score: float | None = None
    if dense_passage is not None:
        dense_score = float(
            dense_passage.dense_score
            if dense_passage.dense_score is not None
            else dense_passage.score
        )

    bm25_score: float | None = None
    if sparse_passage is not None:
        raw_sparse = (
            sparse_passage.bm25_score
            if sparse_passage.bm25_score is not None
            else (
                sparse_passage.sparse_score
                if sparse_passage.sparse_score is not None
                else sparse_passage.score
            )
        )
        bm25_score = float(raw_sparse)

    if dense_passage is not None and sparse_passage is not None:
        matched_in = "both"
    elif dense_passage is not None:
        matched_in = "dense"
    else:
        matched_in = "sparse"

    section_heading = primary.section_heading or (
        secondary.section_heading if secondary is not None else None
    )
    title = primary.title or (secondary.title if secondary is not None else "")
    canonical_url = primary.canonical_url or (
        secondary.canonical_url if secondary is not None else ""
    )

    return replace(
        primary,
        title=title,
        canonical_url=canonical_url,
        section_heading=section_heading,
        chunk_metadata=merged_metadata,
        score=rrf_score,
        dense_score=dense_score,
        sparse_score=bm25_score,
        bm25_score=bm25_score,
        dense_rank=dense_rank,
        sparse_rank=sparse_rank,
        rrf_score=rrf_score,
        matched_in=matched_in,
        retriever="hybrid",
    )


def reciprocal_rank_fusion(
    *,
    dense_passages: Sequence[RetrievedPassage],
    sparse_passages: Sequence[RetrievedPassage],
    k_rrf: int = 60,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
    top_k: int | None = None,
) -> list[RetrievedPassage]:
    """Fuse dense and sparse rankings using RRF: sum(weight_i / (k_rrf + rank_i)).

    Uses strictly 1-based rank positions (never raw cosine/BM25 magnitudes) with
    deterministic tie-breaking by best single-list rank, dense rank, sparse rank,
    and stable string UUID order.
    """
    _validate_rrf_params(
        k_rrf=k_rrf,
        dense_weight=dense_weight,
        sparse_weight=sparse_weight,
        top_k=top_k,
    )
    if top_k == 0 or (not dense_passages and not sparse_passages):
        return []

    dense_ranked = _dedupe_ranked_passages(dense_passages)
    sparse_ranked = _dedupe_ranked_passages(sparse_passages)

    dense_by_id = {passage.chunk_id: (rank, passage) for rank, passage in dense_ranked}
    sparse_by_id = {passage.chunk_id: (rank, passage) for rank, passage in sparse_ranked}

    all_ids = set(dense_by_id) | set(sparse_by_id)
    merged: list[RetrievedPassage] = []
    dw = float(dense_weight)
    sw = float(sparse_weight)

    for chunk_id in all_ids:
        dense_entry = dense_by_id.get(chunk_id)
        sparse_entry = sparse_by_id.get(chunk_id)

        rrf_score = 0.0
        if dense_entry is not None and dw > 0.0:
            rrf_score += dw / (k_rrf + dense_entry[0])
        if sparse_entry is not None and sw > 0.0:
            rrf_score += sw / (k_rrf + sparse_entry[0])

        merged.append(
            _merge_passages(
                dense_entry=dense_entry,
                sparse_entry=sparse_entry,
                rrf_score=rrf_score,
            )
        )

    _INF_RANK = 10**9
    merged.sort(
        key=lambda p: (
            -(p.rrf_score or 0.0),
            min(
                p.dense_rank if p.dense_rank is not None else _INF_RANK,
                p.sparse_rank if p.sparse_rank is not None else _INF_RANK,
            ),
            p.dense_rank if p.dense_rank is not None else _INF_RANK,
            p.sparse_rank if p.sparse_rank is not None else _INF_RANK,
            str(p.chunk_id),
        )
    )
    if top_k is not None:
        return merged[:top_k]
    return merged

"""Corpus-wide sparse BM25 retriever with PostgreSQL GIN and SQLite parity."""

from collections import Counter
from collections.abc import Sequence
import logging
import math
import re
import uuid

from sqlalchemy import and_, bindparam, select, text
from sqlalchemy.orm import Session

from app.models.ingestion import DocumentChunk
from app.models.knowledge import Document
from app.retrieval.hydration import (
    active_scope_filters,
    hydrate_active_chunks,
    validate_retrieval_scope,
)
from app.retrieval.types import BaseRetriever, RetrievalScope, RetrievedPassage, SparseCorpusStats

logger = logging.getLogger("webmind.retrieval.sparse")

# Strictly matches [a-z0-9]+ sequences to match PostgreSQL:
# to_tsvector('simple', regexp_replace(lower(text), '[^a-z0-9]+', ' ', 'g'))
_BM25_TOKEN_RE = re.compile(r"[a-z0-9]+")
_MAX_UNIQUE_QUERY_TERMS = 32
_MAX_TOKEN_LENGTH = 256


def tokenize_for_bm25(text_value: str) -> list[str]:
    """Tokenize text deterministically with 1:1 PostgreSQL tsvector('simple') parity."""
    tokens = _BM25_TOKEN_RE.findall(text_value.lower())
    return [tok[:_MAX_TOKEN_LENGTH] for tok in tokens if tok]


def compute_idf(total_docs: int, doc_freq: int) -> float:
    """Compute non-negative BM25 IDF (Lucene variant) stable for small and large corpora."""
    if total_docs <= 0 or doc_freq <= 0:
        return 0.0
    return math.log(1.0 + (total_docs - doc_freq + 0.5) / (doc_freq + 0.5))


def score_bm25_document(
    *,
    doc_tokens: Sequence[str],
    query_tokens: Sequence[str],
    stats: SparseCorpusStats,
    k1: float = 1.5,
    b: float = 0.75,
) -> float:
    """Compute exact BM25 score for a document given corpus-wide statistics."""
    if not doc_tokens or not query_tokens or stats.total_docs <= 0 or stats.avg_doc_length <= 0.0:
        return 0.0

    dl = len(doc_tokens)
    tf_counts = Counter(doc_tokens)
    norm = k1 * (1.0 - b + b * (dl / stats.avg_doc_length))

    score = 0.0
    for term in query_tokens:
        tf = tf_counts.get(term, 0)
        if tf <= 0:
            continue
        df = stats.doc_freq.get(term, 0)
        if df <= 0:
            continue
        idf = compute_idf(stats.total_docs, df)
        score += idf * ((tf * (k1 + 1.0)) / (tf + norm))
    return score


class SparseBM25Retriever(BaseRetriever):
    """Exact corpus-wide BM25 retriever using PostgreSQL GIN on Postgres and SQLite fallback."""

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def compute_corpus_stats(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
    ) -> SparseCorpusStats:
        """Compute exact corpus-wide N, avgdl, and df(t) over the active retrieval scope."""
        validate_retrieval_scope(db, scope)
        if scope.source_ids is not None and len(scope.source_ids) == 0:
            return SparseCorpusStats(total_docs=0, avg_doc_length=0.0, doc_freq={})

        query_tokens = tokenize_for_bm25(query)
        unique_terms = list(dict.fromkeys(query_tokens))[:_MAX_UNIQUE_QUERY_TERMS]
        if not unique_terms:
            return SparseCorpusStats(total_docs=0, avg_doc_length=0.0, doc_freq={})

        dialect = db.get_bind().dialect.name
        if dialect == "postgresql":
            stats, _ = self._postgres_stats_and_candidates(
                db=db,
                scope=scope,
                unique_terms=unique_terms,
                fetch_candidates=False,
            )
            return stats

        stats, _ = self._sqlite_stats_and_candidates(
            db=db,
            scope=scope,
            unique_terms=unique_terms,
        )
        return stats

    def retrieve(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
        top_k: int = 20,
    ) -> list[RetrievedPassage]:
        """Score matching active-version chunks using corpus-wide BM25 statistics."""
        validate_retrieval_scope(db, scope)
        if top_k <= 0:
            return []
        if scope.source_ids is not None and len(scope.source_ids) == 0:
            return []

        query_tokens = tokenize_for_bm25(query)
        unique_terms = list(dict.fromkeys(query_tokens))[:_MAX_UNIQUE_QUERY_TERMS]
        if not unique_terms:
            return []

        # Keep query_tokens consistent with bounded unique_terms set
        allowed = set(unique_terms)
        bounded_query_tokens = [tok for tok in query_tokens if tok in allowed]

        dialect = db.get_bind().dialect.name
        if dialect == "postgresql":
            stats, candidates = self._postgres_stats_and_candidates(
                db=db,
                scope=scope,
                unique_terms=unique_terms,
                fetch_candidates=True,
            )
        else:
            stats, candidates = self._sqlite_stats_and_candidates(
                db=db,
                scope=scope,
                unique_terms=unique_terms,
            )

        if stats.total_docs == 0 or stats.avg_doc_length <= 0.0 or not candidates:
            return []

        scored: list[tuple[uuid.UUID, float]] = []
        for chunk_id, chunk_tokens in candidates:
            bm25 = score_bm25_document(
                doc_tokens=chunk_tokens,
                query_tokens=bounded_query_tokens,
                stats=stats,
                k1=self.k1,
                b=self.b,
            )
            if bm25 > 0.0:
                scored.append((chunk_id, bm25))

        scored.sort(key=lambda item: (-item[1], str(item[0])))
        top_candidates = scored[:top_k]
        if not top_candidates:
            return []

        return hydrate_active_chunks(
            db,
            scope=scope,
            chunk_scores=top_candidates,
            retriever="sparse",
            strict_scope=False,
        )

    def _sqlite_stats_and_candidates(
        self,
        *,
        db: Session,
        scope: RetrievalScope,
        unique_terms: list[str],
    ) -> tuple[SparseCorpusStats, list[tuple[uuid.UUID, list[str]]]]:
        """Compute exact corpus-wide N, avgdl, df(t) and candidate tokens in SQLite/Python."""
        stmt = (
            select(DocumentChunk.id, DocumentChunk.text)
            .join(Document, Document.active_version_id == DocumentChunk.document_version_id)
            .where(and_(*active_scope_filters(scope)))
        )
        rows = db.execute(stmt).all()
        if not rows:
            return SparseCorpusStats(total_docs=0, avg_doc_length=0.0, doc_freq={}), []

        unique_set = set(unique_terms)
        df_counts: dict[str, int] = {term: 0 for term in unique_terms}
        total_length = 0
        candidates: list[tuple[uuid.UUID, list[str]]] = []

        for chunk_id, chunk_text in rows:
            tokens = tokenize_for_bm25(chunk_text)
            total_length += len(tokens)
            token_set = set(tokens)
            matched = False
            for term in unique_set & token_set:
                df_counts[term] += 1
                matched = True
            if matched:
                candidates.append((chunk_id, tokens))

        total_docs = len(rows)
        avgdl = total_length / total_docs if total_docs > 0 else 0.0
        stats = SparseCorpusStats(
            total_docs=total_docs,
            avg_doc_length=avgdl,
            doc_freq=df_counts,
        )
        return stats, candidates

    def _postgres_stats_and_candidates(
        self,
        *,
        db: Session,
        scope: RetrievalScope,
        unique_terms: list[str],
        fetch_candidates: bool,
    ) -> tuple[SparseCorpusStats, list[tuple[uuid.UUID, list[str]]]]:
        """Compute corpus-wide N, avgdl, df(t) and GIN-indexed candidates in PostgreSQL."""
        scope_clauses = ["d.workspace_id = :workspace_id"]
        params: dict[str, object] = {"workspace_id": scope.workspace_id}

        if scope.project_id is not None:
            scope_clauses.append("d.project_id = :project_id")
            params["project_id"] = scope.project_id
        if scope.source_ids is not None:
            scope_clauses.append("d.data_source_id IN :source_ids")
            params["source_ids"] = list(scope.source_ids)

        where_sql = " AND ".join(scope_clauses)

        df_selects = []
        for idx, term in enumerate(unique_terms):
            param_name = f"term_{idx}"
            params[param_name] = term
            df_selects.append(
                f"COUNT(*) FILTER (WHERE dc.search_vector @@ to_tsquery('simple', :{param_name})) "
                f"AS df_{idx}"
            )

        # Length uses the same character-class normalization as the stored search_vector column
        # so avgdl in PostgreSQL matches len(tokenize_for_bm25(text)) identically.
        stats_sql = (
            "SELECT "
            "COUNT(*) AS total_docs, "
            "COALESCE(AVG("
            "CASE "
            "WHEN trim(regexp_replace(lower(dc.text), '[^a-z0-9]+', ' ', 'g')) = '' THEN 0 "
            "ELSE array_length("
            "regexp_split_to_array("
            "trim(regexp_replace(lower(dc.text), '[^a-z0-9]+', ' ', 'g')), '\\s+'"
            "), 1"
            ") "
            "END"
            "), 0.0) AS avgdl, "
            + ", ".join(df_selects)
            + " FROM document_chunks dc "
            + "JOIN documents d ON d.active_version_id = dc.document_version_id "
            + f"WHERE {where_sql}"
        )

        stats_stmt = text(stats_sql)
        if scope.source_ids is not None:
            stats_stmt = stats_stmt.bindparams(bindparam("source_ids", expanding=True))

        stats_row = db.execute(stats_stmt, params).mappings().one()
        total_docs = int(stats_row["total_docs"] or 0)
        avgdl = float(stats_row["avgdl"] or 0.0)
        doc_freq = {
            term: int(stats_row[f"df_{idx}"] or 0) for idx, term in enumerate(unique_terms)
        }
        stats = SparseCorpusStats(total_docs=total_docs, avg_doc_length=avgdl, doc_freq=doc_freq)

        if not fetch_candidates or total_docs == 0 or avgdl <= 0.0:
            return stats, []

        matched_terms = [term for term in unique_terms if doc_freq.get(term, 0) > 0]
        if not matched_terms:
            return stats, []

        cand_params: dict[str, object] = {
            "workspace_id": scope.workspace_id,
            "or_tsquery": " | ".join(matched_terms),
        }
        if scope.project_id is not None:
            cand_params["project_id"] = scope.project_id
        if scope.source_ids is not None:
            cand_params["source_ids"] = list(scope.source_ids)

        cand_sql = (
            "SELECT dc.id, dc.text "
            "FROM document_chunks dc "
            "JOIN documents d ON d.active_version_id = dc.document_version_id "
            f"WHERE {where_sql} "
            "AND dc.search_vector @@ to_tsquery('simple', :or_tsquery)"
        )
        cand_stmt = text(cand_sql)
        if scope.source_ids is not None:
            cand_stmt = cand_stmt.bindparams(bindparam("source_ids", expanding=True))

        cand_rows = db.execute(cand_stmt, cand_params).all()
        candidates = [(row.id, tokenize_for_bm25(row.text)) for row in cand_rows]
        return stats, candidates

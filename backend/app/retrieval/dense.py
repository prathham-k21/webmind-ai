"""Dense semantic retriever backed by QdrantStore and EmbeddingProvider."""

import logging
import uuid

from fastapi import status
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.embeddings.base import EmbeddingProvider
from app.retrieval.hydration import hydrate_active_chunks, validate_retrieval_scope
from app.retrieval.types import BaseRetriever, RetrievalScope, RetrievedPassage
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.retrieval.dense")


class DenseRetriever(BaseRetriever):
    """Retrieve passages via vector similarity in Qdrant and hydrate active DB chunks."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        qdrant_store: QdrantStore,
        oversample_factor: int = 2,
    ) -> None:
        self.embedding_provider = embedding_provider
        self.qdrant_store = qdrant_store
        self.oversample_factor = max(1, oversample_factor)

    def retrieve(
        self,
        *,
        db: Session,
        query: str,
        scope: RetrievalScope,
        top_k: int = 20,
    ) -> list[RetrievedPassage]:
        """Embed the query, search Qdrant with tenant filters, and validate active versions."""
        validate_retrieval_scope(db, scope)

        cleaned_query = query.strip()
        if not cleaned_query or top_k <= 0:
            return []
        if scope.source_ids is not None and len(scope.source_ids) == 0:
            return []

        vectors = self.embedding_provider.embed_texts([cleaned_query])
        if len(vectors) != 1 or not vectors[0]:
            raise AppError(
                "Embedding provider returned an invalid query vector.",
                code="invalid_query_embedding",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        candidate_limit = min(max(top_k * self.oversample_factor, top_k), 500)
        points = self.qdrant_store.search(
            workspace_id=scope.workspace_id,
            query_vector=vectors[0],
            project_id=scope.project_id,
            source_ids=list(scope.source_ids) if scope.source_ids is not None else None,
            limit=candidate_limit,
        )

        chunk_scores: list[tuple[uuid.UUID, float]] = []
        for point in points:
            payload = getattr(point, "payload", None) or {}
            raw_chunk_id = payload.get("chunk_id")
            if not raw_chunk_id:
                continue
            try:
                chunk_id = uuid.UUID(str(raw_chunk_id))
            except (ValueError, TypeError):
                logger.warning(
                    "Skipping Qdrant point with invalid chunk_id",
                    extra={"point_id": str(getattr(point, "id", ""))},
                )
                continue
            chunk_scores.append((chunk_id, float(getattr(point, "score", 0.0))))

        passages = hydrate_active_chunks(
            db,
            scope=scope,
            chunk_scores=chunk_scores,
            retriever="dense",
            strict_scope=False,
        )
        return passages[:top_k]

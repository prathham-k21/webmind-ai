"""Persistent Qdrant integration with mandatory workspace isolation and model metadata."""

from dataclasses import dataclass
import logging
import uuid

from fastapi import status
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from app.core.config import Settings
from app.core.exceptions import AppError

logger = logging.getLogger("webmind.qdrant")

_POINT_ID_NAMESPACE = uuid.UUID("c2c7e7bc-3c78-4f6a-a7a6-4c32e6a7c8b1")


@dataclass(frozen=True)
class VectorChunkRecord:
    """Chunk payload and vector prepared for persistent Qdrant storage."""

    workspace_id: uuid.UUID
    project_id: uuid.UUID
    source_id: uuid.UUID
    document_id: uuid.UUID
    canonical_url: str
    chunk_index: int
    vector: list[float]
    text_preview: str = ""
    document_version_id: uuid.UUID | None = None
    chunk_id: uuid.UUID | None = None


class QdrantStore:
    """Persistent Qdrant repository enforcing workspace filters and embedding metadata."""

    def __init__(
        self,
        *,
        url: str,
        collection_name: str,
        embedding_model: str,
        embedding_dimension: int,
        client: QdrantClient | None = None,
    ) -> None:
        self.url = url
        self.collection_name = collection_name
        self.embedding_model = embedding_model
        self.embedding_dimension = embedding_dimension
        self._client = client

    def _get_client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=self.url, timeout=10.0)
        return self._client

    @staticmethod
    def build_point_id(document_id: uuid.UUID, chunk_index: int, embedding_model: str) -> str:
        """Generate a deterministic UUIDv5 point ID for document/index upserts."""
        key = f"{document_id}:{chunk_index}:{embedding_model}"
        return str(uuid.uuid5(_POINT_ID_NAMESPACE, key))

    @staticmethod
    def build_chunk_point_id(chunk_id: uuid.UUID, embedding_model: str) -> str:
        """Generate a deterministic UUIDv5 point ID bound to a PostgreSQL DocumentChunk."""
        key = f"chunk:{chunk_id}:{embedding_model}"
        return str(uuid.uuid5(_POINT_ID_NAMESPACE, key))

    def ensure_collection(self) -> None:
        """Create the Qdrant collection if absent and verify compatible vector dimensions."""
        client = self._get_client()
        if client.collection_exists(self.collection_name):
            info = client.get_collection(self.collection_name)
            vectors_cfg = info.config.params.vectors
            existing_size = getattr(vectors_cfg, "size", None)
            if existing_size is not None and int(existing_size) != self.embedding_dimension:
                raise AppError(
                    f"Qdrant collection '{self.collection_name}' dimension {existing_size} "
                    f"does not match configured embedding dimension {self.embedding_dimension}.",
                    code="embedding_dimension_mismatch",
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )
            return

        client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(
                size=self.embedding_dimension,
                distance=Distance.COSINE,
            ),
        )
        for field_name, schema_type in (
            ("workspace_id", PayloadSchemaType.KEYWORD),
            ("project_id", PayloadSchemaType.KEYWORD),
            ("source_id", PayloadSchemaType.KEYWORD),
            ("document_id", PayloadSchemaType.KEYWORD),
            ("document_version_id", PayloadSchemaType.KEYWORD),
            ("chunk_id", PayloadSchemaType.KEYWORD),
            ("embedding_model", PayloadSchemaType.KEYWORD),
            ("embedding_dimension", PayloadSchemaType.INTEGER),
        ):
            client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field_name,
                field_schema=schema_type,
            )

    def upsert_chunks(self, chunks: list[VectorChunkRecord]) -> list[str]:
        """Validate dimensions and upsert vector points with mandatory tenant metadata."""
        if not chunks:
            return []

        self.ensure_collection()
        points: list[PointStruct] = []
        point_ids: list[str] = []

        for chunk in chunks:
            if len(chunk.vector) != self.embedding_dimension:
                raise AppError(
                    f"Vector dimension {len(chunk.vector)} does not match expected "
                    f"embedding dimension {self.embedding_dimension}.",
                    code="embedding_dimension_mismatch",
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )
            point_id = (
                self.build_chunk_point_id(chunk.chunk_id, self.embedding_model)
                if chunk.chunk_id is not None
                else self.build_point_id(
                    chunk.document_id, chunk.chunk_index, self.embedding_model
                )
            )
            point_ids.append(point_id)
            payload_data: dict[str, object] = {
                "workspace_id": str(chunk.workspace_id),
                "project_id": str(chunk.project_id),
                "source_id": str(chunk.source_id),
                "document_id": str(chunk.document_id),
                "canonical_url": chunk.canonical_url,
                "chunk_index": chunk.chunk_index,
                "embedding_model": self.embedding_model,
                "embedding_dimension": self.embedding_dimension,
                "text_preview": chunk.text_preview,
            }
            if chunk.document_version_id is not None:
                payload_data["document_version_id"] = str(chunk.document_version_id)
            if chunk.chunk_id is not None:
                payload_data["chunk_id"] = str(chunk.chunk_id)
            points.append(
                PointStruct(
                    id=point_id,
                    vector=chunk.vector,
                    payload=payload_data,
                )
            )

        client = self._get_client()
        for start in range(0, len(points), 100):
            client.upsert(collection_name=self.collection_name, points=points[start : start + 100])
        return point_ids

    def search(
        self,
        *,
        workspace_id: uuid.UUID,
        query_vector: list[float],
        project_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        limit: int = 5,
    ):
        """Search vectors with mandatory workspace_id and embedding_model filters."""
        if not workspace_id:
            raise AppError(
                "workspace_id filter is mandatory for vector retrieval.",
                code="missing_workspace_filter",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if source_ids is not None and len(source_ids) == 0:
            return []

        self.ensure_collection()
        conditions = [
            FieldCondition(key="workspace_id", match=MatchValue(value=str(workspace_id))),
            FieldCondition(
                key="embedding_model", match=MatchValue(value=self.embedding_model)
            ),
        ]
        if project_id is not None:
            conditions.append(
                FieldCondition(key="project_id", match=MatchValue(value=str(project_id)))
            )
        if source_ids is not None:
            conditions.append(
                FieldCondition(
                    key="source_id",
                    match=MatchAny(any=[str(source_id) for source_id in source_ids]),
                )
            )

        response = self._get_client().query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=Filter(must=conditions),
            limit=limit,
            with_payload=True,
        )
        return response.points

    def delete_by_filter(
        self,
        *,
        workspace_id: uuid.UUID,
        project_id: uuid.UUID | None = None,
        source_id: uuid.UUID | None = None,
        document_id: uuid.UUID | None = None,
        document_version_id: uuid.UUID | None = None,
    ) -> None:
        """Delete vector points scoped to a workspace and optional project/source/document/version."""
        if not workspace_id:
            raise AppError(
                "workspace_id filter is mandatory for vector deletion.",
                code="missing_workspace_filter",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        client = self._get_client()
        if not client.collection_exists(self.collection_name):
            return

        conditions = [
            FieldCondition(key="workspace_id", match=MatchValue(value=str(workspace_id)))
        ]
        if project_id is not None:
            conditions.append(
                FieldCondition(key="project_id", match=MatchValue(value=str(project_id)))
            )
        if source_id is not None:
            conditions.append(
                FieldCondition(key="source_id", match=MatchValue(value=str(source_id)))
            )
        if document_id is not None:
            conditions.append(
                FieldCondition(key="document_id", match=MatchValue(value=str(document_id)))
            )
        if document_version_id is not None:
            conditions.append(
                FieldCondition(
                    key="document_version_id",
                    match=MatchValue(value=str(document_version_id)),
                )
            )

        client.delete(
            collection_name=self.collection_name,
            points_selector=Filter(must=conditions),
        )

    def health_check(self) -> dict[str, object]:
        """Inspect persistent Qdrant connectivity and configured embedding metadata."""
        try:
            client = self._get_client()
            collections = client.get_collections()
            names = [c.name for c in collections.collections]
            return {
                "status": "ok",
                "url": self.url,
                "collection": self.collection_name,
                "collection_exists": self.collection_name in names,
                "embedding_model": self.embedding_model,
                "embedding_dimension": self.embedding_dimension,
            }
        except Exception as exc:
            logger.warning("Qdrant health check failed", extra={"error": str(exc)})
            return {
                "status": "unavailable",
                "url": self.url,
                "collection": self.collection_name,
                "collection_exists": False,
                "embedding_model": self.embedding_model,
                "embedding_dimension": self.embedding_dimension,
                "detail": str(exc),
            }


def create_qdrant_store(settings: Settings) -> QdrantStore:
    """Build a QdrantStore from application settings."""
    return QdrantStore(
        url=settings.QDRANT_URL,
        collection_name=settings.QDRANT_COLLECTION_NAME,
        embedding_model=settings.EMBEDDING_MODEL,
        embedding_dimension=settings.EMBEDDING_DIMENSION,
    )

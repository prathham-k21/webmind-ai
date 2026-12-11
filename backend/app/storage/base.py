"""Provider-independent object storage interface for raw crawled snapshots."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import uuid


@dataclass(frozen=True)
class StoredObject:
    """Reference to an uploaded raw snapshot object."""

    bucket: str
    key: str
    size_bytes: int
    content_type: str


def build_snapshot_key(
    *,
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    content_hash: str,
    extension: str = "html",
) -> str:
    """Build deterministic content-addressed object key scoped by workspace and document."""
    clean_ext = extension.lstrip(".") or "bin"
    return f"workspaces/{workspace_id}/documents/{document_id}/{content_hash}.{clean_ext}"


class ObjectStorage(ABC):
    """Abstract interface decoupling ingestion from specific S3/MinIO providers."""

    @abstractmethod
    def put_object(
        self,
        *,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        """Persist raw bytes under key."""

    @abstractmethod
    def get_object(self, key: str) -> bytes:
        """Retrieve raw bytes stored at key."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Return True if key exists in storage."""

    @abstractmethod
    def delete_object(self, key: str) -> None:
        """Delete object if present."""

    @abstractmethod
    def health_check(self) -> dict[str, object]:
        """Inspect object storage connectivity and bucket availability."""

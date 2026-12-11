"""S3-compatible (MinIO / AWS S3) and in-memory object storage implementations."""

import logging

from fastapi import status

from app.core.config import Settings
from app.core.exceptions import AppError
from app.storage.base import ObjectStorage, StoredObject

logger = logging.getLogger("webmind.storage.s3")


class ObjectStorageError(AppError):
    """Raised when object storage operations fail."""

    def __init__(self, message: str, *, code: str = "object_storage_error") -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_502_BAD_GATEWAY,
        )


class S3ObjectStorage(ObjectStorage):
    """S3-compatible object storage adapter supporting MinIO and cloud S3."""

    def __init__(
        self,
        *,
        endpoint_url: str | None,
        access_key: str,
        secret_key: str,
        bucket_name: str,
        region: str = "us-east-1",
    ) -> None:
        try:
            import boto3
            from botocore.client import Config as BotoConfig
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError as exc:
            raise ObjectStorageError(
                "boto3 is required for S3-compatible object storage.",
                code="object_storage_dependency_missing",
            ) from exc

        self._boto_core_error = BotoCoreError
        self._client_error = ClientError
        self.endpoint_url = endpoint_url
        self.bucket_name = bucket_name
        self.region = region
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=15,
            ),
        )
        self._bucket_verified = False

    def ensure_bucket(self) -> None:
        """Ensure target bucket exists without assuming pre-provisioning."""
        if self._bucket_verified:
            return
        try:
            self._client.head_bucket(Bucket=self.bucket_name)
            self._bucket_verified = True
        except self._client_error as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in ("404", "NoSuchBucket", "NotFound"):
                self._client.create_bucket(Bucket=self.bucket_name)
                self._bucket_verified = True
            else:
                raise ObjectStorageError(f"Unable to access S3 bucket '{self.bucket_name}': {exc}") from exc
        except self._boto_core_error as exc:
            raise ObjectStorageError(f"S3 connection failed: {exc}") from exc

    def put_object(
        self,
        *,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        self.ensure_bucket()
        try:
            self._client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except (self._boto_core_error, self._client_error) as exc:
            raise ObjectStorageError(f"Failed to upload snapshot '{key}': {exc}") from exc

        return StoredObject(
            bucket=self.bucket_name,
            key=key,
            size_bytes=len(data),
            content_type=content_type,
        )

    def get_object(self, key: str) -> bytes:
        self.ensure_bucket()
        try:
            resp = self._client.get_object(Bucket=self.bucket_name, Key=key)
            return resp["Body"].read()
        except (self._boto_core_error, self._client_error) as exc:
            raise ObjectStorageError(f"Failed to read snapshot '{key}': {exc}") from exc

    def exists(self, key: str) -> bool:
        self.ensure_bucket()
        try:
            self._client.head_object(Bucket=self.bucket_name, Key=key)
            return True
        except self._client_error:
            return False

    def delete_object(self, key: str) -> None:
        self.ensure_bucket()
        try:
            self._client.delete_object(Bucket=self.bucket_name, Key=key)
        except (self._boto_core_error, self._client_error) as exc:
            raise ObjectStorageError(f"Failed to delete snapshot '{key}': {exc}") from exc

    def health_check(self) -> dict[str, object]:
        try:
            self._client.head_bucket(Bucket=self.bucket_name)
            return {
                "status": "ok",
                "endpoint": self.endpoint_url,
                "bucket": self.bucket_name,
            }
        except Exception as exc:
            logger.warning("Object storage health check failed", extra={"error": str(exc)})
            return {
                "status": "unavailable",
                "endpoint": self.endpoint_url,
                "bucket": self.bucket_name,
                "detail": str(exc),
            }


class InMemoryObjectStorage(ObjectStorage):
    """Deterministic in-memory ObjectStorage double for unit tests."""

    def __init__(self, bucket_name: str = "test-bucket") -> None:
        self.bucket_name = bucket_name
        self._objects: dict[str, tuple[bytes, str]] = {}

    def put_object(
        self,
        *,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        self._objects[key] = (data, content_type)
        return StoredObject(
            bucket=self.bucket_name,
            key=key,
            size_bytes=len(data),
            content_type=content_type,
        )

    def get_object(self, key: str) -> bytes:
        if key not in self._objects:
            raise ObjectStorageError(f"Object '{key}' not found.")
        return self._objects[key][0]

    def exists(self, key: str) -> bool:
        return key in self._objects

    def delete_object(self, key: str) -> None:
        self._objects.pop(key, None)

    def health_check(self) -> dict[str, object]:
        return {"status": "ok", "endpoint": "memory://", "bucket": self.bucket_name}


def create_object_storage(settings: Settings) -> ObjectStorage:
    """Create configured S3ObjectStorage from environment settings."""
    if not settings.S3_ACCESS_KEY or not settings.S3_SECRET_KEY:
        raise ObjectStorageError(
            "Object storage credentials (S3_ACCESS_KEY / S3_SECRET_KEY) are not configured.",
            code="object_storage_not_configured",
        )
    return S3ObjectStorage(
        endpoint_url=settings.S3_ENDPOINT_URL,
        access_key=settings.S3_ACCESS_KEY,
        secret_key=settings.S3_SECRET_KEY,
        bucket_name=settings.S3_BUCKET_NAME,
        region=settings.S3_REGION,
    )

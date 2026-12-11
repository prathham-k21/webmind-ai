"""Local Sentence Transformers embedding provider with model caching and CPU fallback."""

import logging
from threading import Lock

from fastapi import status

from app.core.config import Settings
from app.core.exceptions import AppError
from app.embeddings.base import EmbeddingProvider
from app.llm.hardware import detect_hardware

logger = logging.getLogger("webmind.embeddings")

_MODEL_CACHE: dict[tuple[str, str], object] = {}
_CACHE_LOCK = Lock()


class EmbeddingError(AppError):
    """Raised when local embedding model loading or encoding fails."""

    def __init__(self, message: str, *, code: str = "embedding_error") -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


def _resolve_device(configured: str) -> str:
    if configured in ("cpu", "cuda"):
        if configured == "cuda" and not detect_hardware().cuda_available:
            logger.warning("CUDA requested for embeddings but unavailable; falling back to CPU.")
            return "cpu"
        return configured
    return detect_hardware().recommended_device


class SentenceTransformersEmbeddingProvider(EmbeddingProvider):
    """Local Sentence Transformers batch encoder reusing a single cached model instance."""

    def __init__(
        self,
        *,
        model_name: str,
        dimension: int,
        device: str = "auto",
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.device = _resolve_device(device)
        self.batch_size = batch_size

    def _get_model(self):
        cache_key = (self.model_name, self.device)
        with _CACHE_LOCK:
            if cache_key in _MODEL_CACHE:
                return _MODEL_CACHE[cache_key]

            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise EmbeddingError(
                    "sentence-transformers is not installed in this environment.",
                    code="embedding_dependency_missing",
                ) from exc

            try:
                logger.info(
                    "Loading local SentenceTransformer model",
                    extra={"model": self.model_name, "device": self.device},
                )
                model = SentenceTransformer(self.model_name, device=self.device)
            except Exception as exc:
                raise EmbeddingError(
                    f"Unable to load local embedding model '{self.model_name}': {exc}",
                    code="embedding_model_unavailable",
                ) from exc

            model_dim = model.get_sentence_embedding_dimension()
            if model_dim is not None and int(model_dim) != self.dimension:
                raise EmbeddingError(
                    f"Embedding model '{self.model_name}' dimension {model_dim} "
                    f"does not match configured EMBEDDING_DIMENSION {self.dimension}.",
                    code="embedding_dimension_mismatch",
                )

            _MODEL_CACHE[cache_key] = model
            return model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        vectors = model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result = [vec.tolist() if hasattr(vec, "tolist") else list(vec) for vec in vectors]
        for vec in result:
            if len(vec) != self.dimension:
                raise EmbeddingError(
                    f"Generated vector dimension {len(vec)} does not match expected {self.dimension}.",
                    code="embedding_dimension_mismatch",
                )
        return result

    def health_check(self) -> dict[str, object]:
        cached = (self.model_name, self.device) in _MODEL_CACHE
        return {
            "provider": "sentence_transformers",
            "model": self.model_name,
            "dimension": self.dimension,
            "device": self.device,
            "model_loaded": cached,
        }


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Create the configured local embedding provider without paid API keys."""
    return SentenceTransformersEmbeddingProvider(
        model_name=settings.EMBEDDING_MODEL,
        dimension=settings.EMBEDDING_DIMENSION,
        device=settings.EMBEDDING_DEVICE,
        batch_size=settings.EMBEDDING_BATCH_SIZE,
    )

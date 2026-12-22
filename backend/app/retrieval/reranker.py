"""Local Cross-Encoder reranking abstraction and Sentence Transformers implementation."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
import logging
from threading import Lock

from fastapi import status

from app.core.config import Settings
from app.core.exceptions import AppError
from app.llm.hardware import detect_hardware

logger = logging.getLogger("webmind.retrieval.reranker")

_RERANKER_CACHE: dict[tuple[str, str], object] = {}
_RERANKER_LOCK = Lock()
_EMPTY_PASSAGE_SCORE = -1_000_000.0


class RerankerError(AppError):
    """Raised when local Cross-Encoder model loading or scoring fails."""

    def __init__(self, message: str, *, code: str = "reranker_error") -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


def resolve_reranker_device(configured: str) -> str:
    """Resolve compute device with explicit CPU fallback when CUDA is unavailable."""
    if configured in ("cpu", "cuda"):
        if configured == "cuda" and not detect_hardware().cuda_available:
            logger.warning("CUDA requested for reranker but unavailable; falling back to CPU.")
            return "cpu"
        return configured
    return detect_hardware().recommended_device


class RerankerProvider(ABC):
    """Provider-independent interface for query-passage relevance scoring."""

    model_name: str
    device: str
    batch_size: int

    @abstractmethod
    def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]:
        """Return one relevance score per passage in the same input order."""

    @abstractmethod
    def health_check(self) -> dict[str, object]:
        """Return model configuration and lazy-load readiness metadata."""


class LocalCrossEncoderReranker(RerankerProvider):
    """Lazy-loaded, singleton-cached local Sentence Transformers CrossEncoder reranker."""

    def __init__(
        self,
        *,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        device: str = "auto",
        batch_size: int = 16,
    ) -> None:
        if not model_name or not model_name.strip():
            raise RerankerError(
                "RERANKER_MODEL must be a non-empty model identifier.",
                code="invalid_reranker_config",
            )
        if batch_size < 1:
            raise RerankerError(
                "RERANKER_BATCH_SIZE must be >= 1.",
                code="invalid_reranker_config",
            )
        self.model_name = model_name.strip()
        self.device = resolve_reranker_device(device)
        self.batch_size = batch_size

    def _get_model(self):
        cache_key = (self.model_name, self.device)
        with _RERANKER_LOCK:
            if cache_key in _RERANKER_CACHE:
                return _RERANKER_CACHE[cache_key]

            try:
                from sentence_transformers import CrossEncoder
            except ImportError as exc:
                raise RerankerError(
                    "sentence-transformers is not installed in this environment.",
                    code="reranker_dependency_missing",
                ) from exc

            try:
                logger.info(
                    "Loading local CrossEncoder model",
                    extra={"model": self.model_name, "device": self.device},
                )
                model = CrossEncoder(self.model_name, device=self.device)
            except Exception as exc:
                raise RerankerError(
                    f"Unable to load local reranker model '{self.model_name}': {exc}",
                    code="reranker_model_unavailable",
                ) from exc

            _RERANKER_CACHE[cache_key] = model
            return model

    def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]:
        """Score (query, passage) pairs in configured batches without mutating order."""
        if not passages:
            return []

        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return [0.0] * len(passages)

        non_empty_indices: list[int] = []
        pairs: list[tuple[str, str]] = []
        for idx, passage_text in enumerate(passages):
            cleaned_passage = (passage_text or "").strip()
            if cleaned_passage:
                non_empty_indices.append(idx)
                pairs.append((cleaned_query, cleaned_passage))

        scores = [_EMPTY_PASSAGE_SCORE] * len(passages)
        if not pairs:
            return scores

        model = self._get_model()
        try:
            raw_predictions = model.predict(
                pairs,
                batch_size=self.batch_size,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise RerankerError(
                f"Local reranker inference failed for '{self.model_name}': {exc}",
                code="reranker_inference_failed",
            ) from exc

        raw_list = (
            raw_predictions.tolist()
            if hasattr(raw_predictions, "tolist")
            else list(raw_predictions)
        )
        if len(raw_list) != len(non_empty_indices):
            raise RerankerError(
                f"Reranker returned {len(raw_list)} scores for {len(non_empty_indices)} pairs.",
                code="reranker_output_mismatch",
            )

        for idx, score_val in zip(non_empty_indices, raw_list):
            if isinstance(score_val, (list, tuple)):
                score_val = score_val[-1]
            scores[idx] = float(score_val)

        return scores

    def health_check(self) -> dict[str, object]:
        """Return non-blocking configuration and cache status without loading weights."""
        cached = (self.model_name, self.device) in _RERANKER_CACHE
        return {
            "provider": "local_cross_encoder",
            "model": self.model_name,
            "device": self.device,
            "batch_size": self.batch_size,
            "model_loaded": cached,
        }


def create_reranker_provider(settings: Settings) -> LocalCrossEncoderReranker:
    """Create the configured local Cross-Encoder reranker without downloading at startup."""
    return LocalCrossEncoderReranker(
        model_name=settings.RERANKER_MODEL,
        device=settings.RERANKER_DEVICE,
        batch_size=settings.RERANKER_BATCH_SIZE,
    )

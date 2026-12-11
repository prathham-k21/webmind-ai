"""Abstract embedding provider interface."""

from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """Provider-independent interface for generating dense text embeddings."""

    model_name: str
    dimension: int

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Encode a batch of texts into float vectors matching self.dimension."""

    @abstractmethod
    def health_check(self) -> dict[str, object]:
        """Return model configuration and readiness metadata."""

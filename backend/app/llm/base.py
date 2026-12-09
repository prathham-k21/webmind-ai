"""Provider-independent interface and contracts for WebMind AI 2.0 inference."""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel, Field


class GenerationConfig(BaseModel):
    """Per-request generation parameters overriding provider defaults."""

    model: str | None = None
    system_prompt: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    top_p: float | None = Field(default=None, gt=0.0, le=1.0)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)
    context_window: int | None = Field(default=None, ge=512, le=131072)
    format_json: bool = False


class LLMResponse(BaseModel):
    """Normalized non-streaming LLM response with latency and token usage."""

    content: str
    model: str
    provider: str
    latency_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class LLMStreamChunk(BaseModel):
    """Normalized streaming chunk emitted by an LLMProvider."""

    content: str
    done: bool = False
    model: str
    provider: str


class ProviderHealth(BaseModel):
    """Health and model availability status for a configured LLM provider."""

    provider: str
    status: Literal["ok", "degraded", "unavailable"]
    base_url: str | None = None
    configured_model: str
    model_available: bool
    available_models: list[str] = Field(default_factory=list)
    detail: str | None = None


class LLMProvider(ABC):
    """Abstract interface decoupling RAG, agents, citations, and reports from model vendors."""

    provider_name: str

    @abstractmethod
    def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
        """Execute a bounded synchronous completion request."""

    @abstractmethod
    def generate_stream(
        self, prompt: str, config: GenerationConfig | None = None
    ) -> Iterator[LLMStreamChunk]:
        """Yield incremental response chunks for a prompt."""

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        """Check provider reachability and configured model availability."""

    @abstractmethod
    def get_available_models(self) -> list[str]:
        """Return model identifiers currently available on this provider."""

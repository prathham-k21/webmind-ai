"""Contract for optional genuinely-free hosted LLM adapters (disabled by default)."""

from pydantic import BaseModel

from app.llm.base import LLMProvider
from app.llm.exceptions import QuotaExhaustedError


class FreeTierLimits(BaseModel):
    """Explicitly documented limits for any optional free hosted provider."""

    requests_per_minute: int
    requests_per_day: int | None = None
    tokens_per_minute: int | None = None
    notes: str


class FreeHostedProvider(LLMProvider):
    """Base class for optional free hosted adapters with no silent paid fallback."""

    allow_paid_fallback: bool = False
    limits: FreeTierLimits

    def handle_quota_exhausted(self, provider_detail: str) -> None:
        """Fail explicitly instead of silently escalating to a paid API tier."""
        raise QuotaExhaustedError(
            f"Free tier quota exhausted for '{self.provider_name}'. "
            "Switch to local Ollama or wait for quota reset; paid fallback is disabled.",
            details={"provider": self.provider_name, "detail": provider_detail},
        )

"""Factory resolving the configured LLMProvider from environment settings."""

from app.core.config import Settings
from app.core.exceptions import AppError
from app.llm.base import LLMProvider
from app.llm.ollama import OllamaProvider


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured LLM provider without paid fallbacks."""
    if settings.LLM_PROVIDER == "ollama":
        return OllamaProvider(
            base_url=settings.OLLAMA_BASE_URL,
            default_model=settings.LLM_MODEL,
            temperature=settings.LLM_TEMPERATURE,
            top_p=settings.LLM_TOP_P,
            max_tokens=settings.LLM_MAX_TOKENS,
            context_window=settings.LLM_CONTEXT_WINDOW,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        )

    raise AppError(
        f"Unsupported LLM_PROVIDER '{settings.LLM_PROVIDER}'.",
        code="unsupported_llm_provider",
        status_code=400,
    )

"""Structured exceptions for LLM providers without silent paid fallbacks."""

from fastapi import status

from app.core.exceptions import AppError


class LLMProviderError(AppError):
    """Base error raised by LLM provider adapters."""


class ProviderUnavailableError(LLMProviderError):
    """Raised when the configured LLM provider service cannot be reached."""

    def __init__(self, message: str, *, details: object = None) -> None:
        super().__init__(
            message,
            code="llm_provider_unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details=details,
        )


class ModelNotInstalledError(LLMProviderError):
    """Raised when a configured local model has not been pulled/installed."""

    def __init__(self, model: str, *, pull_hint: str | None = None) -> None:
        hint = f" Run: {pull_hint}" if pull_hint else ""
        super().__init__(
            f"Configured model '{model}' is not installed.{hint}",
            code="llm_model_not_installed",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"model": model, "pull_hint": pull_hint},
        )


class ProviderTimeoutError(LLMProviderError):
    """Raised when an LLM inference request exceeds the configured timeout."""

    def __init__(self, message: str, *, details: object = None) -> None:
        super().__init__(
            message,
            code="llm_provider_timeout",
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            details=details,
        )


class QuotaExhaustedError(LLMProviderError):
    """Raised when an optional free hosted provider exhausts its free quota."""

    def __init__(self, message: str, *, details: object = None) -> None:
        super().__init__(
            message,
            code="llm_free_quota_exhausted",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details=details,
        )


class InferenceError(LLMProviderError):
    """Raised when the provider returns an unexpected inference failure."""

    def __init__(self, message: str, *, details: object = None) -> None:
        super().__init__(
            message,
            code="llm_inference_error",
            status_code=status.HTTP_502_BAD_GATEWAY,
            details=details,
        )

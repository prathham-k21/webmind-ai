"""Local Ollama LLMProvider implementation."""

from collections.abc import Iterator
import json
import logging
import time
from typing import Any

import httpx

from app.llm.base import (
    GenerationConfig,
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    ProviderHealth,
)
from app.llm.exceptions import (
    InferenceError,
    LLMProviderError,
    ModelNotInstalledError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger("webmind.llm.ollama")


class OllamaProvider(LLMProvider):
    """Local inference adapter communicating with an Ollama HTTP server."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        default_model: str,
        temperature: float = 0.2,
        top_p: float = 0.9,
        max_tokens: int = 1024,
        context_window: int = 8192,
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.temperature = temperature
        self.top_p = top_p
        self.max_tokens = max_tokens
        self.context_window = context_window
        self.timeout_seconds = timeout_seconds
        self._injected_client = http_client

    def _client(self) -> httpx.Client:
        if self._injected_client is not None:
            return self._injected_client
        return httpx.Client(base_url=self.base_url, timeout=self.timeout_seconds)

    def _build_payload(
        self, prompt: str, config: GenerationConfig | None, *, stream: bool
    ) -> tuple[str, dict[str, Any]]:
        cfg = config or GenerationConfig()
        model = cfg.model or self.default_model
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": stream,
            "options": {
                "temperature": cfg.temperature if cfg.temperature is not None else self.temperature,
                "top_p": cfg.top_p if cfg.top_p is not None else self.top_p,
                "num_predict": cfg.max_tokens if cfg.max_tokens is not None else self.max_tokens,
                "num_ctx": cfg.context_window if cfg.context_window is not None else self.context_window,
            },
        }
        if cfg.system_prompt:
            payload["system"] = cfg.system_prompt
        if cfg.format_json:
            payload["format"] = "json"
        return model, payload

    @staticmethod
    def _raise_for_ollama_error(response: httpx.Response, model: str) -> None:
        detail = response.text
        try:
            parsed = response.json()
            if isinstance(parsed, dict) and "error" in parsed:
                detail = str(parsed["error"])
        except ValueError:
            pass

        lowered = detail.lower()
        if response.status_code == 404 or "not found" in lowered or "pull" in lowered:
            raise ModelNotInstalledError(model, pull_hint=f"ollama pull {model}")
        raise InferenceError(
            f"Ollama inference failed with HTTP {response.status_code}: {detail}",
            details={"status_code": response.status_code, "model": model},
        )

    def get_available_models(self) -> list[str]:
        """List models currently pulled in the local Ollama instance."""
        try:
            if self._injected_client is not None:
                response = self._injected_client.get("/api/tags")
            else:
                with self._client() as client:
                    response = client.get("/api/tags")
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Timed out listing models from Ollama at {self.base_url}."
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is running."
            ) from exc

        if response.status_code >= 400:
            raise InferenceError(
                f"Ollama /api/tags failed with HTTP {response.status_code}."
            )

        data = response.json()
        models = data.get("models", []) if isinstance(data, dict) else []
        return [str(item["name"]) for item in models if isinstance(item, dict) and "name" in item]

    def health_check(self) -> ProviderHealth:
        """Verify Ollama reachability and whether the configured model is installed."""
        try:
            available = self.get_available_models()
        except LLMProviderError as exc:
            return ProviderHealth(
                provider=self.provider_name,
                status="unavailable",
                base_url=self.base_url,
                configured_model=self.default_model,
                model_available=False,
                available_models=[],
                detail=exc.message,
            )

        model_available = self.default_model in available
        if not model_available and ":" not in self.default_model:
            model_available = f"{self.default_model}:latest" in available

        return ProviderHealth(
            provider=self.provider_name,
            status="ok" if model_available else "degraded",
            base_url=self.base_url,
            configured_model=self.default_model,
            model_available=model_available,
            available_models=available,
            detail=(
                None
                if model_available
                else f"Model '{self.default_model}' is not installed. Run: ollama pull {self.default_model}"
            ),
        )

    def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
        """Run a non-streaming completion against local Ollama."""
        model, payload = self._build_payload(prompt, config, stream=False)
        started = time.perf_counter()

        try:
            if self._injected_client is not None:
                response = self._injected_client.post("/api/generate", json=payload)
            else:
                with self._client() as client:
                    response = client.post("/api/generate", json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Ollama timed out after {self.timeout_seconds}s for model '{model}'."
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is running."
            ) from exc

        if response.status_code >= 400:
            self._raise_for_ollama_error(response, model)

        data = response.json()
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        prompt_tokens = data.get("prompt_eval_count")
        completion_tokens = data.get("eval_count")
        total_tokens = (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if prompt_tokens is not None or completion_tokens is not None
            else None
        )

        logger.info(
            "Ollama completion finished",
            extra={
                "model": model,
                "latency_ms": latency_ms,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        )
        return LLMResponse(
            content=str(data.get("response", "")),
            model=model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    def generate_stream(
        self, prompt: str, config: GenerationConfig | None = None
    ) -> Iterator[LLMStreamChunk]:
        """Stream incremental completion chunks from local Ollama."""
        model, payload = self._build_payload(prompt, config, stream=True)

        def _iterate(client: httpx.Client) -> Iterator[LLMStreamChunk]:
            try:
                with client.stream("POST", "/api/generate", json=payload) as response:
                    if response.status_code >= 400:
                        response.read()
                        self._raise_for_ollama_error(response, model)
                    for raw_line in response.iter_lines():
                        if not raw_line:
                            continue
                        chunk_data = json.loads(raw_line)
                        yield LLMStreamChunk(
                            content=str(chunk_data.get("response", "")),
                            done=bool(chunk_data.get("done", False)),
                            model=model,
                            provider=self.provider_name,
                        )
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError(
                    f"Ollama stream timed out after {self.timeout_seconds}s for model '{model}'."
                ) from exc
            except httpx.RequestError as exc:
                raise ProviderUnavailableError(
                    f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is running."
                ) from exc

        if self._injected_client is not None:
            yield from _iterate(self._injected_client)
        else:
            with self._client() as client:
                yield from _iterate(client)

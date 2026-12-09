"""Deterministic mocked tests for LLMProvider, OllamaProvider, hardware, and config."""

import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings
from app.llm.base import GenerationConfig, LLMProvider
from app.llm.exceptions import (
    InferenceError,
    ModelNotInstalledError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    QuotaExhaustedError,
)
from app.llm.factory import create_llm_provider
from app.llm.free_hosted import FreeHostedProvider, FreeTierLimits
from app.llm.hardware import detect_hardware
from app.llm.ollama import OllamaProvider


def _make_mock_client(handler) -> httpx.Client:
    return httpx.Client(
        base_url="http://localhost:11434",
        transport=httpx.MockTransport(handler),
    )


def test_settings_starts_without_any_paid_api_key(monkeypatch: pytest.MonkeyPatch):
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL"):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///./test.db",
        JWT_SECRET_KEY="test-only-jwt-secret-key-0123456789",
    )
    assert settings.LLM_PROVIDER == "ollama"
    assert settings.OLLAMA_BASE_URL == "http://localhost:11434"
    assert settings.LLM_MODEL
    assert settings.EMBEDDING_PROVIDER == "sentence_transformers"


def test_factory_creates_ollama_provider_without_hardcoding():
    settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///./test.db",
        JWT_SECRET_KEY="test-only-jwt-secret-key-0123456789",
        LLM_MODEL="custom-local:3b",
        LLM_TEMPERATURE=0.15,
        LLM_MAX_TOKENS=512,
    )
    provider = create_llm_provider(settings)
    assert isinstance(provider, LLMProvider)
    assert isinstance(provider, OllamaProvider)
    assert provider.default_model == "custom-local:3b"
    assert provider.temperature == 0.15
    assert provider.max_tokens == 512


def test_ollama_generate_passes_parameters_and_parses_tokens():
    captured_payload: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/generate":
            captured_payload.update(json.loads(request.content.decode()))
            return httpx.Response(
                200,
                json={
                    "response": '{"answer": "ok"}',
                    "done": True,
                    "prompt_eval_count": 21,
                    "eval_count": 7,
                },
            )
        return httpx.Response(404)

    provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(handler),
    )
    result = provider.generate(
        "Summarize context",
        GenerationConfig(
            system_prompt="Use only provided context.",
            temperature=0.1,
            top_p=0.8,
            max_tokens=256,
            context_window=4096,
            format_json=True,
        ),
    )

    assert captured_payload["model"] == "llama3.2:latest"
    assert captured_payload["stream"] is False
    assert captured_payload["system"] == "Use only provided context."
    assert captured_payload["format"] == "json"
    assert captured_payload["options"] == {
        "temperature": 0.1,
        "top_p": 0.8,
        "num_predict": 256,
        "num_ctx": 4096,
    }
    assert result.content == '{"answer": "ok"}'
    assert result.prompt_tokens == 21
    assert result.completion_tokens == 7
    assert result.total_tokens == 28
    assert result.latency_ms >= 0.0


def test_ollama_generate_stream_yields_chunks():
    ndjson = "\n".join(
        [
            json.dumps({"response": "Hello ", "done": False}),
            json.dumps({"response": "world", "done": True}),
        ]
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=ndjson.encode("utf-8"))

    provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(handler),
    )
    chunks = list(provider.generate_stream("Say hello"))
    assert [c.content for c in chunks] == ["Hello ", "world"]
    assert chunks[-1].done is True


def test_ollama_health_check_states():
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})

    ok_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(ok_handler),
    )
    ok_health = ok_provider.health_check()
    assert ok_health.status == "ok"
    assert ok_health.model_available is True

    missing_model_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="qwen2.5:7b",
        http_client=_make_mock_client(ok_handler),
    )
    degraded = missing_model_provider.health_check()
    assert degraded.status == "degraded"
    assert degraded.model_available is False
    assert "ollama pull qwen2.5:7b" in (degraded.detail or "")

    def down_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    down_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(down_handler),
    )
    unavailable = down_provider.health_check()
    assert unavailable.status == "unavailable"
    assert unavailable.model_available is False


def test_ollama_error_mappings():
    def not_found_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'missing:latest' not found"})

    provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="missing:latest",
        http_client=_make_mock_client(not_found_handler),
    )
    with pytest.raises(ModelNotInstalledError):
        provider.generate("hi")

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    timeout_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(timeout_handler),
    )
    with pytest.raises(ProviderTimeoutError):
        timeout_provider.generate("hi")

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    conn_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(connect_handler),
    )
    with pytest.raises(ProviderUnavailableError):
        conn_provider.generate("hi")

    def server_error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "runner crashed"})

    err_provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        http_client=_make_mock_client(server_error_handler),
    )
    with pytest.raises(InferenceError):
        err_provider.generate("hi")


def test_free_hosted_provider_fails_explicitly_without_paid_fallback():
    class DummyFreeProvider(FreeHostedProvider):
        provider_name = "dummy-free"
        limits = FreeTierLimits(
            requests_per_minute=15,
            requests_per_day=1000,
            notes="Test free-tier limits",
        )

        def generate(self, prompt: str, config: GenerationConfig | None = None):
            self.handle_quota_exhausted("429 daily limit reached")

        def generate_stream(self, prompt: str, config: GenerationConfig | None = None):
            yield from ()

        def health_check(self):
            raise NotImplementedError

        def get_available_models(self):
            return []

    free_provider = DummyFreeProvider()
    assert free_provider.allow_paid_fallback is False
    with pytest.raises(QuotaExhaustedError):
        free_provider.generate("test")


def test_hardware_detection_and_system_endpoints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    profile = detect_hardware()
    assert profile.cpu_count >= 1
    assert profile.recommended_device in ("cpu", "cuda")

    hw_resp = client.get("/api/v1/system/hardware")
    assert hw_resp.status_code == 200
    assert hw_resp.json()["recommended_device"] in ("cpu", "cuda")

    def mock_tags(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})

    monkeypatch.setattr(
        "app.api.routes.health.create_llm_provider",
        lambda settings: OllamaProvider(
            base_url=settings.OLLAMA_BASE_URL,
            default_model=settings.LLM_MODEL,
            http_client=_make_mock_client(mock_tags),
        ),
    )

    llm_resp = client.get("/api/v1/system/llm-health")
    assert llm_resp.status_code == 200
    assert llm_resp.json()["provider"] == "ollama"
    assert llm_resp.json()["status"] == "ok"
    assert llm_resp.json()["model_available"] is True

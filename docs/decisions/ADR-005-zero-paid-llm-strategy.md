# ADR-005: Zero Paid LLM Dependency & Local-First Inference Strategy

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

WebMind AI v1 relies directly on `google-genai` (`gemini-3-flash-preview`) inside `src/engine.py`, requiring a `GEMINI_API_KEY` for every Q&A call. Requiring paid cloud LLM subscriptions or paid API keys creates cost barriers, privacy exposure, vendor lock-in, and hard failures when cloud quotas exhaust or keys are absent.

WebMind AI 2.0 must operate cleanly with **zero paid LLM dependencies** while keeping the RAG, citation, report, evaluation, and agentic layers completely independent of any specific model vendor.

## Decision

1. **Local Inference as the Default (`OllamaProvider`):**
   - Use **Ollama** as the primary local inference integration via `LLM_PROVIDER=ollama` and `OLLAMA_BASE_URL` (default `http://localhost:11434`).
   - Support configurable model names (`LLM_MODEL`), generation parameters (`LLM_TEMPERATURE`, `LLM_TOP_P`, `LLM_MAX_TOKENS`, `LLM_CONTEXT_WINDOW`, `LLM_TIMEOUT_SECONDS`), streaming (`generate_stream()`), health checks (`health_check()`), and installed model discovery (`get_available_models()`).
   - Never assume a GPU or fixed VRAM capacity; allow CPU inference as a first-class fallback and never auto-download large model weights during application startup.

2. **Provider-Independent Abstraction (`LLMProvider`):**
   - Define an abstract `LLMProvider` interface (`generate()`, `generate_stream()`, `health_check()`, `get_available_models()`) with structured error types (`ModelNotInstalledError`, `ProviderUnavailableError`, `ProviderTimeoutError`, `QuotaExhaustedError`, `InferenceError`).
   - Keep RAG pipelines, LangGraph agentic workflows, citation extraction/verification, report generation, conversation management, and Ragas/pytest evaluation strictly decoupled from provider implementations.

3. **Optional Free Hosted Inference (`FreeHostedProvider`):**
   - Support optional `FreeHostedProvider` adapters **only** when a hosted provider's genuinely free tier (with no mandatory payment method) is verified and its request/token/rate limits are explicitly documented.
   - Never silently fall back from a local or free provider to a paid API. Quota exhaustion and missing credentials must surface explicit errors.

4. **Local Embeddings and Reranking:**
   - Default to local **Sentence Transformers** embeddings and local **Cross-Encoder** rerankers (with CUDA detection when PyTorch/CUDA is present and CPU fallback otherwise).
   - Record embedding model name, version, and vector dimension in Qdrant/PostgreSQL metadata and forbid mixing incompatible embedding dimensions in the same collection.

5. **Evidence-Based Model Selection:**
   - Evaluate compact instruction-tuned and quantized open-weight models across representative WebMind workloads (factual QA, multi-document synthesis, citation correctness, contradiction handling, insufficient-evidence refusal, long-context research, structured JSON output, and agentic planning) before finalizing a production default.

## Rationale

- Eliminates mandatory paid API keys so any developer or user can run WebMind AI 2.0 locally with zero inference billing.
- Decoupling business/research logic from `LLMProvider` allows seamless switching between Ollama models and verified free hosted providers without rewriting RAG or LangGraph code.
- Hardware-aware settings and CPU fallback ensure compatibility across developer laptops (including CPU-only or modest-VRAM systems).

## Consequences

- **Hardware Trade-offs:** Local CPU inference and smaller quantized models have higher latency and tighter effective context limits than frontier cloud APIs; timeouts, bounded `max_tokens`, and compact prompts are mandatory.
- **Model Management:** Users pull desired Ollama models explicitly (`ollama pull <model>`); startup validates configuration and reports model availability cleanly rather than blocking on multi-gigabyte downloads.
- **Free Hosted Quota Risks:** Any optional free hosted tier carries rate limits, daily token caps, sudden policy changes, or retirement risks, and must never be treated as a permanent SLA or silent fallback.
- **CI Discipline:** Standard automated tests use mocked/deterministic `LLMProvider` doubles so CI never downloads multi-gigabyte weights; real local-model inference benchmarks run separately when Ollama and target weights are present.

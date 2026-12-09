# ADR-004: Controlled Agentic Multi-Source Research

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Complex research questions often require decomposing a topic into sub-questions, checking multiple sources, detecting conflicting claims, and verifying evidence before answering—capabilities beyond a single-shot RAG query.

## Decision

Use **LangGraph** (implemented in M6) to orchestrate a bounded, deterministic-first state machine for multi-source research:
- Explicit graph states: query planning, retrieval/crawling, synthesis, contradiction detection, and evidence verification.
- Hard execution guardrails: maximum step count, token/LLM call budgets, and allowed-tool constraints.
- Full trace persistence in PostgreSQL for auditability and UI inspection.

## Rationale

- LangGraph provides explicit state transitions, cyclic verification loops, and controllable termination conditions compared to unconstrained autonomous loops.
- Separating standard grounded chat (M5) from controlled agentic research (M6) prevents unnecessary latency on simple questions.

## Consequences

- Agentic workflows will only be introduced after hybrid retrieval and grounded chat are verified (M4–M5).
- Every agentic step must log structured telemetry and obey hard stop conditions to control cost and runtime.

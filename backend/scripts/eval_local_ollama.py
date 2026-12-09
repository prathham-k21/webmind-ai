"""Manual local-model evaluation script for WebMind AI 2.0 workloads (not run in CI)."""

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.llm.base import GenerationConfig  # noqa: E402
from app.llm.ollama import OllamaProvider  # noqa: E402


WORKLOADS = [
    {
        "name": "factual_qa",
        "prompt": "Context: [S1] WebMind AI 2.0 uses PostgreSQL for relational metadata and Qdrant for vectors.\nQuestion: What stores does WebMind AI 2.0 use?",
        "json": False,
        "check": lambda out: "postgresql" in out.lower() and "qdrant" in out.lower(),
    },
    {
        "name": "multi_doc_synthesis",
        "prompt": "Context:\n[S1] FastAPI exposes /api/v1/health.\n[S2] React frontend polls /api/v1/health via Vite.\nQuestion: Summarize how frontend and backend verify connectivity.",
        "json": False,
        "check": lambda out: "health" in out.lower() and ("react" in out.lower() or "frontend" in out.lower()),
    },
    {
        "name": "evidence_grounded_and_citation",
        "prompt": "Answer using ONLY the context and cite passage IDs like [P1] or [P2].\n[P1] Ollama runs on port 11434 by default.\n[P2] Redis acts as Celery's broker.\nQuestion: Which port does Ollama use?",
        "json": False,
        "check": lambda out: "11434" in out and "[P1]" in out,
    },
    {
        "name": "contradiction_handling",
        "prompt": "Identify any contradiction between sources and cite both:\n[P1] Release date is May 10.\n[P2] Release date is June 15.\nQuestion: When is the release date?",
        "json": False,
        "check": lambda out: ("may 10" in out.lower() and "june 15" in out.lower()) and any(w in out.lower() for w in ("contradict", "conflict", "disagree", "differ")),
    },
    {
        "name": "insufficient_evidence",
        "prompt": "Answer ONLY from context. If the answer is missing, state clearly that the context does not contain it.\n[P1] PostgreSQL stores workspace metadata.\nQuestion: What is the price of WebMind Enterprise?",
        "json": False,
        "check": lambda out: any(w in out.lower() for w in ("not contain", "does not", "not mentioned", "insufficient", "no information", "cannot determine", "missing")),
    },
    {
        "name": "long_context_needle",
        "prompt": ("Background filler text about web indexing pipelines. " * 120)
        + "\n[NEEDLE] The secret verification token code is ALPHA-7492.\n"
        + ("More background filler text about vector indexing. " * 120)
        + "\nQuestion: What is the verification token code?",
        "json": False,
        "check": lambda out: "ALPHA-7492" in out,
    },
    {
        "name": "structured_json_output",
        "prompt": 'Return valid JSON with keys "claim" (string) and "supported" (boolean) for: Context says Qdrant stores vectors. Claim: Qdrant stores vectors.',
        "json": True,
        "check": lambda out: isinstance(json.loads(out), dict) and "claim" in json.loads(out) and "supported" in json.loads(out),
    },
    {
        "name": "agentic_planning_json",
        "prompt": 'Return valid JSON with key "steps" (array of 3 short strings) to research WebMind AI architecture from docs.',
        "json": True,
        "check": lambda out: isinstance(json.loads(out).get("steps"), list) and len(json.loads(out)["steps"]) >= 1,
    },
]


def main() -> None:
    provider = OllamaProvider(
        base_url="http://localhost:11434",
        default_model="llama3.2:latest",
        temperature=0.1,
        max_tokens=300,
        context_window=8192,
        timeout_seconds=60.0,
    )
    health = provider.health_check()
    print(f"Health: {health.model_dump_json()}")
    if health.status != "ok":
        raise SystemExit("Ollama or target model not ready for live evaluation.")

    passed = 0
    for item in WORKLOADS:
        resp = provider.generate(
            item["prompt"],
            GenerationConfig(format_json=item["json"], max_tokens=256),
        )
        ok = False
        try:
            ok = bool(item["check"](resp.content))
        except Exception:
            ok = False
        passed += int(ok)
        print(
            f"[{ 'PASS' if ok else 'FAIL' }] {item['name']} | "
            f"latency_ms={resp.latency_ms} | tokens={resp.total_tokens} | "
            f"preview={resp.content.strip().replace(chr(10), ' ')[:120]}"
        )

    # Also test streaming
    chunks = list(provider.generate_stream("Reply with two words: local ready.", GenerationConfig(max_tokens=32)))
    streamed = "".join(c.content for c in chunks)
    stream_ok = len(chunks) > 0 and chunks[-1].done and len(streamed.strip()) > 0
    print(f"[{'PASS' if stream_ok else 'FAIL'}] streaming | chunks={len(chunks)} | text={streamed.strip()[:80]}")
    print(f"Summary: {passed}/{len(WORKLOADS)} non-streaming workloads passed; streaming={'PASS' if stream_ok else 'FAIL'}")


if __name__ == "__main__":
    main()

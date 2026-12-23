"""Tests for M4.5 Ask API, authorization, 4-turn follow-ups, and SSE streaming."""

from collections.abc import Iterator
import hashlib
import json
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_embedding_provider, get_llm_provider, get_qdrant_store
from app.core.config import Settings
from app.db.session import build_engine
from app.embeddings.base import EmbeddingProvider
from app.llm.base import GenerationConfig, LLMProvider, LLMResponse, LLMStreamChunk, ProviderHealth
from app.llm.exceptions import ProviderTimeoutError, ProviderUnavailableError
from app.models.conversation import ResearchConversation, ResearchMessage
from app.models.ingestion import DocumentChunk, DocumentVersion
from app.models.knowledge import DataSource, Document
from app.rag.service import INSUFFICIENT_EVIDENCE_MESSAGE
from app.vector_store.qdrant_store import VectorChunkRecord


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse_sse(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_raw = line[len("data: ") :].strip()
        if event_name and data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


class _TopicStubEmbedder(EmbeddingProvider):
    model_name = "sentence-transformers/all-MiniLM-L6-v2"
    dimension = 384

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text_val in texts:
            vec = [0.0] * self.dimension
            low = text_val.lower()
            if "port" in low or "minio" in low or "storage" in low:
                vec[0] = 1.0
            elif "qdrant" in low or "vector" in low or "hnsw" in low:
                vec[1] = 1.0
            else:
                vec[2] = 1.0
            out.append(vec)
        return out

    def health_check(self) -> dict[str, object]:
        return {"status": "ok"}


class _RecordingMockLLM(LLMProvider):
    provider_name = "mock-ollama"

    def __init__(self) -> None:
        self.calls: list[tuple[str, GenerationConfig | None]] = []
        self.next_answer: str = "Qdrant indexes dense embeddings for WebMind [1]."
        self.next_stream_chunks: list[str] = [
            "Qdrant indexes dense ",
            "embeddings for WebMind [1].",
        ]
        self.raise_on_generate: Exception | None = None
        self.stream_error_after: int | None = None

    def generate(self, prompt: str, config: GenerationConfig | None = None) -> LLMResponse:
        self.calls.append((prompt, config))
        if self.raise_on_generate is not None:
            raise self.raise_on_generate
        return LLMResponse(
            content=self.next_answer,
            model="llama3.2:latest",
            provider=self.provider_name,
            latency_ms=14.0,
            prompt_tokens=80,
            completion_tokens=16,
            total_tokens=96,
        )

    def generate_stream(
        self, prompt: str, config: GenerationConfig | None = None
    ) -> Iterator[LLMStreamChunk]:
        self.calls.append((prompt, config))
        for idx, chunk_text in enumerate(self.next_stream_chunks):
            if self.stream_error_after is not None and idx >= self.stream_error_after:
                raise ProviderUnavailableError("Simulated Ollama disconnect mid-stream.")
            yield LLMStreamChunk(
                content=chunk_text,
                done=(idx == len(self.next_stream_chunks) - 1),
                model="llama3.2:latest",
                provider=self.provider_name,
            )

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider_name,
            status="ok",
            configured_model="llama3.2:latest",
            model_available=True,
        )

    def get_available_models(self) -> list[str]:
        return ["llama3.2:latest"]


def _seed_workspace_knowledge(
    client: TestClient,
    test_settings: Settings,
    embedder: EmbeddingProvider,
    *,
    headers: dict[str, str],
    ws_name: str,
    proj_name: str,
    chunks: list[tuple[str, str, str]],
) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID], list[uuid.UUID]]:
    ws = client.post("/api/v1/workspaces", json={"name": ws_name}, headers=headers).json()
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_id": ws["id"], "name": proj_name, "description": ""},
        headers=headers,
    ).json()

    ws_id = uuid.UUID(ws["id"])
    proj_id = uuid.UUID(proj["id"])
    src_ids: list[uuid.UUID] = []
    chunk_ids: list[uuid.UUID] = []

    # 1. Create all sources via HTTP API before opening a local write session (avoids SQLite lock)
    source_entries: list[tuple[uuid.UUID, str, str, str]] = []
    for url, title, body in chunks:
        src_resp = client.post(
            "/api/v1/sources",
            json={"project_id": proj["id"], "url": url},
            headers=headers,
        )
        assert src_resp.status_code == 201
        src_id = uuid.UUID(src_resp.json()["id"])
        src_ids.append(src_id)
        source_entries.append((src_id, url, title, body))

    engine = build_engine(test_settings.DATABASE_URL)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    qdrant_store = client.app.dependency_overrides[get_qdrant_store]()
    qdrant_records: list[VectorChunkRecord] = []

    try:
        with SessionLocal() as db:
            for idx, (src_id, url, title, body) in enumerate(source_entries):
                doc = db.scalar(
                    select(Document).where(Document.data_source_id == src_id)
                )
                if doc is None:
                    doc = Document(
                        data_source_id=src_id,
                        project_id=proj_id,
                        workspace_id=ws_id,
                        canonical_url=url,
                        url_hash=_sha256(url),
                        title=title,
                        content_hash=_sha256(body),
                        status="indexed",
                    )
                    db.add(doc)
                    db.flush()
                else:
                    doc.title = title
                    doc.content_hash = _sha256(body)
                    doc.status = "indexed"

                ver = DocumentVersion(
                    document_id=doc.id,
                    version_number=1,
                    content_hash=_sha256(f"{idx}:{body}"),
                    title=title,
                    extracted_text=body,
                    content_type="text/html",
                    storage_key=f"ask-test/{doc.id}/v1.txt",
                    extraction_metadata={},
                )
                db.add(ver)
                db.flush()
                doc.active_version_id = ver.id

                chunk = DocumentChunk(
                    document_version_id=ver.id,
                    chunk_index=0,
                    text=body,
                    token_count=len(body.split()),
                    content_hash=_sha256(body),
                    chunk_metadata={"section_heading": f"Section {idx + 1}"},
                    vector_point_id=uuid.uuid4(),
                )
                db.add(chunk)
                db.flush()
                chunk_ids.append(chunk.id)

                vec = embedder.embed_texts([body])[0]
                qdrant_records.append(
                    VectorChunkRecord(
                        workspace_id=ws_id,
                        project_id=proj_id,
                        source_id=src_id,
                        document_id=doc.id,
                        document_version_id=ver.id,
                        chunk_id=chunk.id,
                        canonical_url=url,
                        chunk_index=0,
                        vector=vec,
                        text_preview=body[:120],
                    )
                )
            db.commit()
    finally:
        engine.dispose()

    qdrant_store.upsert_chunks(qdrant_records)
    return ws_id, proj_id, src_ids, chunk_ids


def test_ask_authentication_and_input_validation(client: TestClient):
    payload = {
        "workspace_id": str(uuid.uuid4()),
        "project_id": str(uuid.uuid4()),
        "question": "What does WebMind index?",
    }
    assert client.post("/api/v1/ask", json=payload).status_code == 401
    assert client.post("/api/v1/ask/stream", json=payload).status_code == 401

    bad_headers = {"Authorization": "Bearer not-a-valid-jwt"}
    assert client.post("/api/v1/ask", json=payload, headers=bad_headers).status_code == 401
    assert client.post("/api/v1/ask/stream", json=payload, headers=bad_headers).status_code == 401

    headers = _auth_headers(client, "ask-val@webmind.test")
    blank = {**payload, "question": "   "}
    assert client.post("/api/v1/ask", json=blank, headers=headers).status_code == 422
    too_long = {**payload, "question": "x" * 2001}
    assert client.post("/api/v1/ask", json=too_long, headers=headers).status_code == 422


def test_ask_authorization_workspace_project_source_and_conversation_isolation(
    client: TestClient, test_settings: Settings
):
    embedder = _TopicStubEmbedder()
    mock_llm = _RecordingMockLLM()
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_llm_provider] = lambda: mock_llm

    alice = _auth_headers(client, "alice-ask@webmind.test")
    bob = _auth_headers(client, "bob-ask@webmind.test")

    ws_a, proj_a, src_a_list, chunk_a_list = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=alice,
        ws_name="Alice Ask WS",
        proj_name="Alice Ask Proj",
        chunks=[
            (
                "https://docs.example.com/qdrant",
                "Qdrant Storage",
                "Qdrant indexes dense 384-dimensional vectors for WebMind retrieval.",
            ),
            (
                "https://docs.example.com/minio",
                "MinIO Storage",
                "MinIO object storage runs cleanly on port 9000.",
            ),
        ],
    )
    ws_a2, proj_a2, _, _ = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=alice,
        ws_name="Alice Second WS",
        proj_name="Alice Second Proj",
        chunks=[("https://docs.example.com/other", "Other", "Other workspace knowledge.")],
    )
    ws_b, proj_b, src_b_list, _ = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=bob,
        ws_name="Bob Ask WS",
        proj_name="Bob Ask Proj",
        chunks=[("https://bob.example.com/secret", "Bob Secret", "Bob secret Qdrant notes.")],
    )

    # 1. Valid request succeeds and returns grounded answer + full citation metadata
    resp = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a),
            "project_id": str(proj_a),
            "question": "How are Qdrant vectors indexed?",
            "source_ids": [str(src_a_list[0])],
        },
        headers=alice,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "Qdrant indexes dense embeddings for WebMind [1]."
    assert body["insufficient_evidence"] is False
    assert body["turn_number"] == 1
    assert body["remaining_turns"] is None
    assert len(body["citations"]) == 1
    assert body["citations"][0]["chunk_id"] == str(chunk_a_list[0])
    assert body["citations"][0]["canonical_url"] == "https://docs.example.com/qdrant"
    assert body["citations"][0]["title"] == "Qdrant Storage"
    assert body["citations"][0]["section_heading"] == "Section 1"
    assert body["citation_validation"]["valid_citation_ids"] == [1]
    assert body["retrieval_metadata"]["reranker_status"] == "bypassed"
    assert body["llm_metadata"]["model"] == "llama3.2:latest"
    conv_id = body["conversation_id"]

    # 2. Bob cannot ask inside Alice's workspace or project
    bob_ws_deny = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a),
            "project_id": str(proj_a),
            "question": "Qdrant?",
        },
        headers=bob,
    )
    assert bob_ws_deny.status_code == 403

    # 3. Project belonging to another workspace rejected cleanly (both cross-user & same-user)
    cross_proj = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a),
            "project_id": str(proj_b),
            "question": "Qdrant?",
        },
        headers=alice,
    )
    assert cross_proj.status_code == 403

    same_user_wrong_ws = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a),
            "project_id": str(proj_a2),
            "question": "Qdrant?",
        },
        headers=alice,
    )
    assert same_user_wrong_ws.status_code == 403

    # 4. Cross-workspace source_ids rejected
    bad_src = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a),
            "project_id": str(proj_a),
            "question": "Qdrant?",
            "source_ids": [str(src_b_list[0])],
        },
        headers=alice,
    )
    assert bad_src.status_code == 403

    # 5. Cross-user conversation_id rejected (403)
    cross_conv = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_b),
            "project_id": str(proj_b),
            "conversation_id": conv_id,
            "question": "Follow-up leak?",
        },
        headers=bob,
    )
    assert cross_conv.status_code == 403
    assert cross_conv.json()["error"]["code"] == "conversation_access_denied"

    # 6. Same-user conversation_id used in wrong project scope rejected (403)
    wrong_scope_conv = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_a2),
            "project_id": str(proj_a2),
            "conversation_id": conv_id,
            "question": "Cross project follow-up?",
        },
        headers=alice,
    )
    assert wrong_scope_conv.status_code == 403
    assert wrong_scope_conv.json()["error"]["code"] == "conversation_scope_mismatch"


def test_ask_followup_four_turn_limit_fresh_retrieval_and_error_handling(
    client: TestClient, test_settings: Settings
):
    embedder = _TopicStubEmbedder()
    mock_llm = _RecordingMockLLM()
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_llm_provider] = lambda: mock_llm

    alice = _auth_headers(client, "alice-turns@webmind.test")
    ws_id, proj_id, src_ids, chunk_ids = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=alice,
        ws_name="Turns WS",
        proj_name="Turns Proj",
        chunks=[
            (
                "https://docs.example.com/minio-setup",
                "MinIO Service",
                "MinIO object storage listens on port 9000 for S3 snapshots.",
            )
        ],
    )

    # Empty/filtered-out source triggers insufficient evidence without invoking LLM
    mock_llm.calls.clear()
    insuff_resp = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "source_ids": [],
            "question": "What does MinIO run?",
        },
        headers=alice,
    )
    assert insuff_resp.status_code == 200
    assert insuff_resp.json()["insufficient_evidence"] is True
    assert insuff_resp.json()["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE
    assert mock_llm.calls == []

    # Turn 1 (MinIO question) -> pretend earlier assistant note mentions wrong stale hint
    mock_llm.next_answer = "MinIO object storage stores raw crawl snapshots [1]."
    r1 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "question": "What does MinIO storage do?",
        },
        headers=alice,
    )
    assert r1.status_code == 200
    conv_id = r1.json()["conversation_id"]
    assert r1.json()["turn_number"] == 1
    assert r1.json()["remaining_turns"] is None

    # Turn 2 follow-up ("What port does it listen on?"): fresh retrieval hits port 9000 chunk,
    # earlier assistant note is explicitly non-authoritative inside <conversation_context>
    mock_llm.calls.clear()
    mock_llm.next_answer = "It listens on port 9000 [1]."
    r2 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "conversation_id": conv_id,
            "question": "What port does it listen on?",
        },
        headers=alice,
    )
    assert r2.status_code == 200
    assert r2.json()["turn_number"] == 2
    assert r2.json()["remaining_turns"] is None
    assert r2.json()["citations"][0]["chunk_id"] == str(chunk_ids[0])
    prompt_t2, cfg_t2 = mock_llm.calls[0]
    assert "CONVERSATION CONTEXT" in prompt_t2
    assert "What does MinIO storage do?" in prompt_t2
    assert "Previous Assistant Note (non-authoritative)" in prompt_t2
    conv_block = prompt_t2.split("CONVERSATION CONTEXT")[1].split("QUESTION:")[0]
    assert "[1]" not in conv_block
    assert "port 9000" in prompt_t2.split("SOURCES:")[1]
    assert "NEVER treat earlier assistant messages as authoritative evidence" in (
        cfg_t2.system_prompt or ""
    )

    # Turns 3 and 4 succeed
    r3 = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "conversation_id": conv_id,
            "question": "Is that for S3 snapshots?",
        },
        headers=alice,
    )
    assert r3.status_code == 200 and r3.json()["turn_number"] == 3 and r3.json()["remaining_turns"] is None

    # Simulate transient LLM timeout BEFORE turn 4 succeeds: turn count must NOT increment
    mock_llm.raise_on_generate = ProviderTimeoutError("Simulated Ollama timeout.")
    err_resp = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "conversation_id": conv_id,
            "question": "Turn 4 failing?",
        },
        headers=alice,
    )
    assert err_resp.status_code == 504
    assert err_resp.json()["error"]["code"] == "llm_provider_timeout"

    # Continue seamlessly through 12 consecutive turns (proving removal of 4-turn limit)
    # with bounded history passed to the LLM and topic switches retrieving independently.
    mock_llm.raise_on_generate = None
    for idx in range(4, 13):
        if idx == 7:
            # Insufficient-evidence style response mid-conversation does not break later turns
            mock_llm.next_answer = "I could not find sufficient evidence in the indexed sources to answer this question."
            q_text = "What does this knowledge base say about quantum Mars rovers?"
        elif idx == 8:
            # Explicit topic switch back to MinIO storage retrieves fresh chunks cleanly
            mock_llm.next_answer = "MinIO stores raw crawl snapshots on port 9000 [1]."
            q_text = "How does MinIO storage handle raw crawl snapshots on port 9000?"
        elif idx == 12:
            # True dependent follow-up on Turn 12 tests bounded context window
            mock_llm.next_answer = "Yes, it runs on port 9000 [1]."
            q_text = "How does that work?"
        else:
            mock_llm.next_answer = f"Turn {idx} grounded answer about port 9000 [1]."
            q_text = f"Follow-up question {idx}: does that use port 9000?"
        turn_resp = client.post(
            "/api/v1/ask",
            json={
                "workspace_id": str(ws_id),
                "project_id": str(proj_id),
                "conversation_id": conv_id,
                "question": q_text,
            },
            headers=alice,
        )
        assert turn_resp.status_code == 200
        assert turn_resp.json()["turn_number"] == idx
        assert turn_resp.json()["remaining_turns"] is None

    # Turn 12 dependent follow-up must keep bounded history (earliest Turn 1 omitted)
    prompt_t12, _ = mock_llm.calls[-1]
    assert "CONVERSATION CONTEXT" in prompt_t12
    assert "What does MinIO storage do?" not in prompt_t12
    assert len(prompt_t12) <= 6500

    # Browser refresh persistence endpoints restore all 12 turns safely with ownership checks
    latest_resp = client.get(
        f"/api/v1/ask/conversations/latest?workspace_id={ws_id}&project_id={proj_id}",
        headers=alice,
    )
    assert latest_resp.status_code == 200
    latest_body = latest_resp.json()
    assert latest_body["id"] == conv_id
    assert latest_body["user_turn_count"] == 12
    assert len(latest_body["messages"]) == 24
    assert latest_body["messages"][-1]["turn_number"] == 12

    detail_resp = client.get(
        f"/api/v1/ask/conversations/{conv_id}?workspace_id={ws_id}&project_id={proj_id}",
        headers=alice,
    )
    assert detail_resp.status_code == 200
    assert detail_resp.json()["user_turn_count"] == 12

    # Concurrent requests on the same conversation serialize turns cleanly (13 and 14)
    from concurrent.futures import ThreadPoolExecutor

    def _ask_concurrent(q: str):
        return client.post(
            "/api/v1/ask",
            json={
                "workspace_id": str(ws_id),
                "project_id": str(proj_id),
                "conversation_id": conv_id,
                "question": q,
            },
            headers=alice,
        )

    mock_llm.next_answer = "Concurrent answer [1]."
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_ask_concurrent, "Concurrent follow-up about port 9000 alpha?")
        f2 = pool.submit(_ask_concurrent, "Concurrent follow-up about port 9000 beta?")
        c1 = f1.result()
        c2 = f2.result()
    assert c1.status_code == 200 and c2.status_code == 200
    assert sorted([c1.json()["turn_number"], c2.json()["turn_number"]]) == [13, 14]

    final_detail = client.get(
        f"/api/v1/ask/conversations/{conv_id}?workspace_id={ws_id}&project_id={proj_id}",
        headers=alice,
    )
    assert final_detail.status_code == 200
    assert final_detail.json()["user_turn_count"] == 14
    assert len(final_detail.json()["messages"]) == 28

    # Other user cannot read Alice's persisted conversation
    bob = _auth_headers(client, "bob-conv-read@webmind.test")
    bob_deny = client.get(
        f"/api/v1/ask/conversations/{conv_id}?workspace_id={ws_id}&project_id={proj_id}",
        headers=bob,
    )
    assert bob_deny.status_code == 403


def test_ask_streaming_sse_events_persistence_and_midstream_errors(
    client: TestClient, test_settings: Settings
):
    embedder = _TopicStubEmbedder()
    mock_llm = _RecordingMockLLM()
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_llm_provider] = lambda: mock_llm

    alice = _auth_headers(client, "alice-stream@webmind.test")
    bob = _auth_headers(client, "bob-stream@webmind.test")

    ws_id, proj_id, _, chunk_ids = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=alice,
        ws_name="Stream WS",
        proj_name="Stream Proj",
        chunks=[
            (
                "https://docs.example.com/qdrant-stream",
                "Qdrant Stream",
                "Qdrant executes dense cosine similarity queries.",
            )
        ],
    )

    # Authorization runs BEFORE opening SSE stream
    deny_stream = client.post(
        "/api/v1/ask/stream",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "question": "Unauthorized?",
        },
        headers=bob,
    )
    assert deny_stream.status_code == 403

    # Authorized SSE stream emits start -> chunk (unvalidated) -> final (validated) and persists turn
    mock_llm.next_stream_chunks = ["Qdrant executes ", "cosine queries [1]. [99]"]
    stream_resp = client.post(
        "/api/v1/ask/stream",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "question": "How does Qdrant query?",
        },
        headers=alice,
    )
    assert stream_resp.status_code == 200
    assert stream_resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(stream_resp.text)
    assert [name for name, _ in events] == ["start", "chunk", "chunk", "final"]
    assert events[0][1]["turn_number"] == 1
    assert events[1][1]["citations_validated"] is False
    assert events[2][1]["citations_validated"] is False

    final_payload = events[-1][1]
    assert final_payload["citations_validated"] is True
    assert final_payload["answer"] == "Qdrant executes cosine queries [1]."
    assert final_payload["citation_validation"]["valid_citation_ids"] == [1]
    assert final_payload["citation_validation"]["invalid_citation_ids"] == [99]
    assert final_payload["citations"][0]["chunk_id"] == str(chunk_ids[0])
    assert final_payload["turn_number"] == 1
    assert final_payload["remaining_turns"] is None
    conv_id = final_payload["conversation_id"]

    # Mid-stream provider error emits error event without advancing turn count
    mock_llm.next_stream_chunks = ["Partial ", "broken chunk"]
    mock_llm.stream_error_after = 1
    err_stream = client.post(
        "/api/v1/ask/stream",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "conversation_id": conv_id,
            "question": "Fails mid stream?",
        },
        headers=alice,
    )
    assert err_stream.status_code == 200
    err_events = _parse_sse(err_stream.text)
    assert err_events[-1][0] == "error"
    assert err_events[-1][1]["code"] == "llm_provider_unavailable"

    engine = build_engine(test_settings.DATABASE_URL)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with SessionLocal() as db:
            conv = db.scalar(
                select(ResearchConversation).where(ResearchConversation.id == uuid.UUID(conv_id))
            )
            assert conv is not None
            assert conv.user_turn_count == 1
            msgs = db.scalars(
                select(ResearchMessage).where(ResearchMessage.conversation_id == conv.id)
            ).all()
            assert len(msgs) == 2
    finally:
        engine.dispose()


def test_ask_rate_limit_enforces_configured_limit(client: TestClient, test_settings: Settings):
    embedder = _TopicStubEmbedder()
    mock_llm = _RecordingMockLLM()
    client.app.dependency_overrides[get_embedding_provider] = lambda: embedder
    client.app.dependency_overrides[get_llm_provider] = lambda: mock_llm
    test_settings.ASK_RATE_LIMIT_PER_MINUTE = 2

    alice = _auth_headers(client, "alice-ratelimit@webmind.test")
    ws_id, proj_id, _, _ = _seed_workspace_knowledge(
        client,
        test_settings,
        embedder,
        headers=alice,
        ws_name="Rate WS",
        proj_name="Rate Proj",
        chunks=[
            (
                "https://docs.example.com/rate",
                "Rate Doc",
                "PostgreSQL supports transactional DDL.",
            )
        ],
    )
    mock_llm.next_answer = "PostgreSQL supports transactional DDL [1]."
    for idx in range(2):
        ok = client.post(
            "/api/v1/ask",
            json={
                "workspace_id": str(ws_id),
                "project_id": str(proj_id),
                "question": f"Rate test {idx + 1}?",
            },
            headers=alice,
        )
        assert ok.status_code == 200

    blocked = client.post(
        "/api/v1/ask",
        json={
            "workspace_id": str(ws_id),
            "project_id": str(proj_id),
            "question": "Rate test 3?",
        },
        headers=alice,
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"


def test_ask_openapi_documentation_contract(client: TestClient):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/v1/ask" in paths
    assert "/api/v1/ask/stream" in paths
    assert "/api/v1/ask/conversations/latest" in paths
    assert "/api/v1/ask/conversations/{conversation_id}" in paths

    post_ask = paths["/api/v1/ask"]["post"]
    assert "401" in post_ask["responses"]
    assert "403" in post_ask["responses"]
    assert "429" in post_ask["responses"]
    assert "HTTPBearer" in json.dumps(post_ask["security"])

    post_stream = paths["/api/v1/ask/stream"]["post"]
    assert "text/event-stream" in post_stream["responses"]["200"]["content"]

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../App";
import { useAuthStore } from "../store/authStore";
import { useResearchStore } from "../store/researchStore";

function renderProtected(initialEntries: string[]) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={initialEntries}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function makeSseStream(events: Array<{ event: string; data: unknown }>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const item of events) {
        const frame = `event: ${item.event}\ndata: ${JSON.stringify(item.data)}\n\n`;
        controller.enqueue(encoder.encode(frame));
      }
      controller.close();
    },
  });
}

const BASE_USER = {
  id: "u-1",
  email: "researcher@example.com",
  is_active: true,
  created_at: "2026-12-23T00:00:00Z",
  updated_at: "2026-12-23T00:00:00Z",
};

const WORKSPACE_LIST = [
  {
    id: "ws-1",
    name: "AI Research Lab",
    owner_id: "u-1",
    role: "owner",
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  },
];

const PROJECT_LIST = [
  {
    id: "proj-1",
    workspace_id: "ws-1",
    name: "RAG Benchmarks",
    description: "Evaluating local RAG",
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  },
];

const SOURCE_LIST = [
  {
    id: "src-1",
    project_id: "proj-1",
    url: "https://docs.example.com/guide",
    canonical_url: "https://docs.example.com/guide",
    url_hash: "h1",
    domain: "docs.example.com",
    status: "indexed",
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  },
];

const DOCUMENT_LIST = [
  {
    id: "doc-html",
    data_source_id: "src-1",
    project_id: "proj-1",
    workspace_id: "ws-1",
    canonical_url: "https://docs.example.com/guide",
    url_hash: "h1",
    title: "WebMind Guide",
    content_hash: "ch1",
    active_version_id: "ver-html",
    status: "indexed",
    last_crawled_at: "2026-12-23T00:00:00Z",
    error_message: null,
    active_content_type: "text/html",
    active_page_count: null,
    active_extraction_status: "extracted",
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  },
  {
    id: "doc-pdf",
    data_source_id: "src-1",
    project_id: "proj-1",
    workspace_id: "ws-1",
    canonical_url: "https://docs.example.com/paper.pdf",
    url_hash: "p1",
    title: "Hybrid Retrieval Whitepaper",
    content_hash: "cp1",
    active_version_id: "ver-pdf",
    status: "indexed",
    last_crawled_at: "2026-12-23T00:00:00Z",
    error_message: null,
    active_content_type: "application/pdf",
    active_page_count: 12,
    active_extraction_status: "extracted",
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  },
];

describe("WebMind AI 2.0 M5 Research Interface & Report Export", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    useAuthStore.getState().setSession("jwt-m5-token", BASE_USER);
    useResearchStore.setState({
      selectedWorkspaceId: null,
      selectedProjectId: null,
      selectedDocumentId: null,
      conversationId: null,
      conversationTurnCount: 0,
      turns: [],
      selectedCitation: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("distinguishes HTML and PDF documents with page count and crawl statuses on Sources page", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        if (url.endsWith("/api/v1/health")) {
          return new Response(
            JSON.stringify({ status: "ok", service: "api", version: "2.0", environment: "test", database: "connected" }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/workspaces")) {
          return new Response(JSON.stringify(WORKSPACE_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/projects")) {
          return new Response(JSON.stringify(PROJECT_LIST), { status: 200 });
        }
        if (url.endsWith("/api/v1/sources/upload-pdf") && method === "POST") {
          return new Response(
            JSON.stringify({
              id: "doc-uploaded",
              data_source_id: "src-upload",
              project_id: "proj-1",
              workspace_id: "ws-1",
              canonical_url: "upload://local/research-paper.pdf",
              url_hash: "u1",
              title: "Local Research Paper",
              content_hash: "cu1",
              active_version_id: "ver-upload",
              status: "indexed",
              last_crawled_at: "2026-12-23T00:00:00Z",
              error_message: null,
              active_content_type: "application/pdf",
              active_page_count: 25,
              active_extraction_status: "extracted",
              active_truncated_pages: true,
              created_at: "2026-12-23T00:00:00Z",
              updated_at: "2026-12-23T00:00:00Z",
            }),
            { status: 201 },
          );
        }
        if (url.includes("/api/v1/sources")) {
          return new Response(JSON.stringify(SOURCE_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/documents/doc-pdf/versions")) {
          return new Response(
            JSON.stringify([
              {
                id: "ver-pdf",
                document_id: "doc-pdf",
                version_number: 1,
                content_hash: "cp1234567890",
                title: "Hybrid Retrieval Whitepaper",
                content_type: "application/pdf",
                storage_key: "workspaces/ws-1/documents/doc-pdf/cp1.pdf",
                extraction_metadata: { page_count: 12, extraction_status: "extracted" },
                created_at: "2026-12-23T00:00:00Z",
              },
            ]),
            { status: 200 },
          );
        }
        if (url.includes("/api/v1/documents/doc-pdf/chunks")) {
          return new Response(
            JSON.stringify([
              {
                id: "chunk-1",
                document_version_id: "ver-pdf",
                chunk_index: 0,
                text: "Page 2 explains RRF weights cleanly.",
                token_count: 7,
                content_hash: "hc1",
                chunk_metadata: { page_number: 2 },
                vector_point_id: "vp-1",
                created_at: "2026-12-23T00:00:00Z",
              },
            ]),
            { status: 200 },
          );
        }
        if (url.includes("/api/v1/documents")) {
          return new Response(JSON.stringify(DOCUMENT_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/crawl-jobs")) {
          return new Response(
            JSON.stringify([
              {
                id: "job-99990000",
                source_id: "src-1",
                project_id: "proj-1",
                workspace_id: "ws-1",
                requested_by: "u-1",
                celery_task_id: "task-1",
                crawl_mode: "domain",
                max_depth: 1,
                max_pages: 10,
                status: "completed",
                progress: 100,
                total_pages: 2,
                processed_pages: 2,
                failed_pages: 0,
                error_message: null,
                started_at: "2026-12-23T00:00:00Z",
                completed_at: "2026-12-23T00:00:05Z",
                created_at: "2026-12-23T00:00:00Z",
                updated_at: "2026-12-23T00:00:05Z",
              },
            ]),
            { status: 200 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );

    renderProtected(["/sources"]);

    expect(await screen.findByText("Hybrid Retrieval Whitepaper")).toBeInTheDocument();
    expect(screen.getByText("PDF")).toBeInTheDocument();
    expect(screen.getByText("HTML")).toBeInTheDocument();
    expect(screen.getByText("12 pages")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Hybrid Retrieval Whitepaper"));
    expect(await screen.findByText(/v1 · application\/pdf · 12 pages/i)).toBeInTheDocument();
    expect(await screen.findByText("Page 2")).toBeInTheDocument();

    // Explicit local PDF upload works cleanly through Sources panel
    const fileInput = screen.getByLabelText("Upload Local PDF") as HTMLInputElement;
    const pdfFile = new File(["%PDF-1.4 sample"], "research-paper.pdf", { type: "application/pdf" });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload PDF" }));
    expect(await screen.findByText(/Indexed local PDF/i)).toBeInTheDocument();
  });

  it("streams grounded answers, inspects PDF citations, handles insufficient evidence, and continues past 4 turns", async () => {
    let askCallCount = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();

        if (url.endsWith("/api/v1/health")) {
          return new Response(
            JSON.stringify({ status: "ok", service: "api", version: "2.0", environment: "test", database: "connected" }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/workspaces")) {
          return new Response(JSON.stringify(WORKSPACE_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/projects")) {
          return new Response(JSON.stringify(PROJECT_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/sources")) {
          return new Response(JSON.stringify(SOURCE_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/ask/conversations/latest")) {
          return new Response("null", { status: 200 });
        }

        if (url.endsWith("/api/v1/ask/stream") && method === "POST") {
          askCallCount += 1;
          if (askCallCount === 1) {
            const sse = makeSseStream([
              {
                event: "start",
                data: { conversation_id: "conv-1", turn_number: 1 },
              },
              {
                event: "chunk",
                data: {
                  delta: "Provisional [99]",
                  accumulated_text: "Provisional [99]",
                  citations_validated: false,
                },
              },
              {
                event: "final",
                data: {
                  answer: "Hybrid RRF improves recall [1] with verified PDF benchmark metrics [2].",
                  citations: [
                    {
                      citation_id: 1,
                      chunk_id: "c-html",
                      document_id: "doc-html",
                      document_version_id: "ver-html",
                      source_id: "src-1",
                      canonical_url: "https://docs.example.com/guide",
                      title: "WebMind Guide",
                      section_heading: "Retrieval",
                      chunk_index: 0,
                      excerpt: "Dense Qdrant search combines with PostgreSQL BM25 via RRF.",
                      rrf_score: 0.032,
                      dense_score: 0.89,
                      bm25_score: 4.1,
                      rerank_score: null,
                      page_number: null,
                      page_numbers: [],
                    },
                    {
                      citation_id: 2,
                      chunk_id: "c-pdf",
                      document_id: "doc-pdf",
                      document_version_id: "ver-pdf",
                      source_id: "src-1",
                      canonical_url: "https://docs.example.com/paper.pdf",
                      title: "Hybrid Retrieval Whitepaper",
                      section_heading: "Page 2",
                      chunk_index: 1,
                      excerpt: "Median latency stays 65ms on CPU under RRF k=60.",
                      rrf_score: 0.029,
                      dense_score: 0.81,
                      bm25_score: 3.4,
                      rerank_score: null,
                      page_number: 2,
                      page_numbers: [2],
                    },
                  ],
                  insufficient_evidence: false,
                  insufficient_evidence_reason: null,
                  citation_validation: {
                    valid_citation_ids: [1, 2],
                    invalid_citation_ids: [99],
                    total_claims: 1,
                    cited_claims: 1,
                    citation_coverage: 1.0,
                    mean_lexical_overlap: 0.72,
                    has_invalid_citations: true,
                  },
                  conversation_id: "conv-1",
                  turn_number: 1,
                  remaining_turns: null,
                  retrieval_metadata: {
                    dense_candidate_count: 5,
                    sparse_candidate_count: 4,
                    unique_candidate_count: 6,
                    final_candidate_count: 2,
                    dropped_invalid_count: 0,
                    reranker_enabled: false,
                    reranker_applied: false,
                    reranker_status: "bypassed",
                    total_latency_ms: 48.2,
                  },
                  llm_metadata: {
                    provider: "ollama",
                    model: "llama3.2:latest",
                    latency_ms: 350.0,
                    prompt_tokens: 120,
                    completion_tokens: 24,
                    total_tokens: 144,
                  },
                  citations_validated: true,
                },
              },
            ]);
            return new Response(sse, {
              status: 200,
              headers: { "Content-Type": "text/event-stream" },
            });
          }

          // Later turn continues seamlessly past 4 turns (Turn 5) & returns insufficient evidence
          const sseTurn5 = makeSseStream([
            {
              event: "start",
              data: { conversation_id: "conv-1", turn_number: 5 },
            },
            {
              event: "final",
              data: {
                answer: "I could not find sufficient evidence in the indexed knowledge base.",
                citations: [],
                insufficient_evidence: true,
                insufficient_evidence_reason: "empty_retrieval",
                citation_validation: {
                  valid_citation_ids: [],
                  invalid_citation_ids: [],
                  total_claims: 1,
                  cited_claims: 0,
                  citation_coverage: 0.0,
                  mean_lexical_overlap: null,
                  has_invalid_citations: false,
                },
                conversation_id: "conv-1",
                turn_number: 5,
                remaining_turns: null,
                retrieval_metadata: {
                  dense_candidate_count: 0,
                  sparse_candidate_count: 0,
                  unique_candidate_count: 0,
                  final_candidate_count: 0,
                  dropped_invalid_count: 0,
                  reranker_enabled: false,
                  reranker_applied: false,
                  reranker_status: "empty",
                  total_latency_ms: 12.1,
                },
                llm_metadata: null,
                citations_validated: true,
              },
            },
          ]);
          return new Response(sseTurn5, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          });
        }

        return new Response("{}", { status: 404 });
      }),
    );

    renderProtected(["/assistant"]);

    const questionBox = await screen.findByLabelText("Research Question");
    fireEvent.change(questionBox, { target: { value: "How fast is Hybrid RRF?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask Research Question" }));

    expect(await screen.findByText(/Hybrid RRF improves recall/i)).toBeInTheDocument();
    expect(screen.queryByText(/Provisional \[99\]/i)).not.toBeInTheDocument();
    expect(screen.getByText("Citations Validated")).toBeInTheDocument();
    expect(
      screen.getByText(/Unsupported citation markers were stripped during validation/i),
    ).toBeInTheDocument();

    // Click inline citation [2] and verify PDF Page 2 & excerpt appear in Inspector
    fireEvent.click(screen.getByRole("button", { name: "Inspect citation 2" }));
    expect(await screen.findByText("Citation [2]")).toBeInTheDocument();
    expect(screen.getByText("Page 2")).toBeInTheDocument();
    expect(
      screen.getByText("Median latency stays 65ms on CPU under RRF k=60."),
    ).toBeInTheDocument();

    // Submit follow-up continuing past turn 4 without arbitrary lock, showing insufficient evidence
    fireEvent.change(screen.getByLabelText("Research Question"), {
      target: { value: "Anything unindexed?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Research Question" }));

    expect(await screen.findByText(/Insufficient Evidence:/i)).toBeInTheDocument();
    expect(await screen.findByText("Active Conversation · Turn 5")).toBeInTheDocument();
    expect(screen.queryByText(/Conversation limit reached/i)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Research Question")).not.toBeDisabled();

    // Clicking New Conversation clears turns cleanly
    fireEvent.click(screen.getByRole("button", { name: "New Conversation" }));
    expect(screen.getByText("New Conversation", { selector: "span" })).toBeInTheDocument();
  });

  it("generates a structured research report and downloads its PDF", async () => {
    const reports: Array<Record<string, unknown>> = [];
    const createUrlSpy = vi.fn(() => "blob:mock-report-pdf");
    const revokeUrlSpy = vi.fn();
    vi.stubGlobal("URL", { ...URL, createObjectURL: createUrlSpy, revokeObjectURL: revokeUrlSpy });
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();

        if (url.endsWith("/api/v1/health")) {
          return new Response(
            JSON.stringify({ status: "ok", service: "api", version: "2.0", environment: "test", database: "connected" }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/workspaces")) {
          return new Response(JSON.stringify(WORKSPACE_LIST), { status: 200 });
        }
        if (url.includes("/api/v1/projects")) {
          return new Response(JSON.stringify(PROJECT_LIST), { status: 200 });
        }
        if (url.endsWith("/api/v1/reports") && method === "POST") {
          const rep = {
            id: "rep-11112222",
            workspace_id: "ws-1",
            project_id: "proj-1",
            title: "Local RAG Synthesis Report",
            research_objective: "Evaluate Hybrid RRF and PDF citation accuracy",
            executive_summary: "Hybrid RRF achieves strong recall [1].",
            sources_examined: [
              {
                source_id: "src-1",
                document_id: "doc-pdf",
                title: "Hybrid Retrieval Whitepaper",
                canonical_url: "https://docs.example.com/paper.pdf",
                content_type: "application/pdf",
                citation_ids: [1],
                page_numbers: [2],
              },
            ],
            key_findings: [
              {
                heading: "Consistent Hybrid Ranking",
                summary: "BM25 and dense vectors reinforce exact and semantic matches [1].",
              },
            ],
            comparative_analysis: null,
            evidence_and_citations: [
              {
                citation_id: 1,
                chunk_id: "c-pdf",
                document_id: "doc-pdf",
                document_version_id: "ver-pdf",
                source_id: "src-1",
                canonical_url: "https://docs.example.com/paper.pdf",
                title: "Hybrid Retrieval Whitepaper",
                section_heading: "Page 2",
                chunk_index: 0,
                excerpt: "Median latency stays 65ms on CPU under RRF k=60.",
                rrf_score: 0.031,
                content_type: "application/pdf",
                page_number: 2,
                page_numbers: [2],
              },
            ],
            limitations_and_gaps: ["Evaluated on 1 indexed PDF source."],
            conclusion: "Hybrid RRF provides grounded answers cleanly [1].",
            references: [
              {
                citation_id: 1,
                title: "Hybrid Retrieval Whitepaper",
                canonical_url: "https://docs.example.com/paper.pdf",
                content_type: "application/pdf",
                page_label: "Page 2",
                section_heading: "Page 2",
              },
            ],
            insufficient_evidence: false,
            insufficient_evidence_reason: null,
            citation_validation: {
              valid_citation_ids: [1],
              invalid_citation_ids: [],
              total_claims: 3,
              cited_claims: 3,
              citation_coverage: 1.0,
              mean_lexical_overlap: 0.8,
              has_invalid_citations: false,
            },
            retrieval_metadata: {
              dense_candidate_count: 2,
              sparse_candidate_count: 2,
              unique_candidate_count: 2,
              final_candidate_count: 1,
              dropped_invalid_count: 0,
              reranker_enabled: false,
              reranker_applied: false,
              reranker_status: "bypassed",
              total_latency_ms: 21.4,
            },
            llm_metadata: {
              provider: "ollama",
              model: "llama3.2:latest",
              latency_ms: 410.0,
              prompt_tokens: 100,
              completion_tokens: 45,
              total_tokens: 145,
            },
            created_at: "2026-12-23T01:00:00Z",
          };
          reports.push(rep);
          return new Response(JSON.stringify(rep), { status: 201 });
        }
        if (url.includes("/api/v1/reports/rep-11112222/pdf") && method === "GET") {
          return new Response(new Blob(["%PDF-1.4 mock-report"], { type: "application/pdf" }), {
            status: 200,
            headers: {
              "Content-Type": "application/pdf",
              "Content-Disposition": 'attachment; filename="webmind-report-rep-1111.pdf"',
            },
          });
        }
        if (url.includes("/api/v1/reports") && method === "GET") {
          return new Response(JSON.stringify(reports), { status: 200 });
        }
        return new Response("{}", { status: 404 });
      }),
    );

    renderProtected(["/reports"]);

    fireEvent.change(await screen.findByLabelText("Research Objective"), {
      target: { value: "Evaluate Hybrid RRF and PDF citation accuracy" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate Research Report" }));

    expect(await screen.findByRole("heading", { name: "Local RAG Synthesis Report" })).toBeInTheDocument();
    expect(screen.getByText(/1\. Consistent Hybrid Ranking/i)).toBeInTheDocument();
    expect(screen.getByText(/\(Page 2\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
    await waitFor(() => {
      expect(createUrlSpy).toHaveBeenCalledTimes(1);
      expect(anchorClickSpy).toHaveBeenCalledTimes(1);
      expect(revokeUrlSpy).toHaveBeenCalledTimes(1);
    });
  });
});

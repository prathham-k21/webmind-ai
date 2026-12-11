import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../App";
import { useAuthStore } from "../store/authStore";

function renderApp(initialEntries: string[] = ["/login"]) {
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

describe("WebMind AI 2.0 M2+M3 Frontend", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    useAuthStore.getState().clearSession();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("registers a user, creates workspace/project/source, triggers crawl, and views versions", async () => {
    const workspaces: Array<Record<string, unknown>> = [];
    const projects: Array<Record<string, unknown>> = [];
    const sources: Array<Record<string, unknown>> = [];
    const documents: Array<Record<string, unknown>> = [];
    const crawlJobs: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/auth/register") && method === "POST") {
        return new Response(
          JSON.stringify({
            id: "u-1",
            email: "alice@example.com",
            is_active: true,
            created_at: "2026-12-11T00:00:00Z",
            updated_at: "2026-12-11T00:00:00Z",
          }),
          { status: 201 },
        );
      }

      if (url.endsWith("/api/v1/auth/login") && method === "POST") {
        return new Response(
          JSON.stringify({
            access_token: "jwt-token-123",
            token_type: "bearer",
            expires_in: 3600,
            user: {
              id: "u-1",
              email: "alice@example.com",
              is_active: true,
              created_at: "2026-12-11T00:00:00Z",
              updated_at: "2026-12-11T00:00:00Z",
            },
          }),
          { status: 200 },
        );
      }

      if (url.endsWith("/api/v1/health")) {
        return new Response(
          JSON.stringify({
            status: "ok",
            service: "WebMind AI 2.0 API",
            version: "2.0.0-m3",
            environment: "test",
            database: "connected",
          }),
          { status: 200 },
        );
      }

      if (url.endsWith("/api/v1/workspaces") && method === "GET") {
        return new Response(JSON.stringify(workspaces), { status: 200 });
      }

      if (url.endsWith("/api/v1/workspaces") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { name: string };
        const ws = {
          id: "ws-1",
          name: body.name,
          owner_id: "u-1",
          role: "owner",
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        };
        workspaces.push(ws);
        return new Response(JSON.stringify(ws), { status: 201 });
      }

      if (url.includes("/api/v1/projects") && method === "GET") {
        return new Response(JSON.stringify(projects), { status: 200 });
      }

      if (url.endsWith("/api/v1/projects") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as {
          workspace_id: string;
          name: string;
          description: string;
        };
        const proj = {
          id: "proj-1",
          workspace_id: body.workspace_id,
          name: body.name,
          description: body.description,
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        };
        projects.push(proj);
        return new Response(JSON.stringify(proj), { status: 201 });
      }

      if (url.endsWith("/api/v1/sources/src-1/crawl") && method === "POST") {
        const job = {
          id: "job-12345678",
          source_id: "src-1",
          project_id: "proj-1",
          workspace_id: "ws-1",
          requested_by: "u-1",
          celery_task_id: "crawl-job-12345678",
          crawl_mode: "single",
          max_depth: 0,
          max_pages: 1,
          status: "completed",
          progress: 100,
          total_pages: 1,
          processed_pages: 1,
          failed_pages: 0,
          error_message: null,
          started_at: "2026-12-11T00:00:01Z",
          completed_at: "2026-12-11T00:00:02Z",
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:02Z",
        };
        crawlJobs.push(job);
        return new Response(JSON.stringify(job), { status: 202 });
      }

      if (url.includes("/api/v1/sources") && method === "GET") {
        return new Response(JSON.stringify(sources), { status: 200 });
      }

      if (url.endsWith("/api/v1/sources") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { project_id: string; url: string };
        const src = {
          id: "src-1",
          project_id: body.project_id,
          url: body.url,
          canonical_url: "https://docs.example.com",
          url_hash: "abc123",
          domain: "docs.example.com",
          status: "pending",
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        };
        sources.push(src);
        documents.push({
          id: "doc-1",
          data_source_id: "src-1",
          project_id: "proj-1",
          workspace_id: "ws-1",
          canonical_url: "https://docs.example.com",
          url_hash: "abc123",
          title: "Example Docs",
          content_hash: "hash12345678",
          active_version_id: "ver-1",
          status: "indexed",
          last_crawled_at: "2026-12-11T00:00:02Z",
          error_message: null,
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:02Z",
        });
        return new Response(JSON.stringify(src), { status: 201 });
      }

      if (url.includes("/api/v1/documents/doc-1/versions") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              id: "ver-1",
              document_id: "doc-1",
              version_number: 1,
              content_hash: "hash1234567890",
              title: "Example Docs",
              content_type: "text/html",
              storage_key: "workspaces/ws-1/documents/doc-1/hash1234567890.html",
              extraction_metadata: { extractor: "requests_bs4" },
              created_at: "2026-12-11T00:00:02Z",
            },
          ]),
          { status: 200 },
        );
      }

      if (url.includes("/api/v1/documents") && method === "GET") {
        return new Response(JSON.stringify(documents), { status: 200 });
      }

      if (url.includes("/api/v1/crawl-jobs") && method === "GET") {
        return new Response(JSON.stringify(crawlJobs), { status: 200 });
      }

      return new Response(JSON.stringify({ error: { message: "Unhandled route" } }), {
        status: 404,
      });
    });

    vi.stubGlobal("fetch", fetchMock);

    renderApp(["/register"]);

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "alice@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password (min 8 characters)"), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.change(screen.getByLabelText("Confirm Password"), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    await waitFor(() => {
      expect(screen.getByText("alice@example.com")).toBeInTheDocument();
    });
    expect(await screen.findByText(/API OK \(connected\)/i)).toBeInTheDocument();

    // Create Workspace
    fireEvent.change(screen.getByLabelText("New workspace name"), {
      target: { value: "Research Lab" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => {
      expect(screen.getByText("Research Lab")).toBeInTheDocument();
    });

    // Create Project
    fireEvent.change(screen.getByLabelText("New project name"), {
      target: { value: "Docs Crawl" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => {
      expect(screen.getByText("Docs Crawl")).toBeInTheDocument();
    });

    // Register Source
    fireEvent.change(screen.getByLabelText("Source URL"), {
      target: { value: "https://docs.example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Register" }));
    await waitFor(() => {
      expect(screen.getByText("Registered Documents (1)")).toBeInTheDocument();
    });

    // Trigger Crawl and verify Monitor shows completed job
    fireEvent.click(screen.getByRole("button", { name: "Start Crawl" }));
    await waitFor(() => {
      expect(screen.getByText(/Job job-1234/i)).toBeInTheDocument();
    });

    // Inspect Document Versions
    fireEvent.click(screen.getByRole("button", { name: /Example Docs/i }));
    await waitFor(() => {
      expect(screen.getByText(/v1 · text\/html/i)).toBeInTheDocument();
    });
  });

  it("displays backend error message when login fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ error: { message: "Invalid email or password." } }), {
          status: 401,
        }),
      ),
    );

    renderApp(["/login"]);
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "alice@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "badpass" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password.");
    });
  });
});

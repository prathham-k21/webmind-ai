import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { cancelCrawlJob, listCrawlJobs } from "../api/crawlJobs";
import { fetchBackendHealth } from "../api/health";
import { createProject, deleteProject, listProjects } from "../api/projects";
import {
  createSource,
  deleteSource,
  listDocuments,
  listDocumentVersions,
  listSources,
  triggerSourceCrawl,
} from "../api/sources";
import { createWorkspace, deleteWorkspace, listWorkspaces } from "../api/workspaces";
import { useAuthStore } from "../store/authStore";

const ACTIVE_CRAWL_STATUSES = new Set([
  "pending",
  "queued",
  "crawling",
  "processing",
  "indexing",
]);

export function DashboardPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((state) => state.user);
  const clearSession = useAuthStore((state) => state.clearSession);

  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState<string | null>(null);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);

  const [workspaceName, setWorkspaceName] = useState("");
  const [projectName, setProjectName] = useState("");
  const [projectDesc, setProjectDesc] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [crawlMode, setCrawlMode] = useState<"single" | "domain">("single");
  const [actionError, setActionError] = useState<string | null>(null);

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: fetchBackendHealth,
  });

  const workspacesQuery = useQuery({
    queryKey: ["workspaces"],
    queryFn: listWorkspaces,
  });

  useEffect(() => {
    const list = workspacesQuery.data;
    if (!list || list.length === 0) {
      setSelectedWorkspaceId(null);
      return;
    }
    if (!selectedWorkspaceId || !list.some((w) => w.id === selectedWorkspaceId)) {
      setSelectedWorkspaceId(list[0].id);
    }
  }, [workspacesQuery.data, selectedWorkspaceId]);

  const projectsQuery = useQuery({
    queryKey: ["projects", selectedWorkspaceId],
    queryFn: () => listProjects(selectedWorkspaceId!),
    enabled: Boolean(selectedWorkspaceId),
  });

  useEffect(() => {
    const list = projectsQuery.data;
    if (!list || list.length === 0) {
      setSelectedProjectId(null);
      setSelectedDocumentId(null);
      return;
    }
    if (!selectedProjectId || !list.some((p) => p.id === selectedProjectId)) {
      setSelectedProjectId(list[0].id);
      setSelectedDocumentId(null);
    }
  }, [projectsQuery.data, selectedProjectId]);

  const crawlJobsQuery = useQuery({
    queryKey: ["crawlJobs", selectedProjectId],
    queryFn: () => listCrawlJobs(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
    refetchInterval: (query) => {
      const jobs = query.state.data ?? [];
      return jobs.some((job) => ACTIVE_CRAWL_STATUSES.has(job.status)) ? 2500 : false;
    },
  });

  const hasActiveCrawl = Boolean(
    crawlJobsQuery.data?.some((job) => ACTIVE_CRAWL_STATUSES.has(job.status)),
  );

  const sourcesQuery = useQuery({
    queryKey: ["sources", selectedProjectId],
    queryFn: () => listSources(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
    refetchInterval: hasActiveCrawl ? 2500 : false,
  });

  const documentsQuery = useQuery({
    queryKey: ["documents", selectedProjectId],
    queryFn: () => listDocuments(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
    refetchInterval: hasActiveCrawl ? 2500 : false,
  });

  const versionsQuery = useQuery({
    queryKey: ["documentVersions", selectedDocumentId],
    queryFn: () => listDocumentVersions(selectedDocumentId!),
    enabled: Boolean(selectedDocumentId),
  });

  const createWorkspaceMutation = useMutation({
    mutationFn: (name: string) => createWorkspace(name),
    onSuccess: (created) => {
      setActionError(null);
      setWorkspaceName("");
      setSelectedWorkspaceId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to create workspace.");
    },
  });

  const deleteWorkspaceMutation = useMutation({
    mutationFn: (id: string) => deleteWorkspace(id),
    onSuccess: () => {
      setActionError(null);
      setSelectedWorkspaceId(null);
      setSelectedProjectId(null);
      setSelectedDocumentId(null);
      void queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to delete workspace.");
    },
  });

  const createProjectMutation = useMutation({
    mutationFn: (vars: { workspaceId: string; name: string; description: string }) =>
      createProject(vars.workspaceId, vars.name, vars.description),
    onSuccess: (created) => {
      setActionError(null);
      setProjectName("");
      setProjectDesc("");
      setSelectedProjectId(created.id);
      setSelectedDocumentId(null);
      void queryClient.invalidateQueries({ queryKey: ["projects", selectedWorkspaceId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to create project.");
    },
  });

  const deleteProjectMutation = useMutation({
    mutationFn: (id: string) => deleteProject(id),
    onSuccess: () => {
      setActionError(null);
      setSelectedProjectId(null);
      setSelectedDocumentId(null);
      void queryClient.invalidateQueries({ queryKey: ["projects", selectedWorkspaceId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to delete project.");
    },
  });

  const createSourceMutation = useMutation({
    mutationFn: (vars: { projectId: string; url: string }) =>
      createSource(vars.projectId, vars.url),
    onSuccess: () => {
      setActionError(null);
      setSourceUrl("");
      void queryClient.invalidateQueries({ queryKey: ["sources", selectedProjectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", selectedProjectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to register source.");
    },
  });

  const deleteSourceMutation = useMutation({
    mutationFn: (id: string) => deleteSource(id),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["sources", selectedProjectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", selectedProjectId] });
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", selectedProjectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to delete source.");
    },
  });

  const startCrawlMutation = useMutation({
    mutationFn: (vars: { sourceId: string; mode: "single" | "domain" }) =>
      triggerSourceCrawl(vars.sourceId, {
        crawl_mode: vars.mode,
        max_depth: vars.mode === "domain" ? 2 : 0,
        max_pages: vars.mode === "domain" ? 15 : 1,
      }),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", selectedProjectId] });
      void queryClient.invalidateQueries({ queryKey: ["sources", selectedProjectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to start crawl.");
    },
  });

  const cancelCrawlMutation = useMutation({
    mutationFn: (jobId: string) => cancelCrawlJob(jobId),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", selectedProjectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to cancel crawl job.");
    },
  });

  function handleCreateWorkspace(e: FormEvent) {
    e.preventDefault();
    if (!workspaceName.trim()) return;
    createWorkspaceMutation.mutate(workspaceName.trim());
  }

  function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    if (!selectedWorkspaceId || !projectName.trim()) return;
    createProjectMutation.mutate({
      workspaceId: selectedWorkspaceId,
      name: projectName.trim(),
      description: projectDesc.trim(),
    });
  }

  function handleCreateSource(e: FormEvent) {
    e.preventDefault();
    if (!selectedProjectId || !sourceUrl.trim()) return;
    createSourceMutation.mutate({
      projectId: selectedProjectId,
      url: sourceUrl.trim(),
    });
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 font-bold text-white">
              W
            </div>
            <div>
              <h1 className="text-base font-semibold text-white">WebMind AI 2.0</h1>
              <p className="text-xs text-slate-400">
                Workspace &amp; Asynchronous Knowledge Ingestion
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${
                healthQuery.data?.status === "ok"
                  ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-300"
                  : "border-amber-500/40 bg-amber-950/40 text-amber-300"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  healthQuery.data?.status === "ok" ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              {healthQuery.isLoading
                ? "Checking API..."
                : healthQuery.data
                  ? `API ${healthQuery.data.status.toUpperCase()} (${healthQuery.data.database})`
                  : "API Offline"}
            </span>

            <span className="text-xs text-slate-300">{user?.email}</span>
            <button
              type="button"
              onClick={clearSession}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:bg-slate-800"
            >
              Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-8">
        {actionError && (
          <div
            role="alert"
            className="flex items-center justify-between rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200"
          >
            <span>{actionError}</span>
            <button
              type="button"
              onClick={() => setActionError(null)}
              className="text-xs font-medium text-rose-300 hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Workspaces Column */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 lg:col-span-4">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
              Workspaces
            </h2>

            <form onSubmit={handleCreateWorkspace} className="mt-4 flex gap-2">
              <input
                type="text"
                value={workspaceName}
                onChange={(e) => setWorkspaceName(e.target.value)}
                placeholder="New workspace name"
                aria-label="New workspace name"
                className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={createWorkspaceMutation.isPending}
                className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
              >
                Create
              </button>
            </form>

            <div className="mt-4 space-y-2">
              {workspacesQuery.isLoading && (
                <p className="text-sm text-slate-400">Loading workspaces...</p>
              )}
              {workspacesQuery.isError && (
                <p className="text-sm text-rose-300">Unable to load workspaces.</p>
              )}
              {workspacesQuery.data?.length === 0 && (
                <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                  No workspaces yet. Create one above to begin.
                </p>
              )}
              {workspacesQuery.data?.map((ws) => {
                const active = ws.id === selectedWorkspaceId;
                return (
                  <div
                    key={ws.id}
                    className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 transition ${
                      active
                        ? "border-indigo-500 bg-indigo-950/40"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedWorkspaceId(ws.id)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <p className="truncate text-sm font-medium text-white">{ws.name}</p>
                      <p className="text-xs text-slate-400">Role: {ws.role ?? "member"}</p>
                    </button>
                    {ws.role === "owner" && (
                      <button
                        type="button"
                        onClick={() => deleteWorkspaceMutation.mutate(ws.id)}
                        className="ml-2 text-xs text-slate-400 hover:text-rose-400"
                      >
                        Delete
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {/* Projects Column */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 lg:col-span-4">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
              Projects
            </h2>

            {selectedWorkspaceId ? (
              <>
                <form onSubmit={handleCreateProject} className="mt-4 space-y-2">
                  <input
                    type="text"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder="New project name"
                    aria-label="New project name"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={projectDesc}
                      onChange={(e) => setProjectDesc(e.target.value)}
                      placeholder="Short description (optional)"
                      aria-label="Project description"
                      className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={createProjectMutation.isPending}
                      className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
                    >
                      Add
                    </button>
                  </div>
                </form>

                <div className="mt-4 space-y-2">
                  {projectsQuery.isLoading && (
                    <p className="text-sm text-slate-400">Loading projects...</p>
                  )}
                  {projectsQuery.data?.length === 0 && (
                    <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                      No projects in this workspace yet.
                    </p>
                  )}
                  {projectsQuery.data?.map((project) => {
                    const active = project.id === selectedProjectId;
                    return (
                      <div
                        key={project.id}
                        className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 transition ${
                          active
                            ? "border-indigo-500 bg-indigo-950/40"
                            : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => setSelectedProjectId(project.id)}
                          className="min-w-0 flex-1 text-left"
                        >
                          <p className="truncate text-sm font-medium text-white">
                            {project.name}
                          </p>
                          <p className="truncate text-xs text-slate-400">
                            {project.description || "No description"}
                          </p>
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteProjectMutation.mutate(project.id)}
                          className="ml-2 text-xs text-slate-400 hover:text-rose-400"
                        >
                          Delete
                        </button>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <p className="mt-4 rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                Select or create a workspace to manage projects.
              </p>
            )}
          </section>

          {/* Knowledge Base Sources & Documents Column */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 lg:col-span-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
                Knowledge Base Sources
              </h2>
              <select
                aria-label="Crawl mode"
                value={crawlMode}
                onChange={(e) => setCrawlMode(e.target.value as "single" | "domain")}
                className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
              >
                <option value="single">Single URL</option>
                <option value="domain">Domain Crawl</option>
              </select>
            </div>

            {selectedProjectId ? (
              <>
                <form onSubmit={handleCreateSource} className="mt-4 flex gap-2">
                  <input
                    type="url"
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                    placeholder="https://docs.example.com"
                    aria-label="Source URL"
                    className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={createSourceMutation.isPending}
                    className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
                  >
                    Register
                  </button>
                </form>

                <div className="mt-4 space-y-2">
                  {sourcesQuery.isLoading && (
                    <p className="text-sm text-slate-400">Loading sources...</p>
                  )}
                  {sourcesQuery.data?.length === 0 && (
                    <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                      No data sources registered in this project yet.
                    </p>
                  )}
                  {sourcesQuery.data?.map((source) => (
                    <div
                      key={source.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium text-white">
                            {source.canonical_url}
                          </p>
                          <p className="text-xs text-slate-400">
                            {source.domain} · {source.status}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={startCrawlMutation.isPending}
                            onClick={() =>
                              startCrawlMutation.mutate({
                                sourceId: source.id,
                                mode: crawlMode,
                              })
                            }
                            className="rounded-md border border-indigo-500/40 bg-indigo-600/20 px-2.5 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-600/40 disabled:opacity-50"
                          >
                            {source.status === "failed" ? "Retry Crawl" : "Start Crawl"}
                          </button>
                          <button
                            type="button"
                            onClick={() => deleteSourceMutation.mutate(source.id)}
                            className="text-xs text-slate-400 hover:text-rose-400"
                          >
                            Remove
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="mt-6 border-t border-slate-800 pt-4">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Registered Documents ({documentsQuery.data?.length ?? 0})
                  </h3>
                  <div className="mt-2 space-y-1.5">
                    {documentsQuery.data?.map((doc) => {
                      const isSelected = doc.id === selectedDocumentId;
                      return (
                        <button
                          key={doc.id}
                          type="button"
                          onClick={() =>
                            setSelectedDocumentId(isSelected ? null : doc.id)
                          }
                          className={`w-full rounded-lg border px-3 py-2 text-left text-xs transition ${
                            isSelected
                              ? "border-indigo-500 bg-indigo-950/30"
                              : "border-slate-800/80 bg-slate-950/40 hover:border-slate-700"
                          }`}
                        >
                          <p className="truncate font-medium text-slate-200">
                            {doc.title || doc.canonical_url}
                          </p>
                          <p className="text-slate-500">Status: {doc.status}</p>
                        </button>
                      );
                    })}
                  </div>

                  {selectedDocumentId && (
                    <div className="mt-3 rounded-xl border border-slate-800 bg-slate-950/80 p-3">
                      <p className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                        Document Versions
                      </p>
                      {versionsQuery.isLoading ? (
                        <p className="mt-1 text-xs text-slate-400">Loading versions...</p>
                      ) : versionsQuery.data?.length === 0 ? (
                        <p className="mt-1 text-xs text-slate-500">
                          No crawled versions stored yet.
                        </p>
                      ) : (
                        <ul className="mt-2 space-y-1.5 text-xs">
                          {versionsQuery.data?.map((ver) => (
                            <li
                              key={ver.id}
                              className="flex items-center justify-between rounded border border-slate-800 px-2.5 py-1.5"
                            >
                              <span className="font-medium text-slate-200">
                                v{ver.version_number} · {ver.content_type}
                              </span>
                              <span className="font-mono text-slate-400">
                                {ver.content_hash.slice(0, 10)}…
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <p className="mt-4 rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                Select or create a project to register URL sources.
              </p>
            )}
          </section>
        </div>

        {/* Crawl Monitoring Section */}
        {selectedProjectId && (
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
                Crawl &amp; Ingestion Monitor
              </h2>
              {hasActiveCrawl && (
                <span className="text-xs text-indigo-300">Auto-refreshing active jobs…</span>
              )}
            </div>

            <div className="mt-4 space-y-3">
              {crawlJobsQuery.isLoading && (
                <p className="text-sm text-slate-400">Loading crawl jobs...</p>
              )}
              {crawlJobsQuery.isError && (
                <p className="text-sm text-rose-300">Unable to load crawl jobs.</p>
              )}
              {crawlJobsQuery.data?.length === 0 && (
                <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                  No crawl jobs yet. Click Start Crawl on any registered source above.
                </p>
              )}
              {crawlJobsQuery.data?.map((job) => {
                const active = ACTIVE_CRAWL_STATUSES.has(job.status);
                return (
                  <div
                    key={job.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/70 p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <p className="text-sm font-medium text-white">
                          Job {job.id.slice(0, 8)} ·{" "}
                          <span className="uppercase text-indigo-300">{job.status}</span> (
                          {job.crawl_mode})
                        </p>
                        <p className="mt-0.5 text-xs text-slate-400">
                          Discovered: {job.total_pages} · Processed: {job.processed_pages} ·
                          Failed: {job.failed_pages} · Progress: {job.progress}%
                        </p>
                      </div>

                      {active && (
                        <button
                          type="button"
                          onClick={() => cancelCrawlMutation.mutate(job.id)}
                          disabled={cancelCrawlMutation.isPending}
                          className="rounded-md border border-rose-500/40 bg-rose-950/40 px-3 py-1 text-xs font-medium text-rose-200 hover:bg-rose-900/50"
                        >
                          Cancel
                        </button>
                      )}
                    </div>

                    <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full transition-all ${
                          job.status === "failed"
                            ? "bg-rose-500"
                            : job.status === "completed"
                              ? "bg-emerald-500"
                              : "bg-indigo-500"
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, job.progress))}%` }}
                      />
                    </div>

                    {job.error_message && (
                      <p className="mt-2 text-xs text-rose-300">{job.error_message}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}

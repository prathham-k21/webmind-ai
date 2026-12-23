import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { cancelCrawlJob, listCrawlJobs } from "../api/crawlJobs";
import {
  createSource,
  deleteSource,
  listDocumentChunks,
  listDocuments,
  listDocumentVersions,
  listSources,
  triggerSourceCrawl,
  uploadPdfSource,
} from "../api/sources";
import { useResearchStore } from "../store/researchStore";
import { StatusBadge } from "./StatusBadge";

const ACTIVE_CRAWL_STATUSES = new Set([
  "pending",
  "queued",
  "crawling",
  "processing",
  "indexing",
]);

interface SourcesAndCrawlPanelProps {
  projectId: string | null;
}

export function SourcesAndCrawlPanel({ projectId }: SourcesAndCrawlPanelProps) {
  const queryClient = useQueryClient();
  const selectedDocumentId = useResearchStore((state) => state.selectedDocumentId);
  const setSelectedDocumentId = useResearchStore((state) => state.setSelectedDocumentId);

  const [sourceUrl, setSourceUrl] = useState("");
  const [selectedPdfFile, setSelectedPdfFile] = useState<File | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);
  const [crawlMode, setCrawlMode] = useState<"single" | "domain">("single");
  const [maxDepth, setMaxDepth] = useState(1);
  const [maxPages, setMaxPages] = useState(10);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const crawlJobsQuery = useQuery({
    queryKey: ["crawlJobs", projectId],
    queryFn: () => listCrawlJobs(projectId!),
    enabled: Boolean(projectId),
    refetchInterval: (query) => {
      const jobs = query.state.data ?? [];
      return jobs.some((job) => ACTIVE_CRAWL_STATUSES.has(job.status)) ? 2500 : false;
    },
  });

  const hasActiveCrawl = Boolean(
    crawlJobsQuery.data?.some((job) => ACTIVE_CRAWL_STATUSES.has(job.status)),
  );

  const sourcesQuery = useQuery({
    queryKey: ["sources", projectId],
    queryFn: () => listSources(projectId!),
    enabled: Boolean(projectId),
    refetchInterval: hasActiveCrawl ? 2500 : false,
  });

  const documentsQuery = useQuery({
    queryKey: ["documents", projectId],
    queryFn: () => listDocuments(projectId!),
    enabled: Boolean(projectId),
    refetchInterval: hasActiveCrawl ? 2500 : false,
  });

  const versionsQuery = useQuery({
    queryKey: ["documentVersions", selectedDocumentId],
    queryFn: () => listDocumentVersions(selectedDocumentId!),
    enabled: Boolean(selectedDocumentId),
  });

  const chunksQuery = useQuery({
    queryKey: ["documentChunks", selectedDocumentId],
    queryFn: () => listDocumentChunks(selectedDocumentId!),
    enabled: Boolean(selectedDocumentId),
  });

  const createSourceMutation = useMutation({
    mutationFn: (vars: { projectId: string; url: string }) =>
      createSource(vars.projectId, vars.url),
    onSuccess: () => {
      setActionError(null);
      setActionSuccess(null);
      setSourceUrl("");
      void queryClient.invalidateQueries({ queryKey: ["sources", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    },
    onError: (err) => {
      setActionSuccess(null);
      setActionError(err instanceof Error ? err.message : "Failed to register source.");
    },
  });

  const uploadPdfMutation = useMutation({
    mutationFn: (vars: { projectId: string; file: File }) =>
      uploadPdfSource(vars.projectId, vars.file),
    onSuccess: (doc) => {
      setActionError(null);
      const pageLabel = doc.active_page_count ? ` (${doc.active_page_count} pages)` : "";
      const truncNote = doc.active_truncated_pages
        ? " — truncated at configured 200-page extraction limit"
        : "";
      setActionSuccess(`Indexed local PDF "${doc.title || doc.canonical_url}"${pageLabel}${truncNote}.`);
      setSelectedPdfFile(null);
      if (pdfInputRef.current) {
        pdfInputRef.current.value = "";
      }
      setSelectedDocumentId(doc.id);
      void queryClient.invalidateQueries({ queryKey: ["sources", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["documentVersions", doc.id] });
      void queryClient.invalidateQueries({ queryKey: ["documentChunks", doc.id] });
    },
    onError: (err) => {
      setActionSuccess(null);
      setActionError(err instanceof Error ? err.message : "Failed to upload PDF.");
    },
  });

  const deleteSourceMutation = useMutation({
    mutationFn: (id: string) => deleteSource(id),
    onSuccess: () => {
      setActionError(null);
      setSelectedDocumentId(null);
      void queryClient.invalidateQueries({ queryKey: ["sources", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", projectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to delete source.");
    },
  });

  const startCrawlMutation = useMutation({
    mutationFn: (vars: {
      sourceId: string;
      mode: "single" | "domain";
      maxDepth: number;
      maxPages: number;
    }) =>
      triggerSourceCrawl(vars.sourceId, {
        crawl_mode: vars.mode,
        max_depth: vars.mode === "single" ? 0 : vars.maxDepth,
        max_pages: vars.mode === "single" ? 1 : vars.maxPages,
      }),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["sources", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to start crawl job.");
    },
  });

  const cancelCrawlMutation = useMutation({
    mutationFn: (jobId: string) => cancelCrawlJob(jobId),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["crawlJobs", projectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to cancel crawl job.");
    },
  });

  function handleCreateSource(e: FormEvent) {
    e.preventDefault();
    if (!projectId) {
      return;
    }
    const trimmed = sourceUrl.trim();
    if (!trimmed) {
      return;
    }
    createSourceMutation.mutate({ projectId, url: trimmed });
  }

  function handleUploadPdf(e: FormEvent) {
    e.preventDefault();
    if (!projectId || !selectedPdfFile) {
      return;
    }
    uploadPdfMutation.mutate({ projectId, file: selectedPdfFile });
  }

  return (
    <div className="space-y-6">
      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200"
        >
          {actionError}
        </div>
      )}
      {actionSuccess && (
        <div
          role="status"
          className="rounded-xl border border-emerald-500/40 bg-emerald-950/40 px-4 py-3 text-sm text-emerald-200"
        >
          {actionSuccess}
        </div>
      )}

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
            Data Sources &amp; Indexed Documents
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Crawl mode"
              value={crawlMode}
              onChange={(e) => setCrawlMode(e.target.value as "single" | "domain")}
              className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200"
            >
              <option value="single">Single URL</option>
              <option value="domain">Domain Crawl</option>
            </select>
            {crawlMode === "domain" && (
              <>
                <label className="flex items-center gap-1 text-xs text-slate-400">
                  Depth
                  <input
                    type="number"
                    min={0}
                    max={5}
                    value={maxDepth}
                    onChange={(e) => setMaxDepth(Math.max(0, Number(e.target.value) || 0))}
                    className="w-12 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-slate-200"
                  />
                </label>
                <label className="flex items-center gap-1 text-xs text-slate-400">
                  Max pages
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={maxPages}
                    onChange={(e) => setMaxPages(Math.max(1, Number(e.target.value) || 1))}
                    className="w-14 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-slate-200"
                  />
                </label>
              </>
            )}
          </div>
        </div>

        {projectId ? (
          <>
            <form onSubmit={handleCreateSource} className="mt-4 flex gap-2">
              <input
                type="url"
                value={sourceUrl}
                onChange={(e) => setSourceUrl(e.target.value)}
                placeholder="https://docs.example.com or https://docs.example.com/paper.pdf"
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

            <form
              onSubmit={handleUploadPdf}
              className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950/50 px-3.5 py-2.5"
            >
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                <label
                  htmlFor="local-pdf-upload"
                  className="text-xs font-medium text-slate-300"
                >
                  Upload Local PDF
                </label>
                <input
                  id="local-pdf-upload"
                  ref={pdfInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  aria-label="Upload Local PDF"
                  onChange={(e) => setSelectedPdfFile(e.target.files?.[0] ?? null)}
                  className="min-w-0 flex-1 text-xs text-slate-300 file:mr-2.5 file:rounded-md file:border file:border-slate-700 file:bg-slate-900 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-200 hover:file:border-indigo-500"
                />
              </div>
              <button
                type="submit"
                disabled={!selectedPdfFile || uploadPdfMutation.isPending}
                className="rounded-lg border border-amber-500/40 bg-amber-600/20 px-3 py-1.5 text-xs font-medium text-amber-200 transition hover:bg-amber-600/40 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {uploadPdfMutation.isPending ? "Indexing PDF..." : "Upload PDF"}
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
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <p className="truncate text-sm font-medium text-white">
                          {source.canonical_url}
                        </p>
                        <StatusBadge status={source.status} />
                      </div>
                      <p className="text-xs text-slate-400">{source.domain}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      {source.domain === "local-upload" ? (
                        <span className="rounded border border-amber-500/30 bg-amber-950/40 px-2 py-0.5 text-[11px] text-amber-200">
                          Local Upload
                        </span>
                      ) : (
                        <button
                          type="button"
                          disabled={startCrawlMutation.isPending}
                          onClick={() =>
                            startCrawlMutation.mutate({
                              sourceId: source.id,
                              mode: crawlMode,
                              maxDepth,
                              maxPages,
                            })
                          }
                          className="rounded-md border border-indigo-500/40 bg-indigo-600/20 px-2.5 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-600/40 disabled:opacity-50"
                        >
                          {source.status === "failed" ? "Retry Crawl" : "Start Crawl"}
                        </button>
                      )}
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
                  const isPdf =
                    doc.active_content_type?.includes("pdf") ||
                    doc.canonical_url.toLowerCase().endsWith(".pdf");
                  return (
                    <button
                      key={doc.id}
                      type="button"
                      onClick={() => setSelectedDocumentId(isSelected ? null : doc.id)}
                      className={`w-full rounded-lg border px-3 py-2.5 text-left text-xs transition ${
                        isSelected
                          ? "border-indigo-500 bg-indigo-950/30"
                          : "border-slate-800/80 bg-slate-950/40 hover:border-slate-700"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="truncate font-medium text-slate-200">
                          {doc.title || doc.canonical_url}
                        </span>
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                              isPdf
                                ? "border border-amber-500/40 bg-amber-950/50 text-amber-200"
                                : "border border-sky-500/40 bg-sky-950/40 text-sky-200"
                            }`}
                          >
                            {isPdf ? "PDF" : "HTML"}
                          </span>
                          {doc.active_page_count ? (
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                              {doc.active_page_count} {doc.active_page_count === 1 ? "page" : "pages"}
                            </span>
                          ) : null}
                          {doc.active_truncated_pages && (
                            <span className="rounded border border-amber-500/40 bg-amber-950/60 px-1.5 py-0.5 text-[10px] text-amber-200">
                              Truncated at 200p
                            </span>
                          )}
                          <StatusBadge status={doc.status} />
                        </div>
                      </div>
                      <p className="mt-1 truncate text-[11px] text-slate-400">
                        {doc.canonical_url}
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        Status: {doc.status}
                        {doc.active_content_type ? ` · ${doc.active_content_type}` : ""}
                        {doc.active_extraction_status
                          ? ` · Extraction: ${doc.active_extraction_status}`
                          : ""}
                      </p>
                      {doc.error_message && (
                        <p className="mt-1 text-[11px] text-rose-300">{doc.error_message}</p>
                      )}
                    </button>
                  );
                })}
              </div>

              {selectedDocumentId && (
                <div className="mt-3 space-y-3 rounded-xl border border-slate-800 bg-slate-950/80 p-3.5">
                  <div>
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
                        {versionsQuery.data?.map((ver) => {
                          const meta = ver.extraction_metadata ?? {};
                          const pages =
                            typeof meta.page_count === "number" ? `${meta.page_count} pages` : null;
                          return (
                            <li
                              key={ver.id}
                              className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 px-2.5 py-1.5"
                            >
                              <span className="font-medium text-slate-200">
                                v{ver.version_number} · {ver.content_type}
                                {pages ? ` · ${pages}` : ""}
                              </span>
                              <span className="font-mono text-slate-400">
                                {ver.content_hash.slice(0, 10)}…
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>

                  {chunksQuery.data && chunksQuery.data.length > 0 && (
                    <div className="border-t border-slate-800 pt-3">
                      <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                        Indexed Passages Preview ({chunksQuery.data.length})
                      </p>
                      <div className="mt-2 max-h-56 space-y-2 overflow-y-auto pr-1">
                        {chunksQuery.data.slice(0, 8).map((chunk) => {
                          const pageNum = chunk.chunk_metadata?.page_number;
                          return (
                            <div
                              key={chunk.id}
                              className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 text-xs"
                            >
                              <div className="flex items-center justify-between text-[11px] text-slate-400">
                                <span>Passage #{chunk.chunk_index}</span>
                                {typeof pageNum === "number" && (
                                  <span className="rounded bg-amber-950/60 px-1.5 py-0.5 text-amber-200">
                                    Page {pageNum}
                                  </span>
                                )}
                              </div>
                              <p className="mt-1 line-clamp-3 text-slate-300">{chunk.text}</p>
                            </div>
                          );
                        })}
                      </div>
                    </div>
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

      {projectId && (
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
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-medium text-white">
                          Job {job.id.slice(0, 8)} ·{" "}
                          <span className="uppercase text-indigo-300">{job.status}</span> (
                          {job.crawl_mode})
                        </p>
                        <StatusBadge status={job.status} />
                      </div>
                      <p className="mt-0.5 text-xs text-slate-400">
                        Discovered: {job.total_pages} · Processed: {job.processed_pages} · Failed:{" "}
                        {job.failed_pages} · Progress: {job.progress}%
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
    </div>
  );
}

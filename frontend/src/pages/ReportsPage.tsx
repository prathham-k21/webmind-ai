import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { downloadReportPdf, generateReport, listReports } from "../api/reports";
import { AppShell } from "../components/AppShell";
import { formatPdfPageLabel } from "../components/CitationInspector";
import { CitationText } from "../components/CitationText";
import { useResearchContext } from "../hooks/useResearchContext";
import type { CitationItem, ReportResponse } from "../types/research";

function toCitationItem(
  ev: ReportResponse["evidence_and_citations"][number],
): CitationItem {
  return {
    citation_id: ev.citation_id,
    chunk_id: ev.chunk_id,
    document_id: ev.document_id,
    document_version_id: ev.document_version_id,
    source_id: ev.source_id,
    canonical_url: ev.canonical_url,
    title: ev.title,
    section_heading: ev.section_heading,
    chunk_index: ev.chunk_index,
    excerpt: ev.excerpt,
    rrf_score: ev.rrf_score,
    dense_score: null,
    bm25_score: null,
    rerank_score: null,
    page_number: ev.page_number,
    page_numbers: ev.page_numbers,
  };
}

export function ReportsPage() {
  const queryClient = useQueryClient();
  const { selectedWorkspaceId, selectedProjectId, currentWorkspace, currentProject } =
    useResearchContext();

  const [objective, setObjective] = useState("");
  const [customTitle, setCustomTitle] = useState("");
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const reportsQuery = useQuery({
    queryKey: ["reports", selectedProjectId],
    queryFn: () => listReports({ projectId: selectedProjectId! }),
    enabled: Boolean(selectedProjectId),
  });

  useEffect(() => {
    const list = reportsQuery.data;
    if (!list) {
      return;
    }
    if (list.length === 0) {
      if (selectedReportId !== null) {
        setSelectedReportId(null);
      }
      return;
    }
    if (!selectedReportId || !list.some((r) => r.id === selectedReportId)) {
      setSelectedReportId(list[0].id);
    }
  }, [reportsQuery.data, selectedReportId]);

  const generateMutation = useMutation({
    mutationFn: () =>
      generateReport({
        workspace_id: selectedWorkspaceId!,
        project_id: selectedProjectId!,
        research_objective: objective.trim(),
        title: customTitle.trim() || null,
      }),
    onSuccess: async (created) => {
      setActionError(null);
      setObjective("");
      setCustomTitle("");
      await queryClient.cancelQueries({ queryKey: ["reports", selectedProjectId] });
      queryClient.setQueryData<ReportResponse[]>(
        ["reports", selectedProjectId],
        (prev) => (prev ? [created, ...prev.filter((item) => item.id !== created.id)] : [created]),
      );
      setSelectedReportId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["reports", selectedProjectId] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to generate report.");
    },
  });

  function handleGenerate(event: FormEvent) {
    event.preventDefault();
    if (!selectedWorkspaceId || !selectedProjectId || !objective.trim()) {
      return;
    }
    generateMutation.mutate();
  }

  async function handleDownloadPdf(report: ReportResponse) {
    setActionError(null);
    setDownloadingId(report.id);
    try {
      const { blob, filename } = await downloadReportPdf(report.id);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to export PDF report.");
    } finally {
      setDownloadingId(null);
    }
  }

  const activeReport =
    reportsQuery.data?.find((item) => item.id === selectedReportId) ??
    reportsQuery.data?.[0] ??
    null;
  const activeCitations: CitationItem[] =
    activeReport?.evidence_and_citations.map(toCitationItem) ?? [];

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <h1 className="text-lg font-semibold text-white">Structured Research Reports</h1>
          <p className="mt-1 text-xs text-slate-400">
            Generate grounded research reports over indexed project evidence and export formatted
            PDFs for{" "}
            <span className="font-medium text-slate-200">
              {currentWorkspace?.name ?? "No workspace"} / {currentProject?.name ?? "No project"}
            </span>
            .
          </p>
        </section>

        {actionError && (
          <div
            role="alert"
            className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200"
          >
            {actionError}
          </div>
        )}

        {!selectedWorkspaceId || !selectedProjectId ? (
          <div className="rounded-2xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center">
            <p className="text-sm text-slate-300">
              Select or create a workspace and research project to generate reports.
            </p>
            <Link
              to="/projects"
              className="mt-3 inline-block rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
            >
              Open Research Projects
            </Link>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            <div className="space-y-4 lg:col-span-4">
              <form
                onSubmit={handleGenerate}
                className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-5"
              >
                <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
                  Generate Research Report
                </h2>

                <div>
                  <label
                    htmlFor="report-objective-input"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Research Objective / Question
                  </label>
                  <textarea
                    id="report-objective-input"
                    aria-label="Research Objective"
                    rows={3}
                    required
                    value={objective}
                    onChange={(e) => setObjective(e.target.value)}
                    placeholder="Synthesize retrieval architecture, performance measurements, and limitations..."
                    className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="report-title-input"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Report Title (optional)
                  </label>
                  <input
                    id="report-title-input"
                    aria-label="Report Title"
                    type="text"
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="Auto-generated if left blank"
                    className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  disabled={generateMutation.isPending || !objective.trim()}
                  className="w-full rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {generateMutation.isPending ? "Generating Report..." : "Generate Research Report"}
                </button>
              </form>

              <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Saved Project Reports ({reportsQuery.data?.length ?? 0})
                </h2>
                <div className="mt-3 space-y-2">
                  {reportsQuery.isLoading && (
                    <p className="text-xs text-slate-400">Loading reports...</p>
                  )}
                  {reportsQuery.data?.length === 0 && (
                    <p className="rounded-lg border border-dashed border-slate-700 p-3 text-center text-xs text-slate-400">
                      No reports generated yet.
                    </p>
                  )}
                  {reportsQuery.data?.map((rep) => {
                    const active = rep.id === activeReport?.id;
                    return (
                      <button
                        key={rep.id}
                        type="button"
                        onClick={() => setSelectedReportId(rep.id)}
                        className={`w-full rounded-xl border px-3 py-2.5 text-left transition ${
                          active
                            ? "border-indigo-500 bg-indigo-950/40"
                            : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                        }`}
                      >
                        <p className="truncate text-xs font-semibold text-white">{rep.title}</p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {new Date(rep.created_at).toLocaleDateString()} · {rep.references.length}{" "}
                          refs
                          {rep.insufficient_evidence ? " · Insufficient evidence" : ""}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </section>
            </div>

            <div className="lg:col-span-8">
              {activeReport ? (
                <article className="space-y-6 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
                  <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
                    <div>
                      <h2 className="text-xl font-semibold text-white">{activeReport.title}</h2>
                      <p className="mt-1 text-xs text-slate-400">
                        Generated {new Date(activeReport.created_at).toLocaleString()} ·{" "}
                        {activeReport.sources_examined.length} sources examined ·{" "}
                        {activeReport.citation_validation.cited_claims}/
                        {activeReport.citation_validation.total_claims} claims cited
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleDownloadPdf(activeReport)}
                      disabled={downloadingId === activeReport.id}
                      className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-60"
                    >
                      {downloadingId === activeReport.id ? "Exporting PDF..." : "Export PDF"}
                    </button>
                  </div>

                  {activeReport.insufficient_evidence && (
                    <div
                      role="status"
                      className="rounded-xl border border-amber-500/40 bg-amber-950/40 px-4 py-3 text-xs text-amber-200"
                    >
                      <strong>Insufficient Evidence Notice:</strong> No sufficiently grounded passages
                      were retrieved for this objective (
                      {activeReport.insufficient_evidence_reason ?? "empty_retrieval"}).
                    </div>
                  )}

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      1. Research Objective
                    </h3>
                    <p className="mt-2 text-sm text-slate-200">{activeReport.research_objective}</p>
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      2. Executive Summary
                    </h3>
                    <div className="mt-2 text-sm text-slate-200">
                      <CitationText
                        text={activeReport.executive_summary}
                        citations={activeCitations}
                        interactive={false}
                      />
                    </div>
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      3. Sources Examined
                    </h3>
                    {activeReport.sources_examined.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-400">
                        No indexed sources matched the objective.
                      </p>
                    ) : (
                      <ul className="mt-2 space-y-2 text-xs">
                        {activeReport.sources_examined.map((src) => {
                          const pageStr = formatPdfPageLabel(null, src.page_numbers);
                          return (
                            <li
                              key={`${src.document_id}-${src.canonical_url}`}
                              className="rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-white">{src.title}</span>
                                <div className="flex items-center gap-1.5">
                                  <span className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300">
                                    {src.content_type}
                                  </span>
                                  {pageStr && (
                                    <span className="rounded bg-amber-950/60 px-1.5 py-0.5 text-[10px] text-amber-200">
                                      {pageStr}
                                    </span>
                                  )}
                                </div>
                              </div>
                              {src.canonical_url.startsWith("http") ? (
                                <a
                                  href={src.canonical_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="mt-1 block break-all text-sky-400 hover:underline"
                                >
                                  {src.canonical_url}
                                </a>
                              ) : (
                                <p className="mt-1 break-all text-slate-400">
                                  Local PDF upload ({src.canonical_url})
                                </p>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      4. Key Findings
                    </h3>
                    {activeReport.key_findings.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-400">No findings recorded.</p>
                    ) : (
                      <div className="mt-2 space-y-3">
                        {activeReport.key_findings.map((finding, idx) => (
                          <div
                            key={`${finding.heading}-${idx}`}
                            className="rounded-xl border border-slate-800 bg-slate-950/50 p-3.5"
                          >
                            <h4 className="text-sm font-semibold text-white">
                              {idx + 1}. {finding.heading}
                            </h4>
                            <p className="mt-1 text-sm text-slate-300">
                              <CitationText
                                text={finding.summary}
                                citations={activeCitations}
                                interactive={false}
                              />
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {activeReport.comparative_analysis && (
                    <section>
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                        5. Comparative Analysis
                      </h3>
                      <p className="mt-2 text-sm text-slate-200">
                        <CitationText
                          text={activeReport.comparative_analysis}
                          citations={activeCitations}
                          interactive={false}
                        />
                      </p>
                    </section>
                  )}

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      Evidence &amp; Citations ({activeReport.evidence_and_citations.length})
                    </h3>
                    {activeReport.evidence_and_citations.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-400">No evidence passages attached.</p>
                    ) : (
                      <div className="mt-2 space-y-2.5">
                        {activeReport.evidence_and_citations.map((ev) => {
                          const pageStr = formatPdfPageLabel(ev.page_number, ev.page_numbers);
                          return (
                            <div
                              key={`${ev.citation_id}-${ev.chunk_id}`}
                              className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-white">
                                  [{ev.citation_id}] {ev.title}
                                  {ev.section_heading ? ` — ${ev.section_heading}` : ""}
                                </span>
                                {pageStr && (
                                  <span className="rounded bg-amber-950/60 px-1.5 py-0.5 text-[10px] text-amber-200">
                                    {pageStr}
                                  </span>
                                )}
                              </div>
                              <p className="mt-1.5 italic text-slate-300">&ldquo;{ev.excerpt}&rdquo;</p>
                              <a
                                href={ev.canonical_url}
                                target="_blank"
                                rel="noreferrer"
                                className="mt-1 block break-all text-sky-400 hover:underline"
                              >
                                {ev.canonical_url}
                              </a>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      Limitations &amp; Information Gaps
                    </h3>
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-300">
                      {activeReport.limitations_and_gaps.map((gap, idx) => (
                        <li key={idx}>{gap}</li>
                      ))}
                    </ul>
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      Conclusion
                    </h3>
                    <p className="mt-2 text-sm text-slate-200">
                      <CitationText
                        text={activeReport.conclusion}
                        citations={activeCitations}
                        interactive={false}
                      />
                    </p>
                  </section>

                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                      References ({activeReport.references.length})
                    </h3>
                    {activeReport.references.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-400">No references cited.</p>
                    ) : (
                      <ul className="mt-2 space-y-1.5 text-xs text-slate-300">
                        {activeReport.references.map((ref) => (
                          <li key={ref.citation_id}>
                            <span className="font-mono font-semibold text-indigo-300">
                              [{ref.citation_id}]
                            </span>{" "}
                            {ref.title}
                            {ref.page_label ? ` (${ref.page_label})` : ""} —{" "}
                            {ref.canonical_url.startsWith("http") ? (
                              <a
                                href={ref.canonical_url}
                                target="_blank"
                                rel="noreferrer"
                                className="break-all text-sky-400 hover:underline"
                              >
                                {ref.canonical_url}
                              </a>
                            ) : (
                              <span className="break-all text-slate-400">{ref.canonical_url}</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                </article>
              ) : (
                <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center text-sm text-slate-400">
                  Generate a structured research report on the left or select an existing report to
                  review findings and export it as a formatted PDF.
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}

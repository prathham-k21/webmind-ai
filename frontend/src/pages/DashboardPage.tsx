import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { listCrawlJobs } from "../api/crawlJobs";
import { listReports } from "../api/reports";
import { listDocuments, listSources } from "../api/sources";
import { AppShell } from "../components/AppShell";
import { SourcesAndCrawlPanel } from "../components/SourcesAndCrawlPanel";
import { StatusBadge } from "../components/StatusBadge";
import { WorkspaceProjectManager } from "../components/WorkspaceProjectManager";
import { useResearchContext } from "../hooks/useResearchContext";

export function DashboardPage() {
  const {
    workspacesQuery,
    projectsQuery,
    selectedWorkspaceId,
    selectedProjectId,
    currentWorkspace,
    currentProject,
  } = useResearchContext();

  const sourcesQuery = useQuery({
    queryKey: ["sources", selectedProjectId],
    queryFn: () => listSources(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
  });

  const documentsQuery = useQuery({
    queryKey: ["documents", selectedProjectId],
    queryFn: () => listDocuments(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
  });

  const jobsQuery = useQuery({
    queryKey: ["crawlJobs", selectedProjectId],
    queryFn: () => listCrawlJobs(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
  });

  const reportsQuery = useQuery({
    queryKey: ["reports", selectedProjectId],
    queryFn: () => listReports({ projectId: selectedProjectId! }),
    enabled: Boolean(selectedProjectId),
  });

  const pdfCount =
    documentsQuery.data?.filter(
      (doc) =>
        doc.active_content_type?.includes("pdf") ||
        doc.canonical_url.toLowerCase().endsWith(".pdf"),
    ).length ?? 0;

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
              Research Workspace Overview
            </p>
            <h1 className="mt-1 text-xl font-semibold text-white">
              {currentProject
                ? `${currentWorkspace?.name ?? "Workspace"} / ${currentProject.name}`
                : "Get started by creating a workspace and research project"}
            </h1>
            <p className="mt-1 text-xs text-slate-400">
              {workspacesQuery.data?.length ?? 0} workspaces ·{" "}
              {projectsQuery.data?.length ?? 0} workspace projects ·{" "}
              {sourcesQuery.data?.length ?? 0} project sources ·{" "}
              {documentsQuery.data?.length ?? 0} documents ({pdfCount} PDF) ·{" "}
              {reportsQuery.data?.length ?? 0} reports
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/assistant"
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500"
            >
              Open Research Assistant
            </Link>
            <Link
              to="/reports"
              className="rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:border-slate-500"
            >
              Generate Report
            </Link>
          </div>
        </section>

        {(jobsQuery.data?.length || reportsQuery.data?.length) ? (
          <section className="grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Recent Crawl Activity
                </h2>
                <Link to="/sources" className="text-xs text-indigo-400 hover:text-indigo-300">
                  View Sources
                </Link>
              </div>
              <ul className="mt-3 space-y-2 text-xs">
                {jobsQuery.data?.slice(0, 3).map((job) => (
                  <li
                    key={job.id}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                  >
                    <span className="text-slate-200">
                      Job {job.id.slice(0, 8)} ({job.processed_pages}/{job.total_pages} pages)
                    </span>
                    <StatusBadge status={job.status} />
                  </li>
                ))}
                {!jobsQuery.data?.length && (
                  <li className="text-slate-500">No crawl jobs yet in this project.</li>
                )}
              </ul>
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Recent Research Reports
                </h2>
                <Link to="/reports" className="text-xs text-indigo-400 hover:text-indigo-300">
                  View Reports
                </Link>
              </div>
              <ul className="mt-3 space-y-2 text-xs">
                {reportsQuery.data?.slice(0, 3).map((report) => (
                  <li
                    key={report.id}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                  >
                    <span className="truncate font-medium text-slate-200">{report.title}</span>
                    <span className="ml-2 shrink-0 text-[11px] text-slate-400">
                      {report.references.length} refs
                    </span>
                  </li>
                ))}
                {!reportsQuery.data?.length && (
                  <li className="text-slate-500">
                    No generated reports yet for this project.
                  </li>
                )}
              </ul>
            </div>
          </section>
        ) : null}

        <div className="grid gap-6 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <WorkspaceProjectManager mode="combined" />
          </div>
          <div className="lg:col-span-7">
            <SourcesAndCrawlPanel
              projectId={selectedWorkspaceId ? selectedProjectId : null}
            />
          </div>
        </div>
      </div>
    </AppShell>
  );
}

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { listCrawlJobs } from "../api/crawlJobs";
import { listDocuments, listSources } from "../api/sources";
import { AppShell } from "../components/AppShell";
import { StatusBadge } from "../components/StatusBadge";
import { WorkspaceProjectManager } from "../components/WorkspaceProjectManager";
import { useResearchContext } from "../hooks/useResearchContext";

export function ProjectsPage() {
  const { currentWorkspace, currentProject, selectedProjectId } = useResearchContext();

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

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div>
            <h1 className="text-lg font-semibold text-white">Research Projects</h1>
            <p className="mt-1 text-xs text-slate-400">
              Workspace: <span className="text-slate-200">{currentWorkspace?.name ?? "None"}</span>
            </p>
          </div>
          {currentProject && (
            <div className="flex gap-2">
              <Link
                to="/sources"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-slate-500"
              >
                Manage Sources
              </Link>
              <Link
                to="/assistant"
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
              >
                Ask Research Questions
              </Link>
            </div>
          )}
        </section>

        <div className="grid gap-6 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <WorkspaceProjectManager mode="projects" />
          </div>
          <div className="lg:col-span-6">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
                Selected Project Summary
              </h2>
              {currentProject ? (
                <div className="mt-4 space-y-4">
                  <div>
                    <h3 className="text-base font-semibold text-white">{currentProject.name}</h3>
                    <p className="mt-1 text-xs text-slate-400">
                      {currentProject.description || "No description provided."}
                    </p>
                  </div>
                  <div className="grid grid-cols-3 gap-3 text-center">
                    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                      <p className="text-lg font-semibold text-white">
                        {sourcesQuery.data?.length ?? 0}
                      </p>
                      <p className="text-[11px] text-slate-400">Sources</p>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                      <p className="text-lg font-semibold text-white">
                        {documentsQuery.data?.length ?? 0}
                      </p>
                      <p className="text-[11px] text-slate-400">Documents</p>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                      <p className="text-lg font-semibold text-white">
                        {jobsQuery.data?.length ?? 0}
                      </p>
                      <p className="text-[11px] text-slate-400">Crawl Jobs</p>
                    </div>
                  </div>
                  {jobsQuery.data && jobsQuery.data.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-slate-300">Latest Crawl Jobs</p>
                      <ul className="mt-2 space-y-1.5 text-xs">
                        {jobsQuery.data.slice(0, 4).map((job) => (
                          <li
                            key={job.id}
                            className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-1.5"
                          >
                            <span className="text-slate-300">
                              {job.crawl_mode} · {job.processed_pages}/{job.total_pages} pages
                            </span>
                            <StatusBadge status={job.status} />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : (
                <p className="mt-4 text-sm text-slate-400">
                  Select or create a research project to view its sources and crawl history.
                </p>
              )}
            </section>
          </div>
        </div>
      </div>
    </AppShell>
  );
}

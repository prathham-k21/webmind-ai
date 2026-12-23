import { AppShell } from "../components/AppShell";
import { SourcesAndCrawlPanel } from "../components/SourcesAndCrawlPanel";
import { useResearchContext } from "../hooks/useResearchContext";

export function SourcesPage() {
  const { currentWorkspace, currentProject, selectedProjectId } = useResearchContext();

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <h1 className="text-lg font-semibold text-white">Sources &amp; Knowledge Base</h1>
          <p className="mt-1 text-xs text-slate-400">
            Register websites or PDF URLs, run single or domain crawls, monitor ingestion jobs, and
            inspect indexed HTML and PDF documents for{" "}
            <span className="font-medium text-slate-200">
              {currentWorkspace?.name ?? "No workspace"} / {currentProject?.name ?? "No project"}
            </span>
            .
          </p>
        </section>
        <SourcesAndCrawlPanel projectId={selectedProjectId} />
      </div>
    </AppShell>
  );
}

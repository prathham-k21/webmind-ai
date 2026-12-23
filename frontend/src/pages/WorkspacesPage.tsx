import { AppShell } from "../components/AppShell";
import { WorkspaceProjectManager } from "../components/WorkspaceProjectManager";
import { useResearchContext } from "../hooks/useResearchContext";

export function WorkspacesPage() {
  const { currentWorkspace } = useResearchContext();

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <h1 className="text-lg font-semibold text-white">Workspaces</h1>
          <p className="mt-1 text-xs text-slate-400">
            Create, select, and manage isolated research workspaces. Active:{" "}
            <span className="font-medium text-slate-200">
              {currentWorkspace ? `${currentWorkspace.name} (${currentWorkspace.role ?? "member"})` : "None selected"}
            </span>
          </p>
        </section>
        <WorkspaceProjectManager mode="workspaces" />
      </div>
    </AppShell>
  );
}

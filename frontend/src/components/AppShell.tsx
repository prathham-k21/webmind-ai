import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { NavLink } from "react-router-dom";

import { fetchBackendHealth } from "../api/health";
import { useResearchContext } from "../hooks/useResearchContext";
import { useAuthStore } from "../store/authStore";

interface AppShellProps {
  children: ReactNode;
}

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/workspaces", label: "Workspaces", end: false },
  { to: "/projects", label: "Research Projects", end: false },
  { to: "/sources", label: "Sources", end: false },
  { to: "/assistant", label: "Research Assistant", end: false },
  { to: "/reports", label: "Reports", end: false },
];

export function AppShell({ children }: AppShellProps) {
  const user = useAuthStore((state) => state.user);
  const clearSession = useAuthStore((state) => state.clearSession);

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: fetchBackendHealth,
  });

  const {
    workspacesQuery,
    projectsQuery,
    selectedWorkspaceId,
    selectedProjectId,
    setSelectedWorkspaceId,
    setSelectedProjectId,
  } = useResearchContext();

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-900/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 font-bold text-white">
              W
            </div>
            <div>
              <span className="text-base font-semibold tracking-tight text-white">
                WebMind AI 2.0
              </span>
              <p className="text-xs text-slate-400">
                Local-First Web Research &amp; Knowledge Platform
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <label className="sr-only" htmlFor="header-workspace-select">
              Active Workspace
            </label>
            <select
              id="header-workspace-select"
              aria-label="Active Workspace"
              value={selectedWorkspaceId ?? ""}
              onChange={(e) => setSelectedWorkspaceId(e.target.value || null)}
              disabled={!workspacesQuery.data?.length}
              className="max-w-[170px] rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200 disabled:opacity-50"
            >
              {!workspacesQuery.data?.length && <option value="">No workspaces</option>}
              {workspacesQuery.data?.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  WS: {ws.name}
                </option>
              ))}
            </select>

            <label className="sr-only" htmlFor="header-project-select">
              Active Research Project
            </label>
            <select
              id="header-project-select"
              aria-label="Active Research Project"
              value={selectedProjectId ?? ""}
              onChange={(e) => setSelectedProjectId(e.target.value || null)}
              disabled={!projectsQuery.data?.length}
              className="max-w-[180px] rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200 disabled:opacity-50"
            >
              {!projectsQuery.data?.length && <option value="">No projects</option>}
              {projectsQuery.data?.map((proj) => (
                <option key={proj.id} value={proj.id}>
                  Project: {proj.name}
                </option>
              ))}
            </select>

            {healthQuery.isLoading ? (
              <span className="rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-slate-300">
                Checking API...
              </span>
            ) : healthQuery.isError ? (
              <span className="rounded-full border border-rose-500/40 bg-rose-950/60 px-3 py-1 text-rose-200">
                API Unreachable
              </span>
            ) : (
              <span className="rounded-full border border-emerald-500/30 bg-emerald-950/50 px-3 py-1 text-emerald-300">
                API {healthQuery.data?.status.toUpperCase()} ({healthQuery.data?.database})
              </span>
            )}

            <span className="text-slate-300">{user?.email}</span>
            <button
              type="button"
              onClick={clearSession}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              Sign Out
            </button>
          </div>
        </div>

        <nav
          aria-label="Primary Navigation"
          className="mx-auto flex max-w-7xl items-center gap-1 overflow-x-auto border-t border-slate-800/80 px-4 py-2 sm:px-6"
        >
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  isActive
                    ? "bg-indigo-600 text-white"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">{children}</main>
    </div>
  );
}

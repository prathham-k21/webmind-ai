import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { createProject, deleteProject } from "../api/projects";
import { createWorkspace, deleteWorkspace } from "../api/workspaces";
import { useResearchContext } from "../hooks/useResearchContext";
import { useResearchStore } from "../store/researchStore";

interface WorkspaceProjectManagerProps {
  mode?: "combined" | "workspaces" | "projects";
}

export function WorkspaceProjectManager({
  mode = "combined",
}: WorkspaceProjectManagerProps) {
  const queryClient = useQueryClient();
  const {
    workspacesQuery,
    projectsQuery,
    selectedWorkspaceId,
    selectedProjectId,
    setSelectedWorkspaceId,
    setSelectedProjectId,
  } = useResearchContext();
  const setSelectedDocumentId = useResearchStore((state) => state.setSelectedDocumentId);

  const [workspaceName, setWorkspaceName] = useState("");
  const [projectName, setProjectName] = useState("");
  const [projectDesc, setProjectDesc] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);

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
    onMutate: async (id: string) => {
      await queryClient.cancelQueries({ queryKey: ["projects", id] });
      queryClient.removeQueries({ queryKey: ["projects", id] });
      if (selectedWorkspaceId === id) {
        setSelectedWorkspaceId(null);
      }
    },
    onSuccess: (_data, id) => {
      setActionError(null);
      queryClient.removeQueries({ queryKey: ["projects", id] });
      if (selectedWorkspaceId === id) {
        setSelectedWorkspaceId(null);
      }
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

  function handleCreateWorkspace(e: FormEvent) {
    e.preventDefault();
    const trimmed = workspaceName.trim();
    if (!trimmed) {
      return;
    }
    createWorkspaceMutation.mutate(trimmed);
  }

  function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    if (!selectedWorkspaceId) {
      return;
    }
    const trimmed = projectName.trim();
    if (!trimmed) {
      return;
    }
    createProjectMutation.mutate({
      workspaceId: selectedWorkspaceId,
      name: trimmed,
      description: projectDesc.trim(),
    });
  }

  const showWorkspaces = mode === "combined" || mode === "workspaces";
  const showProjects = mode === "combined" || mode === "projects";

  return (
    <div className="space-y-4">
      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200"
        >
          {actionError}
        </div>
      )}

      {showWorkspaces && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
              Workspaces ({workspacesQuery.data?.length ?? 0})
            </h2>
          </div>

          <form onSubmit={handleCreateWorkspace} className="mt-4 flex gap-2">
            <input
              type="text"
              value={workspaceName}
              onChange={(e) => setWorkspaceName(e.target.value)}
              placeholder="New workspace name..."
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
            {workspacesQuery.data?.length === 0 && (
              <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                Create your first workspace to begin organizing research projects.
              </p>
            )}
            {workspacesQuery.data?.map((ws) => {
              const selected = ws.id === selectedWorkspaceId;
              return (
                <div
                  key={ws.id}
                  className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 transition ${
                    selected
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
      )}

      {showProjects && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-indigo-400">
            Research Projects ({projectsQuery.data?.length ?? 0})
          </h2>

          {selectedWorkspaceId ? (
            <>
              <form onSubmit={handleCreateProject} className="mt-4 space-y-2">
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder="Project title..."
                    aria-label="New project name"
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
                <input
                  type="text"
                  value={projectDesc}
                  onChange={(e) => setProjectDesc(e.target.value)}
                  placeholder="Optional research scope description"
                  aria-label="New project description"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                />
              </form>

              <div className="mt-4 space-y-2">
                {projectsQuery.isLoading && (
                  <p className="text-sm text-slate-400">Loading projects...</p>
                )}
                {projectsQuery.data?.length === 0 && (
                  <p className="rounded-lg border border-dashed border-slate-700 p-4 text-center text-sm text-slate-400">
                    No research projects in this workspace yet.
                  </p>
                )}
                {projectsQuery.data?.map((proj) => {
                  const selected = proj.id === selectedProjectId;
                  return (
                    <div
                      key={proj.id}
                      className={`flex items-center justify-between rounded-xl border px-3.5 py-2.5 transition ${
                        selected
                          ? "border-indigo-500 bg-indigo-950/40"
                          : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedProjectId(proj.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <p className="truncate text-sm font-medium text-white">{proj.name}</p>
                        {proj.description && (
                          <p className="truncate text-xs text-slate-400">{proj.description}</p>
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteProjectMutation.mutate(proj.id)}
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
              Select or create a workspace first.
            </p>
          )}
        </section>
      )}
    </div>
  );
}

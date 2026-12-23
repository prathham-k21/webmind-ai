import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";

import { listProjects } from "../api/projects";
import { listWorkspaces } from "../api/workspaces";
import { useResearchStore } from "../store/researchStore";

export function useResearchContext() {
  const selectedWorkspaceId = useResearchStore((state) => state.selectedWorkspaceId);
  const selectedProjectId = useResearchStore((state) => state.selectedProjectId);
  const setSelectedWorkspaceId = useResearchStore((state) => state.setSelectedWorkspaceId);
  const setSelectedProjectId = useResearchStore((state) => state.setSelectedProjectId);

  const workspacesQuery = useQuery({
    queryKey: ["workspaces"],
    queryFn: listWorkspaces,
  });

  useEffect(() => {
    const list = workspacesQuery.data;
    if (!list) {
      return;
    }
    if (list.length === 0) {
      if (selectedWorkspaceId !== null) {
        setSelectedWorkspaceId(null);
      }
      return;
    }
    if (!selectedWorkspaceId || !list.some((w) => w.id === selectedWorkspaceId)) {
      setSelectedWorkspaceId(list[0].id);
    }
  }, [workspacesQuery.data, selectedWorkspaceId, setSelectedWorkspaceId]);

  const projectsQuery = useQuery({
    queryKey: ["projects", selectedWorkspaceId],
    queryFn: () => listProjects(selectedWorkspaceId!),
    enabled: Boolean(selectedWorkspaceId),
  });

  useEffect(() => {
    const list = projectsQuery.data;
    if (!list) {
      return;
    }
    if (list.length === 0) {
      if (selectedProjectId !== null) {
        setSelectedProjectId(null);
      }
      return;
    }
    if (!selectedProjectId || !list.some((p) => p.id === selectedProjectId)) {
      setSelectedProjectId(list[0].id);
    }
  }, [projectsQuery.data, selectedProjectId, setSelectedProjectId]);

  const currentWorkspace =
    workspacesQuery.data?.find((w) => w.id === selectedWorkspaceId) ?? null;
  const currentProject =
    projectsQuery.data?.find((p) => p.id === selectedProjectId) ?? null;

  return {
    workspacesQuery,
    projectsQuery,
    selectedWorkspaceId,
    selectedProjectId,
    currentWorkspace,
    currentProject,
    setSelectedWorkspaceId,
    setSelectedProjectId,
  };
}

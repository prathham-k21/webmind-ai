import { apiRequest } from "./client";
import type { Project } from "../types/workspace";

export function listProjects(workspaceId?: string): Promise<Project[]> {
  const query = workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : "";
  return apiRequest<Project[]>(`/api/v1/projects${query}`);
}

export function createProject(
  workspaceId: string,
  name: string,
  description: string,
): Promise<Project> {
  return apiRequest<Project>("/api/v1/projects", {
    method: "POST",
    body: JSON.stringify({ workspace_id: workspaceId, name, description }),
  });
}

export function deleteProject(projectId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/projects/${projectId}`, {
    method: "DELETE",
  });
}

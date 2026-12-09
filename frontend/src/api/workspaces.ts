import { apiRequest } from "./client";
import type { Workspace } from "../types/workspace";

export function listWorkspaces(): Promise<Workspace[]> {
  return apiRequest<Workspace[]>("/api/v1/workspaces");
}

export function createWorkspace(name: string): Promise<Workspace> {
  return apiRequest<Workspace>("/api/v1/workspaces", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function deleteWorkspace(workspaceId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/workspaces/${workspaceId}`, {
    method: "DELETE",
  });
}

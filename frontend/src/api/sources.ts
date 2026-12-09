import { apiRequest } from "./client";
import type { DataSource, DocumentMetadata } from "../types/workspace";

export function listSources(projectId?: string): Promise<DataSource[]> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiRequest<DataSource[]>(`/api/v1/sources${query}`);
}

export function createSource(projectId: string, url: string): Promise<DataSource> {
  return apiRequest<DataSource>("/api/v1/sources", {
    method: "POST",
    body: JSON.stringify({ project_id: projectId, url }),
  });
}

export function deleteSource(sourceId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/sources/${sourceId}`, {
    method: "DELETE",
  });
}

export function listDocuments(projectId?: string): Promise<DocumentMetadata[]> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiRequest<DocumentMetadata[]>(`/api/v1/documents${query}`);
}

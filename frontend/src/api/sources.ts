import { apiRequest, apiUploadFormData } from "./client";
import type {
  CrawlJob,
  DataSource,
  DocumentChunk,
  DocumentMetadata,
  DocumentVersion,
} from "../types/workspace";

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

export function uploadPdfSource(projectId: string, file: File): Promise<DocumentMetadata> {
  const form = new FormData();
  form.append("project_id", projectId);
  form.append("file", file);
  return apiUploadFormData<DocumentMetadata>("/api/v1/sources/upload-pdf", form);
}

export function deleteSource(sourceId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/sources/${sourceId}`, {
    method: "DELETE",
  });
}

export function triggerSourceCrawl(
  sourceId: string,
  options?: { crawl_mode?: "single" | "domain"; max_depth?: number; max_pages?: number },
): Promise<CrawlJob> {
  return apiRequest<CrawlJob>(`/api/v1/sources/${sourceId}/crawl`, {
    method: "POST",
    body: JSON.stringify(options ?? { crawl_mode: "single", max_depth: 1, max_pages: 10 }),
  });
}

export function listDocuments(projectId?: string): Promise<DocumentMetadata[]> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiRequest<DocumentMetadata[]>(`/api/v1/documents${query}`);
}

export function listDocumentVersions(documentId: string): Promise<DocumentVersion[]> {
  return apiRequest<DocumentVersion[]>(`/api/v1/documents/${documentId}/versions`);
}

export function listDocumentChunks(
  documentId: string,
  versionId?: string,
): Promise<DocumentChunk[]> {
  const query = versionId ? `?version_id=${encodeURIComponent(versionId)}` : "";
  return apiRequest<DocumentChunk[]>(`/api/v1/documents/${documentId}/chunks${query}`);
}

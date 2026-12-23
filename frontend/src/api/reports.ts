import type { ReportCreateRequest, ReportResponse } from "../types/research";
import { apiDownloadBlob, apiRequest } from "./client";

export function generateReport(payload: ReportCreateRequest): Promise<ReportResponse> {
  return apiRequest<ReportResponse>("/api/v1/reports", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listReports(params?: {
  projectId?: string;
  workspaceId?: string;
}): Promise<ReportResponse[]> {
  const search = new URLSearchParams();
  if (params?.projectId) {
    search.set("project_id", params.projectId);
  } else if (params?.workspaceId) {
    search.set("workspace_id", params.workspaceId);
  }
  const qs = search.toString();
  return apiRequest<ReportResponse[]>(`/api/v1/reports${qs ? `?${qs}` : ""}`);
}

export function getReport(reportId: string): Promise<ReportResponse> {
  return apiRequest<ReportResponse>(`/api/v1/reports/${reportId}`);
}

export function downloadReportPdf(
  reportId: string,
): Promise<{ blob: Blob; filename: string }> {
  return apiDownloadBlob(`/api/v1/reports/${reportId}/pdf`);
}

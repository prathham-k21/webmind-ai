import { apiRequest } from "./client";
import type { CrawlJob } from "../types/workspace";

export function listCrawlJobs(projectId?: string): Promise<CrawlJob[]> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiRequest<CrawlJob[]>(`/api/v1/crawl-jobs${query}`);
}

export function cancelCrawlJob(jobId: string): Promise<CrawlJob> {
  return apiRequest<CrawlJob>(`/api/v1/crawl-jobs/${jobId}/cancel`, {
    method: "POST",
  });
}

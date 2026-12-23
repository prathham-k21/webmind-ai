export interface Workspace {
  id: string;
  name: string;
  owner_id: string;
  role: string | null;
  created_at: string;
  updated_at: string;
}

export interface Project {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface DataSource {
  id: string;
  project_id: string;
  url: string;
  canonical_url: string;
  url_hash: string;
  domain: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentMetadata {
  id: string;
  data_source_id: string;
  project_id: string;
  workspace_id: string;
  canonical_url: string;
  url_hash: string;
  title: string | null;
  content_hash: string | null;
  active_version_id: string | null;
  status: string;
  last_crawled_at: string | null;
  error_message: string | null;
  active_content_type?: string | null;
  active_page_count?: number | null;
  active_extraction_status?: string | null;
  active_truncated_pages?: boolean;
  created_at: string;
  updated_at: string;
}

export interface DocumentVersion {
  id: string;
  document_id: string;
  version_number: number;
  content_hash: string;
  title: string | null;
  content_type: string;
  storage_key: string | null;
  extraction_metadata: Record<string, unknown>;
  created_at: string;
}

export interface DocumentChunk {
  id: string;
  document_version_id: string;
  chunk_index: number;
  text: string;
  token_count: number;
  content_hash: string;
  chunk_metadata: Record<string, unknown>;
  vector_point_id: string | null;
  created_at: string;
}

export interface CrawlJob {
  id: string;
  source_id: string;
  project_id: string;
  workspace_id: string;
  requested_by: string | null;
  celery_task_id: string | null;
  crawl_mode: "single" | "domain";
  max_depth: number;
  max_pages: number;
  status: string;
  progress: number;
  total_pages: number;
  processed_pages: number;
  failed_pages: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

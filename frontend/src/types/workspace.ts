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
  domain: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentMetadata {
  id: string;
  data_source_id: string;
  canonical_url: string;
  title: string | null;
  content_hash: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

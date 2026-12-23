export interface CitationItem {
  citation_id: number;
  chunk_id: string;
  document_id: string;
  document_version_id: string;
  source_id: string;
  canonical_url: string;
  title: string;
  section_heading: string | null;
  chunk_index: number;
  excerpt: string;
  rrf_score: number;
  dense_score: number | null;
  bm25_score: number | null;
  rerank_score: number | null;
  page_number?: number | null;
  page_numbers?: number[];
}

export interface CitationValidation {
  valid_citation_ids: number[];
  invalid_citation_ids: number[];
  total_claims: number;
  cited_claims: number;
  citation_coverage: number;
  mean_lexical_overlap: number | null;
  has_invalid_citations: boolean;
}

export interface RetrievalMetadata {
  dense_candidate_count: number;
  sparse_candidate_count: number;
  unique_candidate_count: number;
  final_candidate_count: number;
  dropped_invalid_count: number;
  reranker_enabled: boolean;
  reranker_applied: boolean;
  reranker_status: "applied" | "bypassed" | "fallback_rrf" | "empty";
  total_latency_ms: number;
}

export interface LLMMetadata {
  provider: string;
  model: string;
  latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
}

export interface AskRequest {
  workspace_id: string;
  project_id: string;
  question: string;
  conversation_id?: string | null;
  source_ids?: string[] | null;
  use_reranker?: boolean | null;
}

export interface AskResponse {
  answer: string;
  citations: CitationItem[];
  insufficient_evidence: boolean;
  insufficient_evidence_reason: string | null;
  citation_validation: CitationValidation;
  conversation_id: string;
  turn_number: number;
  remaining_turns?: number | null;
  retrieval_metadata: RetrievalMetadata;
  llm_metadata: LLMMetadata | null;
}

export interface ConversationMessage {
  id: string;
  turn_number: number;
  role: "user" | "assistant";
  content: string;
  insufficient_evidence: boolean;
  created_at: string;
}

export interface ConversationDetail {
  id: string;
  workspace_id: string;
  project_id: string;
  user_turn_count: number;
  messages: ConversationMessage[];
  created_at: string;
  updated_at: string;
}

export interface AskStreamStartEvent {
  conversation_id: string;
  turn_number: number;
}

export interface AskStreamChunkEvent {
  delta: string;
  accumulated_text: string;
  citations_validated: false;
}

export interface AskStreamFinalEvent extends AskResponse {
  citations_validated: true;
}

export interface AskStreamErrorEvent {
  code: string;
  message: string;
}

export interface ReportCreateRequest {
  workspace_id: string;
  project_id: string;
  research_objective: string;
  title?: string | null;
  source_ids?: string[] | null;
  use_reranker?: boolean | null;
}

export interface ReportSourceItem {
  source_id: string;
  document_id: string;
  title: string;
  canonical_url: string;
  content_type: string;
  citation_ids: number[];
  page_numbers: number[];
}

export interface ReportFindingItem {
  heading: string;
  summary: string;
}

export interface ReportEvidenceItem {
  citation_id: number;
  chunk_id: string;
  document_id: string;
  document_version_id: string;
  source_id: string;
  canonical_url: string;
  title: string;
  section_heading: string | null;
  chunk_index: number;
  excerpt: string;
  rrf_score: number;
  content_type: string;
  page_number: number | null;
  page_numbers: number[];
}

export interface ReportReferenceItem {
  citation_id: number;
  title: string;
  canonical_url: string;
  content_type: string;
  page_label: string | null;
  section_heading: string | null;
}

export interface ReportResponse {
  id: string;
  workspace_id: string;
  project_id: string;
  title: string;
  research_objective: string;
  executive_summary: string;
  sources_examined: ReportSourceItem[];
  key_findings: ReportFindingItem[];
  comparative_analysis: string | null;
  evidence_and_citations: ReportEvidenceItem[];
  limitations_and_gaps: string[];
  conclusion: string;
  references: ReportReferenceItem[];
  insufficient_evidence: boolean;
  insufficient_evidence_reason: string | null;
  citation_validation: CitationValidation;
  retrieval_metadata: RetrievalMetadata;
  llm_metadata: LLMMetadata | null;
  created_at: string;
}

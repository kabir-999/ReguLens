export type Org = { id: string; name: string; slug: string; role: string };

export type Me = {
  id: string;
  email: string;
  full_name: string;
  email_verified: boolean;
  is_superadmin: boolean;
  active_organization: Org | null;
  organizations: Org[];
  permissions: string[];
};

export type Paged<T> = { items: T[]; total: number; page?: number; page_size?: number };

export type DocumentSummary = {
  id: string;
  title: string;
  document_number: string | null;
  authority: string;
  authority_name: string;
  document_type: string;
  status: string;
  topics: string[];
  publication_date: string | null;
  effective_date: string | null;
  source_url: string | null;
  visibility: "public" | "organization";
  current_version_id: string | null;
  version_count: number | null;
  updated_at: string;
};

export type DocumentVersion = {
  id: string;
  version_number: number;
  status: string;
  content_hash: string;
  file_size: number;
  page_count: number | null;
  extraction_method: string | null;
  security_flags: string[];
  created_at: string;
  indexed_at: string | null;
  graph_synced: boolean;
  source_url: string | null;
  is_current: boolean;
  error: string | null;
};

export type Relationship = {
  id: string;
  relation: string;
  direction: "outgoing" | "incoming";
  confidence: number;
  evidence: string;
  page: number | null;
  reference: string;
  document: { id: string; title: string; document_number: string | null; status: string } | null;
};

export type DocumentDetail = DocumentSummary & {
  effective_date_evidence: string | null;
  metadata: Record<string, unknown>;
  versions: DocumentVersion[];
  relationships: Relationship[];
  change_count: number;
};

export type Chunk = {
  id: string;
  index: number;
  clause_ref: string | null;
  section_ref: string | null;
  heading: string | null;
  text: string;
  page_start: number | null;
  page_end: number | null;
  is_table: boolean;
  injection_flag: boolean;
  highlight: boolean;
};

export type Citation = {
  source_id: string;
  chunk_id: string;
  document_id: string;
  version_id: string;
  version_number: number;
  title: string;
  document_number: string | null;
  authority: string;
  document_type: string;
  publication_date: string | null;
  effective_date: string | null;
  clause_ref: string | null;
  section_ref: string | null;
  heading: string | null;
  page_start: number | null;
  page_end: number | null;
  excerpt: string;
  source_url: string | null;
  injection_flag: boolean;
  scores: Record<string, number | null>;
  via: string;
  cited?: boolean;
};

export type Claim = {
  statement: string;
  type: "explicit" | "interpretation" | "suggested_action";
  citations: string[];
  quote: string;
  quote_match: number;
  status: "verified" | "unverified" | "supported" | "suggestion";
  flags: string[];
};

/** One guardrail that fired while answering (input, retrieved context or output stage). */
export type GuardEvent = {
  stage: "input" | "context" | "output";
  rule: string;
  action: "blocked" | "redacted" | "quarantined";
  detail: string;
};

export type AssistantAnswer = {
  investigation_id?: string;
  message_id?: string;
  answer: string;
  claims: Claim[];
  uncertainties: string[];
  needs_human_verification: string[];
  insufficient_evidence: boolean;
  verification: {
    status: "verified" | "partially_verified" | "unverified" | "no_claims";
    explicit_claims: number;
    verified_explicit_claims: number;
    issues: string[];
    unsupported_figures: string[];
  };
  sources: Citation[];
  mode: "generative" | "extractive" | "insufficient" | "blocked";
  guardrails?: GuardEvent[];
  /** AI-generated context beyond the sources; shown labelled, never verified as fact. */
  insights?: { why_it_matters: string; advantages: string[]; example: string; example_is_illustrative: boolean };
  retrieval: {
    timings_ms?: Record<string, number>;
    stages?: Record<string, number>;
    graph_source?: string;
    reranker?: string;
    embedder?: string;
    intent?: string;
  };
  warnings: string[];
  disclaimer: string;
  agent?: { trace: { node: string; t_ms: number }[]; tokens: number; llm_calls: number; model: string };
};

export type DiffOp = { op: "equal" | "insert" | "delete"; text: string };

export type ChangeSummary = {
  id: string;
  authority: string;
  category: string;
  title: string;
  confidence: number;
  review_status: string;
  publication_date: string | null;
  effective_date: string | null;
  affected_entities: string[];
  explanation_source: string;
  created_at: string;
  previous_clause_ref: string | null;
  updated_clause_ref: string | null;
  document: DocRef | null;
  previous_document: DocRef | null;
};

export type DocRef = {
  id: string;
  title: string;
  document_number: string | null;
  status: string;
  version_id: string | null;
  version_number: number | null;
  source_url: string | null;
};

export type ChangeDetail = ChangeSummary & {
  previous_clause_text: string | null;
  updated_clause_text: string | null;
  related_obligations: string[];
  explanation: string | null;
  evidence: Record<string, unknown>[];
};

export type UserBrief = { id: string; full_name: string; email: string } | null;

export type Task = {
  id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: "low" | "medium" | "high" | "critical";
  due_date: string | null;
  assignee: UserBrief;
  source: string;
  created_by: UserBrief;
  approved_by: UserBrief;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  obligation_id: string | null;
  change_id: string | null;
  overdue: boolean;
  comments?: { id: string; body: string; author: UserBrief; created_at: string }[];
  activity?: { id: string; action: string; details: Record<string, unknown>; actor: UserBrief; created_at: string }[];
  evidence?: {
    id: string;
    filename: string;
    mime_type: string;
    file_size: number;
    sha256: string;
    note: string | null;
    created_at: string;
    uploaded_by: UserBrief;
  }[];
  obligation?: { id: string; description: string; source_quote: string; clause_ref: string | null; document_id: string } | null;
  change?: { id: string; title: string; category: string } | null;
};

export type TaskStatus = "open" | "under_review" | "in_progress" | "awaiting_approval" | "completed" | "rejected";

export type Member = {
  user_id: string;
  full_name: string;
  email: string;
  role: string;
  role_name: string;
  joined_at: string;
  last_login_at: string | null;
};

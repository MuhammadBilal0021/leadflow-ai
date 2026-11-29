/* Shapes returned by the FastAPI backend. All string content is untrusted and rendered as text only. */
export type Verdict = 'match' | 'mismatch' | 'unknown';
export type QualificationStatus = 'qualified' | 'needs_review' | 'not_qualified';
export type FactField = 'industry' | 'location' | 'employees' | 'funding';
export type Mode = 'sample' | 'live';

export interface Source {
  id: string;
  url: string;
  text: string;
  kind: string;
  retrieved_at: string;
}

export interface Citation {
  source_id: string;
  quote: string;
  url: string;
  kind: string;
  retrieved_at: string;
}

export interface Criterion {
  id: string;
  requirement: string;
  verdict: Verdict;
  citations?: Citation[];
  /** "rule" when code decided a headcount or funding-stage requirement from the quotes. */
  checked_by?: string;
  rule_note?: string;
}

export type SignalType = 'recent_funding' | 'hiring_ai' | 'ai_product';

/** A reason the company might buy now, found by code with an exact quote. */
export interface Signal {
  type: SignalType;
  quote: string;
  url: string;
  published?: string | null;
  source_kind?: string;
}

export interface Fact {
  status: 'source_supported' | 'unknown';
  value: string | null;
  citation: Citation | null;
}

export interface Lead {
  id?: string;
  company_name: string;
  website?: string;
  profile_url?: string;
  description?: string;
  sources?: Source[];
  score: number | null;
  score_reason?: string;
  qualification_status: QualificationStatus;
  scoring_status?: string;
  email_status?: string;
  email_draft?: string;
  enrichment_status?: string;
  signals?: Signal[];
  signals_status?: string;
  criteria?: Criterion[];
  facts?: Partial<Record<FactField, Fact>>;
}

export interface Metrics {
  llm_requests?: number;
  search_requests?: number;
  search_credits?: number;
  page_reads?: number;
  input_tokens?: number;
  output_tokens?: number;
  stage_seconds?: Record<string, number>;
  elapsed_seconds?: number;
  estimated_cost_usd?: number | null;
  estimated_cost_per_qualified_lead_usd?: number | null;
  cost_note?: string;
}

export interface RunInput {
  target_industry: string;
  icp_description: string;
  num_leads: number;
  sender_context: string;
  qualification_criteria: string[];
  demo: boolean;
}

export interface RunResult {
  run_id: string;
  created_at: string;
  mode: Mode;
  status: string;
  leads: Lead[];
  summary: string;
  warnings?: string[];
  metrics?: Metrics;
  input?: RunInput;
}

export type RunSummary = Pick<RunResult, 'run_id' | 'created_at' | 'mode' | 'status' | 'summary' | 'metrics'>;

export interface Session {
  live_available: boolean;
  demo_notice: string;
}

export type StreamEvent =
  | { type: 'stage'; stage: string }
  | { type: 'result'; data: RunResult }
  | { type: 'error'; message: string }
  | { type: 'done' };

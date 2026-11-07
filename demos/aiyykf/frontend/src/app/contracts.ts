// Frontend business projection types (T02/T08). No technical SQL/prompt fields.

export type RunState =
  | "running"
  | "needs_clarification"
  | "completed"
  | "denied"
  | "budget_exceeded"
  | "failed"
  | "cancelled"
  | "interrupted"
  | "stale";

export interface ErrorBody {
  code: string;
  message: string;
  trace_id: string;
  retryable: boolean;
  safe_details: Record<string, unknown>;
}

export interface MeView {
  user_id: string;
  capabilities: string[];
  data_scopes: string[];
  doc_scopes: string[];
  grant_revision: number;
  csrf_token: string;
}

export interface RunView {
  run_id: string;
  thread_id: string | null;
  workspace: "analysis" | "knowledge";
  state: RunState;
  current_action: string | null;
  result_id: string | null;
  release_id: string | null;
  trace_id: string;
  revision: number;
}

export interface KpiItem {
  metric_id: string;
  label: string;
  value_cents: number;
  value_display: string;
  result_id: string;
}

export interface ChangeHintView {
  state: string;
  base_cents: number | null;
  current_cents: number | null;
  delta_cents: number | null;
  rule: string;
  reason: string;
  metric?: string;
  base_period?: string;
}

export interface AnalysisResultView {
  kpis: KpiItem[];
  table_rows: Array<Record<string, unknown>>;
  chart: Record<string, unknown>;
  change_hint: ChangeHintView | null;
  evidence: Record<string, unknown>;
  display_notes: string[];
  model_text_safe: string[];
  requires_manual_review: boolean;
  contains_sql: boolean;
}

// Normalized chart projection from /api/analysis/query (backend owns numbers).
export interface ChartSpec {
  type: string;
  categories: string[];
  series: Array<{ name: string; data: number[] }>;
  unit?: string;
  display_unit?: string;
}

export interface ToolSummary {
  tool: string | null;
  status: string | null;
  summary: string;
}

export interface AskResultView {
  state: string;
  answer: string;
  error: string | null;
  facts: Record<string, unknown>;
  tool_summaries: ToolSummary[];
  contains_sql: boolean;
  used_stub_model: boolean;
}

// Frontend business projection types (T02/T08). No technical SQL/prompt fields.

export type RunState =
  | "running"
  | "needs_clarification"
  | "completed"
  | "ungrounded"
  | "truncated"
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
  // T33
  metric_versions?: Record<string, string>;
  caliber?: CaliberCitation[];
  // T42b: 数据产品契约（口径版本 / 质量门禁 / 新鲜度）
  data_products?: DataProductSummary[];
}

// Normalized chart projection from /api/analysis/query (backend owns numbers).
export interface ChartSpec {
  type: string;
  categories: string[];
  series: Array<{ name: string; data: number[] }>;
  unit?: string;
  display_unit?: string;
}

// T33 口径引用：答案卡上的口径是**结构化投影**，不是模型写的自由文本。
export interface CaliberCitation {
  metric_id: string;
  name: string;
  semver: string;
  definition: string;
  includes: string[];
  excludes: string[];
  unit: string;
  grain_note: string;
  valid_from: string;
  valid_to: string | null;
  change_reason: string;
  approved_by: string;
  source_version: string;
}

// T32 口径漂移警告：跨版本对比时必须先看到它，再看数字。
export interface DriftWarningView {
  metric_id: string;
  metric_name: string;
  versions: Array<{
    semver: string;
    period_start: string;
    period_end: string;
    valid_from: string;
    valid_to: string | null;
    status: string;
  }>;
  change_reason: string;
  change_date: string;
  approved_by: string;
  migration_note: string;
  blocks_comparison: boolean;
  options: Array<{ key: string; label: string; recommended: boolean }>;
}

// T42b 数据产品契约摘要（答案卡挂载）。
export interface DataProductSummary {
  id: string;
  name: string;
  domain: string;
  layer: string;
  serving_table: string;
  grain: string;
  metric_count: number;
  metrics: string[];
  consumers: string[];
  freshness: string;
  caliber_version: string;
  // T32: 契约声明它服务的全部口径版本
  caliber_versions?: string[];
  quality_gate: string[];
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

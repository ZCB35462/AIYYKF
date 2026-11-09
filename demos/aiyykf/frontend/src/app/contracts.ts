// Frontend business projection types (T02/T08). No technical SQL/prompt fields.
// ---------------------------------------------------------------------------
// M0 C04/C05：未知值与结果证据
// ---------------------------------------------------------------------------

// 未知值的显式类型：缺失/未加工/过期是 null|undefined（unknown），**不是 0**。
// 显示层一律渲染 —，不补零、不拿查询时刻冒充水位。
export type Undefined = null | undefined;
export type ValueOrUndefined = number | Undefined;

// C04 结果证据：真实水位/批次/查询时间 + 期间/限制/口径/单位。
// data_cutoff / last_successful_batch_at 只报有来源的值（manifest/批次）；
// 无证据如实为 null —— 展示为 —，绝不用查询时刻冒充新鲜度。
export interface ResultEvidence {
  queried_at: string | null;
  data_cutoff: string | null;
  last_successful_batch_at: string | null;
  period: Record<string, unknown> | null;
  limitations: string[];
  caliber: CaliberCitation[];
  units: Record<string, string>;
}

// C05 change-hint 请求侧「一期结构化事实」（对齐后端 ChangeSideIn）。
// C02 起可比性由服务端按事实重算 —— 前端只发事实，不发「可比」结论标志。
export interface ChangeSideFacts {
  cents: number | null;
  period: { start: string; end: string; tz?: string } | null;
  metric_ids: string[];
  group_by?: string[];
  filters?: Array<Record<string, unknown>>;
  as_of?: string | null;
  version: string;
  unit: string;
  currency: string;
}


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

// K04：Prompt 模板指纹 —— 只含 id/version/hash 与上下文层数，
// **不含模板正文**（正文可能含用户/文档内容，不进契约/运行记录）。
export interface PromptFingerprint {
  template_id: string;
  version: string;
  hash: string;
  context_layers: number;
}

// --- V03 WorkPackage：同一 run 绑定的业务理解卡/适配答案/运行过程 ---------
// kind 决定 KPI/表/趋势/比较卡；facts/chart/source/events 共享同一 run_id；
// 执行摘要 events 只含真实事件与耗时（无模型思维链）。

export type WorkKind =
  | "single"
  | "rank"
  | "trend"
  | "compare"
  | "reconcile"
  | "definition"
  | "unsupported";

export interface WorkFact {
  run_id: string;
  metric_id: string;
  label: string;
  value_cents: number | null;
  unit: string;
  dims: Record<string, string>;
}

export interface WorkChart {
  run_id: string;
  type: "line" | "bar";
  categories: string[];
  series: Array<{ name: string; unit: string; data: Array<number | null> }>;
}

export interface WorkEvent {
  run_id: string;
  stage: string;
  status?: string | null;
  duration_ms: number;
  rows?: number;
}

export interface WorkPackage {
  kind: WorkKind;
  run_id: string;
  filters: Record<string, unknown>;
  facts: WorkFact[];
  chart: WorkChart | null;
  limitations: string[];
  source: {
    run_id: string;
    queried_at?: string | null;
    data_cutoff?: string | null;
    last_successful_batch_at?: string | null;
  };
  events: WorkEvent[];
}

export interface AskResultView {
  state: string;
  answer: string;
  error: string | null;
  facts: Record<string, unknown>;
  tool_summaries: ToolSummary[];
  contains_sql: boolean;
  used_stub_model: boolean;
  // K04：本次回答绑定的模板指纹与上下文层数
  prompt?: PromptFingerprint;
}

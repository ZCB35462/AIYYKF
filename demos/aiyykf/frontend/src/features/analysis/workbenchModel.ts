import type { CaliberCitation, ChartSpec } from "../../app/contracts";

export interface MetricOption { metric_id: string; name: string; unit: string; supported_dimensions: string[] }
export interface QuerySpec { metric_ids: string[]; period?: { start: string; end: string; tz?: string } | null; as_of?: string | null; group_by?: string[]; filters?: Array<{ field: string; op: string; value: unknown }>; limit?: number }
export interface ThreadItem { thread_id: string; workspace: string; title?: string; created_at?: string; needs_reauth?: boolean }
export interface SavedMessage { message_id: string; role: string; content: string; result_id?: string | null; result?: Snapshot | null; legacy?: boolean; status?: string }
export interface Snapshot {
  state?: string; answer?: string; error?: string | null; error_code?: string | null; retryable?: boolean;
  answer_result_id?: string | null; thread_id?: string | null; history_saved?: boolean;
  used_stub_model?: boolean; execution_kind?: string; facts?: Record<string, unknown>;
  query_spec?: QuerySpec | null; result_evidence?: { data_cutoff?: string | null; queried_at?: string | null; limitations?: string[]; units?: Record<string, string>; caliber?: CaliberCitation[]; source_routes?: SourceRoute[] };
  totals?: Record<string, number | null>; caliber?: CaliberCitation[]; display_notes?: string[];
  [key: string]: unknown;
}
export interface WorkspaceContext { coverage: { start: string | null; end: string | null }; data_cutoff: string | null; is_demo: boolean; scope: string[] }
export interface SourceRoute { metric_id: string; view: string; fallback_view?: string; status: string; fallback_used: string }
export interface ResultModel { id: string; spec: QuerySpec | null; values: Array<{ id: string; label: string; display: string; unit: string }>; rows: Record<string, unknown>[]; charts: ChartSpec[]; dimension: string | null; caliber: CaliberCitation[]; limitations: string[]; cutoff: string | null; sourceRoutes: SourceRoute[] }

export const DIMENSION_NAMES: Record<string, string> = { region: "地区", channel: "渠道", branch: "分公司", store: "门店", sku: "商品", location: "地点", date: "日期", event_count: "记录数" };
const record = (value: unknown): Record<string, unknown> => value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
const number = (value: unknown): number | null => typeof value === "number" && Number.isFinite(value) ? value : null;

export function displayValue(value: unknown, unit: string): string {
  const n = number(value);
  if (n === null) return "—";
  if (unit === "cent") return `${(n / 100).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} 元`;
  return `${n.toLocaleString("zh-CN")} ${unit === "count" ? "单" : unit === "qty" || unit === "piece" ? "件" : unit === "ratio" ? "" : unit}`.trim();
}

export function businessLimitation(text: string): string {
  if (/水位|data_cutoff|manifest/.test(text)) return "数据更新时间尚未提供，请核对来源。";
  if (/执行层|模型口算/.test(text)) return "净收款由支付与退款按同一范围分别计算。";
  if (/SQL|(?:dm|ads|dwd|dws|ods|ent)_|编译|schema/i.test(text)) return "部分数据暂不可用，请联系管理员核对。";
  return text;
}

export function resultFor(raw: Snapshot | null, metrics: MetricOption[]): ResultModel | null {
  if (!raw) return null;
  const facts = record(raw.facts);
  const id = typeof raw.answer_result_id === "string" ? raw.answer_result_id : typeof facts.result_id === "string" ? facts.result_id : "";
  if (!id || (facts.result_id && facts.result_id !== id)) return null;
  const totals = record(facts.totals ?? raw.totals);
  if (!Object.keys(totals).length) return null;
  const byId = new Map(metrics.map(m => [m.metric_id, m]));
  const units = raw.result_evidence?.units || {};
  const caliber = (raw.caliber || facts.caliber || raw.result_evidence?.caliber || []) as CaliberCitation[];
  const unitOf = (mid: string) => units[mid] || byId.get(mid)?.unit || caliber.find(c => c.metric_id === mid)?.unit || "";
  const ids = Array.isArray(facts.metric_ids) ? facts.metric_ids.map(String) : Object.keys(totals);
  const spec = raw.query_spec || (facts.spec as QuerySpec | undefined) || null;
  const rows = Array.isArray(facts.rows) ? facts.rows.map(record) : [];
  const dimension = spec?.group_by?.[0] || null;
  const charts: ChartSpec[] = [];
  const limited = dimension && spec?.limit && rows.length >= spec.limit
    ? [`当前最多显示 ${spec.limit} 组，数值为返回分组范围内汇总，不能当作全部业务总计。`] : [];
  if (dimension && rows.length >= 2) {
    const groups = new Map<string, string[]>();
    for (const mid of ids) { const u = unitOf(mid); if (u) groups.set(u, [...(groups.get(u) || []), mid]); }
    for (const [unit, mids] of groups) {
      charts.push({ type: "bar", categories: rows.map(r => String(r[dimension] ?? "—")), unit,
        display_unit: unit === "cent" ? "yuan" : unit,
        series: mids.map(mid => ({ name: byId.get(mid)?.name || mid, data: rows.map(r => number(r[mid])) })) });
    }
  }
  return { id, spec, rows, charts, dimension, caliber, cutoff: raw.result_evidence?.data_cutoff || null,
    sourceRoutes: raw.result_evidence?.source_routes || [],
    values: ids.map(mid => ({ id: mid, label: byId.get(mid)?.name || caliber.find(c => c.metric_id === mid)?.name || mid,
      display: displayValue(totals[mid], unitOf(mid)), unit: unitOf(mid) })),
    limitations: [...new Set([...(raw.result_evidence?.limitations || []), ...(Array.isArray(facts.limitations) ? facts.limitations.map(String) : []), ...(raw.display_notes || []), ...limited].map(businessLimitation))] };
}

function shiftDate(input: string, delta: number): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input)) return "";
  const [y, m, d] = input.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d + delta));
  return date.toISOString().slice(0, 10);
}
export const exclusiveEnd = (inclusive: string) => shiftDate(inclusive, 1);
export const inclusivePeriod = (period: { start: string; end: string }) => ({ start: period.start, end: shiftDate(period.end, -1) });

export function starterQuestions(metrics: MetricOption[], coverage: WorkspaceContext["coverage"]): string[] {
  if (!coverage.end) return [];
  const [year, month] = coverage.end.split("-").map(Number);
  const prefix = `${year}年${month}月`;
  const ids = new Set(metrics.map(m => m.metric_id));
  return [ids.has("M01") ? `${prefix}支付成功金额是多少？` : "", ids.has("M03") ? `${prefix}各渠道净收款是多少？` : "",
    ids.has("M02") ? `${prefix}成功退款金额是多少？` : ""].filter(Boolean);
}
export const selectThreads = (threads: ThreadItem[]) => threads.filter(t => t.workspace === "analysis");

export function commonDimensions(spec: QuerySpec | null, metrics: MetricOption[]): string[] {
  if (!spec?.metric_ids.length) return [];
  const selected = spec.metric_ids.map(mid => metrics.find(m => m.metric_id === mid));
  if (selected.some(m => !m)) return [];
  return (selected[0]?.supported_dimensions || []).filter(d => selected.every(m => m!.supported_dimensions.includes(d)));
}

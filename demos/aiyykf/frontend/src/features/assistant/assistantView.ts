// P5-A：企业助手应答视图模型（纯函数）—— 页面只从这里渲染。
//
// 规则在这里定死、可单测：
//   1. partial 明确标注哪一侧不可用；缺失值显示 —，**不显示 0**；
//   2. data 块带 rows(label/value) → 图表；否则退回表格；
//   3. 渲染层零泄漏：SQL / 物理表名 / 绝对路径 / 凭据一律清洗占位；
//   4. 请求失败只出 code + 安全文案（不带堆栈）。

import type { ChartSpec } from "../../app/contracts";

// --- 零泄漏清洗（与后端 api/assistant.py 同规则，渲染层兜底） -----------

const PATH_RE =
  /[A-Za-z]:[\\/][^\s"'，。；：）)]*|\/(?:home|Users|var|tmp|opt|mnt|data|srv|proc)\/[^\s"'，。；：）)]*/g;
const CREDENTIAL_RE =
  /\b(password|passwd|pwd|secret|token|api[_-]?key|authorization|credential)\s*[:=]\s*[^\s,;，。]+/gi;
const SQL_RE =
  /\b(?:select|insert\s+into|update\s+\w|delete\s+from|drop\s+table|pragma|create\s+table)\b[^。！？\n]*/gi;
const TABLE_RE =
  /(?<![A-Za-z0-9_])(?:ods|dwd|dws|ads|dim|ent|dm)_[A-Za-z0-9_]*|(?<![A-Za-z0-9_])(?:cash_events|inventory_events|sqlite_master|app_meta|accounts|sessions|dataset_manifest)(?![A-Za-z0-9_])/g;
const LONG_TOKEN_RE = /[A-Za-z0-9_-]{40,}/g;

export const UNDEFINED_DISPLAY = "—";

/** 出站文本清洗：路径/凭据/SQL/表名/长令牌全部占位。 */
export function sanitizeText(value: unknown): string {
  let out = typeof value === "string" ? value : value == null ? "" : String(value);
  out = out.replace(PATH_RE, "[路径已省略]");
  out = out.replace(CREDENTIAL_RE, "[凭据已省略]");
  out = out.replace(SQL_RE, "[SQL已省略]");
  out = out.replace(TABLE_RE, "[表名已省略]");
  out = out.replace(LONG_TOKEN_RE, "[已省略]");
  return out;
}

// --- 数值/期间展示 -------------------------------------------------------

const UNIT_LABELS: Record<string, string> = {
  cent: "元",
  count: "",
  hour: "小时",
  minute: "分钟",
  day: "天",
  score: "分",
  ratio: "%",
  piece: "件",
};

/** 金额分 → 元；计数/时长原值 + 单位；缺失/非法 → —（绝不显示 0）。 */
export function displayValue(value: unknown, unit?: string): string {
  const n = typeof value === "number" ? value : Number(value);
  if (value === null || value === undefined || !Number.isFinite(n)) {
    return UNDEFINED_DISPLAY;
  }
  const u = (unit || "").trim();
  if (u === "cent") return (n / 100).toFixed(2) + " 元";
  const label = UNIT_LABELS[u];
  return String(n) + (label ? " " + label : "");
}

function periodText(period: unknown): string {
  if (period && typeof period === "object") {
    const p = period as Record<string, unknown>;
    const start = typeof p.start === "string" ? p.start : "";
    const end = typeof p.end === "string" ? p.end : "";
    return start && end ? start + " ~ " + end : UNDEFINED_DISPLAY;
  }
  return typeof period === "string" && period ? sanitizeText(period) : UNDEFINED_DISPLAY;
}

function strList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((v) => typeof v === "string").map((v) => sanitizeText(v))
    : [];
}

// --- 块视图 --------------------------------------------------------------

export interface MetricView {
  metric_id: string;
  label: string;
  value: number | null;
  display: string;
}

export interface CitationView {
  doc_id: string;
  title: string;
  version: string;
}

export interface DataBlockView {
  available: boolean;
  status: string;
  metrics: MetricView[];
  period: string;
  chart: ChartSpec | null;
  /** G1-C：chart_hint 三态映射结果；null = 无 hint（保持现状出图） */
  chartKind: HintChartKind | null;
  rows: Array<Record<string, string>>;
  hasRows: boolean;
  limitations: string[];
}

export interface KnowledgeBlockView {
  available: boolean;
  status: string;
  answer: string;
  citations: CitationView[];
  limitations: string[];
}

export interface AssistantView {
  kind: "answer" | "clarification" | "error";
  status: string;
  answerRunId: string;
  data: DataBlockView | null;
  knowledge: KnowledgeBlockView | null;
  warnings: string[];
  limitations: string[];
  error: { code: string; message: string } | null;
  clarificationNote: string;
}

// --- G1-C：按后端 chart_hint 选图（只认显式 hint，不按标签猜） -----------

export type HintChartKind = "kpi" | "line" | "bar";

/**
 * chart_hint 三态映射：kpi → 不出图（KPI 卡）、trend → 折线、category → 柱。
 * 无 hint / 未知 kind → null（保持现状：rows 成柱、形状不符落表格）；
 * **不按标签猜**（"月份"字样的行标签不构成折线依据）。
 * 饼图可用性不在这里决定 —— 交给 ChartCard 的 decideChartType("pie")。
 */
export function chartKindForHint(hint: unknown): HintChartKind | null {
  if (!hint || typeof hint !== "object") return null;
  const kind = (hint as Record<string, unknown>).kind;
  if (kind === "kpi") return "kpi";
  if (kind === "trend") return "line";
  if (kind === "category") return "bar";
  return null;
}

// --- K4：dimension_labels —— 维度代码 → 中文名（缺失回落代码，不编造） ---

/**
 * 维度值映射：dimension_labels = {"department": {"D03": "财务部", ...}}。
 * 优先精确命中 [column][value]；列名未知时仅在**唯一命中**时兜底（歧义不猜）。
 * 缺失映射返回 null —— 调用方回落原始代码，绝不编造名称。
 */
export function resolveDimensionLabel(
  dimensionLabels: unknown,
  column: string,
  value: string
): string | null {
  if (!dimensionLabels || typeof dimensionLabels !== "object") return null;
  const map = dimensionLabels as Record<string, unknown>;
  const byDim = map[column];
  if (byDim && typeof byDim === "object") {
    const hit = (byDim as Record<string, unknown>)[value];
    if (typeof hit === "string" && hit) return sanitizeText(hit);
  }
  // 列名未知（如 {label,value} 形状）：所有维度表里唯一命中才用
  const hits = new Set<string>();
  for (const sub of Object.values(map)) {
    if (sub && typeof sub === "object") {
      const h = (sub as Record<string, unknown>)[value];
      if (typeof h === "string" && h) hits.add(sanitizeText(h));
    }
  }
  return hits.size === 1 ? [...hits][0] : null;
}

/** 类目/维度值显示名：dimension_labels 优先，其次通用 labels，最后回落代码。 */
function dimValueLabel(
  dimensionLabels: unknown,
  column: string,
  raw: string,
  labels?: Record<string, string>
): string {
  return (
    resolveDimensionLabel(dimensionLabels, column, raw) ||
    (labels && labels[raw]) ||
    raw
  );
}

/** rows(label/value) → 柱状图；形状不符退回 null（页面落表格）。
 *  P5-C：轴标签优先用中文 label，无 label 回落原始 id。
 *  K4：维度代码经 dimension_labels 映射为中文名（缺失回落代码）。 */
export function rowsToChart(
  rows: unknown,
  unit?: string,
  labels?: Record<string, string>,
  dimensionLabels?: unknown
): ChartSpec | null {
  if (!Array.isArray(rows) || rows.length < 2) return null;
  const items = rows as Array<Record<string, unknown>>;
  const okShape = items.every(
    (r) => r && typeof r === "object" && typeof r.label === "string"
  );
  if (!okShape) return null;
  const categories = items.map((r) => {
    const raw = String(r.label);
    return dimValueLabel(dimensionLabels, "label", raw, labels);
  });
  const data = items.map((r) => {
    const v = Number(r.value);
    return r.value === null || r.value === undefined || !Number.isFinite(v)
      ? null
      : v;
  });
  const u = (unit || "").trim();
  return {
    type: "bar",
    categories,
    // 缺失点留 null（图上画空缺），绝不补 0
    series: [{ name: "数值", data: data as unknown as number[] }],
    unit: u === "cent" ? "cent" : u || undefined,
    display_unit: u === "cent" ? "yuan" : undefined,
  } as unknown as ChartSpec;
}

/** 通用行（任意列）→ 类目/系列柱图（K1：chart_hint=category 的行也要能出图）。
 *  类目列 = 第一个非数值列；其余数值列各成一条系列；缺失留 null 不补 0。
 *  无任何数值列 / 有效行 < 2 → null（页面落表格）。 */
export function rowsToSeriesChart(
  rows: unknown,
  labels?: Record<string, string>,
  unit?: string,
  dimensionLabels?: unknown
): ChartSpec | null {
  if (!Array.isArray(rows)) return null;
  const items = rows.filter(
    (r) => r && typeof r === "object"
  ) as Array<Record<string, unknown>>;
  if (items.length < 2) return null;
  const cols = Object.keys(items[0] || {});
  if (!cols.length) return null;
  const numericCols = cols.filter((c) => {
    const vals = items
      .map((r) => r[c])
      .filter((v) => v !== null && v !== undefined && v !== "");
    return (
      vals.length > 0 &&
      vals.every((v) => typeof v === "number" && Number.isFinite(v))
    );
  });
  if (!numericCols.length) return null;
  const catCol = cols.find((c) => !numericCols.includes(c)) ?? cols[0];
  const categories = items.map((r) => {
    const raw = String(r[catCol] ?? "");
    return dimValueLabel(dimensionLabels, catCol, raw, labels);
  });
  const u = (unit || "").trim();
  return {
    type: "bar",
    categories,
    series: numericCols.map((c) => ({
      name: sanitizeText((labels && labels[c]) || c),
      data: items.map((r) => {
        const v = r[c];
        return typeof v === "number" && Number.isFinite(v) ? v : null;
      }) as unknown as number[],
    })),
    unit: u === "cent" ? "cent" : u || undefined,
    display_unit: u === "cent" ? "yuan" : undefined,
  } as unknown as ChartSpec;
}

/** 行 → 表格显示行（逐格清洗；缺失 → —；列名优先中文 label）。 */
function rowsToTable(
  rows: unknown,
  labels?: Record<string, string>,
  dimensionLabels?: unknown
): Array<Record<string, string>> {
  if (!Array.isArray(rows)) return [];
  return (rows as Array<Record<string, unknown>>).map((r) => {
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(r || {})) {
      // K4：维度列（dimension_labels 命中的列）的值映射为中文名，
      // 与图表一致；缺失映射回落代码，不编造。
      const raw = v === null || v === undefined ? UNDEFINED_DISPLAY : String(v);
      const isDimValue = v !== null && v !== undefined;
      out[sanitizeText((labels && labels[k]) || k)] =
        v === null || v === undefined
          ? UNDEFINED_DISPLAY
          : isDimValue
            ? dimValueLabel(dimensionLabels, k, raw, labels)
            : sanitizeText(v);
    }
    return out;
  });
}

function blockStatus(raw: unknown): string {
  return raw && typeof raw === "object" ? String((raw as Record<string, unknown>).status || "") : "";
}

function blockOk(raw: unknown): boolean {
  const s = blockStatus(raw);
  return Boolean(s) && s !== "failed" && s !== "denied";
}

function buildDataBlock(raw: unknown): DataBlockView | null {
  if (!raw || typeof raw !== "object") return null;
  const b = raw as Record<string, unknown>;
  const ok = blockOk(raw);
  const facts =
    b.facts && typeof b.facts === "object" ? (b.facts as Record<string, unknown>) : b;
  const totals =
    facts.totals && typeof facts.totals === "object"
      ? (facts.totals as Record<string, unknown>)
      : {};
  const unitMap =
    facts.unit && typeof facts.unit === "object"
      ? (facts.unit as Record<string, string>)
      : b.unit && typeof b.unit === "object"
        ? (b.unit as Record<string, string>)
        : {};
  const labels =
    facts.labels && typeof facts.labels === "object"
      ? (facts.labels as Record<string, string>)
      : {};
  const metrics: MetricView[] = ok
    ? Object.entries(totals).map(([mid, v]) => ({
        metric_id: sanitizeText(mid),
        // P5-C：优先中文 label，无 label 回落 id
        label: sanitizeText(labels[mid] || mid),
        value: v === null || v === undefined ? null : Number(v),
        display: displayValue(v, unitMap[mid]),
      }))
    : [];
  const rowsRaw = facts.rows ?? b.rows;
  const firstUnit = Object.values(unitMap)[0];
  // K4：维度代码 → 中文名映射（缺失回落代码，不编造）
  const dimensionLabels = facts.dimension_labels ?? b.dimension_labels;
  // G1-C：显式 chart_hint 选图；kpi → 不出图（KPI 卡）；无 hint → 现状
  const hintKind = chartKindForHint(facts.chart_hint ?? b.chart_hint);
  return {
    available: ok,
    status: blockStatus(raw),
    metrics,
    period: periodText(facts.period ?? b.period),
    chart:
      ok && hintKind !== "kpi"
        ? rowsToChart(rowsRaw, firstUnit, labels, dimensionLabels) ??
          rowsToSeriesChart(rowsRaw, labels, firstUnit, dimensionLabels)
        : null,
    chartKind: hintKind,
    rows: rowsToTable(rowsRaw, labels, dimensionLabels),
    hasRows: Array.isArray(rowsRaw) && (rowsRaw as unknown[]).length > 0,
    limitations: strList(b.limitations),
  };
}

function buildKnowledgeBlock(raw: unknown): KnowledgeBlockView | null {
  if (!raw || typeof raw !== "object") return null;
  const b = raw as Record<string, unknown>;
  const citations: CitationView[] = Array.isArray(b.citations)
    ? (b.citations as Array<Record<string, unknown>>).map((c) => ({
        doc_id: sanitizeText(c?.doc_id),
        title: sanitizeText(c?.title),
        version: sanitizeText(c?.version),
      }))
    : [];
  return {
    available: blockOk(raw),
    status: blockStatus(raw),
    answer: sanitizeText(b.answer),
    citations,
    limitations: strList(b.limitations),
  };
}

/**
 * M1 进度指示（与经营分析同款 state-loading）：按已用时分段给文案。
 * 0-3s 正在解析问题… → 3-10s 正在查询受控数据 / 检索制度… → >10s 仍在处理…
 */
export function progressStage(elapsedMs: number): string {
  if (elapsedMs < 3000) return "正在解析问题…";
  if (elapsedMs < 10000) return "正在查询受控数据 / 检索制度…";
  return "仍在处理…";
}

/**
 * M1 限制去重：顶层聚合 limitations 会与块内重复（后端聚合时并入块级条目）。
 * 顶层只保留块内没有的条目；顺序按顶层原序。
 */
export function dedupeLimitations(top: string[], blockLists: string[][]): string[] {
  const inBlocks = new Set<string>();
  for (const list of blockLists) {
    for (const item of list) inBlocks.add(item);
  }
  return top.filter((item) => !inBlocks.has(item));
}

/**200 响应 → 视图模型。*/
export function buildAssistantView(resp: unknown): AssistantView {
  const body = resp && typeof resp === "object" ? (resp as Record<string, unknown>) : {};
  const status = String(body.status || "");
  const blocks =
    body.blocks && typeof body.blocks === "object"
      ? (body.blocks as Record<string, unknown>)
      : {};
  const data = buildDataBlock(blocks.data);
  const knowledge = buildKnowledgeBlock(blocks.knowledge);

  // partial：必须明确哪一侧不可用；缺失不补 0、不编造另一侧
  const warnings: string[] = [];
  if (status === "partial") {
    if (data && !data.available) {
      warnings.push("数据侧不可用（" + data.status + "）：缺失值以 — 呈现，不补 0");
    }
    if (knowledge && !knowledge.available) {
      warnings.push("知识侧不可用（" + knowledge.status + "）：引用缺失不编造");
    }
    if (!warnings.length) {
      warnings.push("部分结果不可用（partial）：以 — 表示缺失，不补 0");
    }
  }

  // M1 去重：顶层只显示块内没有的条目（块内已渲染过的不再重复展示）
  const limitations = dedupeLimitations(strList(body.limitations), [
    data?.limitations ?? [],
    knowledge?.limitations ?? [],
  ]);
  const kind: AssistantView["kind"] =
    status === "clarification" ? "clarification" : "answer";
  return {
    kind,
    status,
    answerRunId: sanitizeText(body.answer_run_id),
    data,
    knowledge,
    warnings,
    limitations,
    error: null,
    clarificationNote:
      kind === "clarification"
        ? "需要补充信息后才能给出受控结果（见下方说明）；请指明主题与指标。"
        : "",
  };
}

/** 请求失败 → 错误视图（只有 code + 安全文案，不带堆栈）。 */
export function buildErrorView(code: unknown, message: unknown): AssistantView {
  return {
    kind: "error",
    status: "error",
    answerRunId: "",
    data: null,
    knowledge: null,
    warnings: [],
    limitations: [],
    error: {
      code: sanitizeText(code || "ERROR"),
      message: sanitizeText(message || "请求失败"),
    },
    clarificationNote: "",
  };
}

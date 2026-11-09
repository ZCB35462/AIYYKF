// M0 C05：结果包纯函数 —— run 选择 / 结果块构建 / change-hint 事实体。
//
// 页面只从结构化契约渲染，所有块共享同一 run_id；竞态、混合单位、
// 跨版本差值、未知值显示这些规则都在这里定死、可单测：
//
//   1. pickLatestRun        —— 晚到的旧响应不得覆盖新结果（按 run_id + 发起顺序）
//   2. buildResultBlocks    —— KPI/表/图/差值/证据块；混合单位不混单轴；
//                              跨版本不可比不出裸差值；undefined 显示 — 不是 0
//   3. restoreResultBlocks  —— 旧历史恢复闸门：依赖不全 fail-closed，
//                              不恢复敏感内容（SQL/明细/单据 id）
//   4. buildChangeHintBody  —— /change-hint 请求体：base/current 两期
//                              结构化事实（C02 起服务端重算，不信客户端标志）
//
// 本模块无副作用、不碰 DOM/网络 —— 只做决定，渲染归页面。

import type {
  ChangeSideFacts,
  ChartSpec,
  ResultEvidence,
  ValueOrUndefined,
} from "./contracts";
import { decideChartType } from "./chartSpec";

// ---------------------------------------------------------------------------
// 1. run 选择：按 run_id + 到达顺序
// ---------------------------------------------------------------------------

export interface RunEnvelope<T> {
  run_id: string;
  /** 请求发起序号（越大越新）。晚到响应携带的是发起当时的旧序号。 */
  seq: number;
  result: T;
}

/**
 * 选择应当展示的 run 结果。
 *
 * - 同一 run_id：按到达顺序，后到者覆盖（同 run 的重复/续期响应）。
 * - 不同 run_id：发起顺序新的一方胜出 —— **晚到的旧响应不得覆盖新结果**。
 *   （只看到达顺序会把「旧 run 的迟到响应」误判为最新，这正是要防的竞态。）
 */
export function pickLatestRun<T>(
  prev: RunEnvelope<T> | null,
  next: RunEnvelope<T>
): RunEnvelope<T> {
  if (!prev) return next;
  if (next.run_id === prev.run_id) return next;
  return next.seq >= prev.seq ? next : prev;
}

/**
 * 口径版本投影归一化：后端 /query 的 metric_versions 可能是
 * [{metric_id, semver}] 列表或 {metric_id: semver} 映射 —— 统一成映射。
 */
export function normalizeMetricVersions(raw: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (item && typeof item === "object") {
        const rec = item as Record<string, unknown>;
        const mid = rec.metric_id;
        const semver = rec.semver ?? rec.version;
        if (typeof mid === "string" && typeof semver === "string") {
          out[mid] = semver;
        }
      }
    }
    return out;
  }
  if (raw && typeof raw === "object") {
    for (const [k, v] of Object.entries(raw)) {
      if (typeof v === "string") out[k] = v;
    }
  }
  return out;
}

// ---------------------------------------------------------------------------
// 2. 结果块构建
// ---------------------------------------------------------------------------

export type MetricUnit = "cent" | "count" | string;

export interface KpiFact {
  metric_id: string;
  label?: string;
  /** 缺失/未加工 = null|undefined —— 显示 —，绝不补 0 */
  value: ValueOrUndefined;
  unit?: MetricUnit;
  /** 计数单位文本（单/人/件）；金额单位固定按分存储、元展示 */
  unit_label?: string;
}

export interface SeriesFact {
  name: string;
  unit?: MetricUnit;
  /** undefined/null = 未知点，画空缺而不是 0 */
  data: Array<ValueOrUndefined>;
}

export interface ChangeFact {
  metric_id?: string;
  base_cents?: ValueOrUndefined;
  current_cents?: ValueOrUndefined;
  base_version?: string;
  current_version?: string;
  base_period?: string;
  state?: string;
  reason?: string;
  /** 服务端重算的可比结论（C02）；same_metric_version=false → 无裸差值 */
  comparability?: { same_metric_version?: boolean; ready?: boolean } | null;
}

export interface ResultInput {
  run_id: string;
  kpis: KpiFact[];
  rows?: Array<Record<string, unknown>>;
  categories?: string[];
  series?: SeriesFact[];
  metric_versions?: Record<string, string>;
  change?: ChangeFact | null;
  evidence?: Partial<ResultEvidence> | null;
}

export type ResultBlock =
  | {
      kind: "kpi";
      run_id: string;
      items: Array<{
        metric_id: string;
        label: string;
        value: ValueOrUndefined;
        display: string;
        unit: MetricUnit;
      }>;
    }
  | {
      kind: "table";
      run_id: string;
      rows: Array<Record<string, string>>;
    }
  | {
      kind: "chart";
      run_id: string;
      rendered: boolean;
      unit: MetricUnit;
      /** rendered=false 时的拒绝原因（mixed_units / single_value） */
      code?: string;
      reason?: string;
      /** 按单位拆分的单轴图（每轴单位唯一）；拒绝单轴时给拆分结果 */
      byUnit: Array<{ unit: MetricUnit; spec: ChartSpec | null }>;
    }
  | {
      kind: "delta";
      run_id: string;
      comparable: boolean;
      delta_cents: ValueOrUndefined;
      display: string;
      base_version?: string;
      current_version?: string;
      reason?: string;
    }
  | {
      kind: "evidence";
      run_id: string;
      queried_at: string | null;
      data_cutoff: string | null;
      data_cutoff_display: string;
      last_successful_batch_at: string | null;
      batch_display: string;
    }
  | { kind: "notice"; run_id: string; code: string; text: string };

/** 未知值显示 —（缺失/未加工 ≠ 0）。 */
export const UNDEFINED_DISPLAY = "—";

/** 金额分 → 元（2 位小数）；计数原值 + 单位文本；未知 → —。 */
export function displayValue(
  value: ValueOrUndefined,
  unit?: MetricUnit,
  unitLabel?: string
): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return UNDEFINED_DISPLAY;
  }
  const n = Number(value);
  if (unit === "cent") return (n / 100).toFixed(2) + " 元";
  if (unit === "count") return String(n) + (unitLabel ?? "");
  return String(n) + (unitLabel ? " " + unitLabel : "");
}

function cellDisplay(v: unknown): string {
  if (v === null || v === undefined) return UNDEFINED_DISPLAY;
  return String(v);
}

/** 跨口径版本 = 不可比：任何差值都不得裸露（不出数、不显示 0）。 */
function crossVersion(change: ChangeFact | null | undefined): boolean {
  if (!change) return false;
  if (change.comparability && change.comparability.same_metric_version === false) {
    return true;
  }
  const b = change.base_version || "";
  const c = change.current_version || "";
  return Boolean(b && c && b !== c);
}

/**
 * 结构化结果 → 可渲染结果块。所有块共享同一 run_id；
 * 单值输出不强行造空图；混合单位不共用同一数值轴。
 */
export function buildResultBlocks(result: ResultInput): ResultBlock[] {
  const run = result.run_id;
  const blocks: ResultBlock[] = [];

  // —— KPI 块：未知值 —，不是 0 ——
  blocks.push({
    kind: "kpi",
    run_id: run,
    items: result.kpis.map((k) => ({
      metric_id: k.metric_id,
      label: k.label || k.metric_id,
      value: k.value ?? null,
      display: displayValue(k.value ?? null, k.unit, k.unit_label),
      unit: k.unit || "cent",
    })),
  });

  // —— 表块：行内未知 → —，不造 0 ——
  if (result.rows && result.rows.length) {
    blocks.push({
      kind: "table",
      run_id: run,
      rows: result.rows.map((row) =>
        Object.fromEntries(Object.entries(row).map(([k, v]) => [k, cellDisplay(v)]))
      ),
    });
  }

  // —— 图块：混合单位不混单轴；单值不造空图 ——
  const series: SeriesFact[] = result.series || [];
  if (series.length) {
    const units = [
      ...new Set(series.map((s) => (s.unit ?? "").trim()).filter((u) => u !== "")),
    ];
    const singleValue = (result.categories || []).length <= 1;
    const decision = decideChartType(
      "bar",
      series.map((s) => ({ unit: s.unit, data: s.data.map((v) => v ?? null) }))
    );
    const byUnit = units.map((u) => ({
      unit: u,
      spec: singleValue
        ? null
        : ({
            type: "bar",
            categories: result.categories || [],
            series: series
              .filter((s) => (s.unit ?? "") === u)
              .map((s) => ({ name: s.name, data: s.data.map((v) => v ?? null) })),
            unit: u,
          } as unknown as ChartSpec),
    }));
    if (singleValue) {
      blocks.push({
        kind: "chart",
        run_id: run,
        rendered: false,
        code: "single_value",
        reason: "单值输出不强行造空图",
        unit: units[0] ?? "unknown",
        byUnit: [],
      });
    } else if (!decision.ok) {
      // 混合单位：拒绝单轴图，按单位拆轴（每轴单位唯一）
      blocks.push({
        kind: "chart",
        run_id: run,
        rendered: false,
        code: decision.code,
        reason: decision.reason,
        unit: units.join("+"),
        byUnit,
      });
    } else {
      blocks.push({
        kind: "chart",
        run_id: run,
        rendered: true,
        unit: decision.unit,
        byUnit,
      });
    }
  }

  // —— 差值块：跨版本不出裸差值；未知差值显示 — ——
  const change = result.change || null;
  if (change) {
    const b = change.base_cents ?? null;
    const c = change.current_cents ?? null;
    const cross = crossVersion(change);
    const delta = b === null || c === null || cross ? null : Number(c) - Number(b);
    blocks.push({
      kind: "delta",
      run_id: run,
      comparable: !cross,
      delta_cents: delta,
      display: displayValue(delta, "cent"),
      base_version: change.base_version,
      current_version: change.current_version,
      reason: cross
        ? "跨口径版本不可比（" + (change.base_version || "?") + " ≠ " +
          (change.current_version || "?") + "），不出裸差值"
        : undefined,
    });
    if (cross) {
      blocks.push({
        kind: "notice",
        run_id: run,
        code: "cross_version",
        text: "两期口径版本不同，差值无意义：不显示差值，也不以 0 代替。",
      });
    }
  }

  // —— 证据块：水位未知显示 —，绝不以查询时刻冒充 ——
  const ev = result.evidence || null;
  if (ev) {
    blocks.push({
      kind: "evidence",
      run_id: run,
      queried_at: ev.queried_at ?? null,
      data_cutoff: ev.data_cutoff ?? null,
      data_cutoff_display: ev.data_cutoff ? String(ev.data_cutoff) : UNDEFINED_DISPLAY,
      last_successful_batch_at: ev.last_successful_batch_at ?? null,
      batch_display: ev.last_successful_batch_at
        ? String(ev.last_successful_batch_at)
        : UNDEFINED_DISPLAY,
    });
  }

  return blocks;
}

// ---------------------------------------------------------------------------
// 3. 旧历史恢复闸门
// ---------------------------------------------------------------------------

export interface RestoredHistory {
  ok: boolean;
  reason: string;
  blocks: ResultBlock[];
}

/**
 * 旧历史/持久化载荷 → 可恢复内容。**fail-closed**：
 * 依赖（run_id + 结果证据 + 口径版本）不全 → 不恢复任何内容；
 * 敏感内容（SQL / 明细行 / 单据 id）在任何情况下都不从历史恢复。
 */
export function restoreResultBlocks(stored: unknown): RestoredHistory {
  if (!stored || typeof stored !== "object") {
    return { ok: false, reason: "历史载荷不可解析，不恢复任何内容", blocks: [] };
  }
  const raw = stored as Record<string, unknown>;
  const runId = typeof raw.run_id === "string" ? raw.run_id : "";
  const evidence = raw.result_evidence ?? raw.evidence;
  const hasEvidence = Boolean(evidence && typeof evidence === "object");
  const hasVersions = Boolean(
    raw.metric_versions && typeof raw.metric_versions === "object"
  );
  const missing: string[] = [];
  if (!runId) missing.push("run_id");
  if (!hasEvidence) missing.push("结果证据(result_evidence)");
  if (!hasVersions) missing.push("口径版本(metric_versions)");
  if (missing.length) {
    return {
      ok: false,
      reason: "旧历史依赖不全（缺 " + missing.join("、") + "），不恢复敏感内容",
      blocks: [],
    };
  }
  // 依赖齐全也只恢复非敏感结构化块：SQL / 明细行 / 单据 id 一律丢弃。
  const kpis = Array.isArray(raw.kpis) ? (raw.kpis as KpiFact[]) : [];
  return {
    ok: true,
    reason: "依赖齐全，仅恢复非敏感结构化块（SQL/明细/单据 id 不恢复）",
    blocks: buildResultBlocks({
      run_id: runId,
      kpis: kpis.map((k) => ({ ...k, value: k.value ?? null })),
      metric_versions: raw.metric_versions as Record<string, string>,
      evidence: evidence as Partial<ResultEvidence>,
    }),
  };
}

// ---------------------------------------------------------------------------
// 4. change-hint 请求体：base/current 两期结构化事实
// ---------------------------------------------------------------------------

export interface ChangeSideInput {
  cents: ValueOrUndefined;
  period: { start: string; end: string } | null;
  metric_ids: string[];
  version?: string;
  unit?: string;
  currency?: string;
  group_by?: string[];
  filters?: Array<Record<string, unknown>>;
}

export interface ChangeHintRequestBody {
  base_cents: number | null;
  current_cents: number | null;
  period_mode: "natural_month" | "equal_length";
  base: ChangeSideFacts;
  current: ChangeSideFacts;
}

function sideFacts(side: ChangeSideInput): ChangeSideFacts {
  return {
    cents: side.cents ?? null,
    period: side.period ? { ...side.period, tz: "Asia/Shanghai" } : null,
    metric_ids: side.metric_ids,
    group_by: side.group_by ?? [],
    filters: side.filters ?? [],
    as_of: null,
    version: side.version ?? "",
    unit: side.unit ?? "",
    currency: side.currency ?? "",
  };
}

/**
 * 期间模式：完整自然月 → natural_month（基期是前一完整自然月，
 * 不是「本期减 30 天」）；其他形状 → equal_length（等长窗口）。
 */
export function resolvePeriodMode(
  period: { start: string; end: string } | null
): "natural_month" | "equal_length" {
  if (!period) return "equal_length";
  const start = period.start || "";
  const end = period.end || "";
  if (!/^\d{4}-\d{2}-01$/.test(start) || !/^\d{4}-\d{2}-01$/.test(end)) {
    return "equal_length";
  }
  const y = Number(start.slice(0, 4));
  const m = Number(start.slice(5, 7));
  const nextY = m === 12 ? y + 1 : y;
  const nextM = m === 12 ? 1 : m + 1;
  const next =
    String(nextY).padStart(4, "0") + "-" + String(nextM).padStart(2, "0") + "-01";
  return end === next ? "natural_month" : "equal_length";
}

/**
 * /api/analysis/change-hint 请求体：**只发结构化事实**，
 * 不发「可比」结论标志（C02 起服务端按事实重算，客户端标志一律不信任）。
 */
export function buildChangeHintBody(
  base: ChangeSideInput,
  current: ChangeSideInput
): ChangeHintRequestBody {
  return {
    base_cents: base.cents ?? null,
    current_cents: current.cents ?? null,
    period_mode: resolvePeriodMode(current.period),
    base: sideFacts(base),
    current: sideFacts(current),
  };
}

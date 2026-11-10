import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, type BadgeTone } from "../../app/Badge";
import { CaliberCard } from "../../app/CaliberCard";
import { DataProductCard } from "../../app/DataProductCard";
import { DomainNav } from "./domainNavView";
import { parseToolSummary, extractSqlFrom } from "./toolSummary";
import { buildPolicyLink, policyHref } from "./policyLink";
import type { DomainIndex } from "./domainNav";
import { ChartCard, ChartKindSwitch, type ChartViewKind } from "../../app/ChartCard";
import { pieAvailability } from "../../app/chartSpec";
import { useAuth } from "../../app/auth";
import {
  appendChat,
  appendHistory,
  conversationStorageKey,
  newConversation,
  parseStoredConversations,
  renameFromQuestion,
  serializeConversations,
  toConversationShell,
  type Conversation,
} from "../../app/conversations";
import type {
  AnalysisResultView,
  AskResultView,
  ChartSpec,
  KpiItem,
  ResultEvidence,
  ToolSummary,
  WorkPackage,
} from "../../app/contracts";
import { workCardFor } from "../../app/chartSpec";
import {
  buildChangeHintBody,
  buildResultBlocks,
  normalizeMetricVersions,
  pickLatestRun,
  restoreResultBlocks,
  type ResultBlock,
  type RunEnvelope,
} from "../../app/resultPackage";
import { humanizeTool } from "../../app/toolHumanize";
import { StatusPanel } from "../../app/StatusPanel";
import { MarkdownText } from "../../app/MarkdownText";
import {
  METRIC_ZH,
  parseDeduceLines,
  parseSixSections,
} from "./sixSections";

const API = "";

// 显示层中文名：列名与维度值（目录接口提供指标名，此处只做展示映射）
const COL_LABEL: Record<string, string> = {
  metric_id: "指标",
  value_cents: "金额",
  value_display: "金额（元）",
  event_count: "事件数",
  delta_cents: "变动",
  period: "期间",
  share_pct: "变动占比",
  channel: "渠道",
  region: "地区",
  branch: "分公司",
  store: "门店",
  sku: "商品",
  location: "仓库",
  supplier: "供应商",
  customer: "客户",
};
// 计数型指标（2026-10-24）：存个数不是分，KPI/明细不得 ÷100 当金额
const COUNT_UNITS: Record<string, string> = { M04: "单", M05: "人" };
const DIM_VALUE_REVERSE: Record<string, string> = {
  线上: "online",
  线下: "offline",
};

// 指标编号 → 中文名已移至 sixSections.ts（解析器兜底替换与渲染共用）

/** 明细列：去掉外对齐附带的 Mxx 冗余列（指标值已由"指标/金额"两列承载）。 */
function detailCols(row0: Record<string, unknown>): string[] {
  return Object.keys(row0).filter((k) => !/^M\d{2}$/.test(k));
}

/** KPI/明细数值展示：计数型指标（订单数/客户数）原值+单位，金额分→元。 */
function kpiDisplay(metricId: string, cents: number): string {
  if (COUNT_UNITS[metricId]) {
    return `${cents.toLocaleString("zh-CN")}${COUNT_UNITS[metricId]}`;
  }
  return `${(cents / 100).toLocaleString("zh-CN", { minimumFractionDigits: 2 })} 元`;
}

const DIM_VALUE_LABEL: Record<string, string> = {
  online: "线上",
  offline: "线下",
  "CN-ALL": "全国",
  "CN-EAST": "华东",
  "CN-WEST": "华西",
  "CN-SOUTH": "华南",
  "CN-NORTH": "华北",
};

// P6-D/P7-E：空应答/失败的明确提示 —— 单一真源在 analysisNotice.ts（fail-loud 映射）。
import { EMPTY_ANSWER_NOTICE, answerNotice } from "./analysisNotice";

export { EMPTY_ANSWER_NOTICE };

/** 归因意图检测："为什么下降/上升/什么原因/主要是哪个渠道/地区"等。 */
export function isAttributionQuestion(q: string): boolean {
  return /为什么|什么原因|原因|归因|下降|上升|下滑|增长|哪个渠道|哪个地区|哪些渠道|哪些地区|主要差/.test(
    q || ""
  );
}

/** 上期窗口：同期同长度前移（2026-02-01~03-01 → 2026-01-01~02-01）。 */
function prevWindow(start: string, end: string): { s: string; e: string } {
  const d = (iso: string, days: number) => {
    const dt = new Date(iso);
    dt.setDate(dt.getDate() + days);
    return dt.toISOString().slice(0, 10);
  };
  const len = Math.max(
    1,
    Math.round((new Date(end).getTime() - new Date(start).getTime()) / 86400000)
  );
  return { s: d(start, -len), e: start };
}

function prevWindowZh(start: string, end: string): string {
  return `${prevWindow(start, end).s.slice(0, 7)} ~ ${prevWindow(start, end).e.slice(0, 7)}`;
}

/** 确定性归因管道：当期+上期 × 总额/渠道/地区，6 个受控查询并行，组装归因卡。 */
async function fetchQuery(
  csrf: string,
  body: Record<string, unknown>,
  signal?: AbortSignal
): Promise<{
  totals: Record<string, number>;
  metricIds: string[];
  rows: Record<string, unknown>[];
  status: string;
  sql: string;
} | null> {
  try {
    const r = await fetch(`${API}/api/analysis/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      credentials: "include",
      signal,
      body: JSON.stringify(body),
    });
    if (!r.ok) return null;
    const d = (await r.json()) as {
      status?: string;
      totals?: Record<string, number>;
      metric_ids?: string[];
      table_rows?: Record<string, unknown>[];
      sql?: string | null;
    };
    if (d.status !== "completed" || !d.totals) return null;
    return {
      totals: d.totals,
      metricIds: d.metric_ids || Object.keys(d.totals),
      rows: (d.table_rows as Record<string, unknown>[]) || [],
      status: d.status,
      sql: d.sql || "",
    };
  } catch {
    return null;
  }
}

async function runAttribution(
  csrf: string,
  metricsStr: string,
  start: string,
  end: string
): Promise<{
  kpis: { metric_id: string; cents: number }[];
  charts: { title: string; chart: ChartSpec }[];
  tableRows: Record<string, unknown>[];
  sqls: string[];
} | null> {
  const metricIds = metricsStr.split(",").map((x) => x.trim()).filter(Boolean);
  if (!metricIds.length) return null;
  const pw = prevWindow(start, end);
  const mk = (p: { s: string; e: string }, groupBy?: string[]) => ({
    metric_ids: metricIds,
    period: { start: p.s, end: p.e, tz: "Asia/Shanghai" },
    claims: [],
    ...(groupBy ? { group_by: groupBy } : {}),
  });
  const [cur, prev, curCh, prevCh, curRg, prevRg] = await Promise.all([
    fetchQuery(csrf, mk({ s: start, e: end })),
    fetchQuery(csrf, mk(pw)),
    fetchQuery(csrf, mk({ s: start, e: end }, ["channel"])),
    fetchQuery(csrf, mk(pw, ["channel"])),
    fetchQuery(csrf, mk({ s: start, e: end }, ["region"])),
    fetchQuery(csrf, mk(pw, ["region"])),
  ]);
  if (!cur) return null; // 当期都没查到 → 不出归因卡，保留 ask 结果

  const name = (id: string) => METRIC_ZH[id] || id;
  const yuan = (c: number) => (c / 100).toLocaleString("zh-CN", { minimumFractionDigits: 2 });

  // KPI：当期各指标
  const kpis = metricIds
    .filter((id) => cur?.totals[id] != null)
    .map((id) => ({ metric_id: id, cents: cur!.totals[id] }));

  const charts: { title: string; chart: ChartSpec }[] = [];

  // 图1：两期总额对比（每指标一系列）
  if (prev) {
    charts.push({
      title: "期间对比",
      chart: {
        type: "bar",
        categories: metricIds.map(name),
        series: [
          { name: prevWindowZh(start, end), data: metricIds.map((id) => (prev.totals[id] || 0) / 100) },
          { name: "当期", data: metricIds.map((id) => (cur.totals[id] || 0) / 100) },
        ],
        unit: "yuan",
      },
    });
  }

  // 图2/图3：渠道、地区两期贡献（维度值中文）
  // HTTP table_rows 每行按 Mxx 键携带各指标值；系列取"当期−上期"变动（归因核心）
  const dimSeries = (
    label: string,
    curRows: Record<string, unknown>[] | undefined,
    prevRows: Record<string, unknown>[] | undefined,
    dimKey: string
  ) => {
    if (!curRows?.length) return null;
    const keys = [...new Set(curRows.map((r) => String(r[dimKey])))];
    const getVals = (
      rows: Record<string, unknown>[] | undefined
    ): Map<string, Record<string, number>> => {
      const m = new Map<string, Record<string, number>>();
      for (const r of rows || []) {
        const k = String(r[dimKey]);
        const vals: Record<string, number> = {};
        for (const [kk, vv] of Object.entries(r)) {
          if (/^M\d{2}$/.test(kk)) vals[kk] = Number(vv) || 0;
        }
        m.set(k, vals);
      }
      return m;
    };
    const curMap = getVals(curRows);
    const prevMap = getVals(prevRows);
    const hasPrev = !!prevRows && prevRows.length > 0;
    return {
      title: hasPrev ? `${label}贡献（两期·变动）` : `${label}贡献（当期）`,
      chart: {
        type: "bar",
        categories: keys.map((k) => DIM_VALUE_LABEL[k] || k),
        series: metricIds.map((id) => ({
          name: METRIC_ZH[id] || id,
          data: keys.map((k) => {
            const cv = curMap.get(k)?.[id] ?? 0;
            const pv = hasPrev ? prevMap.get(k)?.[id] ?? 0 : 0;
            return (cv - pv) / 100;
          }),
        })),
        unit: "yuan",
      },
    };
  };
  const chChart = dimSeries("渠道", curCh?.rows, prevCh?.rows, "channel");
  if (chChart) charts.push(chChart);
  const rgChart = dimSeries("地区", curRg?.rows, prevRg?.rows, "region");
  if (rgChart) charts.push(rgChart);

  // 明细：渠道行（含变动列）。HTTP table_rows 每行 = (维度×指标) 一条事实，
  // 上期必须按「渠道|指标」复合键对齐，只按渠道键会让跨指标互相覆盖。
  // share_pct = 该行变动 / 该指标总变动（Adtributor 式贡献占比，P2-8）
  const tableRows: Record<string, unknown>[] = [];
  if (curCh?.rows.length) {
    const pmap = new Map(
      (prevCh?.rows || []).map((r) => [
        `${r.channel}|${r.metric_id}`,
        Number(r.value_cents ?? 0),
      ])
    );
    // 先算各指标总变动（分母）
    const deltaSum = new Map<string, number>();
    for (const r of curCh.rows) {
      const key = `${r.channel}|${r.metric_id}`;
      const prevV = pmap.get(key) || 0;
      const d = Number(r.value_cents ?? 0) - prevV;
      deltaSum.set(String(r.metric_id), (deltaSum.get(String(r.metric_id)) || 0) + d);
    }
    for (const r of curCh.rows) {
      const ch = String(r.channel);
      const mid = String(r.metric_id);
      const curV = Number(r.value_cents ?? 0);
      const prevV = pmap.get(`${ch}|${mid}`) || 0;
      const delta = curV - prevV;
      const denom = deltaSum.get(mid) || 0;
      tableRows.push({
        channel: ch,
        metric_id: mid,
        value_cents: curV,
        delta_cents: delta,
        share_pct: denom !== 0 ? Math.round((delta / denom) * 1000) / 10 : null,
      });
    }
  }

  return {
    kpis,
    charts,
    tableRows: tableRows.length
      ? tableRows
      : kpis.map((k) => ({ metric_id: k.metric_id, value_cents: k.cents })),
    // 技术核对区：6 个受控查询各自真实执行的 SQL（去空）
    sqls: [cur, prev, curCh, prevCh, curRg, prevRg]
      .map((q) => q?.sql || "")
      .filter(Boolean),
  };
}

/** 从 Agent 提问的工具轨迹中提取真实查询结果（最后一次成功的 query_metrics）。
 *  摘要可能被后端截断导致 JSON.parse 失败 → 正则回退提取（同 toolHumanize 策略）。 */
function parseAgentResult(
  tools: { tool: string | null; status: string | null; summary: string }[]
): {
  totals: Record<string, number>;
  metricIds: string[];
  period: { start?: string; end?: string } | null;
  rows: Record<string, unknown>[];
} | null {
  for (let i = tools.length - 1; i >= 0; i--) {
    const t = tools[i];
    if (t.tool !== "query_metrics" || t.status !== "ok") continue;
    const facts = parseToolSummary(t.summary);
    if (!facts) continue;
    if (facts.status !== "completed") continue;
    if (!facts.metricIds.length || !Object.keys(facts.totals).length) continue;
    return {
      totals: facts.totals,
      metricIds: facts.metricIds,
      period: facts.period,
      rows: facts.rows,
    };
  }
  return null;
}

/** "2026-02-01" → "2月"；期间键统一到月份。 */
function monthZh(iso?: string): string {
  const m = /(\d{4})-(\d{2})/.exec(iso || "");
  return m ? `${Number(m[2])}月` : (iso || "—").slice(0, 7);
}

/** 维度键中文名（图表标题/轴用）。 */
const DIM_KEY_LABEL: Record<string, string> = {
  channel: "渠道",
  region: "地区",
  branch: "分公司",
  store: "门店",
  location: "仓库",
  sku: "商品",
};

/** 一次无维度查询的归一化记录（期间 + 总额 + 指标集）。 */
type Q = {
  period: { start?: string; end?: string } | null;
  totals: Record<string, number>;
  metricIds: string[];
  rows: Record<string, unknown>[];
  sql: string;
};

/** 工具摘要中提取真实执行 SQL：JSON 可解析直接取，截断时正则回退（sql 在投影末尾）。 */
const extractSql = extractSqlFrom;

/**
 * 从一次提问的全部工具轨迹组装"叙事图表组"（对话驱动画布）：
 * - 多个无维度查询（模型查了多期）→ 期间对比图（每指标一系列，单位元）
 * - 带维度查询（渠道/地区分组）→ 维度贡献图 + 该分组的明细行
 * - KPI 取最后一次总额查询；截断摘要走正则回退
 */
function buildAgentCharts(
  tools: { tool: string | null; status: string | null; summary: string }[],
  metricNames: Record<string, string>
): {
  kpis: { metric_id: string; cents: number }[];
  charts: { title: string; chart: ChartSpec }[];
  tableRows: Record<string, unknown>[];
  metricIds: string[];
  period: { start?: string; end?: string } | null;
  flatQs: Q[];
  sqls: string[];
} {
  const qs: Q[] = [];
  for (const t of tools) {
    if (t.tool !== "query_metrics" || t.status !== "ok") continue;
    // 摘要要么是合法 JSON，要么是半截 JSON —— 两种都能解出事实。
    // 关键：期间必须一起解出来，否则归因管道不知道当期是哪一段，
    // 归因卡永远不出现（这正是 2026-11-08 的那个静默故障）。
    const facts = parseToolSummary(t.summary);
    if (!facts) continue;
    if (facts.status !== "completed") continue;
    if (!facts.metricIds.length) continue;
    if (!Object.keys(facts.totals).length) continue;
    qs.push({
      totals: facts.totals,
      metricIds: facts.metricIds,
      period: facts.period,
      rows: facts.rows,
      sql: facts.sql,
    });
  }
  if (!qs.length) {
    return { kpis: [], charts: [], tableRows: [], metricIds: [], period: null, flatQs: [], sqls: [] };
  }

  // 金额查询优先：模型可能以空期间探边（2024/2025 同期无数据）收尾，
  // KPI/明细必须取"有非零金额"的查询，而不是字面上的最后一次
  const hasMoney = (q: Q) => q.metricIds.some((id) => (q.totals[id] ?? 0) !== 0);
  const moneyQs = qs.filter(hasMoney);
  const lastMoney = moneyQs[moneyQs.length - 1] || qs[qs.length - 1];
  const flat = qs.filter((q) => !q.rows.length);
  const grouped = qs.filter((q) => q.rows.length);

  // KPI：最后一个有金额的查询
  const kpis = lastMoney.metricIds
    .filter((id) => lastMoney.totals[id] != null)
    .map((id) => ({ metric_id: id, cents: lastMoney.totals[id] }));

  const charts: { title: string; chart: ChartSpec }[] = [];

  // 期间对比：≥2 个"有金额"的不同期间的无维度查询
  // 同期间多次查询（先查 M01 再查 M04/M06）按指标合并，不互相覆盖
  const byPeriod = new Map<string, Q>();
  for (const q of moneyQs) {
    if (q.rows.length) continue;
    const key = (q.period?.start || "").slice(0, 7);
    if (!key) continue;
    const old = byPeriod.get(key);
    if (!old) {
      byPeriod.set(key, q);
    } else {
      const mergedIds = [...new Set([...old.metricIds, ...q.metricIds])];
      byPeriod.set(key, {
        ...old,
        totals: { ...old.totals, ...q.totals },
        metricIds: mergedIds,
        period: q.period?.start ? q.period : old.period,
      });
    }
  }
  if (byPeriod.size >= 2) {
    const periods = [...byPeriod.keys()].sort();
    const common = lastMoney.metricIds.filter((id) =>
      periods.every((p) => byPeriod.get(p)!.totals[id] != null)
    );
    charts.push({
      title: "期间对比",
      chart: {
        type: "bar",
        categories: periods.map(monthZh),
        series: common.map((id) => ({
          name: metricNames[id] || id,
          data: periods.map((p) => (byPeriod.get(p)!.totals[id] || 0) / 100),
        })),
        unit: "yuan",
      },
    });
  }

  // 维度贡献：最后一个"行里带金额"的分组查询（事件数-only 的分组不算）
  const dimKeyOf = (q: Q) =>
    Object.keys(q.rows[0] || {}).find((k) => DIM_KEY_LABEL[k] && k !== "event_count");
  const gMoney = [...grouped]
    .reverse()
    .find((q) => {
      const dk = dimKeyOf(q);
      return dk && q.rows.some((r) => q.metricIds.some((id) => r[id] != null));
    });
  if (gMoney) {
    const dimKey = dimKeyOf(gMoney)!;
    const cats = gMoney.rows.map((r) => DIM_VALUE_LABEL[String(r[dimKey])] || String(r[dimKey]));
    charts.push({
      title: `${DIM_KEY_LABEL[dimKey]}对比`,
      chart: {
        type: "bar",
        categories: cats,
        series: gMoney.metricIds
          .filter((id) => gMoney.rows.some((r) => r[id] != null))
          .map((id) => ({
            name: metricNames[id] || id,
            data: gMoney.rows.map((r) => Number(r[id] || 0) / 100),
          })),
        unit: "yuan",
      },
    });
  }

  // 明细行归一化：分组行 → {维度, metric_id, value_cents}（每指标一行），
  // detailCols 会滤掉 Mxx 原始列，直接吐分组行会只剩"事件数"
  let tableRows: Record<string, unknown>[] = [];
  if (gMoney) {
    const dk = dimKeyOf(gMoney)!;
    for (const r of gMoney.rows) {
      for (const id of gMoney.metricIds) {
        if (r[id] == null) continue;
        tableRows.push({ [dk]: r[dk], metric_id: id, value_cents: Number(r[id]) });
      }
    }
  }
  if (!tableRows.length) {
    // 期间明细：每个"有金额"期间 × 每指标一行（期间列中文），1月/2月都展示
    // （旧行为只显示末期一条，且期间列裸 ISO 日期）
    const periods = [...byPeriod.keys()].sort();
    for (const p of periods) {
      const q = byPeriod.get(p)!;
      for (const id of q.metricIds) {
        const v = q.totals[id];
        if (v == null) continue;
        tableRows.push({ period: monthZh(p), metric_id: id, value_cents: v });
      }
    }
  }
  if (!tableRows.length) {
    tableRows = lastMoney.metricIds
      .filter((id) => lastMoney.totals[id] != null)
      .map((id) => ({
        period: monthZh(lastMoney.period?.start || ""),
        metric_id: id,
        value_cents: lastMoney.totals[id],
      }));
  }

  return {
    kpis,
    charts,
    tableRows,
    metricIds: lastMoney.metricIds,
    period: lastMoney.period,
    flatQs: moneyQs, // 归因管道选期用：只看有金额的查询
    // 技术核对区：本卡全部受控查询真实执行的 SQL（去重去空）
    sqls: [...new Set(qs.map((q) => q.sql).filter(Boolean))],
  };
}

function loadConversations(user: string): Conversation[] {
  // 本地只存会话元数据：旧整包格式也只取元数据，旧答案不复活（M0-P01）。
  try {
    const convs = parseStoredConversations(
      localStorage.getItem(conversationStorageKey(user))
    ).map((meta) => {
      // C05：旧历史恢复过 restoreResultBlocks 闸门 —— 依赖（run_id/结果证据/
      // 口径版本）不全即 fail-closed，只回空壳，不恢复敏感内容（SQL/明细/单据）。
      const restored = restoreResultBlocks(meta);
      const shell = toConversationShell(meta);
      return restored.ok ? shell : { ...shell, history: [], chat: [] };
    });
    return convs.length ? convs : [newConversation()];
  } catch {
    /* 损坏/不可用的本地存储静默回退到新会话 */
    return [newConversation()];
  }
}

function hintTone(state: string): BadgeTone {
  if (state === "hit") return "hit";
  if (state === "not_applicable") return "warn";
  return "neutral";
}

function hintLabel(state: string): string {
  if (state === "hit") return "触发提示";
  if (state === "not_hit") return "未达阈值";
  if (state === "not_applicable") return "不适用（口径不可比）";
  return state;
}

async function runQuery(
  csrf: string,
  metricIds: string[],
  start: string,
  end: string,
  signal?: AbortSignal,
  groupBy: string[] = [],
  filters: { field: string; op: string; value: unknown }[] = []
) {
  const r = await fetch(`${API}/api/analysis/query`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
    },
    credentials: "include",
    signal,
    body: JSON.stringify({
      metric_ids: metricIds,
      period: { start, end, tz: "Asia/Shanghai" },
      claims: [],
      group_by: groupBy,
      filters,
    }),
  });
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw new Error(body?.error?.message || `查询失败 (${r.status})`);
  }
  return r.json();
}

// —— M2 O01：可比对账与营销专题展示（差异与不可比原因；事实/推断/建议分开标）——
// 贡献只作统计解释；未知差额只标待核查，不编原因。

export interface ReconLineView {
  metric_id: string;
  scope: string;
  primary: number | null;
  reference: number | null;
  delta_cents: number | null;
  state: string;
  rule_id?: string;
  rule_note?: string;
}

export interface ReconReportViewData {
  comparable: boolean;
  delta_cents: number | null;
  reasons: string[];
  lines: ReconLineView[];
  explained: {
    metric_id: string;
    scope: string;
    delta_cents: number;
    rule_id: string;
    rule_note: string;
  }[];
  unexplained: { metric_id: string; scope: string; delta_cents: number; reason: string }[];
  contributions: {
    kind: string;
    note: string;
    by_scope: { scope: string; delta_cents: number; share: number | null }[];
  };
  limitations: string[];
  level: string;
}

const RECON_STATE_LABELS: Record<string, string> = {
  zero: "零差额",
  missing: "缺失（≠0，不补零）",
  explained: "已解释",
  unexplained: "未知差额",
};

function ReconTag({ tag }: { tag: "fact" | "inference" | "suggestion" }) {
  const label = tag === "fact" ? "事实" : tag === "inference" ? "推断" : "建议";
  return <b style={{ marginRight: 4 }}>[{label}]</b>;
}

export function ReconReportView({ report }: { report: ReconReportViewData }) {
  return (
    <div style={{ marginTop: 8 }}>
      <p style={{ margin: "4px 0", fontSize: 13.5 }}>
        <b>{report.comparable ? "可比" : "不可比"}</b>
        {report.comparable && report.delta_cents !== null
          ? `：净差 ${report.delta_cents} 分（主侧 − 参考对照，整数分）`
          : " —— 不给净差"}
        {" "}｜ 对账级别：{report.level}
      </p>
      {report.reasons.map((r, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13.5 }}>
          · {r}
        </p>
      ))}
      {report.lines.map((l, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · [{RECON_STATE_LABELS[l.state] || l.state}] {l.metric_id}（{l.scope}）：
          主侧 {l.primary ?? "—"} / 参考 {l.reference ?? "—"} / 差 {l.delta_cents ?? "—"} 分
          {l.rule_id ? `（规则 ${l.rule_id}）` : ""}
        </p>
      ))}
      {report.explained.map((e, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="fact" />
          已解释差额 {e.delta_cents} 分（{e.metric_id}/{e.scope}）：{e.rule_note || e.rule_id}
        </p>
      ))}
      {report.unexplained.map((u, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="inference" />
          未知差额 {u.delta_cents} 分（{u.metric_id}/{u.scope}）：{u.reason}
        </p>
      ))}
      <p className="hint" style={{ margin: "4px 0" }}>
        · <ReconTag tag="fact" />
        {report.contributions.note}
      </p>
      {report.contributions.by_scope.map((c, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="fact" />
          统计贡献 {c.scope}：{c.delta_cents} 分
        </p>
      ))}
      {report.limitations.map((x, i) => (
        <p key={i} className="hint" style={{ margin: "4px 0" }}>
          · {x}
        </p>
      ))}
    </div>
  );
}

export function ReconciliationPanel({
  csrf,
  metricIds,
  start,
  end,
}: {
  csrf: string;
  metricIds?: string[];
  start?: string;
  end?: string;
}) {
  const [refJson, setRefJson] = useState("");
  const [report, setReport] = useState<ReconReportViewData | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const reference = JSON.parse(refJson || "{}");
      const res = await fetch(`${API}/api/analysis/reconciliation`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        credentials: "include",
        body: JSON.stringify({
          metric_ids: metricIds && metricIds.length ? metricIds : ["M03"],
          period: { start: start || "2026-02-01", end: end || "2026-03-01" },
          reference,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setReport(null);
        setError(data?.error?.message || "对账失败");
      } else {
        setReport(data as ReconReportViewData);
      }
    } catch {
      setReport(null);
      setError("参考对照 JSON 无效或服务不可用");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h5>经营对账（独立权威对照）</h5>
      <p className="hint" style={{ margin: "4px 0" }}>
        参考报表 JSON 需含 source/period/scope/version/unit/batch/access_scopes/lines
        （来源·期间·范围·口径版本·单位·批次·权限）；期间或口径不同只给不可比原因，不给净差。
      </p>
      <textarea
        value={refJson}
        onChange={(e) => setRefJson(e.target.value)}
        rows={4}
        style={{ width: "100%", fontFamily: "monospace", fontSize: 12 }}
        placeholder='{"source":"营销月报","period":{"start":"2026-02-01","end":"2026-03-01"},"scope":"全渠道","version":"2.0.0","unit":"cent","batch":"…","access_scopes":["CN-ALL"],"lines":[{"metric_id":"M03","version":"2.0.0","value":7100}]}'
      />
      <button type="button" disabled={busy} onClick={run} style={{ marginTop: 6 }}>
        {busy ? "对账中…" : "运行对账"}
      </button>
      {error ? (
        <p style={{ margin: "6px 0", fontSize: 13, color: "#b33" }}>{error}</p>
      ) : null}
      {report ? <ReconReportView report={report} /> : null}
    </div>
  );
}

export function AnalysisPage() {
  const { me, loginDemo } = useAuth();
  const csrf = me?.csrf_token || "";
  const user = me?.user_id || "";
  // 服务端要求 run_analysis 能力；无能力时诚实禁用而不是点了报错
  const canAnalyze = !!me?.capabilities?.includes("run_analysis");
  const [start, setStart] = useState("2026-02-01");
  const [end, setEnd] = useState("2026-03-01");
  const [metrics, setMetrics] = useState("M01,M02,M03");
  const [view, setView] = useState<
    (AnalysisResultView & {
      totals?: Record<string, number>;
      _fromAgent?: boolean;
      charts?: { title: string; chart: ChartSpec }[];
      /** 模型六段式回答原文（交付包 V1.1），前端解析为①~⑥区块 */
      answerText?: string;
      /** 本卡全部受控查询真实执行的 SQL（技术核对区） */
      sqls?: string[];
    }) | null
  >(null);
  // 对话驱动画布：历史提问卡（最新一张即当前 view，渲染时跳过避免重复）。
  // 每张卡带条件快照——点柱图下钻/切期间会把当前 view 换成查询结果，
  // "回到此卡"按快照还原六段回答卡与查询条件（点了回得去）
  const [agentCards, setAgentCards] = useState<
    {
      id: string;
      question: string;
      metrics: string;
      start: string;
      end: string;
      card: AnalysisResultView & {
        totals?: Record<string, number>;
        charts?: { title: string; chart: ChartSpec }[];
        answerText?: string;
        sqls?: string[];
      };
    }[]
  >([]);
  // 竞态防线（T15）：ask 与 query 各自独立序号 + AbortController；
  // 晚到响应按序号丢弃。resultModel.acceptResult 为同一契约的纯函数实现（单测覆盖），
  // 待后端返回 run_id 后由此接管状态收敛。
  const askSeqRef = useRef(0);
  const askAbortRef = useRef<AbortController | null>(null);
  const querySeqRef = useRef(0);
  const queryAbortRef = useRef<AbortController | null>(null);
  // C05：跨提问/查询流程的统一发起顺序 —— pickLatestRun 按它选最新 run，
  // 晚到的旧响应不得覆盖新结果（纯函数单测见 resultPackage.test.ts）。
  const runOrderRef = useRef(0);
  const runAcceptRef = useRef<RunEnvelope<unknown> | null>(null);
  const acceptRun = useCallback(
    (runId: string, seq: number, result: unknown): boolean => {
      const incoming: RunEnvelope<unknown> = { run_id: runId, seq, result };
      const accepted = pickLatestRun(runAcceptRef.current, incoming);
      runAcceptRef.current = accepted;
      return accepted === incoming;
    },
    []
  );
  // 结果叙事屏（图01/计划§3）：受控查询默认收起；反馈/依据条状态
  // 下钻条件状态：分组按钮行已移除，分组经自然语言提问/归因管道；
  // 仅线上筛选由点渠道柱触发，跨查询保留
  const [drillOnline, setDrillOnline] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  // 图表类型切换（柱/折/表），按图表标题记忆
  // 类型随 ChartViewKind 扩展（含 pie）；仅为类型口径，不改运行时语义
  const [chartKinds, setChartKinds] = useState<Record<string, ChartViewKind>>({});

  const [fbOpen, setFbOpen] = useState(false);
  const [fbText, setFbText] = useState("");
  const [fbMsg, setFbMsg] = useState("");
  // 指标中文名（来自 /api/analysis/catalog）
  const [metricNames, setMetricNames] = useState<Record<string, string>>({});
  const [metricOptions, setMetricOptions] = useState<{ metric_id: string; name: string }[]>([]);
  // T41: 主题域索引（先划域再问数）
  const [domainIndex, setDomainIndex] = useState<DomainIndex | null>(null);
  // few-shot 例库（自学习飞轮）：成功提问自动积累，相似问题作规划参考
  const [fewshot, setFewshot] = useState<
    { question: string; spec: Record<string, unknown>; hit_count: number }[]
  >([]);
  const [fewshotOpen, setFewshotOpen] = useState(false);
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await fetch(`${API}/api/analysis/catalog`, { credentials: "include" });
        if (!r.ok) return;
        const body = (await r.json()) as { metrics?: { metric_id: string; name: string }[] };
        if (alive && body.metrics) {
          setMetricNames(
            Object.fromEntries(body.metrics.map((m) => [m.metric_id, m.name]))
          );
          setMetricOptions(body.metrics);
        }
      } catch {
        /* 目录不可用时不阻塞主流程，显示原始编号 */
      }
      // T41: 主题域索引 —— 先划域再问数的目录视图
      try {
        const r = await fetch(`${API}/api/analysis/semantic/domains`, { credentials: "include" });
        if (!r.ok) return;
        const d = (await r.json()) as DomainIndex;
        if (alive && d && Array.isArray(d.domains)) setDomainIndex(d);
      } catch {
        /* 域索引不可用不阻塞主流程 */
      }
      try {
        const r = await fetch(`${API}/api/analysis/fewshot`, { credentials: "include" });
        if (!r.ok) return;
        const d = (await r.json()) as { examples?: { question: string; spec: Record<string, unknown>; hit_count: number }[] };
        if (alive && d.examples) setFewshot(d.examples);
      } catch {
        /* 例库不可用不阻塞主流程 */
      }
    })();
    return () => {
      alive = false;
    };
  }, []);
  const [prev, setPrev] = useState<{
    start: string;
    end: string;
    totals: Record<string, number>;
    // C05：基期事实 —— change-hint 请求要带 base 期的口径版本/单位
    metric_versions?: Record<string, string>;
    units?: Record<string, string>;
  } | null>(null);
  // 业务推演开关（交付包 V1.1 规则7）：个人偏好 deduction_enabled，默认开；
  // 关闭时后端 prompt 整块移除推演指令，前端同步隐藏④区块（双保险）
  const [deductionOn, setDeductionOn] = useState(true);
  const [deductionRev, setDeductionRev] = useState<number | null>(null);
  // **修订号必须用 ref 读，不能读 state。**
  //
  // 偏好保存用乐观并发（expected_revision），后端会拒掉过期的修订号。
  // 原来从 state 读，而 state 只在响应回来后才更新 —— 于是
  // 「上一次保存还在飞的时候再点一次」会带着旧修订号发出去，
  // 后端回 409，前端 catch 里回滚，复选框又变回未勾选。
  //
  // 实测（Playwright probe-dedoff）：
  //   POST /api/preferences 200 OK
  //   POST /api/preferences 409 Conflict   ← 同一个浏览器，紧接着
  // 最后一次断言「恢复开启」就失败了。
  //
  // 修法：修订号存 ref（永远是最新的），保存串行化（后一次等前一次）。
  const deductionRevRef = useRef<number | null>(null);
  // C05 结果包：KPI/图/差值/证据块（纯函数构建，所有块共享同一 run_id）。
  // 混合单位不混单轴、跨版本不出裸差值、undefined 显示 — 都在块层定死，
  // 页面只从结构化契约渲染。
  const runBlocks = useMemo<ResultBlock[]>(() => {
    if (!view) return [];
    const evidence =
      (view as unknown as { result_evidence?: ResultEvidence }).result_evidence ??
      null;
    const versions = normalizeMetricVersions(view.metric_versions);
    const unitOf = (id: string): string =>
      evidence?.units?.[id] || (COUNT_UNITS[id] ? "count" : "cent");
    const kpis = (view.kpis || []).map((k) => {
      const value = (k as { value_cents?: number | null }).value_cents ?? null;
      return {
        metric_id: k.metric_id,
        label: metricNames[k.metric_id] || k.label || k.metric_id,
        value,
        unit: unitOf(k.metric_id),
        unit_label: COUNT_UNITS[k.metric_id],
      };
    });
    // 单轴图 = 各指标值共用一条数值轴的回退指标图；系列按单位分组，
    // 是否允许单轴由 buildResultBlocks 判（混合单位一律拒绝）。
    const unitSet = [...new Set(kpis.map((k) => k.unit))];
    const series = kpis.length
      ? unitSet.map((u) => ({
          name: u === "cent" ? "金额" : "数量",
          unit: u,
          data: kpis.map((k) => (k.unit === u ? (k.value ?? null) : null)),
        }))
      : [];
    const hint = view.change_hint;
    const hintCompat =
      (hint &&
        (hint as unknown as {
          comparability?: { same_metric_version?: boolean; ready?: boolean };
        }).comparability) ||
      null;
    const workPkg = (view as unknown as { work_package?: WorkPackage })
      .work_package ?? null;
    const wpChart = workPkg?.chart ?? null;
    return buildResultBlocks({
      run_id:
        (view as unknown as { result_id?: string }).result_id ||
        view.kpis?.[0]?.result_id ||
        "res-local",
      kpis,
      // V03：图表优先用 WorkPackage 的真实序列（趋势按月真实拆分、缺失留 null）；
      // 没有真实序列才退回 KPI 回退图 —— 任何情况下都不补假点假图。
      categories: wpChart?.categories?.length
        ? wpChart.categories
        : kpis.map((k) => k.label),
      series: wpChart?.series?.length
        ? wpChart.series.map((s) => ({
            name: s.name,
            unit: s.unit,
            data: s.data.map((v) => v ?? null),
          }))
        : series,
      metric_versions: versions,
      change: hint
        ? {
            base_cents: hint.base_cents,
            current_cents: hint.current_cents,
            base_version: prev?.metric_versions?.[hint.metric || ""] || "",
            current_version: versions[hint.metric || ""] || "",
            comparability: hintCompat,
          }
        : null,
      evidence,
    });
  }, [view, metricNames, prev]);
  // V03：按 WorkPackage.kind 选卡 —— 澄清/不支持不出图（无假图假数字），
  // 趋势/比较用后端真实序列；KPI/表/趋势/比较卡共享同一 run_id。
  // 空态（view=null）下必须可选链：整页首屏渲染不能被 work_package 拖崩
  const workPkg = (view as unknown as { work_package?: WorkPackage } | null)
    ?.work_package ?? null;
  const workCard = workPkg ? workCardFor(workPkg.kind) : "kpi";
  const kpiBlock = runBlocks.find((b) => b.kind === "kpi");
  const chartBlock =
    workCard === "notice" ? undefined : runBlocks.find((b) => b.kind === "chart");
  const deltaBlock = runBlocks.find((b) => b.kind === "delta");
  /** C05：缺失/未加工值显示 —（块层已定死），不是 0、不是 NaN。 */
  const kpiDisplayOf = (metricId: string): string => {
    const item =
      kpiBlock && kpiBlock.kind === "kpi"
        ? kpiBlock.items.find((i) => i.metric_id === metricId)
        : undefined;
    return item ? item.display : "—";
  };
  const deductionSavingRef = useRef<Promise<void> | null>(null);
  useEffect(() => {
    let alive = true;
    (async () => {
      if (!csrf) return;
      try {
        const r = await fetch(`${API}/api/preferences`, { credentials: "include" });
        if (!r.ok) return;
        const d = (await r.json()) as {
          preferences?: Record<string, string>;
          revision?: number;
        };
        if (!alive) return;
        if (typeof d.revision === "number") {
          setDeductionRev(d.revision);
          deductionRevRef.current = d.revision;
        }
        if (d.preferences?.deduction_enabled != null) {
          setDeductionOn(d.preferences.deduction_enabled !== "off");
        }
      } catch {
        /* 偏好不可用不阻塞分析主流程 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [csrf]);
  const onToggleDeduction = useCallback(async () => {
    if (!csrf) return;
    // 串行化：后一次切换等前一次保存完成。
    // 没有这个闸门，两次快速点击会各发一个 POST，带同一个修订号，
    // 后端把第二个判成 409，前端回滚 —— 复选框状态和真实偏好就对不上了。
    const prev = deductionSavingRef.current;
    if (prev) await prev.catch(() => undefined);

    const next = !deductionOn;
    setDeductionOn(next); // 乐观更新，保存失败回滚
    const run = (async () => {
      try {
        const r = await fetch(`${API}/api/preferences`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          credentials: "include",
          body: JSON.stringify({
            key: "deduction_enabled",
            value: next ? "on" : "off",
            // 从 ref 读 —— 一定是上一次保存返回的最新修订号
            expected_revision: deductionRevRef.current ?? 0,
          }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(d?.error?.message || "偏好保存失败");
        if (typeof d.revision === "number") {
          setDeductionRev(d.revision);
          deductionRevRef.current = d.revision;
        }
      } catch (e) {
        setDeductionOn(!next);
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
    deductionSavingRef.current = run;
    await run;
    if (deductionSavingRef.current === run) deductionSavingRef.current = null;
  }, [csrf, deductionOn]);
  const [error, setError] = useState<string>("");
  // P6-D：上次因模型空应答未得到回答的问句 —— 提供「重试」入口
  const [retryableQ, setRetryableQ] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [question, setQuestion] = useState("2月支付金额是多少？");
  const [asking, setAsking] = useState(false);
  const [convs, setConvs] = useState<Conversation[]>(() => loadConversations(user));
  const [activeConvId, setActiveConvId] = useState<string>("");
  const active = convs.find((c) => c.id === activeConvId) || convs[0];
  // 已选指标（从 metrics 字符串派生，避免多处解析不一致）
  const selectedMetrics = metrics.split(",").map((x) => x.trim()).filter(Boolean);

  useEffect(() => {
    try {
      // 持久化走序列化器：只落会话元数据，question/answer/tools/SQL 不落盘
      localStorage.setItem(
        conversationStorageKey(user),
        serializeConversations(convs)
      );
    } catch {
      /* 存储不可用时仅丢失持久化，不影响当次会话 */
    }
  }, [convs, user]);

  const updateActive = useCallback(
    (fn: (c: Conversation) => Conversation) => {
      setConvs((cs) => {
        const targetId = activeConvId || cs[0]?.id;
        return cs.map((c) => (c.id === targetId ? fn(c) : c));
      });
    },
    [activeConvId]
  );

  const switchConversation = useCallback((id: string) => {
    setActiveConvId(id);
  }, []);

  const startNewConversation = useCallback(() => {
    setConvs((cs) => {
      const fresh = newConversation();
      setActiveConvId(fresh.id);
      return [fresh, ...cs].slice(0, 12);
    });
  }, []);

  const onAsk = useCallback(async (askQ?: string) => {
    if (!csrf) {
      setError("请先登录");
      return;
    }
    const qq = (askQ ?? question).trim() || question;
    // 计划 T15：新一轮提问中止上一轮请求；响应按序号匹配，晚到即丢弃。
    askAbortRef.current?.abort();
    const controller = new AbortController();
    askAbortRef.current = controller;
    const seq = ++askSeqRef.current;
    const runSeq = ++runOrderRef.current;
    setAsking(true);
    setError("");
    // 提问后刷新例库面板（新成功问句被收割）
    const refreshFewshot = () => {
      fetch(`${API}/api/analysis/fewshot`, { credentials: "include" })
        .then((r) => (r.ok ? r.json() : null))
        .then((d: { examples?: typeof fewshot } | null) => {
          if (d?.examples) setFewshot(d.examples);
        })
        .catch(() => {});
    };
    try {
      // 指代消解：携带最近 3 轮问答（T04 对话上下文）
      const history = active.chat
        .slice(-3)
        .map((e) => [
          { role: "user", content: e.question },
          { role: "assistant", content: e.answer },
        ])
        .flat();
      const r = await fetch(`${API}/api/analysis/ask`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        credentials: "include",
        signal: controller.signal,
        body: JSON.stringify({ question: qq, history }),
      });
      if (seq !== askSeqRef.current) return; // 旧响应晚到：丢弃
      const body = await r.json();
      if (!r.ok) {
        throw new Error(body?.error?.message || "提问失败");
      }
      const result = body as AskResultView;
      // P7-E fail-loud：任何最终答案为空都给明确提示 + 重试入口 ——
      // 带错误码用错误码提示；failed 无码也给通用失败提示；
      // 任何分支都禁止再渲染「（无回答）」空白。
      const fail = answerNotice(result);
      const emptyAnswer = !(result.answer || "").trim();
      setRetryableQ(fail.showRetry && emptyAnswer ? qq : null);
      updateActive((c) =>
        appendChat(
          renameFromQuestion(c, qq),
          {
            question: qq,
            answer: emptyAnswer ? fail.notice : result.answer || fail.notice,
            state: result.state || "",
            stub: !!result.used_stub_model,
            tools: result.tool_summaries || [],
          }
        )
      );
      refreshFewshot();
      if (emptyAnswer) return; // 无可展示结果：不组装卡片、不造空图
      // 提问驱动结果区（图01·对话驱动画布）：从全部工具查询组装叙事图表组
      // （期间对比 + 渠道/地区贡献），条件回填表单，下钻直接接续。
      if (seq === askSeqRef.current) {
        const ac = buildAgentCharts(result.tool_summaries || [], metricNames);
        if (ac.kpis.length) {
          const ids = ac.kpis.map((k) => k.metric_id);
          const totalsMap = Object.fromEntries(ac.kpis.map((k) => [k.metric_id, k.cents]));
          const agentView: AnalysisResultView & {
            totals?: Record<string, number>;
            _fromAgent?: boolean;
            charts?: { title: string; chart: ChartSpec }[];
            answerText?: string;
            sqls?: string[];
          } = {            kpis: ac.kpis.map((k) => ({
              metric_id: k.metric_id,
              label: metricNames[k.metric_id] || k.metric_id,
              value_cents: k.cents,
              value_display: kpiDisplay(k.metric_id, k.cents),
              result_id: "",
            })),
            table_rows: ac.tableRows,
            // 兼容单图渲染：无组装图时回退指标柱状
            chart: ac.charts.length
              ? (ac.charts[0].chart as unknown as Record<string, unknown>)
              : {
                  type: "bar",
                  categories: ids.map((id) => metricNames[id] || id),
                  series: [{ name: "数值（元）", data: ac.kpis.map((k) => k.cents / 100) }],
                  unit: "yuan",
                },
            charts: ac.charts,
            change_hint: null,
            evidence: {},
            display_notes: [],
            model_text_safe: [],
            requires_manual_review: false,
            contains_sql: false,
            totals: totalsMap,
            _fromAgent: true,
            // 六段式原文：卡片①~⑥区块 + 左侧气泡摘要共用
            answerText: result.answer || "",
            // 技术核对区：本卡受控查询真实执行的 SQL
            sqls: ac.sqls,
          };
          if (!acceptRun("ask-" + String(seq), runSeq, agentView)) return;
          setView(agentView);
          const cardId = `ac-${Date.now()}-${askSeqRef.current}`;
          setAgentCards((cs) =>
            [
              {
                id: cardId,
                question: qq,
                metrics: ids.join(","),
                start: ac.period?.start || start,
                end: ac.period?.end || end,
                card: agentView,
              },
              ...cs,
            ].slice(0, 6)
          );
          setMetrics(ids.join(",") || metrics);
          // 归因意图（"为什么下降/主要是哪个地区"）：确定性归因管道补全
          // 当期 = 全部查询中最新期间（模型对比时会查基期，最后一条是基期不是当期）
          // 当期 = 最窄的有非零数据期间（最具体）；全范围聚合与无数据期排除
          const span = (q: Q) =>
            new Date(q.period?.end || 0).getTime() - new Date(q.period?.start || 0).getTime();
          const nonZero = (q: Q) => Object.values(q.totals).some((v) => Number(v) !== 0);
          const latestFlat = [...ac.flatQs]
            .filter((q) => q.period?.start && nonZero(q))
            .sort((a, b) => span(a) - span(b))[0];
          if (latestFlat && isAttributionQuestion(qq)) {
            const curStart = latestFlat.period?.start || start;
            const curEnd = latestFlat.period?.end || end;
            const attrIds =
              latestFlat.metricIds.filter((id) => latestFlat.totals[id] != null).join(",") ||
              ids.join(",");
            setMetrics(attrIds);
            if (latestFlat.period?.start) setStart(latestFlat.period.start);
            if (latestFlat.period?.end) setEnd(latestFlat.period.end);
            void runAttribution(csrf, attrIds, curStart, curEnd).then((attr) => {
              if (!attr || seq !== askSeqRef.current) return;
              const attrView: AnalysisResultView & {
                totals?: Record<string, number>;
                _fromAgent?: boolean;
                charts?: { title: string; chart: ChartSpec }[];
                answerText?: string;
                sqls?: string[];
              } = {
                kpis: attr.kpis.map((k) => ({
                  metric_id: k.metric_id,
                  label: metricNames[k.metric_id] || METRIC_ZH[k.metric_id] || k.metric_id,
                  value_cents: k.cents,
                  value_display: kpiDisplay(k.metric_id, k.cents),
                  result_id: "",
                })),
                table_rows: attr.tableRows,
                chart: attr.charts[0]?.chart as unknown as Record<string, unknown>,
                charts: attr.charts,
                change_hint: null,
                evidence: {},
                display_notes: [
                  "归因分析为确定性受控查询（当期/上期 × 总额/渠道/地区），非模型生成数据。",
                ],
                model_text_safe: [],
                requires_manual_review: false,
                contains_sql: false,
                _fromAgent: true,
                // 归因卡沿用本轮模型六段式原文（①④⑤⑥来自模型，②③来自受控查询）
                answerText: result.answer || "",
                // 技术核对区：归因管道 6 个受控查询的 SQL
                sqls: attr.sqls,
              };
              if (!acceptRun("ask-" + String(seq), runSeq, attrView)) return;
              setView(attrView);
              // 同步更新本轮提问卡：还原时回到用户实际看过的归因卡
              setAgentCards((cs) =>
                cs.map((c) => (c.id === cardId ? { ...c, card: attrView } : c))
              );
            });
          }
        }
      }
    } catch (e) {
      if (seq !== askSeqRef.current) return; // 已被新一轮取代
      if (e instanceof DOMException && e.name === "AbortError") return;
      setError(String(e));
    } finally {
      if (seq === askSeqRef.current) setAsking(false);
    }
  }, [csrf, question, updateActive, metricNames, metrics]);

  const onLogin = useCallback(async () => {
    setError("");
    try {
      await loginDemo();
    } catch (e) {
      setError(String(e));
    }
  }, [loginDemo]);

  const onQuery = useCallback(async (overrides?: {
    metrics?: string;
    start?: string;
    end?: string;
    groupBy?: string[];
    online?: boolean;
    filters?: { field: string; op: string; value: unknown }[];
  }) => {
    if (!csrf) {
      setError("请先登录");
      return;
    }
    const qMetrics = overrides?.metrics ?? metrics;
    const qStart = overrides?.start ?? start;
    const qEnd = overrides?.end ?? end;
    // 下钻条件组合：仅线上筛选跨查询保留；分组经提问/归因管道
    const qGroup = overrides?.groupBy ?? [];
    const qOnline = overrides?.online ?? drillOnline;
    const qFilters = [
      ...(qOnline ? [{ field: "channel", op: "eq", value: "online" }] : []),
      ...(overrides?.filters ?? []),
    ];
    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;
    const seq = ++querySeqRef.current;
    const runSeq = ++runOrderRef.current;
    setLoading(true);
    setError("");
    try {
      const data = await runQuery(
        csrf,
        qMetrics
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        qStart,
        qEnd,
        controller.signal,
        qGroup,
        qFilters
      );
      let nextView = data;
      const periodChanged = prev !== null && (prev.start !== qStart || prev.end !== qEnd);
      const overlap = Object.keys(data.totals || {}).filter(
        (m) => prev?.totals?.[m] !== undefined && prev.totals[m] !== null
      );
      if (prev && periodChanged && overlap.length) {
        // 期间变化提示：复用受控 change-hint 规则端点，基期=上一次查询结果
        const m = overlap[0];
        try {
          // C05：只发 base/current 两期结构化事实（period/指标/口径版本/
          // 单位/币种/金额）—— C02 起可比性由服务端按事实重算，
          // 客户端不再发「可比」结论标志。
          const curVersions = normalizeMetricVersions(data.metric_versions);
          const curUnits: Record<string, string> =
            (data as { result_evidence?: ResultEvidence }).result_evidence?.units ||
            {};
          const r = await fetch(`${API}/api/analysis/change-hint`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
            credentials: "include",
            body: JSON.stringify(
              buildChangeHintBody(
                {
                  cents: prev.totals[m],
                  period: { start: prev.start, end: prev.end },
                  metric_ids: [m],
                  version: prev.metric_versions?.[m] || "",
                  unit: prev.units?.[m] || "",
                },
                {
                  cents: data.totals![m],
                  period: { start: qStart, end: qEnd },
                  metric_ids: [m],
                  version: curVersions[m] || "",
                  unit: curUnits[m] || "",
                }
              )
            ),
          });
          const hint = await r.json();
          if (r.ok && hint && hint.state) {
            nextView = {
              ...data,
              change_hint: {
                ...hint,
                metric: m,
                base_period: `${prev.start} ~ ${prev.end}`,
              },
            };
          }
        } catch {
          /* 变化提示失败不阻塞查询结果 */
        }
      }
      if (seq !== querySeqRef.current) return; // 已被新一轮取代
      // C05：run 级收敛 —— 晚到的旧响应不得覆盖新结果
      if (!acceptRun(data.result_id || "query-" + String(seq), runSeq, nextView))
        return;
      (nextView as { sqls?: string[] }).sqls = data?.sql ? [data.sql] : [];
      setView(nextView);
      // 基期事实：记录本次真实查询的期间/口径版本/单位（change-hint 的 base 来源）
      setPrev({
        start: qStart,
        end: qEnd,
        totals: data.totals || {},
        metric_versions: normalizeMetricVersions(data.metric_versions),
        units:
          (data as { result_evidence?: ResultEvidence }).result_evidence?.units ||
          {},
      });
      const first = (data.kpis || [])[0];
      updateActive((c) =>
        appendHistory(c, {
          metrics: qMetrics,
          start: qStart,
          end: qEnd,
          headline: first ? `${first.label} ${first.value_display}` : "—",
        })
      );
    } catch (e) {
      if (seq !== querySeqRef.current) return; // 已被新一轮取代
      if (e instanceof DOMException && e.name === "AbortError") return;
      setError(String(e));
    } finally {
      if (seq === querySeqRef.current) setLoading(false);
    }
  }, [csrf, metrics, start, end, prev, updateActive, drillOnline]);

  /** 历史提问卡还原：点柱图下钻/切期间会把当前 view 换成查询结果卡，
   *  回到此卡按快照恢复六段回答卡与查询条件（修"点了回不去"） */
  const restoreCard = useCallback(
    (entry: (typeof agentCards)[number]) => {
      setView(entry.card);
      if (entry.metrics) setMetrics(entry.metrics);
      if (entry.start) setStart(entry.start);
      if (entry.end) setEnd(entry.end);
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    []
  );

  /** 柱图点击下钻（点击式，T04 对话驱动）：点渠道柱 → 仅线上筛选；点期间柱 → 切期间；点地区柱 → 地区筛选 */
  const handleBarClick = useCallback(
    (chartTitle: string, category: string) => {
      if (chartTitle === "渠道对比") {
        const val = DIM_VALUE_REVERSE[category] || category;
        setDrillOnline(true);
        void onQuery({
          online: true,
          filters: [{ field: "channel", op: "eq", value: val }],
        });
      } else if (chartTitle === "地区对比") {
        void onQuery({ filters: [{ field: "region", op: "eq", value: category }] });
      } else if (chartTitle === "期间对比") {
        // 类目是"2月"等：切到对应月份窗口
        const m = /(\d+)月/.exec(category);
        if (m) {
          const y = 2026; // 当前数据集期间（演示）
          const mo = Number(m[1]);
          const s = `${y}-${String(mo).padStart(2, "0")}-01`;
          const e = mo === 12 ? `${y + 1}-01-01` : `${y}-${String(mo + 1).padStart(2, "0")}-01`;
          setStart(s);
          setEnd(e);
          void onQuery({ start: s, end: e });
        }
      }
    },
    [onQuery]
  );


  const onReportIssue = useCallback(async () => {
    if (!csrf || !view?.kpis?.length) return;
    try {
      const r = await fetch(`${API}/api/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        credentials: "include",
        body: JSON.stringify({
          result_id: view.kpis[0].result_id,
          target: "analysis",
          comment: fbText.trim(),
        }),
      });
      const body = await r.json();
      if (!r.ok) throw new Error(body?.error?.message || "反馈提交失败");
      setFbMsg(
        `已提交反馈${body.feedback_id ? ` ${body.feedback_id}` : ""}，可在「我的反馈」查看进度`
      );
      setFbText("");
      setFbOpen(false);
    } catch (e) {
      setFbMsg(e instanceof Error ? e.message : String(e));
    }
  }, [csrf, view, fbText]);

  // 六段式（交付包 V1.1）：仅当本轮回答带模型原文且含①标记时启用；
  // 查询流/老格式回答回退原渲染，测试锚点（关键发现/明细与图表定义）不受影响
  const six = view?.answerText ? parseSixSections(view.answerText) : null;
  const deduceLines = six?.deduction ? parseDeduceLines(six.deduction) : [];
  const fmtYuan = (c: unknown) =>
    (Number(c || 0) / 100).toLocaleString("zh-CN", { minimumFractionDigits: 2 });
  // ② 数据明细单元格：指标/维度中文 + 金额元（计数指标原值）+ 期间中文 + 变动着色
  const detailCell = (k: string, v: unknown, row?: Record<string, unknown>) => {
    if (k === "metric_id") return metricNames[String(v)] || String(v);
    if (k === "value_cents" || k === "delta_cents") {
      const mid = String(row?.metric_id || "");
      if (COUNT_UNITS[mid]) return Number(v || 0).toLocaleString("zh-CN");
      return fmtYuan(v);
    }
    if (k === "share_pct") {
      return v == null ? "—" : `${Number(v).toFixed(1)}%`;
    }
    if (k === "period") return monthZh(String(v));
    return DIM_VALUE_LABEL[String(v)] || String(v);
  };
  // T41: 主题域勾选指标 —— 直接改写查询条件里的指标集合
  const onToggleDomainMetric = useCallback((metricId: string) => {
    setMetrics((prev) => {
      const ids = prev.split(",").map((x) => x.trim()).filter(Boolean);
      const next = ids.includes(metricId)
        ? ids.filter((m) => m !== metricId)
        : [...ids, metricId];
      return next.join(",");
    });
  }, []);

  const deltaCls = (v: unknown) => {
    const n = Number(v || 0);
    return n < 0 ? "delta-neg" : n > 0 ? "delta-pos" : "delta-flat";
  };

  return (
    <div>
      <div className="page-head">
        <h2 style={{ margin: 0, fontSize: 20 }}>
          经营分析
          {canAnalyze ? (
            <label
              className="deduce-toggle"
              style={{ marginLeft: 14, fontSize: 13, fontWeight: 400 }}
              title="关闭后回答整块移除「业务推演·潜在风险」（个人偏好）"
            >
              <input
                type="checkbox"
                checked={deductionOn}
                onChange={() => void onToggleDeduction()}
              />
              🟡 业务推演
            </label>
          ) : null}
        </h2>
        <p className="muted" style={{ margin: "4px 0 16px" }}>
          金额展示为元，内部整数分；数值仅来自受控查询结果，不含 SQL。
        </p>
        {!canAnalyze ? (
          <div className="note" role="status" style={{ marginBottom: 12 }}>
            当前账号（{user || "未登录"}）无分析能力：查询与提问已禁用。请退出后使用
            <b> 运营人员 </b>账号（ops_east）登录使用本工作台；技术维护者请前往管理后台。
          </div>
        ) : null}
      </div>

      <div className="workbench2">
        {/* 左栏：会话选择 + 对话气泡 + 追问框（图01） */}
        <div className="wb-col">
          <div className="panel" style={{ marginBottom: 12 }}>
            <h3 style={{ marginTop: 0, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              会话
              <button type="button" className="btn-ghost" onClick={startNewConversation}>
                + 新会话
              </button>
            </h3>
            <ul className="conv-list">
              {convs.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={c.id === active.id ? "conv-item conv-active" : "conv-item"}
                    onClick={() => {
                      switchConversation(c.id);
                      const last = c.history[0];
                      if (last) {
                        setMetrics(last.metrics);
                        setStart(last.start);
                        setEnd(last.end);
                      }
                    }}
                  >
                    <span className="conv-title">{c.title}</span>
                    <span className="muted">
                      {c.history.length} 次查询 · {c.chat.length} 次问答
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <div className="panel" style={{ marginBottom: 12 }}>
            <h3 style={{ marginTop: 0 }}>本次对话</h3>
            <div className="chat-flow">
              {active.chat.length === 0 ? (
                <div className="state-empty">
                  在下方输入问题，Agent 将真实调用受控工具作答
                </div>
              ) : (
                active.chat.slice(-8).map((entry, idx) => {
                  const sixBubble = parseSixSections(entry.answer);
                  return (
                    <div key={idx} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      <div className="chat-bubble-user">{entry.question}</div>
                      <div className="chat-bubble-assistant">
                        {/* 六段式气泡：结论摘要加粗置顶，完整回答折叠（图 v3 交互） */}
                        {sixBubble?.summary ? (
                          <>
                            <b style={{ fontSize: 13 }}>{sixBubble.summary}</b>
                            <details style={{ marginTop: 4 }}>
                              <summary
                                className="muted"
                                style={{ cursor: "pointer", fontSize: 12 }}
                              >
                                查看完整回答 ▸
                              </summary>
                              <MarkdownText text={entry.answer} />
                            </details>
                          </>
                        ) : (
                          <MarkdownText text={entry.answer} />
                        )}
                        {entry.stub ? (
                          <span className="badge badge-warn" style={{ marginTop: 6 }}>
                            stub 模型
                          </span>
                        ) : null}
                      </div>
                    </div>
                  );
                })
              )}
              {asking ? (
                <div className="state-loading">
                  <span className="dot" />
                  Agent 分析中，真模型调用可能需要数十秒…
                </div>
              ) : null}
            </div>
            <div className="ask-composer">
              <input
                style={{ flex: 1 }}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                aria-label="业务问题"
                placeholder="继续追问，例如：只看线下的变化？"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !asking) void onAsk();
                }}
              />
              <button
                type="button"
                onClick={() => void onAsk()}
                disabled={asking || !canAnalyze}
                title={!canAnalyze ? "当前账号无分析能力，请用运营人员账号登录" : undefined}
              >
                {asking ? "分析中…" : "提问"}
              </button>
              {retryableQ ? (
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => {
                    const q = retryableQ;
                    setRetryableQ(null);
                    void onAsk(q);
                  }}
                  disabled={asking || !canAnalyze}
                  title="重试上次未得到回答的提问（模型空应答）"
                >
                  重试
                </button>
              ) : null}
            </div>
          </div>

          {/* T41: 主题域导航 —— 先划业务域，再问数 */}
          <DomainNav
            index={domainIndex}
            selected={selectedMetrics}
            onToggleMetric={onToggleDomainMetric}
          />

          <details className="panel" style={{ marginBottom: 0 }}>
            <summary style={{ cursor: "pointer", fontSize: 13.5, fontWeight: 600 }}>
              当前会话查询历史
            </summary>
            {active.history.length === 0 ? (
              <div className="state-empty" style={{ marginTop: 8 }}>
                本会话暂无查询；执行查询后可回填条件
              </div>
            ) : (
              <ul className="hist-list">
                {active.history.map((h, i) => (
                  <li key={i}>
                    <button
                      type="button"
                      className="hist-item"
                      onClick={() => {
                        setMetrics(h.metrics);
                        setStart(h.start);
                        setEnd(h.end);
                      }}
                      title="点击回填查询条件"
                    >
                      <span className="hist-period">
                        {h.start} ~ {h.end}
                      </span>
                      <span className="hist-metrics">{h.metrics}</span>
                      <span className="hist-headline">{h.headline}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </details>

          {/* few-shot 例库（自学习飞轮，Vanna/SuperSonic 设计）：成功提问自动积累 */}
          <details
            className="panel"
            style={{ marginBottom: 0 }}
            open={fewshotOpen}
            onToggle={(e) => setFewshotOpen((e.target as HTMLDetailsElement).open)}
          >
            <summary style={{ cursor: "pointer", fontSize: 13.5, fontWeight: 600 }}>
              示例库 · 自学习飞轮（{fewshot.length}）
            </summary>
            {fewshot.length === 0 ? (
              <div className="state-empty" style={{ marginTop: 8 }}>
                暂无示例；成功提问会自动积累，相似问题将作为规划参考
              </div>
            ) : (
              <ul className="hist-list" style={{ marginTop: 8 }}>
                {fewshot.slice(0, 12).map((e) => (
                  <li key={e.question}>
                    <div
                      className="hist-item"
                      title="问句 → 受控查询参数（模型规划参考）"
                      style={{ cursor: "default", display: "block" }}
                    >
                      <span className="hist-period">
                        {e.question.slice(0, 26)}
                        {e.question.length > 26 ? "…" : ""}
                      </span>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {(e.spec?.metric_ids as string[] | undefined)
                          ?.map((id) => metricNames[id] || id)
                          .join("、") || "—"}
                        {(e.spec?.group_by as string[] | undefined)?.length
                          ? ` · 按${(e.spec!.group_by as string[])
                              .map((d) => DIM_KEY_LABEL[d] || d)
                              .join("/")}`
                          : ""}
                        {e.hit_count > 0 ? ` · 被参考 ${e.hit_count} 次` : ""}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </details>
        </div>

        {/* 主区：结果叙事屏（图01/计划§3）——条件面板常驻，叙事卡随结果出现 */}
        <div className="wb-col">
          <div className="panel" style={{ marginBottom: view ? 12 : 0 }}>
            {view ? (
              <>
                <h3 style={{ marginTop: 0, marginBottom: 2, fontSize: 20 }}>
                  {metricNames[view.kpis[0]?.metric_id || ""] ||
                    view.kpis[0]?.label ||
                    "查询结果"}
                  分析
                  {view._fromAgent ? (
                    <span
                      className="badge badge-hit"
                      style={{ marginLeft: 10, verticalAlign: "middle", fontSize: 12 }}
                      title="结果来自刚才提问中 Agent 的真实查询"
                    >
                      来自提问
                    </span>
                  ) : null}
                </h3>
                <p className="muted" style={{ margin: "0 0 12px" }}>
                  期间 {start} ~ {end} · 依据{" "}
                  <code style={{ fontSize: 11.5 }}>
                    {(view.kpis[0]?.result_id || "").slice(0, 10)}…
                  </code>
                </p>
                <div className="chip-row">
                  <span className="badge badge-neutral">
                    期间：{start} ~ {end}
                  </span>
                  <span className="badge badge-neutral">
                    指标：
                    {metrics
                      .split(",")
                      .map((id) => id.trim())
                      .filter(Boolean)
                      .map((id) => metricNames[id] || id)
                      .join("、")}
                  </span>
                  {drillOnline ? (
                    <span className="badge badge-hit">仅线上</span>
                  ) : null}
                </div>
              </>
            ) : (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 12,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ flex: 1, minWidth: 240 }}>
                  <h3 style={{ margin: 0, fontSize: 18 }}>用一句话开始分析</h3>
                  <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
                    在左侧输入问题（如"上月期间净收款为什么下降？主要差在哪个渠道？"），
                    图表会自动生成；继续提问可追加对比，下钻按钮可换角度。
                  </p>
                </div>
              </div>
            )}
          </div>

          {view ? (
            <div className="panel" style={{ marginBottom: 0 }}>
              {six?.summary ? (
                <div style={{ marginBottom: 14 }}>
                  <div className="six-h">
                    <span className="six-no">①</span>结论摘要
                  </div>
                  <div className="six-summary">{six.summary}</div>
                </div>
              ) : null}
              <div className="kpi-grid" style={{ marginBottom: 14 }}>
                {view.kpis.map((k: KpiItem) => (
                  <div className="kpi" key={k.metric_id}>
                    {/* 渲染时动态映射：Agent 结果构造早于目录加载时不留编码 */}
                    <div className="label">
                      {metricNames[k.metric_id] || k.label}
                    </div>
                    <div className="value">
                      {(k as { value_cents?: number | null }).value_cents == null
                        ? kpiDisplayOf(k.metric_id)
                        : k.value_display}
                    </div>
                  </div>
                ))}
              </div>

              {/* ② 数据明细：受控查询结构化行（事实区，模型不得改写数字） */}
              {six && view.table_rows.length ? (
                <div style={{ marginBottom: 14 }}>
                  <div className="six-h">
                    <span className="six-no">②</span>数据明细
                  </div>
                  <table className="six-table">
                    <thead>
                      <tr>
                        {detailCols(view.table_rows[0]).map((k) => (
                          <th key={k}>
                            {/* 六段表展示元（detailCell 已 ÷100），与折叠区原始分区分 */}
                            {k === "value_cents"
                              ? "金额（元）"
                              : k === "delta_cents"
                                ? "变动（元）"
                                : COL_LABEL[k] || k}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {view.table_rows.map((row: Record<string, unknown>, i: number) => (
                        <tr key={i}>
                          {detailCols(view.table_rows[0] || {}).map((k) => (
                            <td key={k} className={k === "delta_cents" ? deltaCls(row[k]) : undefined}>
                              {detailCell(k, row[k], row)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}

              {six ? (
                <div className="six-h">
                  <span className="six-no">③</span>可视化
                  {six.visualization ? (
                    <span className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>
                      {six.visualization}
                    </span>
                  ) : null}
                </div>
              ) : null}
              {view.charts?.length ? (
                view.charts.map((c) => (
                  <div key={c.title} style={{ marginTop: 14 }}>
                    <h5 style={{ margin: "0 0 4px", display: "flex", alignItems: "center", gap: 8 }}>
                      {c.title}
                      <ChartKindSwitch
                        kind={chartKinds[c.title] || "bar"}
                        onChange={(k) =>
                          setChartKinds((m) => ({ ...m, [c.title]: k }))
                        }
                        pie={pieAvailability({
                          unit: c.chart.unit,
                          series: c.chart.series.map((s) => ({
                            unit: (s as { unit?: string }).unit,
                            data: s.data,
                          })),
                        })}
                      />
                    </h5>
                    <ChartCard
                      chart={c.chart}
                      kindOverride={chartKinds[c.title]}
                      labels={{
                        ...metricNames,
                        ...DIM_VALUE_LABEL,
                        value_cents: "金额（分）",
                        ...Object.fromEntries(
                          view.kpis.map((k: KpiItem) => [k.metric_id, k.label])
                        ),
                      }}
                      onBarClick={(cat) => handleBarClick(c.title, cat)}
                    />
                  </div>
                ))
              ) : chartBlock &&
                chartBlock.kind === "chart" &&
                !chartBlock.rendered &&
                chartBlock.code === "mixed_units" ? (
                <p className="hint" style={{ margin: "8px 0" }}>
                  · {chartBlock.reason} —— 不同单位不共用同一条数值轴，已拒绝单轴图。
                </p>
              ) : (
                <ChartCard
                  chart={view.chart as unknown as ChartSpec}
                  labels={{
                    ...metricNames,
                    ...DIM_VALUE_LABEL,
                    value_cents: "金额（分）",
                    ...Object.fromEntries(
                      view.kpis.map((k: KpiItem) => [k.metric_id, k.label])
                    ),
                  }}
                />
              )}

              {/* T42b 数据产品契约卡：这个数从哪来、什么口径版本、过了哪些门禁 */}
              {view.data_products && view.data_products.length ? (
                <DataProductCard products={view.data_products} />
              ) : null}

              {/* T33 口径卡：答案卡上的口径来自后端结构化投影（带版本号），
                  不是模型写的自由文本。放在图表之后、关键发现之前 —— 
                  读者先看到数字，再看到「这个数是怎么算的」。 */}
              {view.caliber && view.caliber.length ? (
                <CaliberCard citations={view.caliber} />
              ) : null}

              {/* 关键发现：查询流专用叙事；六段式下其内容并入②/⑥，避免重复 */}
              {!six ? (
                <>
                  <h5 style={{ marginTop: 16 }}>关键发现</h5>
                  {view.change_hint ? (
                    <p style={{ margin: "4px 0", fontSize: 13.5 }}>
                      ·{" "}
                      <Badge tone={hintTone(view.change_hint.state)}>
                        {hintLabel(view.change_hint.state)}
                      </Badge>{" "}
                      {view.change_hint.metric} 较基期{" "}
                      {deltaBlock && deltaBlock.kind === "delta"
                        ? deltaBlock.display
                        : "—"}{" "}
                      （{view.change_hint.base_period} → 当前）。
                    </p>
                  ) : null}
                  {view.display_notes.map((n: string, i: number) => (
                    <p key={i} style={{ margin: "4px 0", fontSize: 13.5 }}>
                      · {n}
                    </p>
                  ))}
                  {!view.change_hint && !view.display_notes.length ? (
                    <p className="muted" style={{ margin: "4px 0" }}>
                      · 本次为单期查询；继续提问（如"对比上月"）可获得期间比较。
                    </p>
                  ) : null}
                  <p className="hint" style={{ margin: "6px 0 0" }}>
                    以上为统计结果与变化归因提示，尚未证明业务根因。
                  </p>
                </>
              ) : null}

              {/* M2 O01：可比对账与营销专题（差异与不可比原因；事实/推断/建议分开标） */}
              <ReconciliationPanel
                csrf={csrf}
                metricIds={metrics.split(",").map((s: string) => s.trim()).filter(Boolean)}
                start={start}
                end={end}
              />

              {/* 归因/口径说明（display_notes）：六段式下归入③图表说明位，保持可见 */}
              {six && view.display_notes.length ? (
                <div style={{ marginTop: 8 }}>
                  {view.display_notes.map((n: string, i: number) => (
                    <p key={i} className="hint" style={{ margin: "2px 0", fontSize: 12.5 }}>
                      · {n}
                    </p>
                  ))}
                </div>
              ) : null}

              {/* ④ 业务推演 · 潜在风险：与事实区强制隔离，带固定免责句；
                  偏好关闭时整块不渲染（交付包规则7，不残留小字提示） */}
              {six && deductionOn && six.deduction ? (
                <div style={{ marginTop: 14 }}>
                  <div className="six-h">
                    <span className="six-no">④</span>🟡 业务推演 · 潜在风险
                  </div>
                  <div className="six-deduce">
                    {deduceLines.map((l, i) => {
                      if (l.kind === "disclaimer")
                        return (
                          <div className="dd" key={i}>
                            {l.text}
                          </div>
                        );
                      if (l.kind === "risk")
                        return (
                          <div className="risk-line" key={i}>
                            <span className={`risk-badge lv-${l.level}`}>
                              {l.level === "h" ? "🔴 高风险" : l.level === "m" ? "🟡 中风险" : "🟢 低风险"}
                            </span>
                            <span>{l.text}</span>
                          </div>
                        );
                      if (l.kind === "action")
                        return (
                          <div className="action-line" key={i}>
                            ✅ {l.text}
                          </div>
                        );
                      return (
                        <div key={i} style={{ margin: "4px 0" }}>
                          {l.text}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {/* ⑤ 推荐追问：自然语言问句 chips，点击即发起下一轮提问 */}
              {six?.followups.length ? (
                <div style={{ marginTop: 14 }}>
                  <div className="six-h">
                    <span className="six-no">⑤</span>推荐追问
                  </div>
                  <div className="chip-row">
                    {six.followups.map((f) => (
                      <button
                        key={f}
                        type="button"
                        className="follow-chip"
                        disabled={asking || !canAnalyze}
                        onClick={() => void onAsk(f)}
                      >
                        {f}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}

              {/* T37 跨模块联动：把这个发现带去制度页问。
                  显式预填跳转，两个模块**不互调 Agent**（07 计划裁定）。 */}
              {(() => {
                const link = buildPolicyLink(question, six?.followups || []);
                if (!link) return null;
                return (
                  <div style={{ marginTop: 10 }}>
                    <a
                      className="btn-ghost"
                      href={policyHref(link)}
                      title="把这个问题带到制度问答页（预填跳转，两个模块独立作答）"
                      style={{
                        display: "inline-block",
                        textDecoration: "none",
                        fontSize: 12.5,
                      }}
                    >
                      📚 {link.label}
                    </a>
                    <span className="muted" style={{ marginLeft: 8, fontSize: 12 }}>
                      跳转后由制度问答独立作答
                    </span>
                  </div>
                );
              })()}

              {/* ⑥ 统计口径：默认折叠、文字弱化（交付包第6段） */}
              {six ? (
                <div style={{ marginTop: 14 }}>
                  <div className="six-h">
                    <span className="six-no">⑥</span>统计口径
                  </div>
                  <details className="six-method">
                    <summary className="muted" style={{ cursor: "pointer", fontSize: 12.5 }}>
                      口径与数据范围（点击展开）
                    </summary>
                    {six.methodology ? <p>{six.methodology}</p> : null}
                  </details>
                </div>
              ) : null}

              {/* 继续下钻按钮行已移除（ChatBI 范式：下钻走⑤追问 chips / 点柱图 / 自然语言）；
                  点柱图下钻仍可用，历史提问卡可随时"回到此卡" */}

              {/* 技术核对区（2026-10-24 产品裁定）：真实执行的只读 SQL + 受控图表 JSON。
                  业务表在②六段明细；模型回答正文仍禁 SQL（交付包规则8） */}
              <details style={{ marginTop: 14 }}>
                <summary className="muted" style={{ cursor: "pointer", fontSize: 12.5 }}>
                  查询 SQL 与受控图表定义（技术核对，只读）
                </summary>
                {view.sqls?.length ? (
                  view.sqls.map((s: string, i: number) => (
                    <pre
                      key={i}
                      style={{
                        overflow: "auto",
                        fontSize: 12,
                        marginTop: 8,
                        background: "var(--bg)",
                        padding: 10,
                        borderRadius: 8,
                      }}
                    >
                      {s}
                    </pre>
                  ))
                ) : (
                  <p className="muted" style={{ marginTop: 8, fontSize: 12.5 }}>
                    本卡无受控查询记录（模型文字作答）。
                  </p>
                )}
                <pre style={{ overflow: "auto", fontSize: 12, marginTop: 8 }}>
                  {JSON.stringify(view.chart, null, 2)}
                </pre>
              </details>

              {/* V03 执行摘要：只投影真实事件与耗时，不输出模型思维链 */}
              {workPkg && workPkg.events.length ? (
                <details style={{ marginTop: 8 }}>
                  <summary
                    className="muted"
                    style={{ cursor: "pointer", fontSize: 12.5 }}
                  >
                    执行摘要（真实事件与耗时，不含模型思维链）
                  </summary>
                  <ul
                    style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 12.5 }}
                  >
                    {workPkg.events.map((e, i) => (
                      <li key={`${e.run_id}-${i}`}>
                        {e.stage}
                        {e.status ? ` · ${e.status}` : ""} · {e.duration_ms} ms
                        {typeof e.rows === "number" ? ` · ${e.rows} 行` : ""}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}

              <div className="ground-bar">
                <span className="muted">
                  统计口径：{" "}
                  {view.change_hint?.rule || "以指标目录定义为准（期间左闭右开，金额单位分）"}
                </span>
                {/* T33: 口径版本徽章上提到底栏 —— 随时能看到"这个数是哪一版口径算的" */}
                {view.metric_versions &&
                Object.keys(view.metric_versions).length ? (
                  <span className="chip-row">
                    {Object.entries(view.metric_versions).map(([mid, ver]) => (
                      <span key={mid} className="badge badge-neutral">
                        {metricNames[mid] || mid} v{ver}
                      </span>
                    ))}
                  </span>
                ) : null}
                <span className="chip-row">
                  {evidenceOpen ? null : null}
                  <button type="button" className="btn-ghost" onClick={() => setFbOpen((v) => !v)}>
                    指出问题
                  </button>
                </span>
              </div>
              {fbOpen ? (
                <div style={{ marginTop: 10 }}>
                  <div className="form-row">
                    <input
                      style={{ flex: 1 }}
                      value={fbText}
                      onChange={(e) => setFbText(e.target.value)}
                      placeholder="指出这条结果的问题（关联本次 result_id）"
                      aria-label="反馈内容"
                    />
                    <button type="button" onClick={() => void onReportIssue()} disabled={!fbText.trim()}>
                      提交反馈
                    </button>
                  </div>
                  <p className="hint">反馈将出现在「我的反馈」，由复核流程处理。</p>
                </div>
              ) : null}
              {fbMsg ? (
                <p className="note note-info" role="status">
                  {fbMsg}
                </p>
              ) : null}
            </div>
          ) : null}

          {loading ? (
            <div className="panel" style={{ marginBottom: 0 }}>
              <div className="state-loading">
                <span className="dot" />
                查询中，受控查询与渲染由服务端完成…
              </div>
            </div>
          ) : null}

          {/* 历史提问卡（对话驱动画布）：继续提问即追加分析卡，可前后对照 */}
          {agentCards
            .filter((c) => c.card !== (view as unknown))
            .slice(0, 5)
            .map((c) => (
              <div key={c.id} className="panel" style={{ marginBottom: 12 }}>
                <h3
                  style={{
                    marginTop: 0,
                    marginBottom: 2,
                    fontSize: 15,
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {c.question.slice(0, 24)}
                  </span>
                  <span className="badge badge-neutral" style={{ fontSize: 11 }}>
                    历史提问
                  </span>
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ fontSize: 12 }}
                    onClick={() => restoreCard(c)}
                    title="把这张卡恢复为当前结果（含当时的查询条件）"
                  >
                    回到此卡
                  </button>
                </h3>
                <div className="kpi-grid" style={{ marginBottom: 10 }}>
                  {c.card.kpis.slice(0, 3).map((k) => (
                    <div className="kpi" key={k.metric_id}>
                      <div className="label">
                        {metricNames[k.metric_id] || k.label}
                      </div>
                      <div className="value" style={{ fontSize: 22 }}>
                        {k.value_display}
                      </div>
                    </div>
                  ))}
                </div>
                {(c.card.charts || []).map((ch) => (
                  <div key={ch.title}>
                    <h5 style={{ margin: "0 0 4px" }}>{ch.title}</h5>
                    <ChartCard
                      chart={ch.chart}
                      labels={{
                        ...metricNames,
                        ...DIM_VALUE_LABEL,
                        value_cents: "金额（分）",
                      }}
                    />
                  </div>
                ))}
              </div>
            ))}
        </div>
      </div>
    </div>
  );
}

// Humanize agent tool summaries for business users: parse the controlled
// tool JSON into one short Chinese line; raw JSON stays behind a <details>.

import { parseToolSummary } from "../features/analysis/toolSummary";

export interface HumanizedTool {
  tone: "ok" | "error" | "neutral";
  action: string;
  detail: string;
  raw: string;
}

function fmtCents(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const yuan = v / 100;
  if (Math.abs(yuan) >= 10000) return `${(yuan / 10000).toFixed(2)} 万元`;
  return `${yuan.toFixed(2)} 元`;
}

const METRIC_SHORT: Record<string, string> = {
  M01: "支付金额",
  M02: "成功退款",
  M03: "期间净收款",
};

function parse(jsonish: string): Record<string, unknown> | null {
  try {
    const v = JSON.parse(jsonish);
    return v && typeof v === "object" ? (v as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function describeQuery(obj: Record<string, unknown>): string {
  const status = String(obj.status ?? "");
  const ids = Array.isArray(obj.metric_ids) ? obj.metric_ids.map(String) : [];
  const names = ids.map((id) => METRIC_SHORT[id] || id).join("、");
  const period = (obj.period_or_as_of ?? {}) as Record<string, unknown>;
  let window = "";
  if (period && typeof period === "object") {
    const s = typeof period.start === "string" ? period.start.slice(0, 7) : "";
    const e = typeof period.end === "string" ? period.end.slice(0, 7) : "";
    if (s && e) window = `${s} ~ ${e.slice(5)}`;
  }
  if (status === "completed") {
    const totals = (obj.totals ?? {}) as Record<string, number>;
    const parts = ids
      .filter((id) => typeof totals[id] === "number")
      .map((id) => `${METRIC_SHORT[id] || id} ${fmtCents(totals[id])}`);
    const dims = Array.isArray(obj.group_by)
      ? (obj.group_by as string[]).join("/")
      : "";
    return `查得${names || "指标"}${window ? `（${window}）` : ""}${
      dims ? ` 按${dims}分组` : ""
    }：${parts.join("，") || "无数值"}`;
  }
  if (status === "no_data") {
    return `${names || "指标"}在${window || "该期间"}无数据`;
  }
  return `${names || "指标"}查询状态：${status || "未知"}`;
}

// Backend truncates long summaries, so JSON.parse often fails. Fall back to
// the shared salvage (same rule as the canvas: a summary is either valid
// JSON or it is not - and a cut one still carries the facts).
function describeQueryLoose(raw: string): { detail: string; tone: HumanizedTool["tone"] } {
  const facts = parseToolSummary(raw);
  const status = facts ? facts.status : "";
  const ids = facts ? facts.metricIds : [];
  const names = [...new Set(ids)].map((id) => METRIC_SHORT[id] || id).join("、");
  const totals = facts ? Object.entries(facts.totals) : [];
  const s = facts?.period?.start ? facts.period.start.slice(0, 7) : "";
  const e = facts?.period?.end ? facts.period.end.slice(0, 7) : "";
  const window = s && e ? `${s} ~ ${e.slice(5)}` : "";
  if (status === "completed" && totals.length) {
    const parts = totals.map(
      ([id, cents]) => `${METRIC_SHORT[id] || id} ${fmtCents(Number(cents))}`
    );
    return {
      detail: `查得${names || "指标"}${window ? `（${window}）` : ""}：${parts.join("，")}`,
      tone: "ok",
    };
  }
  if (status === "no_data") {
    return { detail: `${names || "指标"}在${window || "该期间"}无数据`, tone: "neutral" };
  }
  if (status === "completed") {
    return { detail: `查得${names || "指标"}${window ? `（${window}）` : ""}`, tone: "ok" };
  }
  return { detail: `查询状态：${status || "未知"}`, tone: "error" };
}

export function humanizeTool(
  tool: string | null,
  summary: string
): HumanizedTool {
  const raw = summary || "";
  let tone: HumanizedTool["tone"] = "neutral";
  let action = tool || "工具";
  let detail = raw.slice(0, 120);

  if (tool === "list_metrics") {
    action = "查询指标目录";
    tone = "ok";
    const obj = parse(raw);
    const count = obj && typeof obj.count === "number" ? obj.count : null;
    const countMatch = !obj ? raw.match(/"count":\s*(\d+)/) : null;
    const n = count ?? (countMatch ? Number(countMatch[1]) : null);
    const names = obj && Array.isArray(obj.metrics)
      ? (obj.metrics as Array<Record<string, unknown>>)
          .map((m) => String(m.name ?? ""))
          .filter(Boolean)
          .slice(0, 3)
          .join("、")
      : [...raw.matchAll(/"name":\s*"([^"]{2,12})"/g)]
          .map((m) => m[1])
          .slice(0, 3)
          .join("、");
    detail =
      n === null
        ? "读取指标目录"
        : n === 0
          ? "目录中无匹配指标"
          : `目录共 ${n} 项${names ? `：${names}${n > 3 ? " 等" : ""}` : ""}`;
  } else if (tool === "query_metrics") {
    action = "受控查数";
    const obj = parse(raw);
    if (obj) {
      detail = describeQuery(obj);
      tone = obj.status === "completed" ? "ok" : obj.status === "no_data" ? "neutral" : "error";
    } else {
      const loose = describeQueryLoose(raw);
      detail = loose.detail;
      tone = loose.tone;
    }
  } else if (raw.startsWith("{") || raw.startsWith("[")) {
    const obj = parse(raw);
    if (obj) detail = JSON.stringify(obj).slice(0, 120);
  }
  return { tone, action, detail, raw };
}

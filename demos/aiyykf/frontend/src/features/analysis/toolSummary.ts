// Tool summary parsing: one place that turns a tool summary into facts.
//
// The accident this module is about
// --------------------------------
// A tool summary is the only channel through which a controlled query result
// reaches the frontend canvas. The backend used to truncate it with a byte
// slice, which cut the JSON in the middle of a string. Every consumer then
// failed SILENTLY - and the failure looked like an unrelated product bug:
// the deterministic attribution card never appeared, because the fallback
// recovered totals and metric ids but NOT the period, so the pipeline could
// not tell which window the query was about.
//
// Measured on the live demo (2026-11-08):
//
//     len(summary) = 2000
//     JSON.parse   -> Unterminated string starting at line 1 column 1995
//
// The backend has had a regex fallback for this for a long time; the
// frontend did not. Same truncation, two different silent failures.
//
// The rule: a summary is either valid JSON or it is not. There is no third
// state. So parse it properly, and when it is not parseable, salvage the
// fields that actually matter instead of dropping the query.

export interface ToolSummaryFacts {
  /** "completed" | "no_data" | "error" ... */
  status: string;
  /** metric id -> integer cents (or raw count for count metrics) */
  totals: Record<string, number>;
  metricIds: string[];
  /** the query window, when it could be recovered */
  period: { start?: string; end?: string } | null;
  rows: Record<string, unknown>[];
  /** the real read-only SQL, for the technical check panel */
  sql: string;
}

const RESULT_ID_RE = /"result_id"\s*:\s*"(res-[0-9a-zA-Z_-]+)"/;
const STATUS_RE = /"status"\s*:\s*"([a-z_]+)"/;
const TOTALS_RE = /"totals"\s*:\s*(\{[^{}]*\})/;
const PERIOD_RE = /"period_or_as_of"\s*:\s*(\{[^{}]*\})/;
const METRIC_IDS_RE = /"metric_ids"\s*:\s*(\[[^\]]*\])/;
const ROWS_RE = /"rows"\s*:\s*(\[[\s\S]*?\])(?=\s*,\s*"(limitations|cached|metric_versions|caliber|sql|spec)"|\s*$)/;
const SQL_RE = /"sql"\s*:\s*"((?:[^"\\]|\\.)*)"/;
const SQL_CUT_RE = /"sql"\s*:\s*"((?:[^"\\]|\\.)*)$/;

/**
 * True when the text looks like a JSON OBJECT.
 *
 * Only an object counts: every tool payload in this system is a JSON object,
 * while the error summaries start with "[" ("[BUDGET_EXCEEDED] ..."). Those
 * must never be mistaken for a truncated payload - that would turn an error
 * into a fake "no_data" query.
 */
export function isJsonLike(text: string): boolean {
  return (text || "").trimStart().startsWith("{");
}

function parseJson(text: string): Record<string, unknown> | null {
  try {
    const v = JSON.parse(text);
    return v && typeof v === "object" && !Array.isArray(v)
      ? (v as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function parseJsonArray(text: string): Record<string, unknown>[] | null {
  try {
    const v = JSON.parse(text);
    return Array.isArray(v) ? (v as Record<string, unknown>[]) : null;
  } catch {
    return null;
  }
}

function numMap(raw: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const m of raw.matchAll(/"(M\d{2})"\s*:\s*(-?\d+)/g)) {
    out[m[1]] = Number(m[2]);
  }
  return out;
}

function decodeSql(raw: string): string {
  try {
    return JSON.parse("\"" + raw + "\"") as string;
  } catch {
    return raw.replace(/\\n/g, "\n").replace(/\\"/g, '"');
  }
}

/**
 * Parse a tool summary into the facts the canvas needs.
 *
 * Returns null when the summary is not a query result at all (an error
 * message, an empty string) - the caller then keeps the previous
 * behaviour of ignoring that tool.
 */
export function parseToolSummary(summary: string): ToolSummaryFacts | null {
  const raw = summary || "";
  if (!raw.trim()) return null;

  // 1) the normal path: valid JSON
  const obj = parseJson(raw);
  if (obj) {
    const status = String(obj.status ?? "");
    const totals =
      obj.totals && typeof obj.totals === "object"
        ? (obj.totals as Record<string, number>)
        : {};
    const metricIds = Array.isArray(obj.metric_ids)
      ? (obj.metric_ids as string[])
      : [];
    const period = (obj.period_or_as_of ?? null) as {
      start?: string;
      end?: string;
    } | null;
    const rows = Array.isArray(obj.rows)
      ? (obj.rows as Record<string, unknown>[])
      : [];
    const sql = typeof obj.sql === "string" ? obj.sql : extractSqlFrom(raw);
    if (!status && !metricIds.length && !Object.keys(totals).length) return null;
    return { status, totals, metricIds, period, rows, sql };
  }

  // 2) the fallback: a summary that was cut short.
  //    Only a JSON-looking text can be salvaged - an error message must not
  //    turn into a fake "no_data" query.
  if (!isJsonLike(raw)) return null;

  const statusM = STATUS_RE.exec(raw);
  const totalsM = TOTALS_RE.exec(raw);
  const periodM = PERIOD_RE.exec(raw);
  const metricIdsM = METRIC_IDS_RE.exec(raw);
  const rowsM = ROWS_RE.exec(raw);

  const totals = totalsM ? numMap(totalsM[1]) : {};
  const metricIds = metricIdsM
    ? [...new Set([...metricIdsM[1].matchAll(/"(M\d{2})"/g)].map((m) => m[1]))]
    : [];
  let period: { start?: string; end?: string } | null = null;
  if (periodM) {
    const start = /"start"\s*:\s*"([^"]+)"/.exec(periodM[1]);
    const end = /"end"\s*:\s*"([^"]+)"/.exec(periodM[1]);
    if (start || end) period = { start: start?.[1], end: end?.[1] };
  }
  let rows: Record<string, unknown>[] = [];
  if (rowsM) {
    const parsedRows = parseJsonArray(rowsM[1]);
    if (parsedRows) {
      rows = parsedRows;
    } else {
      // the rows array itself was cut - read the complete objects only
      for (const m of rowsM[1].matchAll(/\{[^{}]*\}/g)) {
        const r = parseJson(m[0]);
        if (r) rows.push(r);
      }
    }
  }
  const status = statusM ? statusM[1] : "";
  if (!status && !metricIds.length && !Object.keys(totals).length) return null;
  return { status, totals, metricIds, period, rows, sql: extractSqlFrom(raw) };
}

/** Extract the real read-only SQL from a summary (it lives at the end). */
export function extractSqlFrom(summary: string): string {
  const raw = summary || "";
  const obj = parseJson(raw);
  if (obj && typeof obj.sql === "string") return obj.sql;
  const m = SQL_RE.exec(raw);
  if (m) return decodeSql(m[1]);
  // the summary was cut inside the sql string - take what is there
  const cut = SQL_CUT_RE.exec(raw);
  if (cut) return decodeSql(cut[1]);
  return "";
}

/** The result id, when the summary carries one. */
export function extractResultId(summary: string): string {
  const raw = summary || "";
  const obj = parseJson(raw);
  if (obj && typeof obj.result_id === "string") return obj.result_id;
  const m = RESULT_ID_RE.exec(raw);
  return m ? m[1] : "";
}

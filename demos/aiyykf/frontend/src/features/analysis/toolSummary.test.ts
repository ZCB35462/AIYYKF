// Tool summary parsing: a cut-short summary must still yield the facts.
//
// The accident this file is about
// -------------------------------
// The backend truncated the tool summary at 2000 characters, cutting the
// JSON in the middle of a string. The frontend fallback recovered totals
// and metric ids but NOT the period, so `latestFlat` was always undefined
// and the deterministic attribution card never appeared - silently, on
// every attribution question.
//
// Measured on the live demo (2026-11-08):
//
//     len(summary) = 2000
//     JSON.parse   -> Unterminated string starting at line 1 column 1995
//
// These tests pin the recovery: a cut summary keeps status, totals,
// metric ids and the period.

import { describe, expect, it } from "vitest";
import {
  extractResultId,
  extractSqlFrom,
  isJsonLike,
  parseToolSummary,
} from "./toolSummary";

/** The exact shape the live backend produced on 2026-11-08. */
const CUT_SUMMARY = [
  '{"result_id": "res-3490e849eb7047b2", "status": "completed", ' +
  '"totals": {"M01": 10000000, "M02": 2000000, "M03": 8000000, "M04": 96}, ' +
  '"metric_ids": ["M01", "M02", "M03", "M04"], ' +
  '"period_or_as_of": {"start": "2026-02-01", "end": "2026-03-01", ' +
  '"tz": "Asia/Shanghai"}, "row_count": 0, "rows": [], "limitations": [], ' +
  '"cached": false, "metric_versions": {"M01": "1.0.0"}, "caliber": ' +
  '[{"metric_id": "M01", "name": "支付成功金额", "semver": "1.0.0", ' +
  '"definition": "支付事件成功金额合计，按支付发生期归属", "includes": ' +
  '["全渠道成功支付事件", "含第三方支付渠道"], "excludes": ' +
  '["未支付订单", "支付失败订单"], "unit": "cent", "grain_note": ' +
  '"transaction，按支付发生期归属", "valid_from": "1970-01-01", ' +
  '"valid_to": null, "change_reason": "", "approved_by": "", ' +
  '"source_version": "v1"}], "sql": "SELECT metric_id, SUM(metric_value',
].join("");

describe("parseToolSummary", () => {
  it("reads a valid JSON summary", () => {
    const raw = JSON.stringify({
      result_id: "res-1",
      status: "completed",
      totals: { M01: 100, M03: 80 },
      metric_ids: ["M01", "M03"],
      period_or_as_of: { start: "2026-02-01", end: "2026-03-01" },
      rows: [],
      sql: "SELECT 1",
    });
    const facts = parseToolSummary(raw);
    expect(facts).not.toBeNull();
    expect(facts!.status).toBe("completed");
    expect(facts!.totals).toEqual({ M01: 100, M03: 80 });
    expect(facts!.metricIds).toEqual(["M01", "M03"]);
    expect(facts!.period).toEqual({ start: "2026-02-01", end: "2026-03-01" });
    expect(facts!.sql).toBe("SELECT 1");
  });

  it("recovers the facts from a summary that was cut short", () => {
    const facts = parseToolSummary(CUT_SUMMARY);
    expect(facts).not.toBeNull();
    expect(facts!.status).toBe("completed");
    expect(facts!.totals).toEqual({
      M01: 10000000,
      M02: 2000000,
      M03: 8000000,
      M04: 96,
    });
    expect(facts!.metricIds).toEqual(["M01", "M02", "M03", "M04"]);
  });

  it("recovers the period from a cut summary - the attribution bug", () => {
    // Without the period the canvas cannot pick the current window, so
    // runAttribution never fires and the attribution card never renders.
    const facts = parseToolSummary(CUT_SUMMARY);
    expect(facts!.period).not.toBeNull();
    expect(facts!.period!.start).toBe("2026-02-01");
    expect(facts!.period!.end).toBe("2026-03-01");
  });

  it("recovers the result id and the sql from a cut summary", () => {
    expect(extractResultId(CUT_SUMMARY)).toBe("res-3490e849eb7047b2");
    expect(extractSqlFrom(CUT_SUMMARY)).toContain("SELECT metric_id");
  });

  it("does not invent a query out of an error message", () => {
    expect(parseToolSummary("[BUDGET_EXCEEDED] 调用预算耗尽")).toBeNull();
    expect(parseToolSummary("M01=30000")).toBeNull();
    expect(parseToolSummary("")).toBeNull();
    expect(parseToolSummary("   ")).toBeNull();
  });

  it("keeps a no_data summary distinguishable from an error", () => {
    const raw = JSON.stringify({
      status: "no_data",
      totals: {},
      metric_ids: ["M01"],
      period_or_as_of: { start: "2026-02-01", end: "2026-03-01" },
    });
    const facts = parseToolSummary(raw);
    expect(facts!.status).toBe("no_data");
    expect(facts!.totals).toEqual({});
  });

  it("reads the rows of a cut summary when they survived", () => {
    const raw =
      '{"result_id": "res-2", "status": "completed", ' +
      '"totals": {"M01": 100}, "metric_ids": ["M01"], ' +
      '"rows": [{"sku": "保温饭盒", "M01": 100}], "sql": "SELECT 1"}';
    const facts = parseToolSummary(raw);
    expect(facts!.rows.length).toBe(1);
    expect(facts!.rows[0].sku).toBe("保温饭盒");
  });
});

describe("isJsonLike", () => {
  it("accepts a json object and rejects everything else", () => {
    expect(isJsonLike('{"a": 1}')).toBe(true);
    expect(isJsonLike('  {"a": 1}')).toBe(true);
    expect(isJsonLike("M01=30000")).toBe(false);
    // tool error summaries start with "[" - they are NOT truncated payloads
    expect(isJsonLike("[BUDGET_EXCEEDED] x")).toBe(false);
    expect(isJsonLike("[1,2]")).toBe(false);
    expect(isJsonLike("")).toBe(false);
  });
});

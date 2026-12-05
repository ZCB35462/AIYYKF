import { describe, expect, it } from "vitest";
import { resultFor, displayValue, inclusivePeriod, exclusiveEnd, starterQuestions, selectThreads } from "./workbenchModel";

const metrics = [{ metric_id: "M01", name: "支付成功金额", unit: "cent", supported_dimensions: ["region", "channel"] },
  { metric_id: "M04", name: "支付订单数", unit: "count", supported_dimensions: ["channel"] }];
const snapshot = { answer_result_id: "r1", query_spec: { metric_ids: ["M01"], group_by: ["channel"],
  period: { start: "2026-02-01", end: "2026-03-01" }, filters: [] },
  facts: { result_id: "r1", metric_ids: ["M01"], totals: { M01: 0 }, rows: [{ channel: "线上", M01: 0 }, { channel: "线下", M01: null }] } };

describe("single result identity and truthful display", () => {
  it("uses real zero and never replaces it with a supporting tool result", () => {
    const result = resultFor({ ...snapshot, tool_summaries: [{ summary: JSON.stringify({ totals: { M01: 99999 } }) }] }, metrics)!;
    expect(result.values[0].display).toBe("0.00 元");
    expect(result.charts[0].series[0].data).toEqual([0, null]);
  });
  it("does not invent a result for a plain model answer", () => {
    expect(resultFor({ answer: "猜测是100元", facts: { totals: { M01: 10000 } } }, metrics)).toBeNull();
  });
  it("rejects mismatched anchor ids", () => {
    expect(resultFor({ ...snapshot, answer_result_id: "other" }, metrics)).toBeNull();
  });
  it("formats unknown as unknown and respects counts", () => {
    expect(displayValue(null, "cent")).toBe("—");
    expect(displayValue(125, "count")).toBe("125 单");
    expect(displayValue(125, "cent")).toBe("1.25 元");
  });
  it("does not put counts and money on the same numerical axis", () => {
    const mixed = resultFor({ ...snapshot, query_spec: { ...snapshot.query_spec, metric_ids: ["M01", "M04"] },
      facts: { ...snapshot.facts, metric_ids: ["M01", "M04"], totals: { M01: 100, M04: 2 },
        rows: [{ channel: "线上", M01: 100, M04: 1 }, { channel: "线下", M01: null, M04: 1 }] } }, metrics)!;
    expect(mixed.charts).toHaveLength(2);
  });
  it("renders totals with no invented chart for a single number", () => {
    expect(resultFor({ ...snapshot, query_spec: { ...snapshot.query_spec, group_by: [] }, facts: { ...snapshot.facts, rows: [] } }, metrics)!.charts).toHaveLength(0);
  });
  it("does not present limited groups as the complete business total", () => {
    const result = resultFor({ ...snapshot, query_spec: { ...snapshot.query_spec, limit: 1 }, facts: { ...snapshot.facts, rows: [snapshot.facts.rows[0]] } }, metrics)!;
    expect(result.limitations.some(text => text.includes("返回分组范围"))).toBe(true);
  });
  it("carries aggregate route evidence into the result", () => {
    const result = resultFor({
      ...snapshot,
      result_evidence: {
        source_routes: [
          { metric_id: "M01", view: "dm_cash_daily", status: "hit", fallback_used: "false" },
        ],
      },
    }, metrics)!;
    expect(result.sourceRoutes[0]).toMatchObject({
      metric_id: "M01",
      view: "dm_cash_daily",
      status: "hit",
    });
  });
});

describe("dates, available questions and server threads", () => {
  it("converts leap months without locale or timezone shifts", () => {
    expect(exclusiveEnd("2024-02-29")).toBe("2024-03-01");
    expect(inclusivePeriod({ start: "2024-02-01", end: "2024-03-01" })).toEqual({ start: "2024-02-01", end: "2024-02-29" });
  });
  it("uses actual coverage and available metrics for starter questions", () => {
    const questions = starterQuestions(metrics, { start: "2026-01-02", end: "2026-02-28" });
    expect(questions[0]).toContain("2026年2月");
    expect(questions.some(q => q.includes("净收款"))).toBe(false);
    expect(starterQuestions(metrics, { start: null, end: null })).toEqual([]);
  });
  it("never shows knowledge threads in the analysis conversation rail", () => {
    expect(selectThreads([{ thread_id: "a", workspace: "analysis" }, { thread_id: "k", workspace: "knowledge" }]).map(t => t.thread_id)).toEqual(["a"]);
  });
});

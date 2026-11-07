import { describe, expect, it } from "vitest";

import { acceptResult, initialResultState, type ResultState } from "./resultModel";

const RESULT = { kpis: [], table_rows: [], chart: {}, change_hint: null, evidence: {}, display_notes: [], model_text_safe: [], requires_manual_review: false, contains_sql: false };

describe("resultModel（计划 T15：只接受当前 run 的结果）", () => {
  it("旧 run 响应晚到被丢弃", () => {
    const state: ResultState = { ...initialResultState, activeRunId: "new" };
    expect(acceptResult(state, { run_id: "old", revision: 1, result: RESULT })).toBe(state);
  });

  it("匹配活动 run 时更新结果并清除更新中", () => {
    const state: ResultState = { ...initialResultState, activeRunId: "new", updating: true };
    const next = acceptResult(state, { run_id: "new", revision: 1, result: RESULT });
    expect(next).not.toBe(state);
    expect(next.result).toEqual(RESULT);
    expect(next.updating).toBe(false);
  });

  it("条件修订号不匹配时丢弃", () => {
    const state: ResultState = { ...initialResultState, activeRunId: "r", revision: 2 };
    expect(acceptResult(state, { run_id: "r", revision: 1, result: RESULT })).toBe(state);
  });

  it("无修订号约束时接受", () => {
    const state: ResultState = { ...initialResultState, activeRunId: "r", revision: null };
    const next = acceptResult(state, { run_id: "r", revision: null, result: RESULT });
    expect(next.result).toEqual(RESULT);
  });
});

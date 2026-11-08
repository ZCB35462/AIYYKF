import { describe, expect, it } from "vitest";

import { STATUS_VIEW, statusView, type RunStatus } from "./statuses";

describe("统一状态表（计划 §3 统一状态）", () => {
  it("覆盖计划列出的 13 种状态", () => {
    const expected: RunStatus[] = [
      "idle",
      "running",
      "needs_clarification",
      "completed",
      "ungrounded",
      "truncated",
      "no_data",
      "insufficient_evidence",
      "conflict",
      "denied",
      "budget_exceeded",
      "failed",
      "cancelled",
      "interrupted",
      "stale",
    ];
    for (const s of expected) {
      expect(STATUS_VIEW[s], `missing status: ${s}`).toBeTruthy();
    }
  });

  it("每种状态都有中文文案和下一步动作", () => {
    for (const [, v] of Object.entries(STATUS_VIEW)) {
      expect(v.label.length).toBeGreaterThan(0);
      expect(v.next.length).toBeGreaterThan(0);
    }
  });

  it("no_data 是业务结果，不是故障色", () => {
    expect(statusView("no_data").tone).not.toBe("danger");
    expect(statusView("no_data").label).toContain("无数据");
  });

  it("truncated 说明是输出上限导致的（A15）", () => {
    const v = statusView("truncated");
    expect(v.label).toContain("截断");
    expect(v.next).toContain("缩小");
  });

  it("ungrounded 明确说数字没有查询证据支撑（A13）", () => {
    const v = statusView("ungrounded");
    expect(v.tone).toBe("danger");
    expect(v.label).toContain("未经查询验证");
    expect(v.next).toContain("证据");
  });

  it("interrupted 给出检查后恢复动作", () => {
    const v = statusView("interrupted");
    expect(v.next).toContain("恢复");
  });

  it("未知状态回退为中性展示且不抛错", () => {
    const v = statusView("mystery_state");
    expect(v.tone).toBe("neutral");
    expect(v.label).toContain("mystery_state");
  });

  it("故障类状态用 danger 色，进行中用 info 色", () => {
    expect(statusView("failed").tone).toBe("danger");
    expect(statusView("denied").tone).toBe("danger");
    expect(statusView("running").tone).toBe("info");
  });
});

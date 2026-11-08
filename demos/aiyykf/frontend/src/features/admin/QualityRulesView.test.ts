import { describe, it, expect } from "vitest";
import {
  blockingRules,
  ruleCategories,
  rulesBySeverity,
  severityView,
  ruleSummary,
  type QualityRuleIndex,
  type QualityRuleView,
} from "./QualityRulesView";

function rule(over: Partial<QualityRuleView> = {}): QualityRuleView {
  return {
    code: "QR-REF-001",
    name: "孤儿退款检查",
    category: "一致性",
    severity: "blocker",
    expression: "refund without matching payment",
    rationale: "孤儿退款会让净收款虚高",
    on_fail: "block_activation",
    blocks_activation: true,
    ...over,
  };
}

const index: QualityRuleIndex = {
  version: "v1",
  updated_at: "2026-11-08",
  standards: [],
  rules: [
    rule(),
    rule({ code: "QR-DUP-002", name: "重复事件检查", severity: "warning", blocks_activation: false, on_fail: "report_only" }),
    rule({ code: "QR-NAM-003", name: "空值检查", severity: "info", blocks_activation: false, on_fail: "report_only" }),
  ],
  severity_counts: { blocker: 1, warning: 1, info: 1 },
};

describe("T42 质量规则库视图", () => {
  it("级别有中文名与色调", () => {
    expect(severityView("blocker").label).toBe("阻断");
    expect(severityView("blocker").blocking).toBe(true);
    expect(severityView("warning").label).toBe("告警");
    expect(severityView("warning").blocking).toBe(false);
    expect(severityView("info").label).toBe("提示");
  });

  it("未知级别不当成阻断（宁可漏拦也不误拦）", () => {
    const v = severityView("mystery");
    expect(v.label).toBe("mystery");
    expect(v.blocking).toBe(false);
    expect(v.tone).toBe("neutral");
  });

  it("阻断规则可单独取出", () => {
    expect(blockingRules(index).map((r) => r.code)).toEqual(["QR-REF-001"]);
    expect(blockingRules(null)).toEqual([]);
  });

  it("按级别分组，顺序固定为 阻断→告警→提示", () => {
    const g = rulesBySeverity(index);
    expect(g.map((x) => x.severity)).toEqual(["blocker", "warning", "info"]);
    expect(g[0].rules.length).toBe(1);
  });

  it("没有某级别时该组不出现", () => {
    const only: QualityRuleIndex = { ...index, rules: [rule()] };
    expect(rulesBySeverity(only).map((x) => x.severity)).toEqual(["blocker"]);
  });

  it("类别去重且顺序稳定", () => {
    const c = ruleCategories(index);
    expect(c).toEqual(["一致性"]);
    expect(c.length).toBe(new Set(c).size);
  });

  it("规则摘要带编号与级别", () => {
    const s = ruleSummary(rule());
    expect(s).toContain("QR-REF-001");
    expect(s).toContain("孤儿退款检查");
    expect(s).toContain("阻断");
  });
});

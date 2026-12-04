import { describe, it, expect } from "vitest";
import type { CaliberCitation } from "../../app/contracts";
import {
  caliberHistory,
  caliberSummary,
  isShowableCitation,
  showableCitations,
  versionBadges,
} from "./caliberView";

function cite(over: Partial<CaliberCitation> = {}): CaliberCitation {
  return {
    metric_id: "M02",
    name: "成功退款金额",
    semver: "2.0.0",
    definition: "退款事件成功金额合计",
    includes: ["退款成功事件"],
    excludes: ["退款失败事件"],
    unit: "分",
    grain_note: "按天",
    valid_from: "2026-02-01",
    valid_to: null,
    change_reason: "退款归属口径由原支付期调整为退款发生期",
    approved_by: "业务负责人 - 营销总监",
    source_version: "v1",
    ...over,
  };
}

describe("T33 口径展示", () => {
  it("摘要同时给出指标名和版本号", () => {
    const line = caliberSummary([cite(), cite({ metric_id: "M01", name: "支付成功金额", semver: "1.0.0" })]);
    expect(line).toContain("成功退款金额 v2.0.0");
    expect(line).toContain("支付成功金额 v1.0.0");
  });

  it("空列表摘要为空", () => {
    expect(caliberSummary([])).toBe("");
  });

  it("没有版本号的口径不上卡", () => {
    // 半截的口径比没有口径更危险 —— 它会让人以为口径是确定的
    expect(isShowableCitation(cite({ semver: "" }))).toBe(false);
    expect(isShowableCitation(cite({ metric_id: "" }))).toBe(false);
  });

  it("过滤掉半截的口径引用", () => {
    const out = showableCitations([cite(), cite({ semver: "" })]);
    expect(out.length).toBe(1);
    expect(out[0].metric_id).toBe("M02");
  });

  it("版本徽章用中文指标名", () => {
    const badges = versionBadges({ M02: "2.0.0", M01: "1.0.0" }, { M02: "成功退款金额" });
    expect(badges.length).toBe(2);
    expect(badges[0].label).toBe("成功退款金额");
    expect(badges[0].version).toBe("2.0.0");
    // 没有中文名的退回指标号
    expect(badges[1].label).toBe("M01");
  });

  it("没有版本映射时不产生徽章", () => {
    expect(versionBadges(undefined, {})).toEqual([]);
    expect(versionBadges({}, {})).toEqual([]);
  });

  it("空版本的指标不进徽章", () => {
    expect(versionBadges({ M02: "" }, {})).toEqual([]);
  });

  it("变更历史单版起步、列表可扩展（计划 25 R3）", () => {
    const c = cite({ semver: "2.0.0", valid_from: "2026-02-01", valid_to: null });
    const history = caliberHistory(c);
    expect(history.length).toBe(1);
    expect(history[0].version).toBe("2.0.0");
    expect(history[0].current).toBe(true);
    expect(history[0].validFrom).toBe("2026-02-01");
    expect(caliberHistory(cite({ semver: "" }))).toEqual([]);
  });
});

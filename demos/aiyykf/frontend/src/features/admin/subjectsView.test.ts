// P6-B：主题与指标浏览 —— 16 主题/成熟度/非权威徽标/sample 脱敏表格。

import { describe, expect, it } from "vitest";

import {
  buildSampleView,
  buildSubjectsView,
  maskSampleCell,
  metricRowView,
} from "./DocumentsMetricsPage";
import type { EnterpriseMetricView, EnterpriseSubjectView } from "./api";

const SUBJECT_IDS = [
  "sales_received", "expense", "hr_attendance", "quality", "security",
  "recruitment", "procurement", "warehouse", "fulfillment", "aftersale",
  "training", "assets", "finance", "legal", "visits", "meetings",
];

function metric(over: Partial<EnterpriseMetricView> = {}): EnterpriseMetricView {
  return {
    id: "received_amount",
    label: "回款金额",
    unit: "cent",
    time_field: "实收日期",
    agg: "sum",
    derived: false,
    source_table: "ent_payment_received",
    authoritative: true,
    ...over,
  };
}

function subject(i: number, over: Partial<EnterpriseSubjectView> = {}): EnterpriseSubjectView {
  return {
    subject: SUBJECT_IDS[i],
    name: "主题" + String(i),
    grain: "明细",
    publishable: i % 2 === 0,
    limitations: [],
    metrics: [metric()],
    dimensions: [],
    ...over,
  };
}

describe("主题与指标视图", () => {
  it("16 个主题列表 + 名称与成熟度徽标", () => {
    const view = buildSubjectsView(SUBJECT_IDS.map((_, i) => subject(i)), "", false);
    expect(view.kind).toBe("ready");
    expect(view.subjects).toHaveLength(16);
    expect(view.subjects[0].maturityText).toBe("可发布");
    expect(view.subjects[1].maturityText).toBe("未成熟");
    expect(view.subjects[0].maturityTone).toBe("hit");
  });

  it("加载/空/失败三态", () => {
    expect(buildSubjectsView(null, "", true).kind).toBe("loading");
    expect(buildSubjectsView([], "", false).kind).toBe("empty");
    expect(buildSubjectsView(null, "无权访问", false).kind).toBe("error");
  });

  it("指标表行：单位/时间字段/聚合/派生", () => {
    const row = metricRowView(metric({ derived: true, unit: "count", agg: "count" }));
    expect(row.unit).toBe("count");
    expect(row.timeField).toBe("实收日期");
    expect(row.agg).toBe("count");
    expect(row.derivedText).toBe("派生");
  });

  it("非权威来源显示 ⚠ 仅展示/质量；权威无徽标", () => {
    const warn = metricRowView(metric({ authoritative: false }));
    expect(warn.authoritative).toBe(false);
    expect(warn.warnBadge).toContain("仅展示/质量");
    const ok = metricRowView(metric());
    expect(ok.warnBadge).toBe("");
  });

  it("sample 表格：5 行脱敏、缺失显示 —", () => {
    const rows = [
      { 回款编号: "r1", 金额: 10000, 备注: "password=abc123" },
      { 回款编号: "r2", 金额: null, 备注: "" },
    ];
    const view = buildSampleView(rows);
    expect(view.kind).toBe("ready");
    expect(view.columns).toEqual(["回款编号", "金额", "备注"]);
    expect(view.cells).toHaveLength(2);
    expect(view.cells[0][2]).not.toContain("abc123");
    expect(view.cells[1][1]).toBe("—");
    // 超过 5 行只取 5 行
    expect(buildSampleView(Array.from({ length: 8 }, (_, i) => ({ a: i }))).cells).toHaveLength(5);
  });

  it("sample 空/形状不符 → 空表", () => {
    expect(buildSampleView([]).kind).toBe("empty");
    expect(buildSampleView(null).kind).toBe("empty");
    expect(buildSampleView([1, 2]).kind).toBe("empty");
  });

  it("sample 单元格凭据掩码", () => {
    expect(maskSampleCell("sk-abcdef123456")).toBe("***");
    expect(maskSampleCell(null)).toBe("—");
  });
});

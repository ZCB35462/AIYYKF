import { describe, expect, it } from "vitest";

import type { ChartSpec } from "./contracts";
import { applyTopN, decideChartType, toEChartsOption, workCardFor } from "./chartSpec";

const SPEC: ChartSpec = {
  type: "bar",
  categories: ["M01", "M02", "M03"],
  series: [{ name: "value_cents", data: [30000, 10000, 20000] }],
  unit: "cent",
  display_unit: "yuan",
};

describe("toEChartsOption", () => {
  it("converts cents to yuan when unit=cent and display_unit=yuan", () => {
    const option = toEChartsOption(SPEC);
    expect((option.series[0] as { data: number[] }).data).toEqual([300, 100, 200]);
  });

  it("maps category ids to display labels when provided", () => {
    const option = toEChartsOption(SPEC, {
      M01: "支付成功金额",
      M02: "成功退款金额",
      M03: "期间净收款",
    });
    expect(option.xAxis.data).toEqual(["支付成功金额", "成功退款金额", "期间净收款"]);
  });

  it("falls back to raw ids without labels and never mutates the input", () => {
    const option = toEChartsOption(SPEC);
    expect(option.xAxis.data).toEqual(["M01", "M02", "M03"]);
    expect(SPEC.series[0].data).toEqual([30000, 10000, 20000]);
  });

  it("keeps bare values when there is no cent→yuan conversion", () => {
    const option = toEChartsOption({
      type: "bar",
      categories: ["a", "b"],
      series: [{ name: "count", data: [3, 5] }],
    });
    expect((option.series[0] as { data: number[] }).data).toEqual([3, 5]);
  });

  it("shows value labels on bars in display unit", () => {
    const option = toEChartsOption(SPEC);
    const s = option.series[0];
    expect(s.label.show).toBe(true);
    // ECharts calls series label formatter with a params object (params.value
    // is the rendered data point), not a bare number
    expect(
      s.label.formatter({ value: (option.series[0] as { data: number[] }).data[0] })
    ).toBe("¥300.00");
  });

  it("shows a legend only for multi-series charts", () => {
    const single = toEChartsOption(SPEC);
    expect(single.legend).toBeUndefined();
    const multi = toEChartsOption({
      type: "bar",
      categories: ["M01", "M02"],
      series: [
        { name: "支付", data: [1, 2] },
        { name: "退款", data: [2, 1] },
      ],
      unit: "cent",
      display_unit: "yuan",
    });
    expect(multi.legend?.data).toEqual(["支付", "退款"]);
  });
});

describe("decideChartType（C03 图表规则）", () => {
  it("混合单位不混同一数值轴", () => {
    const decision = decideChartType("bar", [
      { unit: "cent", data: [30000] },
      { unit: "件", data: [500] },
    ]);
    expect(decision.ok).toBe(false);
    if (!decision.ok) {
      expect(decision.code).toBe("mixed_units");
      expect(decision.units).toEqual(["cent", "件"]);
    }
  });

  it("同一单位的 series 可以共用一个数值轴", () => {
    const decision = decideChartType("bar", [
      { unit: "cent", data: [30000] },
      { unit: "cent", data: [10000] },
    ]);
    expect(decision).toEqual({ ok: true, type: "bar", unit: "cent" });
  });

  it("负值不用饼图", () => {
    const decision = decideChartType("pie", [{ unit: "cent", data: [300, -50] }]);
    expect(decision.ok).toBe(false);
    if (!decision.ok) {
      expect(decision.code).toBe("negative_pie");
    }
  });

  it("同样的负值序列可以用柱图", () => {
    expect(decideChartType("bar", [{ unit: "cent", data: [300, -50] }]).ok).toBe(true);
  });

  it("金额（cent）和人数（count）并列时拒绝共轴", () => {
    const decision = decideChartType("bar", [
      { unit: "cent", data: [30000] },
      { unit: "count", data: [42] },
    ]);
    expect(decision.ok).toBe(false);
    if (!decision.ok) {
      expect(decision.code).toBe("mixed_units");
    }
  });

  // --- V03 / Review Focus #4：Top N 截断必须有显式说明 ----------------------

describe("applyTopN", () => {
  const rows = {
    categories: ["华东", "华西", "华南", "华北"],
    series: [{ name: "支付成功金额", unit: "cent", data: [400, 300, 200, 100] }],
  };

  it("截断时给出显式说明与被省略项数", () => {
    const out = applyTopN(rows, 2);
    expect(out.truncated).toBe(true);
    expect(out.dropped).toBe(2);
    expect(out.categories).toEqual(["华东", "华西"]);
    expect(out.note).toContain("前 2 项");
    expect(out.note).toContain("共 4 项");
    expect(out.note).toContain("已省略");
  });

  it("截断只保留真实 Top 值，不补 0、不造「其他」假聚合", () => {
    const out = applyTopN(rows, 3);
    expect(out.series[0].data).toEqual([400, 300, 200]);
    expect(out.categories).not.toContain("其他");
    expect(out.series[0].data).not.toContain(0);
  });

  it("未截断时不加说明", () => {
    const out = applyTopN(rows, 10);
    expect(out.truncated).toBe(false);
    expect(out.dropped).toBe(0);
    expect(out.note).toBeNull();
    expect(out.categories).toHaveLength(4);
  });

  it("负值参与排序截断（按真实值保留最大的前 N）", () => {
    const out = applyTopN(
      { categories: ["A", "B", "C"], series: [{ name: "净额", data: [-50, 300, -200] }] },
      2
    );
    expect(out.categories).toEqual(["B", "A"]);
    expect(out.series[0].data).toEqual([300, -50]);
    expect(out.note).toContain("已省略");
  });
});

describe("workCardFor", () => {
  it("按 WorkPackage.kind 选择结果卡", () => {
    expect(workCardFor("single")).toBe("kpi");
    expect(workCardFor("rank")).toBe("table");
    expect(workCardFor("trend")).toBe("trend");
    expect(workCardFor("compare")).toBe("compare");
    expect(workCardFor("reconcile")).toBe("compare");
    expect(workCardFor("definition")).toBe("notice");
    expect(workCardFor("unsupported")).toBe("notice");
  });
});

  it("非负值可以用饼图", () => {
    const decision = decideChartType("pie", [{ unit: "件", data: [3, 5] }]);
    expect(decision).toEqual({ ok: true, type: "pie", unit: "件" });
  });

  it("null 空档（比值 undefined）不参与负值判断", () => {
    expect(decideChartType("pie", [{ unit: "件", data: [null, 5] }]).ok).toBe(true);
  });

  it("未声明单位不构成混合单位，但明确标为 unknown", () => {
    const decision = decideChartType("bar", [{ data: [1] }, { data: [2] }]);
    expect(decision).toEqual({ ok: true, type: "bar", unit: "unknown" });
  });
});

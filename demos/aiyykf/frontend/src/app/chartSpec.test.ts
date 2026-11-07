import { describe, expect, it } from "vitest";

import type { ChartSpec } from "./contracts";
import { toEChartsOption } from "./chartSpec";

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

import { describe, it, expect } from "vitest";
import { contractComplete } from "./DataProductCard";
import type { DataProductSummary } from "./contracts";

function product(over: Partial<DataProductSummary> = {}): DataProductSummary {
  return {
    id: "DP-CASH-001",
    name: "现金经营分析集",
    domain: "营销域/支付",
    layer: "ADS",
    serving_table: "ads_cash_metric",
    grain: "按天",
    metric_count: 3,
    metrics: ["M01", "M02", "M03"],
    consumers: ["ChatBI"],
    freshness: "T+1 每日 07:00",
    caliber_version: "2.0.0",
    quality_gate: ["QR-REF-001", "QR-CAL-008"],
    ...over,
  };
}

describe("T42b 数据产品契约完整性", () => {
  it("三项齐备才是完整契约", () => {
    expect(contractComplete(product())).toBe(true);
  });

  it("缺口径版本 —— 不完整", () => {
    expect(contractComplete(product({ caliber_version: "" }))).toBe(false);
  });

  it("缺质量门禁 —— 不完整", () => {
    expect(contractComplete(product({ quality_gate: [] }))).toBe(false);
  });

  it("缺新鲜度 —— 不完整", () => {
    expect(contractComplete(product({ freshness: "" }))).toBe(false);
  });

  it("三样缺一都不算完整（契约不能有半截）", () => {
    expect(contractComplete(product({ caliber_version: "", freshness: "" }))).toBe(false);
  });
});

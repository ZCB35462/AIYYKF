import { describe, expect, it } from "vitest";

import type { ResultBlock } from "./resultPackage";
import {
  buildChangeHintBody,
  buildResultBlocks,
  pickLatestRun,
  resolvePeriodMode,
  restoreResultBlocks,
} from "./resultPackage";

// ---------------------------------------------------------------------------
// 1. run 选择：晚到的旧响应不得覆盖新结果
// ---------------------------------------------------------------------------

describe("pickLatestRun", () => {
  it("A/B 先后返回后，晚到的 A 不覆盖 B", () => {
    const runA = { run_id: "run-a", seq: 1, result: { tag: "A" } };
    const runB = { run_id: "run-b", seq: 2, result: { tag: "B" } };
    // 先 A 后 B：B 是新结果
    let current = pickLatestRun(null, runA);
    current = pickLatestRun(current, runB);
    expect(current.result.tag).toBe("B");
    // 晚到的旧响应 A 再到达：不得覆盖 B
    current = pickLatestRun(current, { run_id: "run-a", seq: 1, result: { tag: "A-late" } });
    expect(current.result.tag).toBe("B");
  });

  it("同一 run_id 按到达顺序后者胜", () => {
    const first = { run_id: "run-a", seq: 1, result: { tag: "first" } };
    const again = { run_id: "run-a", seq: 1, result: { tag: "again" } };
    const current = pickLatestRun(first, again);
    expect(current.result.tag).toBe("again");
  });

  it("发起顺序新的 run 胜出，与到达顺序无关", () => {
    const older = { run_id: "run-a", seq: 1, result: { tag: "old" } };
    const newer = { run_id: "run-b", seq: 3, result: { tag: "new" } };
    // 新 run 先到、旧 run 后到 —— 仍保新
    let current = pickLatestRun(null, newer);
    current = pickLatestRun(current, older);
    expect(current.result.tag).toBe("new");
  });
});

// ---------------------------------------------------------------------------
// 2. 结果块：共享 run_id / 混合单位 / 跨版本 / undefined 显示
// ---------------------------------------------------------------------------

const BASE_INPUT = {
  run_id: "run-1",
  kpis: [
    { metric_id: "M01", label: "支付成功金额", value: 10_000, unit: "cent" },
    { metric_id: "M02", label: "成功退款金额", value: 3_000, unit: "cent" },
  ],
  categories: ["2026-01", "2026-02"],
  series: [
    { name: "支付", unit: "cent", data: [10_000, 0] },
    { name: "退款", unit: "cent", data: [3_000, 0] },
  ],
};

function blockOf(blocks: ResultBlock[], kind: ResultBlock["kind"]): ResultBlock | undefined {
  return blocks.find((b) => b.kind === kind);
}

describe("buildResultBlocks", () => {
  it("KPI/表/图/差值/证据块共享同一 run_id", () => {
    const blocks = buildResultBlocks({
      ...BASE_INPUT,
      rows: [{ metric_id: "M01", value_cents: 10_000 }],
      change: { base_cents: 12_000, current_cents: 10_000 },
      evidence: { queried_at: "2026-03-01T00:00:00+00:00" },
    });
    expect(blocks.length).toBeGreaterThanOrEqual(5);
    for (const b of blocks) expect(b.run_id).toBe("run-1");
  });

  it("混合单位不混单轴：拒绝单轴图并按单位拆轴", () => {
    const blocks = buildResultBlocks({
      run_id: "run-2",
      kpis: [
        { metric_id: "M01", value: 10_000, unit: "cent" },
        { metric_id: "M04", value: 12, unit: "count", unit_label: "单" },
      ],
      categories: ["2026-01", "2026-02"],
      series: [
        { name: "支付金额", unit: "cent", data: [10_000, 8_000] },
        { name: "支付订单数", unit: "count", data: [12, 9] },
      ],
    });
    const chart = blockOf(blocks, "chart");
    expect(chart && chart.kind === "chart" ? chart.rendered : true).toBe(false);
    if (chart && chart.kind === "chart") {
      expect(chart.code).toBe("mixed_units");
      // 不混轴：拆成每轴单位唯一的单轴图
      expect(chart.byUnit.map((g) => g.unit).sort()).toEqual(["cent", "count"]);
      for (const group of chart.byUnit) {
        expect(group.spec?.unit).toBe(group.unit);
      }
    }
  });

  it("同单位多系列允许单轴图", () => {
    const chart = blockOf(buildResultBlocks(BASE_INPUT), "chart");
    expect(chart && chart.kind === "chart" ? chart.rendered : false).toBe(true);
  });

  it("单值输出不强行造空图", () => {
    const blocks = buildResultBlocks({
      run_id: "run-3",
      kpis: [{ metric_id: "M03", value: 7_000, unit: "cent" }],
      categories: ["2026-01"],
      series: [{ name: "净收款", unit: "cent", data: [7_000] }],
    });
    const chart = blockOf(blocks, "chart");
    expect(chart && chart.kind === "chart" ? chart.rendered : true).toBe(false);
    if (chart && chart.kind === "chart") expect(chart.code).toBe("single_value");
  });

  it("跨口径版本不出裸差值（防御性契约，单版化后不触发）", () => {
    // 计划 25 R3：正常路径两期恒为当前版、直接给差值；
    // 异常载荷（版本不一致）仍兜底不出裸差值 —— 校验保留，无 notice 横幅。
    const blocks = buildResultBlocks({
      run_id: "run-4",
      kpis: [{ metric_id: "M02", value: 2_000, unit: "cent" }],
      change: {
        base_cents: 3_000,
        current_cents: 2_000,
        base_version: "1.0.0",
        current_version: "2.0.0",
      },
    });
    const delta = blockOf(blocks, "delta");
    expect(delta && delta.kind === "delta" ? delta.delta_cents : 0).toBeNull();
    if (delta && delta.kind === "delta") {
      expect(delta.comparable).toBe(false);
      expect(delta.display).toBe("—");
      expect(delta.reason).toContain("1.0.0");
    }
  });

  it("单版口径下差值直接给出（计划 25 R3）", () => {
    const blocks = buildResultBlocks({
      run_id: "run-4b",
      kpis: [],
      change: {
        base_cents: 3_000,
        current_cents: 2_000,
        base_version: "2.0.0",
        current_version: "2.0.0",
      },
    });
    const delta = blockOf(blocks, "delta");
    expect(delta && delta.kind === "delta" ? delta.delta_cents : null).toBe(-1_000);
    if (delta && delta.kind === "delta") {
      expect(delta.comparable).toBe(true);
      expect(delta.reason).toBeUndefined();
    }
  });

  it("服务端判 same_metric_version=false 时同样不出差值", () => {
    const blocks = buildResultBlocks({
      run_id: "run-5",
      kpis: [],
      change: {
        base_cents: 3_000,
        current_cents: 2_000,
        comparability: { same_metric_version: false, ready: false },
      },
    });
    const delta = blockOf(blocks, "delta");
    expect(delta && delta.kind === "delta" ? delta.delta_cents : 0).toBeNull();
  });

  it("同版本可比时照常给差值", () => {
    const blocks = buildResultBlocks({
      run_id: "run-6",
      kpis: [],
      change: { base_cents: 12_000, current_cents: 10_000, base_version: "2.0.0", current_version: "2.0.0" },
    });
    const delta = blockOf(blocks, "delta");
    expect(delta && delta.kind === "delta" ? delta.delta_cents : null).toBe(-2_000);
    if (delta && delta.kind === "delta") expect(delta.display).toBe("-20.00 元");
  });

  it("undefined/缺失值显示 —，不是 0", () => {
    const blocks = buildResultBlocks({
      run_id: "run-7",
      kpis: [
        { metric_id: "M01", value: 10_000, unit: "cent" },
        { metric_id: "M02", value: null, unit: "cent" },
        { metric_id: "M03", value: undefined, unit: "cent" },
      ],
      rows: [{ metric_id: "M02", value_cents: null, note: undefined }],
      change: { base_cents: null, current_cents: 10_000 },
      evidence: { queried_at: "2026-03-01T00:00:00+00:00", data_cutoff: null },
    });
    const kpi = blockOf(blocks, "kpi");
    if (kpi && kpi.kind === "kpi") {
      expect(kpi.items[0].display).toBe("100.00 元");
      expect(kpi.items[1].display).toBe("—");
      expect(kpi.items[2].display).toBe("—");
    }
    const table = blockOf(blocks, "table");
    if (table && table.kind === "table") {
      expect(table.rows[0].value_cents).toBe("—");
      expect(table.rows[0].note).toBe("—");
    }
    const delta = blockOf(blocks, "delta");
    if (delta && delta.kind === "delta") expect(delta.display).toBe("—");
    // 水位未知显示 —，绝不以查询时刻冒充
    const evidence = blockOf(blocks, "evidence");
    if (evidence && evidence.kind === "evidence") {
      expect(evidence.data_cutoff_display).toBe("—");
      expect(evidence.batch_display).toBe("—");
    }
  });
});

// ---------------------------------------------------------------------------
// 3. 旧历史缺依赖不渲染敏感内容
// ---------------------------------------------------------------------------

describe("restoreResultBlocks", () => {
  it("旧历史缺依赖（run_id/证据/口径）→ fail-closed，不恢复敏感内容", () => {
    const legacy = {
      // 旧整包格式：带敏感内容，但依赖不全
      sqls: ["SELECT * FROM dm_payment_daily"],
      rows: [{ event_id: "e-1", amount_cent: 10_000 }],
      record_refs: ["e-1"],
      kpis: [{ metric_id: "M01", value: 10_000, unit: "cent" }],
    };
    const restored = restoreResultBlocks(legacy);
    expect(restored.ok).toBe(false);
    expect(restored.blocks).toEqual([]);
    const dump = JSON.stringify(restored);
    expect(dump).not.toContain("dm_payment_daily");
    expect(dump).not.toContain("e-1");
  });

  it("依赖齐全也只恢复非敏感块：SQL/明细/单据 id 不恢复", () => {
    const stored = {
      run_id: "run-9",
      metric_versions: { M01: "1.0.0" },
      result_evidence: { queried_at: "2026-03-01T00:00:00+00:00", data_cutoff: null },
      kpis: [{ metric_id: "M01", value: 10_000, unit: "cent" }],
      sqls: ["SELECT * FROM dm_refund_daily"],
      rows: [{ event_id: "e-2" }],
      record_refs: ["e-2"],
    };
    const restored = restoreResultBlocks(stored);
    expect(restored.ok).toBe(true);
    expect(blockOf(restored.blocks, "kpi")).toBeTruthy();
    expect(blockOf(restored.blocks, "table")).toBeUndefined();
    const dump = JSON.stringify(restored);
    expect(dump).not.toContain("dm_refund_daily");
    expect(dump).not.toContain("e-2");
  });

  it("不可解析载荷一律不恢复", () => {
    expect(restoreResultBlocks(null).ok).toBe(false);
    expect(restoreResultBlocks("{}").blocks).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// 4. change-hint 请求体：base/current 两期结构化事实
// ---------------------------------------------------------------------------

describe("buildChangeHintBody", () => {
  it("补 base/current 事实（period/metric_ids/version/unit/currency/cents），不发可比标志", () => {
    const body = buildChangeHintBody(
      {
        cents: 3_000,
        period: { start: "2026-01-01", end: "2026-02-01" },
        metric_ids: ["M02"],
        version: "1.0.0",
        unit: "cent",
        currency: "CNY",
      },
      {
        cents: 2_000,
        period: { start: "2026-02-01", end: "2026-03-01" },
        metric_ids: ["M02"],
        version: "2.0.0",
        unit: "cent",
        currency: "CNY",
      }
    );
    expect(body.base_cents).toBe(3_000);
    expect(body.current_cents).toBe(2_000);
    expect(body.base.version).toBe("1.0.0");
    expect(body.current.version).toBe("2.0.0");
    expect(body.base.period).toEqual({
      start: "2026-01-01",
      end: "2026-02-01",
      tz: "Asia/Shanghai",
    });
    expect(body.base.metric_ids).toEqual(["M02"]);
    expect(body.base.unit).toBe("cent");
    expect(body.base.currency).toBe("CNY");
    // C02：客户端不再发「可比」结论标志，服务端按事实重算
    expect("comparability" in body).toBe(false);
  });

  it("完整自然月本期 → natural_month（基期不是本期减 30 天）", () => {
    expect(
      resolvePeriodMode({ start: "2026-02-01", end: "2026-03-01" })
    ).toBe("natural_month");
    expect(
      resolvePeriodMode({ start: "2026-02-01", end: "2026-02-28" })
    ).toBe("equal_length");
    expect(resolvePeriodMode(null)).toBe("equal_length");
  });
});

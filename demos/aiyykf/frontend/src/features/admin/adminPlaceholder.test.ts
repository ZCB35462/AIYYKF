import { describe, expect, it } from "vitest";

import { regressionRows } from "./FeedbackPage";

/**
 * L3 后台示例/占位清算 —— 纯函数行为测试（不读文件、不引 node API）。
 * 源码级「假数据/标注/空态」扫描在独立脚本 scripts/check_admin_placeholders.mjs。
 */

type Row = { type: string; content: string };
const asView = (accepted_fix: unknown) => ({ accepted_fix }) as never;

describe("regressionRows：回归明细只取真实改写记录", () => {
  const fix = {
    original_example: "历史订单本月退款，为什么没有算进去？",
    rewrite: "本月成功退款是否包含历史订单？",
    adjacent_counterexample: "上月下单、本月退款应计入哪期？",
  };

  it("无 accepted_fix 时返回空数组（走空态，不造示例行）", () => {
    expect(regressionRows(asView(null))).toEqual([]);
    expect(regressionRows(asView(undefined))).toEqual([]);
  });

  it("有记录时只输出原问题/同义改写/相邻反例三行真实内容", () => {
    const rows: Row[] = regressionRows(asView(fix));
    expect(rows.map((r) => r.type)).toEqual(["原问题", "同义改写", "相邻反例"]);
    expect(rows.map((r) => r.content)).toEqual([
      fix.original_example,
      fix.rewrite,
      fix.adjacent_counterexample,
    ]);
  });

  it("不生成虚构的「权限边界」行（无真实数据即无行）", () => {
    const rows: Row[] = regressionRows(asView(fix));
    expect(rows.some((r) => r.type === "权限边界")).toBe(false);
  });

  it("行结构仅含 type/content —— 无假结果列、无虚构说明字段", () => {
    const rows: Row[] = regressionRows(asView(fix));
    for (const row of rows) {
      expect(Object.keys(row).sort()).toEqual(["content", "type"]);
    }
  });

  it("部分记录只输出有内容的行，缺失字段不补占位", () => {
    const rows: Row[] = regressionRows(asView({ rewrite: "仅改写" }));
    expect(rows).toEqual([{ type: "同义改写", content: "仅改写" }]);
    expect(rows.some((r) => r.content === "待核验")).toBe(false);
  });
});

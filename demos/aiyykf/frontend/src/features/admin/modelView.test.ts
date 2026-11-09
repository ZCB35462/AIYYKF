// M1-V01：语义模型视图 —— 列表空/加载/失败/真实状态文案，
// 不显示静态「(示例)」假指标（数据只来自服务端语义模型接口）。

import { describe, expect, it } from "vitest";

import {
  buildModelGroups,
  buildModelView,
  modelStatusText,
} from "./DocumentsMetricsPage";
import type { ModelDetailView, SemanticModelEntry } from "./api";

function entry(over: Partial<SemanticModelEntry> = {}): SemanticModelEntry {
  return {
    model_id: "semantic-cash-v1",
    business_name: "现金域（支付/退款）双 DM 语义模型",
    version: "r1",
    status: "candidate",
    owner: "数据团队 - 营销数据组",
    metrics: ["M01", "M02", "M03"],
    dimensions: ["date", "region", "channel"],
    dm_source_summary: "现金域（支付/退款）双 DM 语义模型",
    watermark: "unknown",
    candidate_hash: "abc123",
    active_hash: "",
    affected_metrics: ["M01", "M02", "M03"],
    consumers: ["ai-application:chatbi"],
    validation: { state: "pending", blocking_reasons: [] },
    ...over,
  };
}

describe("语义模型列表视图", () => {
  it("加载中/空/失败三态分开", () => {
    expect(buildModelView(null, "", true).kind).toBe("loading");
    expect(buildModelView([], "", false).kind).toBe("empty");
    expect(buildModelView(null, "无权访问", false).kind).toBe("error");
    expect(buildModelView([entry()], "", false).kind).toBe("ready");
  });

  it("真实状态文案：已发布/待发布/验证阻断", () => {
    expect(modelStatusText("published")).toBe("已发布");
    expect(modelStatusText("candidate")).toBe("待发布");
    expect(modelStatusText("failed")).toBe("验证阻断");
    const rows = buildModelView(
      [entry({ status: "published" }), entry({ model_id: "m2", status: "failed" })],
      "",
      false
    ).rows;
    expect(rows[0].status_text).toBe("已发布");
    expect(rows[1].status_text).toBe("验证阻断");
  });

  it("水位未核验显示未知，不伪造新鲜度", () => {
    const rows = buildModelView([entry({ watermark: "unknown" })], "", false).rows;
    expect(rows[0].watermark).toContain("未知");
    expect(rows[0].watermark).not.toMatch(/\d{4}-\d{2}-\d{2}/);
  });

  it("视图不含静态「(示例)」假指标", () => {
    const view = buildModelView([entry()], "", false);
    expect(JSON.stringify(view)).not.toContain("(示例)");
    expect(JSON.stringify(view)).not.toContain("示例");
  });
});

describe("模型详情四组", () => {
  const detail: ModelDetailView = {
    model_id: "semantic-cash-v1",
    groups: {
      基础字段: { model_id: "semantic-cash-v1", business_name: "现金域语义模型", owner: "" },
      指标维度: { metrics: ["M01", "M02", "M03"], dimensions: ["date", "region", "channel"] },
      质量来源: { source_summary: "现金域语义模型", watermark: "unknown" },
      验证发布: { status: "candidate", consumers: ["unknown"] },
    },
    preview: { available: false, reason: "需要技术权限" },
  };

  it("四组齐全：基础字段/指标维度/质量来源/验证发布", () => {
    const groups = buildModelGroups(detail);
    expect(groups.map((g) => g.title)).toEqual([
      "基础字段",
      "指标维度",
      "质量来源",
      "验证发布",
    ]);
  });

  it("空字段如实显示 unknown，对象序列化不丢", () => {
    const groups = buildModelGroups(detail);
    const basic = groups[0];
    const owner = basic.fields.find(([k]) => k === "owner");
    expect(owner?.[1]).toBe("unknown");
    const md = groups[1];
    expect(md.fields.find(([k]) => k === "metrics")?.[1]).toContain("M03");
  });

  it("无详情时四组仍在（值为空），不显示示例数据", () => {
    const groups = buildModelGroups(null);
    expect(groups).toHaveLength(4);
    expect(JSON.stringify(groups)).not.toContain("示例");
  });
});

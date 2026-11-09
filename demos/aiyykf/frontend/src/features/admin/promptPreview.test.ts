// M2-O04：Prompt 运营视图 —— 候选/阻断原因/对照结果真实状态文案，
// 脱敏预览掩码密钥；空/加载/失败三态与「未验证(unknown)」不冒充通过。

import { describe, expect, it } from "vitest";

import {
  buildPromptOpsView,
  redactPromptText,
  type PromptOpsData,
} from "./AgentConfigPage";

function data(over: Partial<PromptOpsData> = {}): PromptOpsData {
  return {
    active: { revision: 2, candidate_hash: "abcdef1234567890" },
    gate: { state: "pending", blocking_reasons: [] },
    compare: [],
    loading: false,
    error: "",
    ...over,
  };
}

describe("脱敏预览", () => {
  it("掩码密钥类内容", () => {
    // 整段掩码（键名一并替换）：密钥内容绝不出现在预览里
    const masked = redactPromptText("api_key=sk-abcdef123456");
    expect(masked).toContain("***");
    expect(masked).not.toContain("sk-abcdef");
    const pw = redactPromptText("password: hunter2");
    expect(pw).not.toContain("hunter2");
    expect(redactPromptText("普通文本不受影响")).toBe("普通文本不受影响");
  });
});

describe("Prompt 运营视图", () => {
  it("加载中/失败三态分开", () => {
    expect(buildPromptOpsView(data({ loading: true })).kind).toBe("loading");
    expect(buildPromptOpsView(data({ error: "无权访问" })).kind).toBe("error");
    expect(buildPromptOpsView(data()).kind).toBe("ready");
  });

  it("活动模板与门禁文案真实：未发布/待验证/通过/阻断", () => {
    const none = buildPromptOpsView(data({ active: null, gate: null }));
    expect(none.activeLine).toContain("未发布");
    expect(none.gateText).toContain("unknown");
    expect(none.gateTone).toBe("neutral");

    const ok = buildPromptOpsView(data({ gate: { state: "validated", blocking_reasons: [] } }));
    expect(ok.gateText).toContain("验证通过");
    expect(ok.gateTone).toBe("hit");

    const blocked = buildPromptOpsView(
      data({ gate: { state: "failed", blocking_reasons: ["注入回归失败（retrieved）"] } })
    );
    expect(blocked.gateText).toContain("验证阻断");
    expect(blocked.gateText).toContain("注入回归失败");
    expect(blocked.gateTone).toBe("warn");

    const pending = buildPromptOpsView(data());
    expect(pending.gateText).toContain("待验证");
  });

  it("对照结果逐用例可查（差异/一致都不冒充）", () => {
    const view = buildPromptOpsView(
      data({
        compare: [
          { case_id: "c1", changed: true, current_hash: "aaaa1111", candidate_hash: "bbbb2222" },
          { case_id: "c2", changed: false, current_hash: "cccc3333", candidate_hash: "cccc3333" },
        ],
      })
    );
    expect(view.rows[0].diffText).toContain("差异可查");
    expect(view.rows[0].diffText).toContain("aaaa1111");
    expect(view.rows[1].diffText).toContain("一致");
    expect(view.rows).toHaveLength(2);
  });

  it("视图不显示静态『示例』假状态", () => {
    const view = buildPromptOpsView(data());
    expect(JSON.stringify(view)).not.toContain("示例");
  });
});

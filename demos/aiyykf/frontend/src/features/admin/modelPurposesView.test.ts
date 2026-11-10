// P6-B：模型用途区视图 —— 四组渲染/状态/密钥零显示/embedding 重建索引警告。

import { describe, expect, it } from "vitest";

import {
  buildPurposeRows,
  purposeSaveNotice,
  purposeSaveWarnings,
  PURPOSE_ORDER,
} from "./AgentConfigPage";

const PURPOSES = {
  chat: {
    configured: true,
    status: "已配置",
    model: "gpt-4o",
    base_url: "https://api.example.com",
    api_key_set: true,
    fingerprint: "fp-chat-1",
  },
  embedding: {
    configured: true,
    status: "已配置",
    model: "bge-m3",
    base_url: "",
    api_key_set: false,
    fingerprint: "fp-emb-2",
  },
  rerank: {
    configured: false,
    status: "",
    model: "",
    base_url: "",
    api_key_set: false,
    fingerprint: "",
  },
  judge: {
    configured: false,
    status: "",
    model: "",
    base_url: "",
    api_key_set: false,
    fingerprint: "",
  },
  custom_unknown: {
    configured: true,
    status: "x",
    model: "m",
    base_url: "",
    api_key_set: true,
    fingerprint: "f",
  },
};

describe("模型用途视图", () => {
  it("四组按固定顺序渲染，未知用途不出现", () => {
    const rows = buildPurposeRows(PURPOSES);
    expect(rows.map((r) => r.key)).toEqual([...PURPOSE_ORDER]);
    expect(rows).toHaveLength(4);
  });

  it("状态/模型/指纹展示：configured 出状态文本，指纹原样", () => {
    const rows = buildPurposeRows(PURPOSES);
    const chat = rows.find((r) => r.key === "chat")!;
    expect(chat.statusText).toBe("已配置");
    expect(chat.model).toBe("gpt-4o");
    expect(chat.fingerprint).toBe("fp-chat-1");
    expect(chat.keyState).toBe("已配置 · 不回显");
  });

  it("judge 未配置显示 NOT CONFIGURED", () => {
    const judge = buildPurposeRows(PURPOSES).find((r) => r.key === "judge")!;
    expect(judge.statusText).toBe("NOT CONFIGURED");
  });

  it("密钥永不显示：明文/掩码字段不进视图", () => {
    const withSecret = {
      chat: { ...PURPOSES.chat, api_key: "sk-SUPERSECRET", api_key_masked: "sk-***" },
    };
    const dump = JSON.stringify(buildPurposeRows(withSecret));
    expect(dump).not.toContain("sk-");
    expect(dump).not.toContain("SECRET");
    expect(buildPurposeRows(withSecret)[0].keyState).toBe("已配置 · 不回显");
  });

  it("embedding 保存警告 → 明确提示需重建索引", () => {
    const result = { warnings: ["embedding 已变更：需重建向量索引后生效"] };
    const warnings = purposeSaveWarnings(result);
    expect(warnings).toHaveLength(1);
    expect(purposeSaveNotice(warnings)).toContain("需重建索引");
    expect(purposeSaveNotice(purposeSaveWarnings({ warnings: [] }))).toBe("");
    expect(purposeSaveWarnings(null)).toEqual([]);
  });
});

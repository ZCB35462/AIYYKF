// H1-B：统一演示入口 —— 单账号（demo/demo）、单卡片、文案与权限语义。

import { describe, expect, it } from "vitest";

import { DEMO_CREDENTIALS } from "../../app/auth";
import { DEMO_ENTRY, demoEntryCards } from "./LoginPage";

describe("统一演示账号", () => {
  it("loginDemo/loginAdmin 指向同一 demo/demo 账号", () => {
    expect(DEMO_CREDENTIALS).toEqual({ username: "demo", password: "demo" });
  });

  it("演示区是单个卡片入口（进入演示），账号即统一演示账号", () => {
    const cards = demoEntryCards();
    expect(cards).toHaveLength(1); // 不再是多账号网格
    expect(cards[0].button).toBe("进入演示");
    expect(cards[0].username).toBe(DEMO_CREDENTIALS.username);
    expect(DEMO_ENTRY.button).toBe("进入演示"); // E2E 选择器锚点
    expect(DEMO_ENTRY.heading).toBe("演示账号说明"); // 既有 E2E 断言锚点不变
  });

  it("文案：完整演示权限 + 服务端校验（不写成没有权限控制）", () => {
    expect(DEMO_ENTRY.desc).toContain("完整演示权限");
    expect(DEMO_ENTRY.desc).toContain("服务端");
    expect(DEMO_ENTRY.desc).not.toMatch(/没有权限|无权限控制|无需权限/);
  });

  it("旧多账号内容不再出现", () => {
    const dump = JSON.stringify({ entry: DEMO_ENTRY, cards: demoEntryCards() });
    for (const legacy of [
      "ops_east",
      "content_editor",
      "technical_reviewer",
      "使用此账号",
      "使用各自账号",
    ]) {
      expect(dump).not.toContain(legacy);
    }
  });
});

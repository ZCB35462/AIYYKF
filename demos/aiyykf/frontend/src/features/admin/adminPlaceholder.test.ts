// @ts-ignore -- vitest 运行在 node 环境；构建侧无需 node 类型声明
import { readFileSync } from "node:fs";
// @ts-ignore -- 同上
import path from "node:path";
import { describe, expect, it } from "vitest";

const CWD: string =
  (globalThis as { process?: { cwd?: () => string } }).process?.cwd?.() ?? ".";

/**
 * L3 后台示例/占位内容清算的回归护栏：
 * 1) 清单内的示例假数据一律不得再出现（无标注假数据 = 0）；
 * 2) 保留的「未接入/仅示意」文案必须带明确标注；
 * 3) 删除位置必须有空态说明。
 */

const ADMIN_DIR = path.join(CWD, "src", "features", "admin");
const PAGES = [
  "AgentConfigPage.tsx",
  "FeedbackPage.tsx",
  "ReleasesPage.tsx",
  "RuntimePermissionsPage.tsx",
] as const;
const read = (f: string): string => readFileSync(path.join(ADMIN_DIR, f), "utf-8");

// 清单内被判「删除」的示例假数据：任何一页都不允许再出现
const BANNED: ReadonlyArray<[string, string]> = [
  ["范围：华东 · 示例数据", "AgentConfigPage 沙盒示例范围"],
  ["问题：上月净收变化主要在哪个渠道", "AgentConfigPage 沙盒示例问题"],
  ["示例通过", "FeedbackPage/ReleasesPage 假成绩徽标"],
  ["示例回归状态，非实测成绩", "FeedbackPage 假回归声明"],
  ["示例回归明细", "ReleasesPage 假回归表头"],
  ["差异视图示例", "死按钮 title（差异视图示例）"],
  ["跳转评测与发布（示例入口）", "死按钮 title（示例入口）"],
  ["配置项由服务器注册，此处为示例布局", "AgentConfigPage 假配置声明"],
  ["示例计数仅为布局演示", "RuntimePermissionsPage 假计数声明"],
  ["越权请求已拒绝（状态示例）", "RuntimePermissionsPage 假状态徽标"],
  ["需要权限管理能力（示例布局）", "RuntimePermissionsPage 假按钮标注"],
  ["当前v1.2", "AgentConfigPage 假版本号"],
  ["metrics prompt v1", "AgentConfigPage 假提示词版本"],
  ["8192", "AgentConfigPage 假预算默认值"],
];

describe("admin pages：示例假数据清算", () => {
  it("四个页面均不再包含清单内的无标注示例假数据", () => {
    for (const f of PAGES) {
      const src = read(f);
      for (const [needle, why] of BANNED) {
        expect(src.includes(needle), f + " 不应再出现「" + needle + "」（" + why + "）").toBe(false);
      }
    }
  });

  it("保留出现的「示例/占位」字样必须紧邻未接入/非实测标注", () => {
    for (const f of PAGES) {
      for (const line of read(f).split("\n")) {
        if (!/示例|占位/.test(line)) continue;
        const marked = /未接入|非实测|示意|真实/.test(line);
        const isComment = /^\s*({\/\*|\/\*|\*|\/\/)/.test(line);
        expect(marked || isComment, f + " 存在未标注的示例字样：" + line.trim()).toBe(true);
      }
    }
  });

  it("删除位置有明确空态说明（每页至少一处「未接入」空态）", () => {
    for (const f of PAGES) {
      const src = read(f);
      expect(src.includes("未接入"), f + " 缺少「未接入」空态说明").toBe(true);
    }
    expect(read("AgentConfigPage.tsx").includes("state-empty")).toBe(true);
    expect(read("FeedbackPage.tsx").includes("state-empty")).toBe(true);
    expect(read("ReleasesPage.tsx").includes("state-empty")).toBe(true);
    expect(read("RuntimePermissionsPage.tsx").includes("state-empty")).toBe(true);
  });

  it("Agent 工具清单已接真：从 /api/mcp tools/list 实时读取", () => {
    const src = read("AgentConfigPage.tsx");
    expect(src.includes("tools/list")).toBe(true);
    expect(src.includes("serverTools")).toBe(true);
    // 不再内置示例名单
    expect(src.includes("TOOLS:")).toBe(false);
    expect(src.includes("PROMPT_REF[")).toBe(false);
  });

  it("FeedbackPage 回归表只展示真实改写记录，虚构说明列已删", () => {
    const src = read("FeedbackPage.tsx");
    expect(src.includes("accepted_fix")).toBe(true); // 真实内容保留
    expect(src.includes("与独立复核一致。")).toBe(false); // 虚构说明已删
    expect(src.includes("旧订单当期退款已计入。")).toBe(false);
    expect(src.includes("越权请求被拒绝。")).toBe(false);
    expect(src.includes("真实改写记录")).toBe(true); // 表头如实标注
  });

  it("RuntimePermissionsPage 不再展示假计数表与假状态徽标", () => {
    const src = read("RuntimePermissionsPage.tsx");
    expect(src.includes("实际拦截以审计日志为准")).toBe(true);
    expect(src.includes("不展示任何计数")).toBe(true);
    expect(/\[.?模型请求/.test(src)).toBe(false); // 假计数表已删
  });

  it("ReleasesPage 兼容检查仅保留已标注「待检查接口」的真实门禁", () => {
    const src = read("ReleasesPage.tsx");
    expect(src.includes("待检查接口")).toBe(true); // 保留但明确未接入
    expect(src.includes("SAMPLE_REGRESSION")).toBe(false); // 假回归数据已删
    expect(src.includes("相关验证")).toBe(true); // 真实门禁保留
  });
});

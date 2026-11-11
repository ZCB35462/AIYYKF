#!/usr/bin/env node
/**
 * L3 后台示例/占位清算 —— 源码扫描护栏（独立脚本，不放 vitest）。
 *
 * 用法：node scripts/check_admin_placeholders.mjs
 * 退出码：0 = 全过；1 = 存在违规（清单假数据/未标注示例/缺空态）。
 *
 * 为什么独立：前端 tsconfig 未开 node types，vitest 测试不得 import node:fs /
 * process；源码级扫描放在 node 脚本里，CI/本地一行命令即可复跑。
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ADMIN_DIR = path.join(HERE, "..", "frontend", "src", "features", "admin");
const PAGES = [
  "AgentConfigPage.tsx",
  "FeedbackPage.tsx",
  "ReleasesPage.tsx",
  "RuntimePermissionsPage.tsx",
];
const read = (f) => readFileSync(path.join(ADMIN_DIR, f), "utf-8");

// 清单内被判「删除」的示例假数据：任何一页都不允许再出现
const BANNED = [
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
  ["与独立复核一致。", "FeedbackPage 虚构说明"],
  ["旧订单当期退款已计入。", "FeedbackPage 虚构说明"],
  ["越权请求被拒绝。", "FeedbackPage 虚构说明"],
];

let failures = 0;
const ok = (cond, msg) => {
  if (cond) {
    console.log("  PASS " + msg);
  } else {
    failures += 1;
    console.log("  FAIL " + msg);
  }
};

console.log("[1/7] 清单假数据字面量禁令");
for (const f of PAGES) {
  const src = read(f);
  for (const [needle, why] of BANNED) {
    ok(!src.includes(needle), f + " 不含「" + needle + "」（" + why + "）");
  }
}

console.log("[2/7] 保留的「示例/占位」字样必须紧邻标注");
for (const f of PAGES) {
  for (const line of read(f).split("\n")) {
    if (!/示例|占位/.test(line)) continue;
    const marked = /未接入|非实测|示意|真实/.test(line);
    const isComment = /^\s*({\/\*|\/\*|\*|\/\/)/.test(line);
    ok(marked || isComment, f + " 行已标注/为注释：" + line.trim().slice(0, 60));
  }
}

console.log("[3/7] 删除位置有空态说明");
for (const f of PAGES) {
  const src = read(f);
  ok(src.includes("未接入"), f + " 含「未接入」空态说明");
  ok(src.includes("state-empty"), f + " 使用 state-empty 空态样式");
}

console.log("[4/7] Agent 工具清单已接真（POST /mcp tools/list）");
{
  const src = read("AgentConfigPage.tsx");
  ok(src.includes("tools/list"), "实时读取 tools/list");
  ok(src.includes("serverTools"), "serverTools 状态存在");
  ok(src.includes('"/mcp"'), "调用正确路由前缀 POST /mcp");
  ok(!src.includes('"/api/mcp"'), "不使用错误路径 /api/mcp（MCP 挂在根前缀 /mcp）");
  ok(!src.includes("TOOLS:"), "不再内置 TOOLS 示例名单");
  ok(!src.includes("PROMPT_REF["), "不再展示 PROMPT_REF 示例版本");
}

console.log("[5/7] FeedbackPage 只展示真实改写记录");
{
  const src = read("FeedbackPage.tsx");
  ok(src.includes("accepted_fix"), "保留 accepted_fix 真实内容");
  ok(src.includes("真实改写记录"), "表头如实标注");
  ok(!src.includes("与独立复核一致。"), "虚构说明已删");
}

console.log("[6/7] RuntimePermissionsPage 无假计数/假状态");
{
  const src = read("RuntimePermissionsPage.tsx");
  ok(src.includes("实际拦截以审计日志为准"), "越权说明改为审计口径");
  ok(src.includes("不展示任何计数"), "计数空态存在");
  ok(!/\[.?模型请求/.test(src), "假计数表已删");
}

console.log("[7/7] ReleasesPage 仅留已标注占位");
{
  const src = read("ReleasesPage.tsx");
  ok(src.includes("待检查接口"), "保留已标注「待检查接口」");
  ok(!src.includes("SAMPLE_REGRESSION"), "假回归数据已删");
  ok(src.includes("相关验证"), "真实门禁保留");
}

console.log(failures === 0 ? "\nALL CHECKS PASSED" : "\n" + failures + " CHECK(S) FAILED");
process.exit(failures === 0 ? 0 : 1);

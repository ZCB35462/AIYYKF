// Wave-2 结构断言：结果叙事屏/右信息列/沙盒/工具条/期间字段/右列常驻/候选审阅。
// 先看它失败（结构缺失），实现后转绿。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("01 结果叙事屏：标题/条件chips/KPI/关键发现/继续下钻/依据条 + 会话气泡与追问框", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // 纯提问驱动：无结果时引导卡（不再有查询表单）
  await expect(page.getByRole("heading", { name: "用一句话开始分析" })).toBeVisible();
  await expect(page.getByRole("button", { name: "查询", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "高级查询" })).toHaveCount(0);

  // 真实提问 → 自动出结果叙事（模型偶发直答不走工具，重试一次）。
  // 条件等待：先挂 ask 响应监听再点击 —— 等的是「本轮回答真的完成」，
  // 替代固定 sleep / 5s 短等（真模型观测延迟 6.6–13.2s，气泡出现≠回答完成）。
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 60000 });
    await askResp;
    // 结果卡渲染完成 → 本轮成功；模型直答无结果卡 → 重试一次
    const cardReady = await page
      .getByText("来自提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (cardReady) break;
  }
  // 显式上限 30s：等待对象是 ask 响应到达后的结果卡渲染，不是固定时长
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 30_000 });

  // 结果叙事结构（六段式交付包范式：提问流=①摘要②明细⑤追问；
  // 模型未按六段输出时回退旧渲染=关键发现，两路径都合法）
  await expect(page.getByRole("heading", { level: 3, name: /分析/ })).toBeVisible();
  await expect(page.locator(".badge", { hasText: /期间：/ }).first()).toBeVisible();
  // （气泡折叠的完整回答里也有"【结论摘要】"字样 → 用结果卡专属 .six-h 定位）
  if (await page.locator(".six-h", { hasText: "结论摘要" }).first().isVisible()) {
    await expect(page.locator(".six-h", { hasText: "数据明细" }).first()).toBeVisible();
    await expect(page.locator(".six-h", { hasText: "推荐追问" }).first()).toBeVisible();
  } else {
    await expect(page.getByRole("heading", { name: "关键发现" })).toBeVisible();
  }
  await expect(page.getByPlaceholder(/继续追问/)).toBeVisible();
  await expect(page.locator(".chat-bubble-user").first()).toBeVisible();
  // 依据条常驻（气泡折叠区里也有"统计口径"隐藏匹配，不能 getByText.first）
  await expect(page.locator(".ground-bar", { hasText: "统计口径" })).toBeVisible();
  await expect(page.getByRole("button", { name: "指出问题" })).toBeVisible();

  // 下钻走提问（ChatBI 范式）："哪个渠道"必触发归因管道 → ②明细含渠道列
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月支付金额主要是哪个渠道贡献的？");
  const askResp2 = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".chat-bubble-user").last()).toBeVisible({ timeout: 90000 });
  await askResp2;
  // 渠道列随归因结果卡渲染：显式 30s（含渲染），替代贴着气泡的 15s 短等
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
    timeout: 30000,
  });
});

test("05 我的历史：右侧记录信息列", async ({ page }) => {
  await loginAs(page, page.request, "ops_east");
  await page.goto("/history");
  await page.waitForTimeout(1500);
  const info = page.getByRole("heading", { name: "记录信息" });
  const empty = page.locator(".state-empty");
  // 有记录 → 右信息列；无记录 → 诚实空态
  if (await info.count()) {
    await expect(info).toBeVisible();
    await expect(page.getByText(/数据与版本/).first()).toBeVisible();
  } else {
    await expect(empty.first()).toBeVisible();
  }
});

test("09 生成器含期间字段", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");
  await expect(page.getByText(/期间/).first()).toBeVisible();
  await expect(page.locator('input[value="2026-01-01"]').first()).toBeVisible();
});

test("10 资料与口径：工具条筛选与搜索", async ({ page }) => {
  // 测试过期修正（后台真数据化，两处理由）：
  // ① 示例行「费用报销制度」已被真实语料清算，版本表按分类目作用域 ——
  //    改锚定真实语料行「费用报销审批流程」（财务报销类目下）；
  // ② technical_reviewer 视图无分类树且表格恒空（权限视图缺口，已报产品），
  //    工具条验证改用可见文档的角色 permission_admin；断言语义不变
  //    （筛选+搜索能定位行）。
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/assets");
  await page.getByRole("button", { name: "制度文档" }).click();
  await page.getByLabel("状态筛选").selectOption({ label: "全部状态" });
  await page.locator(".tree li", { hasText: "财务报销" }).click();
  await page.getByPlaceholder("搜索制度名称").fill("费用报销");
  await expect(page.getByRole("cell", { name: "费用报销审批流程" })).toBeVisible({
    timeout: 10000,
  });
});

test("12 运行与权限：右列当前能力与权限管理常驻", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/runtime");
  await expect(page.getByRole("heading", { name: "当前能力" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "权限管理" })).toBeVisible();
});

test("13 沙盒：检索效果试跑真实返回", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "technical_reviewer");
  await page.goto("/admin/agents");
  const kbAgent = page.locator(".pick-item", { hasText: "制度办理Agent" });
  await kbAgent.first().click();
  await page.waitForTimeout(600);
  await expect(
    page.getByRole("heading", { name: "检索效果沙盒" })
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "沙盒问题" })
    .fill("退回商品已到仓，为什么还不能上架？");
  await page.getByRole("button", { name: "运行沙盒" }).click();
  await expect(page.getByText(/召回候选/).first()).toBeVisible({
    timeout: 30000,
  });
  await expect(page.getByText(/条/).first()).toBeVisible();
});

test("11 候选审阅：哈希出候选卡与门禁stepper，示例兼容chip退场", async ({
  page,
}) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  await page.getByLabel("候选哈希").fill("real:deepseek-flash");
  await page.waitForTimeout(1200);
  await expect(page.getByText(/候选状态/).first()).toBeVisible();
  await expect(page.getByText(/验证通过/).first()).toBeVisible();
  await expect(page.getByText("示例兼容")).toHaveCount(0);
});

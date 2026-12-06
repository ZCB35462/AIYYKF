// 模拟真人全流程旅程测试：管理员治理旅程 + 运营人员使用旅程。
// 每步真实点击，逐步记录 PASS/FAIL，最后汇总断言。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

const results: string[] = [];
async function step(name: string, cond: boolean) {
  results.push(`${cond ? "PASS" : "FAIL"} ${name}`);
  test.info().annotations.push({ type: cond ? "pass" : "fail", description: name });
}

test("全流程：管理员治理旅程", async ({ page }) => {
  test.setTimeout(120_000);
  // 【1】管理员登录
  await loginAs(page, page.request, "permission_admin");
  await step(
    "1 登录管理员并进入工作台",
    !page.url().includes("/login"),
  );

  // 【2】进入管理后台壳，核对新的四入口
  await page.getByRole("complementary").getByRole("link", { name: "管理后台" }).click();
  await page.waitForTimeout(500);
  const nav = page.locator(".sidenav");
  for (const name of ["数据与指标", "问题反馈", "系统设置"]) {
    await expect(nav.getByRole("link", { name, exact: true })).toBeVisible();
  }
  await expect(nav.getByRole("link", { name: "数据与场景", exact: true })).toHaveCount(0);

  // 【3】数据与指标：新页签、中文搜索、连接详情
  await nav.getByRole("link", { name: "数据与指标", exact: true }).click();
  await expect(page.getByRole("tab", { name: "分析数据集", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "数据连接", exact: true })).toBeVisible();
  await page.getByLabel("搜索数据表或字段", { exact: true }).fill("支付");
  await expect(page.getByText("现金日聚合视图", { exact: true })).toBeVisible();
  await step("2 数据与指标新页签和中文搜索可用", true);

  await page.getByRole("tab", { name: "数据连接", exact: true }).click();
  await expect(page.getByRole("heading", { name: /业务数据连接/ })).toBeVisible();
  await page.getByRole("button", { name: "详情", exact: true }).first().click();
  await expect(page.getByRole("heading", { name: /连接详情/ })).toBeVisible();
  await page.getByRole("button", { name: "关闭", exact: true }).last().click();
  await step("3 连接列表和详情可打开", true);

  // 【4】其余后台入口与系统设置页签
  await nav.getByRole("link", { name: "问题反馈", exact: true }).click();
  await expect(page.getByRole("heading", { name: "问题反馈", exact: true })).toBeVisible();
  await nav.getByRole("link", { name: "系统设置", exact: true }).click();
  await expect(page.getByRole("tab", { name: "用户与范围", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "模型与检索", exact: true })).toBeVisible();
  await step("4 后台四入口与系统设置可用", true);

  // 【5】登出
  await page.getByRole("button", { name: "退出登录" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await step("5 登出回到登录页", true);

  const fails = results.filter((r) => r.startsWith("FAIL"));
  expect(fails, results.join("\n")).toHaveLength(0);
});

test("全流程：运营人员使用旅程", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  // 测试过期修正（M1）：登录默认落地页 /analysis → /assistant；
  // 本旅程第 8 步是经营分析工作台流程，显式进入 /analysis 后再提问。
  await step("7 运营人员登录", !page.url().includes("/login"));
  await page.goto("/analysis");

  // 【8】经营分析：提问驱动 → 下钻 → 指出问题
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.getByText("已按当前统计口径查询，结果如下。")).toBeVisible({
    timeout: 90000,
  });
  await step("8a 提问自动出结果叙事", true);
  // 下钻走提问（ChatBI 范式）："哪个渠道"必触发归因管道 → ②明细渠道列
  // （模型偶发直答/自主分组不走归因路径 → 重试一次）
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额主要是哪个渠道贡献的？");
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".analysis-question")).toContainText(
      "2月支付金额主要是哪个渠道贡献的？",
      { timeout: 90000 },
    );
    if (await page.getByRole("heading", { name: "渠道对比", exact: true }).isVisible()) break;
  }
  await expect(page.getByRole("heading", { name: "渠道对比", exact: true })).toBeVisible({
    timeout: 15000,
  });
  await step("8b 渠道下钻（提问驱动，渠道对比图出现）", true);
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月期间净收款是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".analysis-question")).toContainText("2月期间净收款是多少？", {
    timeout: 60000,
  });
  await step("8c 真模型提问出气泡", true);
  await page.getByRole("button", { name: "指出问题" }).click();
  await page
    .getByLabel("问题描述")
    .fill("旅程测试：请核对2月口径");
  await page.getByRole("button", { name: "提交反馈" }).click();
  await expect(page.getByText("问题已提交")).toBeVisible({ timeout: 15000 });
  await step("8d 指出问题提交成功", true);

  // 【9】我的历史：选择服务端记录 → 检查后恢复
  await page.locator(".sidenav").getByRole("link", { name: "我的历史" }).click();
  await page.waitForTimeout(1500);
  const histItem = page.locator(".pick-item").first();
  if (await histItem.count()) {
    // 裁决 3（task-39）：本地工作台会话 datasetId=""（倒序常排第一）→「检查后恢复」诚实禁用
    // （tooltip「本地会话无服务端记录，无法恢复」）。改选服务端记录（/api/threads 的 th-*
    // 且带 dataset_id，详情面板显示其 dataset_id）后再断言恢复按钮可用 —— 断言不变。
    const threads = await (await page.request.get("/api/threads")).json();
    const server = (threads.threads ?? []).find(
      (t: any) => t.thread_id && t.dataset_id
    );
    expect(server, "应存在带 dataset_id 的服务端记录").toBeTruthy();
    const title = String(server.title || server.question || "").slice(0, 24);
    const datasetId = String(server.dataset_id);
    const candidates = page.locator(".pick-item", { hasText: title });
    const candCount = await candidates.count();
    let picked = false;
    for (let i = 0; i < candCount; i++) {
      await candidates.nth(i).click();
      if (await page.getByText(datasetId).first().isVisible().catch(() => false)) {
        picked = true;
        break;
      }
    }
    expect(picked, "列表中应能定位该服务端记录（详情显示其 dataset_id）").toBe(true);
    const restore = page.getByRole("button", { name: "检查后恢复" });
    await expect(restore).toBeEnabled();
    await restore.click();
    await expect(page).toHaveURL(/\/analysis\?thread=/, { timeout: 15000 });
    await step("9 检查后恢复成功", true);
  } else {
    await step("9 无历史记录可恢复", false);
  }

  // 【10】我的反馈：刚提交的反馈出现在列表
  await page.locator(".sidenav").getByRole("link", { name: "我的反馈" }).click();
  await page.waitForTimeout(1500);
  const t10 = await page.locator("main").innerText();
  await step("10 我的反馈列表有记录", t10.includes("旅程测试") || (await page.locator(".pick-item").count()) >= 1);

  // 【11】个人偏好：保存万元
  await page.locator(".sidenav").getByRole("link", { name: "个人偏好" }).click();
  await page.waitForTimeout(1200);
  await page.getByRole("radio", { name: "万元" }).check();
  await page.getByRole("button", { name: "保存偏好" }).click();
  // 已是万元时零变更，两种提示都代表目标态达成
  await expect(page.getByText(/偏好已保存|没有可保存的修改/)).toBeVisible();
  await step("11 偏好保存万元成功", true);

  const fails = results.filter((r) => r.startsWith("FAIL"));
  expect(fails, results.join("\n")).toHaveLength(0);
});

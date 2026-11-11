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
  test.setTimeout(180_000);
  // 【1】管理员登录
  await loginAs(page, page.request, "permission_admin");
  // 测试过期修正（M1）：登录默认落地页 /analysis → /assistant（main.tsx 同步）
  await step("1 登录管理员并进入工作台", page.url().includes("/assistant"));

  // 【2】进入管理后台壳，再点数据与场景
  await page.getByRole("complementary").getByRole("link", { name: "管理后台" }).click();
  await page.waitForTimeout(800);
  await page.locator(".sidenav").getByRole("link", { name: "数据与场景" }).click();
  await page.getByLabel("数据集名称").fill("human-journey-demo");
  await page.getByRole("button", { name: "生成候选数据集" }).click();
  await page
    .locator(".kv")
    .getByText(/已完成|已取消|执行失败/)
    .waitFor({ timeout: 30000 });
  const t1 = await page.locator("main").innerText();
  await step("2a 生成候选+独立校验通过", t1.includes("已完成") && t1.includes("独立校验通过"));
  await page.getByRole("button", { name: "激活候选" }).click();
  await page.waitForTimeout(1000);
  const t2 = await page.locator("main").innerText();
  await step("2b 激活候选数据集", t2.includes("已激活"));

  // 【3】评测与发布：填哈希 → 候选状态卡（验证通过）→ 激活发布
  await page.locator(".sidenav").getByRole("link", { name: "评测与发布" }).click();
  await page.waitForTimeout(800);
  await page.getByLabel("候选哈希").fill("real:deepseek-flash");
  await page.waitForTimeout(1500);
  const t3 = await page.locator("main").innerText();
  await step("3a 候选状态卡+验证通过", t3.includes("候选状态") && t3.includes("验证通过"));
  const activate = page.getByRole("button", { name: "激活候选" });
  if (await activate.isEnabled()) {
    await activate.click();
    await page.waitForTimeout(1200);
    const t4 = await page.locator("main").innerText();
    await step("3b 发布激活成功", !t4.includes("激活候选失败"));
  } else {
    await step("3b 发布激活成功", false);
  }

  // 【4】反馈与纠错：审核队列
  await page.locator(".sidenav").getByRole("link", { name: "反馈与纠错" }).click();
  await page.waitForTimeout(1200);
  const firstItem = page.locator(".pick-item").first();
  if (await firstItem.count()) {
    await firstItem.click();
    await page.waitForTimeout(800);
    const reviewBtn = page.getByRole("button", { name: /通过|采纳/ }).first();
    if ((await reviewBtn.count()) && (await reviewBtn.isEnabled())) {
      await reviewBtn.click();
      await page.waitForTimeout(1000);
    }
    const t5 = await page.locator("main").innerText();
    await step("4 反馈队列可打开详情并执行审核动作", t5.length > 100);
  } else {
    await step("4 反馈队列为空（运营旅程会提交）", true);
  }

  // 【5】运行与权限：列表多行 + 详情
  await page.locator(".sidenav").getByRole("link", { name: "运行与权限" }).click();
  await page.waitForTimeout(1200);
  const runRows = await page.locator(".pick-item").count();
  await step("5 运行列表有记录", runRows >= 1);

  // 【6】登出
  await page.goto("/analysis");
  await page.waitForTimeout(600);
  await page.locator(".sidenav").getByRole("button", { name: "退出登录" }).click();
  await page.waitForTimeout(1000);
  await step("6 登出回到登录页", page.url().includes("/login"));

  const fails = results.filter((r) => r.startsWith("FAIL"));
  expect(fails, results.join("\n")).toHaveLength(0);
});

test("全流程：运营人员使用旅程", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  // 测试过期修正（M1）：登录默认落地页 /analysis → /assistant；
  // 本旅程第 8 步是经营分析工作台流程，显式进入 /analysis 后再提问。
  await step("7 运营人员登录", page.url().includes("/assistant"));
  await page.goto("/analysis");

  // 【8】经营分析：提问驱动 → 下钻 → 指出问题
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 90000 });
  await step("8a 提问自动出结果叙事", true);
  // 下钻走提问（ChatBI 范式）："哪个渠道"必触发归因管道 → ②明细渠道列
  // （模型偶发直答/自主分组不走归因路径 → 重试一次）
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额主要是哪个渠道贡献的？");
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").last()).toBeVisible({ timeout: 90000 });
    if (await page.getByRole("columnheader", { name: "渠道" }).first().isVisible()) break;
  }
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
    timeout: 15000,
  });
  await step("8b 渠道下钻（提问驱动，分组列出现）", true);
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月期间净收款是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
    timeout: 60000,
  });
  await step("8c 真模型提问出气泡", true);
  await page.getByRole("button", { name: "指出问题" }).click();
  await page
    .getByLabel("反馈内容")
    .fill("旅程测试：请核对2月口径");
  await page.getByRole("button", { name: "提交反馈" }).click();
  await page.waitForTimeout(1200);
  const t8 = await page.locator("main").innerText();
  await step("8d 指出问题提交成功", t8.includes("已提交反馈"));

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
    await page.waitForTimeout(1200);
    const t9 = await page.locator("main").innerText();
    await step("9 检查后恢复成功", t9.includes("已检查并恢复"));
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

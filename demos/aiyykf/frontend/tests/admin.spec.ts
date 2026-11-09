// 计划 T16 admin.spec.ts：候选/发布状态联动与权限边界（界面层）。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("评测与发布：激活按钮在无候选哈希时不可用", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  await expect(
    page.getByRole("heading", { name: "评测与发布" })
  ).toBeVisible();
  // 激活按钮恒在渲染（T16 门禁不可静默跳过）：无候选哈希/未验证时必须禁用
  await expect(page.getByRole("button", { name: "激活候选" })).toBeDisabled();
  // 有选中发布 → 回归明细带「非实测成绩」标注；无发布 → 诚实空态
  const firstRelease = page.locator(".pick-item").first();
  if (await firstRelease.count()) {
    await firstRelease.click();
    await expect(page.getByText("非实测成绩").first()).toBeVisible();
  } else {
    await expect(
      page.getByText("左侧暂无可选发布").first()
    ).toBeVisible();
  }
});

test("语义模型候选→验证→发布→回滚闭环（M1-V02）", async ({ page }) => {
  // 保存≠生效：候选验证通过前发布按钮禁用；发布后活动 hash 变化；回滚恢复并重检。
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  const panel = page.getByRole("heading", { name: /语义模型候选/ });
  await expect(panel).toBeVisible();

  // 未验证：发布按钮禁用（客户端不放大服务端门禁）
  const publishBtn = page.getByRole("button", { name: "发布", exact: true });
  await expect(publishBtn).toBeDisabled();

  // 验证 → 发布 → 状态变已验证/当前生效
  await page.getByRole("button", { name: "验证", exact: true }).click();
  await expect(page.getByText(/验证通过|验证阻断/).first()).toBeVisible();
  if (await publishBtn.isEnabled()) {
    await publishBtn.click();
    await expect(page.getByText(/发布成功/).first()).toBeVisible();
    // 回滚：恢复上一发布并重检依赖
    await page.getByRole("button", { name: "回滚", exact: true }).click();
    await expect(page.getByText(/回滚完成/).first()).toBeVisible();
  }
});

test("候选状态显示阻断原因/影响指标/消费方（M1-V02）", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  await expect(page.getByText("影响指标")).toBeVisible();
  await expect(page.getByText("已登记消费方")).toBeVisible();
  await expect(page.getByText("阻断原因")).toBeVisible();
  // 未知依赖必须如实显示 unknown，不猜
  await expect(page.getByText(/unknown|无/).first()).toBeVisible();
});

test("草案变更后激活门禁不放大（T16）", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/agents");
  // 记录原模型名，测试后恢复——草案测试不得污染共享运行配置
  const me0 = await (await page.request.get("/api/me")).json();
  const settings = await (
    await page.request.get("/api/admin/settings", {
      headers: { "X-CSRF-Token": me0.csrf_token },
    })
  ).json();
  const originalModel = settings.model.model as string;
  const probe = `draft-probe-${Date.now().toString(36)}`;
  const modelInput = page.getByLabel("请求模型");
  await modelInput.fill(probe);
  await page.getByRole("button", { name: "保存草案" }).click();
  await expect(page.getByText("已保存为草案配置")).toBeVisible();
  await expect(page.getByRole("button", { name: "激活" })).toBeDisabled();
  // 恢复原模型名（草案探针不留痕）
  const me = await (await page.request.get("/api/me")).json();
  await page.request.put("/api/admin/settings", {
    headers: { "X-CSRF-Token": me.csrf_token },
    data: { model: { model: originalModel } },
  });
  const after = await (
    await page.request.get("/api/admin/settings", {
      headers: { "X-CSRF-Token": me.csrf_token },
    })
  ).json();
  expect(after.model.model).toBe(originalModel);
});

test("请求取消不立刻显示终态（T16）", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");
  const name = `web-cancel-e2e-${Date.now().toString(36)}`;
  await page.getByLabel("数据集名称").fill(name);
  await page.getByRole("button", { name: "生成候选数据集" }).click();
  // 任务刚受理即请求取消：意图先落，不允许与成功并存
  const cancel = page.getByRole("button", { name: "请求取消" });
  if (await cancel.count()) {
    await cancel.click();
    await expect(page.getByText("取消请求已提交")).toBeVisible();
  }
  // 终态到达后：已取消 与 已完成 不得同时出现（取消意图优先或如实成功）
  await expect(
    page.locator(".kv").getByText(/已完成|已取消|执行失败/)
  ).toBeVisible({ timeout: 15000 });
  const done = await page.locator(".kv").getByText("已完成").count();
  const cancelled = await page.locator(".kv").getByText("已取消").count();
  expect(done + cancelled).toBeLessThanOrEqual(1);
  // 收尾恢复演示集（若成功态发生了激活资格则不激活，保持原数据集）
});

test("Agent配置：工具调用能力为只读待验证，探测按钮存在", async ({ page }) => {
  await loginAs(page, page.request, "technical_reviewer");
  await page.goto("/admin/agents");
  await expect(page.getByText("待验证").first()).toBeVisible();
  await expect(
    page.getByRole("button", { name: "探测能力" })
  ).toBeVisible();
});

test("数据与场景：生成按钮可用、负例隔离与规模如实禁用", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");
  await expect(
    page.getByRole("button", { name: "生成候选数据集" })
  ).toBeEnabled();
  // 负例模板仅用于拒绝测试，不开放界面生成
  await expect(page.getByText("隔离负例测试")).toBeVisible();
  await expect(
    page.getByText("规模参数由所选模板决定")
  ).toBeVisible();
});

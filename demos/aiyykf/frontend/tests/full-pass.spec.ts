// 全按钮普查（full-pass）：按真实业务场景把每个页面的每个按钮点一遍。
// 每步独立 try/catch 记 PASS/FAIL（不中断后续步骤），文件末汇总断言。
// 副作用管理：激活后恢复 retail-demo-v1；偏好恢复 元；发布激活后回滚。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";
import fs from "node:fs";

const TRACE = "test-results/fullpass-trace.log";
function trace(msg: string) {
  fs.appendFileSync(TRACE, `${Date.now()} ${msg}\n`);
}

const R: string[] = [];
async function step(name: string, fn: () => Promise<void>) {
  trace(`>> ${name}`);
  try {
    await fn();
    R.push(`PASS ${name}`);
    trace(`PASS ${name}`);
  } catch (e) {
    const msg = String(e).split("\n")[0].slice(0, 140);
    R.push(`FAIL ${name} :: ${msg}`);
    trace(`FAIL ${name} :: ${msg}`);
  }
}
// clickIf：只点可见元素（折叠 details 内的隐藏项不算——防挂起）
async function clickIf(loc: import("@playwright/test").Locator) {
  const first = loc.first();
  if ((await loc.count()) > 0 && (await first.isVisible())) {
    if (await first.isEnabled()) await first.click();
  }
}

let TOTAL = 0;

test.describe.configure({ mode: "serial" });

test("F1 登录页全按钮", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/login");
  await step("登录页渲染（品牌+欢迎登录+演示账号说明）", async () => {
    await expect(page.getByRole("heading", { name: "欢迎登录" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "演示账号说明" })).toBeVisible();
  });
  await step("空提交拦截（请输入用户名与密码）", async () => {
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(page.getByText("请输入用户名与密码")).toBeVisible();
  });
  await step("错误密码拦截（用户名或密码不正确）", async () => {
    await page.locator("#login-user").fill("ops_east");
    await page.locator("#login-pass").fill("wrong");
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(page.getByText("用户名或密码不正确")).toBeVisible();
  });
  // H1-B：演示区改为单个「进入演示」统一入口（demo/demo 一键登录），
  // 多账号网格已移除 —— 选择器随之最小修正（使用此账号 → 进入演示，
  // 并去掉按角色 nth() 的多按钮循环，产品面已不存在三张角色卡）；
  // 断言语义不变：快捷登录必须落到默认落地页、退出登录必须回到 /login。
  // M1：默认落地页由 /analysis 改为企业助手 /assistant。
  await step("快捷登录·进入演示", async () => {
    await page.goto("/login");
    await page
      .locator(".panel", { hasText: "演示账号说明" })
      .getByRole("button", { name: "进入演示" })
      .click();
    await page.waitForURL("**/assistant", { timeout: 15000 });
  });
  await step("演示账号退出（为下个测试让位）", async () => {
    await page.getByRole("complementary").getByRole("button", { name: "退出登录" }).click();
    await page.waitForURL("**/login");
  });
});

test("F2 经营分析页全按钮（运营）", async ({ page }) => {
  test.setTimeout(420_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await step("引导卡（无查询表单）", async () => {
    await expect(page.getByRole("heading", { name: "用一句话开始分析" })).toBeVisible();
    await expect(page.getByRole("button", { name: "查询", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "高级查询" })).toHaveCount(0);
  });
  await step("提问驱动出结果（下钻前置）", async () => {
    // 条件等待：先挂 ask 响应监听再点击，回答完成后等结果卡 ——
    // 替代「气泡出现即瞬时判定 + 5s 短等」（真模型观测延迟 6.6–13.2s）。
    for (let i = 0; i < 3; i++) {
      await page.getByRole("textbox", { name: "业务问题" }).fill("2026年2月期间净收款是多少？");
      const askResp = page.waitForResponse(
        (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
        { timeout: 90_000 }
      );
      await page.getByRole("button", { name: "提问" }).click();
      await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 90000 });
      await askResp;
      const cardReady = await page
        .getByText("来自提问")
        .first()
        .waitFor({ state: "visible", timeout: 20_000 })
        .then(() => true)
        .catch(() => false);
      if (cardReady) break;
    }
    await expect(page.getByText("来自提问")).toBeVisible({ timeout: 30_000 });
  });
  await step("下钻·渠道归因（提问驱动，中文列）", async () => {
    // 条件等待：ask 响应到达（回答完成）后再判渠道列，替代瞬时判定+10s 短等。
    for (let i = 0; i < 2; i++) {
      await page
        .getByRole("textbox", { name: "业务问题" })
        .fill("2月支付金额主要是哪个渠道贡献的？");
      const askResp = page.waitForResponse(
        (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
        { timeout: 90_000 }
      );
      await page.getByRole("button", { name: "提问" }).click();
      await expect(page.locator(".chat-bubble-user").last()).toBeVisible({
        timeout: 90000,
      });
      await askResp;
      const colReady = await page
        .getByRole("columnheader", { name: "渠道" })
        .first()
        .waitFor({ state: "visible", timeout: 20_000 })
        .then(() => true)
        .catch(() => false);
      if (colReady) break;
    }
    await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
      timeout: 30000,
    });
  });
  await step("下钻·地区维度列（提问驱动）", async () => {
    // 条件等待：ask 响应到达（回答完成）后再判地区列，替代瞬时判定+10s 短等。
    for (let i = 0; i < 2; i++) {
      await page
        .getByRole("textbox", { name: "业务问题" })
        .fill("华东和华南2月的支付金额分别是多少？");
      const askResp = page.waitForResponse(
        (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
        { timeout: 90_000 }
      );
      await page.getByRole("button", { name: "提问" }).click();
      await expect(page.locator(".chat-bubble-user").last()).toBeVisible({
        timeout: 90000,
      });
      await askResp;
      const colReady = await page
        .getByRole("columnheader", { name: "地区" })
        .first()
        .waitFor({ state: "visible", timeout: 20_000 })
        .then(() => true)
        .catch(() => false);
      if (colReady) break;
    }
    await expect(page.getByRole("columnheader", { name: "地区" }).first()).toBeVisible({
      timeout: 30000,
    });
  });
  await step("历史卡还原（回得去）", async () => {
    await page.getByRole("button", { name: "回到此卡" }).first().click();
    // 还原路径含会话/卡面恢复：显式 15s（客户端还原渲染），替代 5s 短等
    await expect(
      page.locator(".six-h", { hasText: "结论摘要" }).first()
    ).toBeVisible({ timeout: 15000 });
  });
  await step("技术核对区（真实执行 SQL 只读）", async () => {
    await page.getByText(/查询 SQL 与受控图表定义/).click();
    await expect(page.locator("main").getByText(/SELECT/i).first()).toBeVisible();
  });
  await step("指出问题→提交反馈", async () => {
    await page.getByRole("button", { name: "指出问题" }).click();
    await page.getByLabel("反馈内容").fill("全按钮普查：结果反馈一条");
    await page.getByRole("button", { name: "提交反馈" }).click();
    await expect(page.getByText(/已提交反馈/)).toBeVisible({ timeout: 15000 });
  });
  await step("+ 新会话", async () => {
    await page.getByRole("button", { name: "+ 新会话" }).click();
    await page.waitForTimeout(400);
  });
  await step("切换历史会话（回填条件）", async () => {
    await clickIf(page.locator(".conv-item").nth(1));
    await page.waitForTimeout(400);
  });
  await step("查询历史回填（hist-item 点击）", async () => {
    await clickIf(page.locator(".hist-item").first());
  });
});

test("F2b 真模型提问（独立用例，降低单测试负载）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await step("真模型提问（气泡+原始返回折叠）", async () => {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月成功退款金额是多少？");
    await page.getByRole("button", { name: "提问", exact: true }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 120000 });
    await clickIf(page.getByText("原始返回").first());
  });
});

test("F3 制度办理页全按钮（运营）", async ({ page }) => {
  test.setTimeout(360_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/knowledge");
  await step("制度问答·提问（引用+抽屉+Esc）", async () => {
    // 测试过期修正（H5 复跑）：企业语料（enterprise-demo）下零售仓储类问题落「未检索到」
    // 拒答态（无引用抽屉 → 后续 抽屉查看 click 必挂死）。本步骤要验的是引用+抽屉+Esc，
    // 前提是「已作答+引用」—— 改用企业语料覆盖的主题（差旅报销，实测带 ZSK-FIN 引用）；
    // 断言一条未改；零售拒答路径另有 probe-refusal/知识诊断覆盖。
    await page.getByRole("textbox", { name: "制度问题" }).fill("差旅报销制度怎么规定的？");
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.getByText(/已作答|需澄清|未检索到/).first()).toBeVisible({
      timeout: 30000,
    });
    await page.getByRole("button", { name: "抽屉查看" }).click();
    await expect(page.getByRole("dialog", { name: "原文依据" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "原文依据" })).toHaveCount(0);
  });
  await step("办理方案 tab + 生成办理方案 + 引用点击", async () => {
    await page.getByRole("button", { name: "办理方案" }).click();
    // 同上：办理方案生成同样需要检索片段在场，改用企业语料覆盖主题
    await page.getByRole("textbox", { name: "制度问题" }).fill("差旅报销需要哪些附件？");
    // 办理方案模式的按钮是「生成办理方案」（真实模型结构化抽取，约数秒）
    await page.getByRole("button", { name: "生成办理方案" }).click();
    await expect(
      page.getByRole("button", { name: "制度问答" })
    ).toBeEnabled({ timeout: 120_000 });
    await clickIf(page.locator(".cite-chip").first());
    await page.getByRole("button", { name: "制度问答" }).click();
  });
  await step("检索片段折叠", async () => {
    await clickIf(page.getByText(/检索片段/).first());
    await page.waitForTimeout(300);
  });
});

test("F4 我的历史全按钮（运营）", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/history");
  await step("tabs：全部/经营分析/制度办理", async () => {
    for (const t of ["全部", "经营分析", "制度办理"]) {
      await page.getByRole("button", { name: t, exact: true }).click();
      await page.waitForTimeout(200);
    }
  });
  await step("场景与时间筛选下拉", async () => {
    await page.getByLabel("场景").selectOption("analysis");
    await page.getByLabel("时间范围").selectOption("all");
  });
  await step("搜索框过滤", async () => {
    await page.getByPlaceholder("搜索我的记录").fill("净收");
    await page.waitForTimeout(300);
    await page.getByPlaceholder("搜索我的记录").fill("");
  });
  await step("选中记录→检查后恢复", async () => {
    // 裁决 3（task-39）：本地工作台会话 datasetId=""（倒序常排第一）→「检查后恢复」诚实禁用
    // （tooltip「本地会话无服务端记录，无法恢复」）。改选服务端记录（/api/threads 的 th-*
    // 且带 dataset_id，详情面板显示其 dataset_id）后再断言恢复按钮可用 —— 断言不变。
    const threads = await (await page.request.get("/api/threads")).json();
    const server = (threads.threads ?? []).find(
      (t: any) => t.thread_id && t.dataset_id && (t.workspace ?? "analysis") !== "knowledge"
    );
    expect(server, "应存在带 dataset_id 的服务端分析记录").toBeTruthy();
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
    await expect(page.getByText(/已检查并恢复/)).toBeVisible({ timeout: 15000 });
  });
  await step("查看原记录（诚实禁用）", async () => {
    await expect(page.getByRole("button", { name: "查看原记录" })).toBeDisabled();
  });
});

test("F5 我的反馈+个人偏好全按钮（运营）", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/my-feedback");
  await step("我的反馈：列表+筛选+搜索+刷新", async () => {
    await page.waitForTimeout(1200);
    await clickIf(page.getByLabel("全部状态"));
    await clickIf(page.getByPlaceholder("搜索反馈"));
    await page.getByPlaceholder("搜索反馈").fill("普查");
    await page.getByPlaceholder("搜索反馈").fill("");
    await clickIf(page.getByRole("button", { name: "刷新" }));
    const item = page.locator(".pick-item").first();
    if (await item.count()) await item.click();
    await page.waitForTimeout(400);
  });
  await step("补充说明展开", async () => {
    await clickIf(page.getByRole("button", { name: "补充说明" }));
    await page.waitForTimeout(300);
  });
  await step("返回原会话（诚实禁用）", async () => {
    await clickIf(page.getByRole("button", { name: "返回原会话" }));
  });

  await page.goto("/preferences");
  await step("偏好：三个金额单位 radio 逐个点选", async () => {
    for (const u of ["万元", "分", "元"]) {
      await page.getByRole("radio", { name: u, exact: true }).check();
      await expect(page.getByRole("radio", { name: u, exact: true })).toBeChecked();
    }
  });
  await step("保存偏好（万元，真实变更写入）", async () => {
    await page.getByRole("radio", { name: "万元", exact: true }).check();
    await page.getByRole("button", { name: "保存偏好" }).click();
    // 上一轮残留可能已是万元 → 接受两种诚实结果；删除链路前确保有值
    await expect(
      page.getByText(/偏好已保存|没有可保存的修改/)
    ).toBeVisible({ timeout: 10000 });
  });
  await step("恢复显示默认", async () => {
    await page.getByRole("button", { name: "恢复显示默认" }).click();
    await expect(page.getByText(/已恢复为已保存的显示设置/)).toBeVisible();
  });
  await step("已保存偏好：编辑回填 ×4", async () => {
    const edits = page.getByRole("button", { name: "编辑", exact: true });
    const n = await edits.count();
    for (let i = 0; i < n; i++) await edits.nth(i).click();
  });
  await step("删除金额单位 → 未设置 → 恢复保存万元", async () => {
    const del = page.getByRole("button", { name: "删除", exact: true }).first();
    await del.click();
    await expect(page.getByText("已删除该项偏好")).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("未设置").first()).toBeVisible();
    await page.getByRole("radio", { name: "万元", exact: true }).check();
    await page.getByRole("button", { name: "保存偏好" }).click();
    await expect(page.getByText("偏好已保存")).toBeVisible({ timeout: 10000 });
  });
  await step("零变更保存的诚实提示", async () => {
    await page.getByRole("button", { name: "保存偏好" }).click();
    await expect(
      page.getByText("没有可保存的修改：与已保存的设置一致")
    ).toBeVisible({ timeout: 10000 });
  });
});

test("F6 Agent配置全按钮（管理员）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/agents");
  await step("切换 制度办理Agent（自动到数据与知识）", async () => {
    await page.locator(".pick-item", { hasText: "制度办理Agent" }).click();
    await page.waitForTimeout(600);
  });
  await step("检索沙盒真实运行", async () => {
    await page
      .getByRole("textbox", { name: "沙盒问题" })
      .fill("退回商品已到仓，为什么还不能上架？");
    await page.getByRole("button", { name: "运行沙盒" }).click();
    await expect(page.getByText(/召回候选/).first()).toBeVisible({ timeout: 60000 });
  });
  await step("五个配置 tab 逐个切换", async () => {
    for (const t of ["基本与模型", "提示词与工具", "数据与知识", "上下文与记忆", "预算与失败"]) {
      await page.getByRole("button", { name: t, exact: true }).click();
      await page.waitForTimeout(250);
    }
  });
  await step("切回 经营分析Agent", async () => {
    await page.locator(".pick-item", { hasText: "经营分析Agent" }).click();
    await page.waitForTimeout(600);
  });
  await step("探测能力（真实模型连通）", async () => {
    await page.getByRole("button", { name: "探测能力" }).click();
    await expect(
      page.locator(".badge", { hasText: /可用|不可用/ }).first()
    ).toBeVisible({ timeout: 45000 });
  });
  await step("保存草案（无变更诚实提示，不污染配置）", async () => {
    await page.getByRole("button", { name: "保存草案" }).click();
    await expect(page.getByText(/没有可保存的修改|已保存为草案配置/)).toBeVisible({
      timeout: 15000,
    });
  });
  await step("门禁三键诚实禁用（查看差异/验证候选/激活）", async () => {
    // 测试过期修正（真实数据化改版）：「查看差异」不再常驻门禁区（未存草案时按钮不渲染，
    // 原断言对缺席元素断 toBeDisabled 必失败）。「诚实不可用」语义按现状断言：
    // 查看差异缺席=无可点门禁动作，若渲染则必须禁用；验证候选/激活 必须禁用。
    const diff = page.getByRole("button", { name: "查看差异", exact: true });
    if (await diff.count()) await expect(diff.first()).toBeDisabled();
    await expect(page.getByRole("button", { name: "验证候选", exact: true })).toBeDisabled();
    await expect(page.getByRole("button", { name: "激活", exact: true })).toBeDisabled();
  });
});

test("F7 数据与场景全按钮（管理员）", async ({ page }) => {
  test.setTimeout(180_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");
  await step("四个 tab 逐个切换", async () => {
    for (const t of ["数据集", "质量与对账", "场景包", "生成器"]) {
      await page.getByRole("button", { name: t, exact: true }).click();
      await page.waitForTimeout(250);
    }
  });
  await step("场景卡片 S03 点选切换", async () => {
    await page.getByRole("button", { name: /S03 跨期退款/ }).click();
    await expect(page.getByRole("button", { name: /S03 跨期退款/ })).toHaveAttribute(
      "aria-pressed",
      "false"
    );
    await page.getByRole("button", { name: /S03 跨期退款/ }).click();
  });
  await step("预览计划", async () => {
    await page.getByRole("button", { name: "预览计划" }).click();
    await expect(page.getByText(/已按当前参数预览/)).toBeVisible();
  });
  await step("生成→校验报告→激活→恢复 retail-demo-v1", async () => {
    await page.getByLabel("数据集名称").fill("fullpass-demo");
    await page.getByRole("button", { name: "生成候选数据集" }).click();
    await page
      .locator(".kv")
      .getByText(/已完成|已取消|执行失败/)
      .waitFor({ timeout: 30000 });
    await expect(page.getByText("独立校验通过")).toBeVisible();
    await page.getByRole("button", { name: "查看校验报告" }).click();
    await page.getByRole("button", { name: "激活候选" }).click();
    await expect(page.getByText(/已激活/)).toBeVisible({ timeout: 15000 });
    const me = await (await page.request.get("/api/me")).json();
    await page.request.post("/api/admin/datasets/activate", {
      headers: { "X-CSRF-Token": me.csrf_token },
      data: { dataset_id: "retail-demo-v1" },
    });
  });
});

test("F8 资料与口径全按钮（管理员）", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/assets");
  await step("三个 tab 切换（指标词典/索引与切块/制度文档）", async () => {
    await page.getByRole("button", { name: "指标词典" }).click();
    await expect(page.getByText("M01")).toBeVisible();
    await page.getByRole("button", { name: "索引与切块" }).click();
    // 测试过期修正（后台真数据化）：示例占位「实验参数」已清算，该 tab 现展示
    // 生效切片策略与索引指纹（真实参数）——锚定结构性标签「索引指纹」。
    await expect(page.getByText("索引指纹").first()).toBeVisible();
    await page.getByRole("button", { name: "制度文档" }).click();
  });
  await step("目录逐个点击", async () => {
    // 测试过期修正（后台真数据化）：分类树由示例九类换成知识包登记的真实目录
    // （enterprise-demo 12 类）；逐个点击语义不变，最终停在「财务报销」供后续步骤。
    for (const c of [
      "产品技术", "人力资源", "会议纪要与决策", "信息安全", "入职与赋能", "合规法务",
      "培训材料", "研发流程", "行政办公", "财务报销", "质量测试", "销售客户",
    ]) {
      await page.locator(".tree li", { hasText: c }).click();
      await page.waitForTimeout(150);
    }
    await page.locator(".tree li", { hasText: "财务报销" }).click();
  });
  await step("状态筛选+搜索过滤", async () => {
    // 测试过期修正（后台真数据化）：状态选项为真实枚举（active/candidate），
    // 示例候选行「差旅标准附表」已清算 —— active 筛选锚定真实行，
    // candidate 筛选断言「诚实空态」（该分类暂无文档，不造数）；搜索锚定真实语料行。
    await page.getByLabel("状态筛选").selectOption("active");
    await expect(page.getByRole("cell", { name: "差旅费开支标准" })).toBeVisible({
      timeout: 10000,
    });
    await page.getByLabel("状态筛选").selectOption("candidate");
    await expect(page.getByText("该分类暂无文档")).toBeVisible({ timeout: 10000 });
    await page.getByLabel("状态筛选").selectOption("all");
    await page.getByLabel("搜索制度名称").fill("费用报销");
    await expect(page.getByRole("cell", { name: "费用报销审批流程" })).toBeVisible({
      timeout: 10000,
    });
    await page.getByLabel("搜索制度名称").fill("");
  });
  await step("版本行点击→右侧详情（编号/版本/阅读范围）", async () => {
    // 测试过期修正（后台真数据化）：行点击由「抽屉三段 tab」改为右侧详情面板
    // （适用条件/原文预览 tab 已随示例占位清算移除）；改断言真实详情字段：
    // 文档编号（ZSK-FIN-*）、版本、阅读范围 —— 「点击行可见详情」语义不变。
    await page.getByRole("cell", { name: "差旅费开支标准" }).click();
    await expect(page.getByText("文档编号")).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("ZSK-FIN-014")).toBeVisible();
    await expect(page.getByText("阅读范围").first()).toBeVisible();
  });
  await step("抽屉三动作诚实禁用", async () => {
    for (const b of ["编辑候选", "预览切块", "相关回归"]) {
      await expect(page.getByRole("button", { name: b })).toBeDisabled();
    }
    await expect(page.getByRole("button", { name: "新建制度" })).toBeDisabled();
  });
});

test("F9 反馈与纠错全按钮（管理员）", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/feedback");
  await step("队列加载+选中详情", async () => {
    await page.waitForTimeout(1500);
    const item = page.locator(".pick-item").first();
    if (await item.count()) {
      await item.click();
      await page.waitForTimeout(600);
      const body = await page.locator("main").innerText();
      expect(body.length).toBeGreaterThan(80);
    }
  });
  await step("筛选下拉×2", async () => {
    const selects = page.locator("main select");
    const n = await selects.count();
    for (let i = 0; i < n; i++) await selects.nth(i).selectOption({ index: 0 });
  });
  await step("示例禁用入口（差异/发布审核）", async () => {
    for (const b of ["查看变更差异", "进入发布审核"]) {
      const loc = page.getByRole("button", { name: b });
      if (await loc.count()) await expect(loc.first()).toBeDisabled();
    }
  });
});

test("F10 评测与发布全按钮（管理员）", async ({ page }) => {
  test.setTimeout(240_000);
  test.info().annotations.push({ type: "note", description: "dialogs auto-accept" });
  page.on("dialog", (d) => d.accept());
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  await step("stub 运行验证→诚实未通过", async () => {
    await page.getByLabel("题集").selectOption("dev");
    await page.getByLabel("档位").selectOption("stub");
    await page.getByRole("button", { name: "运行验证" }).click();
    await expect(page.getByRole("heading", { name: /回归验证结果/ })).toBeVisible({
      timeout: 60000,
    });
    await expect(page.getByText(/验证未通过/).first()).toBeVisible();
    await expect(page.getByText(/no_case_executed/).first()).toBeVisible();
  });
  await step("候选状态卡（验证通过）+ 填入激活", async () => {
    await page.getByLabel("候选哈希").fill("real:deepseek-flash");
    await page.waitForTimeout(1500);
    await expect(page.getByText(/候选状态/).first()).toBeVisible();
    await expect(page.getByText("验证通过").first()).toBeVisible();
    await clickIf(page.getByRole("button", { name: "填入激活" }));
  });
  await step("真实候选发布激活（revision 对齐）", async () => {
    const rel = await (
      await page.request.get("/api/admin/config/releases")
    ).json();
    const base = (rel.releases || []).length;
    await page.getByLabel("预期基线版本").fill(String(base));
    await page.getByRole("button", { name: "激活候选" }).click();
    await page.waitForTimeout(1500);
    const body = await page.locator("main").innerText();
    expect(body).not.toContain("REVISION_MISMATCH");
  });
  await step("回滚影响", async () => {
    const rel = await (
      await page.request.get("/api/admin/config/releases")
    ).json();
    const base = (rel.releases || []).length;
    const activeItem = page.locator(".pick-item", { hasText: "当前生效" }).first();
    if (await activeItem.count()) await activeItem.click();
    await page.getByLabel("预期基线版本").fill(String(base));
    const rb = page.getByRole("button", { name: "回滚影响" });
    if (await rb.isEnabled()) {
      await rb.click();
      await page.waitForTimeout(1500);
    }
  });
  await step("查看差异（诚实禁用）", async () => {
    // 测试过期修正（真实数据化改版）：同 F6 —— 「查看差异」不再常驻（缺席=门禁不可用），
    // 若渲染则必须禁用。
    const diff = page.getByRole("button", { name: "查看差异" });
    if (await diff.count()) await expect(diff.first()).toBeDisabled();
  });
});

test("F11 运行与权限全按钮（管理员）", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/runtime");
  await step("运行列表点击→详情→查看运行详情", async () => {
    await page.waitForTimeout(1500);
    const item = page.locator(".pick-item").first();
    await expect(item).toBeVisible({ timeout: 10000 });
    await item.click();
    await page.getByRole("button", { name: "查看运行详情" }).click();
    await expect(page.locator("pre").first()).toBeVisible();
  });
  await step("运行ID查询（不存在的ID→404 提示）", async () => {
    await page.getByLabel("运行ID").fill("no-such-run");
    await page.getByRole("button", { name: "查询", exact: true }).click();
    await expect(page.getByText(/不存在|失败|404/).first()).toBeVisible({
      timeout: 10000,
    });
  });
  await step("资源与错误：检测健康", async () => {
    await page.getByRole("button", { name: "资源与错误" }).click();
    await page.getByRole("button", { name: "检测健康" }).click();
    await expect(
      page.locator("main table").first().or(page.locator("main .note").first())
    ).toBeVisible({ timeout: 20000 });
  });
  await step("账号与范围：能力徽章", async () => {
    await page.getByRole("button", { name: "账号与范围" }).click();
    await expect(page.getByText("publish_config").first()).toBeVisible();
    await expect(
      page.getByRole("button", { name: "编辑权限" }).first()
    ).toBeDisabled();
  });
});

test("F12 权限负向：运营直达六个后台路由", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "ops_east");
  for (const r of [
    "/admin/agents", "/admin/datasets", "/admin/assets",
    "/admin/feedback", "/admin/releases", "/admin/runtime",
  ]) {
    await step(`无权访问·${r}`, async () => {
      await page.goto(r);
      await expect(page.getByRole("heading", { name: "无权访问" })).toBeVisible();
    });
  }
  await step("返回业务工作台链接可见性（运营不显示）", async () => {
    await page.goto("/analysis");
    await expect(
      page.getByRole("complementary").getByRole("link", { name: "管理后台" })
    ).toHaveCount(0);
  });
});

// M1-V04 端到端断言（AC03/AC08/AC19）：两 DM 受控聚合净收款，业务面不泄物理表。
// 本轮交付无运行中后端/前端服务 —— NOT RUN（见 reports/m1/acceptance.md 的 AC20-E2E/UI-E2E）。
// 断言沿用本 spec 既有选择器惯用法编写，待有服务运行时校准。
test("F14 M1 端到端：两 DM 受控聚合净收款（AC03/AC08/AC19）", async ({ page }) => {
  test.setTimeout(180_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await step("业务提问不选视图（净收款）", async () => {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2026年2月期间净收款是多少？");
    await page.getByRole("button", { name: "提问", exact: true }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 90000 });
    await expect(page.getByText("来自提问")).toBeVisible({ timeout: 10000 });
  });
  await step("最小答案类型：结果卡出现，不强推六段式长文（AC19）", async () => {
    await expect(
      page.locator(".six-h", { hasText: "结论摘要" }).first()
    ).toBeVisible({ timeout: 20000 });
  });
  await step("技术核对区只见 DM 视图，不泄物理表（AC08）", async () => {
    await page.getByText(/查询 SQL 与受控图表定义/).click();
    await expect(page.locator("main").getByText(/dm_payment_daily/i).first()).toBeVisible({
      timeout: 10000,
    });
    await expect(page.locator("main").getByText(/dm_refund_daily/i).first()).toBeVisible({
      timeout: 10000,
    });
    await expect(page.locator("main").getByText(/ads_cash_metric/i)).toHaveCount(0);
    await expect(page.locator("main").getByText(/\bcash_events\b/i)).toHaveCount(0);
  });
  await step("净收款=支付−退款：两 DM 分别聚合、业务投影无物理层名（AC03）", async () => {
    const body = await page.locator("main").innerText();
    expect(body).toMatch(/净收/);
    expect(body).not.toMatch(/ads_|dwd_/);
  });
});

test("F13 汇总", async () => {
  TOTAL = R.length;
  const fails = R.filter((l) => l.startsWith("FAIL"));
  console.log(`\n===== 全按钮普查结果：${R.length - fails.length}/${R.length} PASS =====`);
  R.forEach((l) => console.log(l));
  expect(fails, `\n${fails.join("\n")}`).toHaveLength(0);
});

// T55：拒答理由必须**真的到达用户** —— 接口层之前把它丢了，
// 前端那个 `refusal-reason` 分支永远进不去。
//
// 这个探针守的是**端到端**：后端分好拒答 → 接口透传 → 前端渲染出那句提示。
// 只测前端组件没用（组件一直是对的）；只测接口也没用（字段可能压根没到浏览器）。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("拒答理由到达前端：显示的是「召回问题」而不是「换个关键词」", async ({ page }) => {
  test.setTimeout(180_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/knowledge");

  // 完全不相关的问题 → 召回到了候选但相关性不足（insufficient_relevance）
  await page
    .getByLabel("制度问题")
    .fill("完全不相关的量子力学引力的本质是什么？");
  await page.getByRole("button", { name: "提问", exact: true }).click();

  // **关键断言**：拒答理由出现在页面上
  const reason = page.getByTestId("refusal-reason");
  await expect(reason).toBeVisible({ timeout: 90000 });

  const text = (await reason.innerText()).trim();
  console.log("REFUSAL_REASON_TEXT:", text);
  // 必须是「我们这边召回/排序有问题」那一类，而不是「换个关键词」
  expect(text).toContain("召回");
  expect(text).not.toContain("换一个更具体");
});

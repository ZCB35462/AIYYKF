import { test, expect } from '@playwright/test';

async function login(page) {
  await page.goto('/login');
  await page.getByLabel('用户名').fill('demo');
  await page.getByLabel('密码').fill('demo');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForURL(/\/analysis$/);
}

test('personal amount refusal survives reload and transfers the original question without submitting', async ({ page }) => {
  await login(page);
  await page.goto('/knowledge');
  const question = '这个月我报销了多少钱？';
  await page.getByLabel('制度问题').fill(question);
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('knowledge-answer')).toContainText('当前不支持');
  await expect(page.getByTestId('knowledge-answer')).toContainText('尚未接入个人');
  await expect(page.locator('.knowledge-citations')).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId('knowledge-answer')).toContainText('当前不支持');
  let analysisPosts = 0;
  page.on('request', request => { if (request.method() === 'POST' && request.url().includes('/api/analysis/ask')) analysisPosts++; });
  await page.getByRole('link', { name: '转到经营分析' }).click();
  await expect(page.getByLabel('业务问题')).toHaveValue(question);
  await expect(page.getByTestId('single-result-area')).toHaveCount(0);
  expect(analysisPosts).toBe(0);
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('single-result-area')).toContainText('尚未接入个人');
  await page.reload();
  await expect(page.getByTestId('single-result-area')).toContainText('尚未接入个人');
});

test('business amounts in policy workspace give a route while real policy questions still answer', async ({ page }) => {
  await login(page); await page.goto('/knowledge');
  await page.getByLabel('制度问题').fill('2026年2月净收款是多少？');
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('knowledge-answer')).toContainText('请到经营分析查询');
  await expect(page.getByRole('link', { name: '转到经营分析' })).toBeVisible();
  await page.getByRole('button', { name: '新建咨询', exact: true }).click();
  await page.getByLabel('制度问题').fill('请病假连续两天需要什么材料？');
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('knowledge-answer')).toContainText('医疗机构');
});

test('out-of-coverage month and ambiguous receipts give actionable explanations', async ({ page }) => {
  await login(page);
  await page.getByLabel('业务问题').fill('2099年12月支付成功金额是多少？');
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('single-result-area')).toContainText(
    /没有该期间的数据|该期间尚未开始/
  );
  await expect(page.getByTestId('single-result-area')).toContainText('不能据此判断金额为零');
  await page.getByRole('button', { name: '新建分析', exact: true }).click();
  await page.getByLabel('业务问题').fill('这个月的收款是多少？');
  await page.getByRole('button', { name: '提问', exact: true }).click();
  await expect(page.getByTestId('single-result-area')).toContainText('明确统计口径');
});

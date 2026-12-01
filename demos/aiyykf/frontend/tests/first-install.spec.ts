import { test, expect } from '@playwright/test';
import path from 'node:path';

test('empty installation imports its first dataset without a generated seed', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('用户名').fill('demo');
  await page.getByLabel('密码').fill('demo');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForURL(/\/analysis$/);
  await page.goto('/admin/data');
  await expect(page.getByRole('heading', { name: '尚未导入数据' })).toBeVisible();
  await page.getByLabel('数据包', { exact: true }).setInputFiles(path.resolve(process.env.AIYYKF_E2E_FIXTURE_DIR!, 'valid.zip'));
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('88.00 元');
  await expect(page.getByRole('heading', { name: '尚未导入数据' })).toBeVisible();
  await dialog.getByRole('button', { name: '确认切换', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.reload();
  await expect(page.locator('.maintenance-facts').first()).toContainText('2 条');
  await expect(page.getByRole('button', { name: '恢复上一版', exact: true })).toHaveCount(0);
});

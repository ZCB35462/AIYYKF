import {test,expect} from '@playwright/test';
test.use({baseURL:process.env.AIYYKF_E2E_BASE_URL||'http://127.0.0.1:5187'});
test('production preview retires old writes while the new task endpoints stay usable',async({page})=>{
  await page.goto('/login');await page.getByLabel('用户名').fill('demo');await page.getByLabel('密码').fill('demo');await page.getByRole('button',{name:'登录',exact:true}).click();await page.waitForURL(/\/analysis$/);
  const me=await(await page.request.get('/api/me')).json();
  for(const path of ['/api/assistant/ask','/api/knowledge/procedure','/api/admin/datasets/activate','/api/knowledge/documents/publish','/api/admin/knowledge/reindex']){
    const response=await page.request.post(path,{headers:{'X-CSRF-Token':me.csrf_token},data:{}});
    expect(response.status(),path).toBe(410);
  }
  expect((await page.request.get('/api/admin/workspace/accounts')).status()).toBe(200);
  const response=await page.request.put('/api/admin/settings',{headers:{'X-CSRF-Token':me.csrf_token},data:{embedding:{provider:'hash'}}});
  expect(response.status()).toBe(410);
  for(const [old,next] of [['datasets','data'],['assets','documents'],['agents','settings'],['releases','data'],['runtime','settings']]){
    await page.goto('/admin/'+old);await expect(page).toHaveURL(new RegExp('/admin/'+next+'$'));await expect(page.locator('.maintenance-header').first()).toBeVisible();
  }
});

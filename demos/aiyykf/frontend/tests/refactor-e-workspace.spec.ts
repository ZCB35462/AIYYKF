import {test,expect,type Page} from '@playwright/test';
import path from 'node:path';
test.use({baseURL:process.env.AIYYKF_E2E_BASE_URL||'http://127.0.0.1:5187'});
test.setTimeout(60_000);
const fixture=(name:string)=>path.resolve(process.env.AIYYKF_E2E_FIXTURE_DIR||'../../../var/refactor-e',name);
const shot=(name:string)=>path.resolve(process.env.AIYYKF_E2E_ARTIFACT_DIR||'tests/artifacts','refactor-e',name);
async function login(page:Page){await page.goto('/login');await page.getByLabel('用户名').fill('demo');await page.getByLabel('密码').fill('demo');await page.getByRole('button',{name:'登录',exact:true}).click();await page.waitForURL(/\/analysis$/);}
async function open(page:Page,section:string){await page.goto(`/admin/${section}`);await expect(page.locator('.maintenance-header')).toBeVisible();}
test('four task entries and legacy paths lead to a usable maintenance page',async({page})=>{
  await login(page);await open(page,'data');
  for(const name of ['数据与指标','制度资料','问题反馈','系统设置'])await expect(page.locator('.sidenav').getByRole('link',{name,exact:true})).toBeVisible();
  await expect(page.getByText('生成器',{exact:true})).toHaveCount(0);
  await page.goto('/admin/agents');await expect(page).toHaveURL(/\/admin\/settings$/);
  await expect(page.getByRole('tab',{name:'用户与范围'})).toBeVisible();
  await expect(page.locator('.maintenance-health')).toHaveText('服务就绪');
  await page.screenshot({path:shot('desktop-settings.png'),fullPage:true});
});
test('upload preview confirms exact totals, switches only after confirmation and restores',async({page})=>{
  await login(page);await open(page,'data');
  await page.getByRole('tab',{name:'数据包与版本',exact:true}).click();
  const before=await page.locator('.maintenance-facts').first().innerText();
  await page.getByLabel('数据包',{exact:true}).setInputFiles(fixture('valid.zip'));
  const dialog=page.getByRole('dialog');await expect(dialog).toContainText('待确认切换');await expect(dialog).toContainText('88.00 元');
  expect(await page.locator('.maintenance-facts').first().innerText()).toBe(before);
  await page.screenshot({path:shot('desktop-data-preview.png'),fullPage:true});
  await dialog.getByRole('button',{name:'确认切换',exact:true}).click();await expect(dialog).not.toBeVisible();
  await page.reload();await page.getByRole('tab',{name:'数据包与版本',exact:true}).click();await expect(page.locator('.maintenance-facts').first()).toContainText('2 条');
  await page.getByRole('button',{name:'恢复上一版',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'确认恢复',exact:true}).click();
  await expect(page.locator('.maintenance-facts').first()).toContainText('retail-demo-v1');
});
test('bad package gives actionable row errors and cannot be activated',async({page})=>{
  await login(page);await open(page,'data');await page.getByRole('tab',{name:'数据包与版本',exact:true}).click();await page.getByLabel('数据包',{exact:true}).setInputFiles(fixture('invalid.zip'));
  const dialog=page.getByRole('dialog');await expect(dialog).toContainText('失败');await expect(dialog).toContainText('cash_events.csv');await expect(dialog).toContainText('缺少必需列');
  await expect(dialog.getByRole('button',{name:'确认切换',exact:true})).toHaveCount(0);await page.screenshot({path:shot('desktop-data-error.png'),fullPage:true});
});
test('one form publishes actual text and reopened task survives refresh',async({page})=>{
  await login(page);await open(page,'documents');await page.getByRole('button',{name:'新增制度',exact:true}).click();const dialog=page.getByRole('dialog');
  const title=`验收资料管理办法${Date.now()}`;await dialog.getByLabel('制度名称',{exact:true}).fill(title);await dialog.getByLabel('生效日期',{exact:true}).fill('2026-01-01');
  await dialog.getByLabel('全员',{exact:true}).check();await dialog.getByLabel('制度正文',{exact:true}).fill('# 资料保管\n原始凭证必须由经办人保管。');
  await dialog.getByRole('button',{name:'检查并发布',exact:true}).click();await expect(dialog).toContainText('已发布');await expect(dialog).toContainText('本地检索已就绪');
  await dialog.getByRole('button',{name:'关闭',exact:true}).click();await page.reload();await page.getByLabel('搜索制度',{exact:true}).fill(title);await page.getByRole('button',{name:title,exact:true}).click();
  await expect(dialog).toContainText('原始凭证必须由经办人保管');await page.screenshot({path:shot('desktop-document.png'),fullPage:true});
  await dialog.getByRole('button',{name:'下线此版本',exact:true}).click();await dialog.getByRole('button',{name:'确认下线',exact:true}).click();await expect(dialog).not.toBeVisible();
  const library=await(await page.request.get('/api/knowledge/library')).json();expect(library.documents.some((d:{title:string})=>d.title===title)).toBe(false);
});

test('new document waits for category choices before opening a usable draft',async({page})=>{
  await login(page);
  let release:()=>void=()=>{};
  const held=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/admin/workspace/documents',async route=>{
    if(route.request().method()==='GET')await held;
    await route.continue();
  });
  await page.goto('/admin/documents');
  const create=page.getByRole('button',{name:'新增制度',exact:true});
  await expect(create).toBeDisabled();
  release();
  await expect(create).toBeEnabled();await create.click();
  const select=page.getByRole('dialog').locator('select').first();
  const value=await select.inputValue();
  expect(value).not.toBe('');
  expect(await select.locator('option').evaluateAll(options=>options.map(option=>(option as HTMLOptionElement).value))).toContain(value);
});

test('feedback is claimed and resolved without publishing a model change',async({page})=>{
  await login(page);const me=await(await page.request.get('/api/me')).json();
  const answer=await(await page.request.post('/api/knowledge/ask',{headers:{'X-CSRF-Token':me.csrf_token},data:{question:'请病假需要什么材料'}})).json();
  const comment=`后台验收反馈${Date.now()}`;await page.request.post('/api/feedback',{headers:{'X-CSRF-Token':me.csrf_token},data:{result_id:answer.result_id,target:'knowledge',comment}});
  await open(page,'feedback');const row=page.getByRole('row').filter({hasText:comment});await row.getByRole('button',{name:'处理',exact:true}).click();
  const dialog=page.getByRole('dialog');await dialog.getByRole('button',{name:'查看本轮依据',exact:true}).click();await expect(dialog).toContainText('请病假需要什么材料');await dialog.getByLabel('处理说明',{exact:true}).fill('已认领，核对制度原文');await dialog.getByRole('button',{name:'认领并保存',exact:true}).click();await expect(dialog).not.toBeVisible();
  await page.getByLabel('处理状态',{exact:true}).selectOption('in_progress');await page.getByRole('row').filter({hasText:comment}).getByRole('button',{name:'处理',exact:true}).click();
  await dialog.getByLabel('处理状态',{exact:true}).selectOption('resolved');await dialog.getByLabel('处理说明',{exact:true}).fill('已核对并补充正确说明');await dialog.getByRole('button',{name:'保存处理结果',exact:true}).click();await expect(dialog).not.toBeVisible();
  await page.getByLabel('处理状态',{exact:true}).selectOption('resolved');await expect(page.getByRole('row').filter({hasText:comment})).toContainText('已解决');await page.screenshot({path:shot('desktop-feedback.png'),fullPage:true});
});
test('account scopes are explicit and disable invalidates its session',async({page,browser})=>{
  await login(page);await open(page,'settings');await page.getByRole('button',{name:'新增账号',exact:true}).click();const dialog=page.getByRole('dialog');const user=`accept${Date.now()}`;
  await dialog.getByLabel('账号',{exact:true}).fill(user);await dialog.getByLabel('初始密码',{exact:true}).fill('acceptance-password');await dialog.getByLabel('华东',{exact:true}).check();await dialog.getByLabel('全员',{exact:true}).check();await dialog.getByRole('button',{name:'保存账号',exact:true}).click();await expect(dialog).not.toBeVisible();
  const context=await browser.newContext({baseURL:process.env.AIYYKF_E2E_BASE_URL||'http://127.0.0.1:5187'});const second=await context.newPage();await second.goto('/login');await second.getByLabel('用户名').fill(user);await second.getByLabel('密码').fill('acceptance-password');await second.getByRole('button',{name:'登录',exact:true}).click();await second.waitForURL(/\/analysis$/);await expect(second.locator('.sidenav').getByRole('link',{name:'管理后台',exact:true})).toHaveCount(0);
  const row=page.getByRole('row').filter({hasText:user});await row.getByRole('button',{name:'编辑',exact:true}).click();await dialog.getByLabel('启用账号',{exact:true}).uncheck();await dialog.getByRole('button',{name:'保存账号',exact:true}).click();await expect(row).toContainText('停用');expect((await second.request.get('/api/me')).status()).toBe(401);await context.close();
});
test('mobile forms fit, source dialog returns focus and tables scroll inside page',async({page})=>{
  await page.setViewportSize({width:390,height:844});await login(page);await open(page,'documents');const trigger=page.getByRole('button',{name:'新增制度',exact:true});await trigger.click();const dialog=page.getByRole('dialog');
  expect(await page.locator('.maintenance-page').evaluate(el=>el.getBoundingClientRect().width)).toBeGreaterThan(320);
  const width=await dialog.evaluate(el=>el.getBoundingClientRect().width);expect(width).toBeGreaterThan(320);expect(width).toBeLessThanOrEqual(390);
  await page.screenshot({path:shot('mobile-document-form.png'),fullPage:true});await page.keyboard.press('Escape');await expect(dialog).not.toBeVisible();await expect(trigger).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await page.screenshot({path:shot('mobile-documents.png'),fullPage:true});
  await open(page,'settings');await page.getByRole('button',{name:'新增账号',exact:true}).click();await page.screenshot({path:shot('mobile-account-form.png'),fullPage:true});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
test('a single conversation connection form persists without making an automatic model call',async({page})=>{
  await login(page);await open(page,'settings');await page.getByRole('tab',{name:'模型与检索',exact:true}).click();
  const me=await(await page.request.get('/api/me')).json();const original=await(await page.request.get('/api/admin/settings',{headers:{'X-CSRF-Token':me.csrf_token}})).json();
  let tests=0;page.on('request',request=>{if(request.url().includes('/api/admin/settings/model/test'))tests++;});
  await page.getByLabel('服务地址',{exact:true}).fill('http://127.0.0.1:9/v1');await page.getByLabel('模型名称',{exact:true}).fill('acceptance-chat');
  await page.getByRole('button',{name:'保存连接',exact:true}).click();await expect(page.getByRole('status')).toContainText('对话连接已保存');
  await page.reload();await page.getByRole('tab',{name:'模型与检索',exact:true}).click();await expect(page.getByLabel('模型名称',{exact:true})).toHaveValue('acceptance-chat');
  expect(tests).toBe(0);await expect(page.getByLabel('更新密钥',{exact:true})).toHaveValue('');await page.screenshot({path:shot('desktop-connections.png'),fullPage:true});
  await page.request.put('/api/admin/settings',{headers:{'X-CSRF-Token':me.csrf_token},data:{model:{model:original.model.model,base_url:original.model.base_url},purposes:{chat:{model:original.purposes.chat.model,base_url:original.purposes.chat.base_url}}}});
});
test('retrieval connection is enabled only after a candidate index task succeeds',async({page})=>{
  await login(page);await open(page,'settings');await page.getByRole('tab',{name:'模型与检索',exact:true}).click();
  await page.getByText('检索连接与索引',{exact:true}).click();
  await expect(page.getByLabel('检索服务地址',{exact:true})).toBeVisible();
  await page.getByLabel('检索方式',{exact:true}).selectOption('hash');
  await page.getByRole('button',{name:'构建并启用',exact:true}).click();
  await expect(page.locator('.maintenance-embedding')).toContainText('检索连接和索引已启用');
  await page.reload();await page.getByRole('tab',{name:'模型与检索',exact:true}).click();await page.getByText('检索连接与索引',{exact:true}).click();
  await expect(page.getByLabel('检索方式',{exact:true})).toHaveValue('hash');
  await expect(page.getByLabel('检索密钥',{exact:true})).toHaveValue('');
  await page.screenshot({path:shot('desktop-retrieval.png'),fullPage:true});
});

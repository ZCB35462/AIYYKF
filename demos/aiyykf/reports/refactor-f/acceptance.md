# Refactor F：入口与配置清理验收

日期：2026-11-24（北京时间）。依据计划33与总包27。结论：F批完成并验收，A–F计划范围已实施；后端2293 passed /1同基线失败，前端295项与构建通过，浏览器25项通过。未提交、推送、合并或部署。

## 当前产品

经营分析、制度问答两项业务工作台；数据与指标、制度资料、问题反馈、系统设置四项后台任务。
普通维护流程均使用/api/admin/workspace；对话连接保存和显式连接测试继续使用受权限/CSRF保护的/api/admin/settings。

## 调用盘点与处理

| 对象 | 当前处理 | 保留或删除依据 |
|---|---|---|
| /assistant网页 | 重定向默认授权工作台 | C已实现，浏览器继续核验 |
| AssistantPage.tsx | 删除 | main无import，全src/tests搜索无其他引用 |
| ReleasesPage.tsx | 删除 | 旧评测发布页不再路由，源码/测试无调用 |
| RuntimePermissionsPage.tsx | 删除 | 系统设置已替换，源码/测试无调用 |
| AgentConfigPage/DocumentsMetricsPage/DataScenariosPage | 保留非路由代码 | modelPurposes/promptPreview/l2RealData/l4Indexing/adminAccessStates等测试仍导入投影函数；不为删文件而抹掉边界测试 |
| 旧企业助手HTTP /api/assistant/ask | 正式运行410 | 已退出产品范围，不继续执行旧编排 |
| 旧办理方案HTTP /api/knowledge/procedure | 正式运行410 | D已合并到/ask，同轮授权与引用验证 |
| /api/knowledge/documents/* | 正式运行410，含状态读取 | 由后台范围过滤后的草稿/发布/下线任务替代，不泄漏旧全库状态 |
| /api/admin/datasets/*写操作 | 正式运行410 | 旧造数/取消/激活不能绕过持久维护任务和数据修订 |
| /api/admin/config/*写操作 | 正式运行410 | 停止旧配置中心即时发布/回退入口；代码/YAML/CLI仍可离线治理，不冒充新后台功能 |
| /api/admin/knowledge/reindex及settings检索/knowledge写操作 | 正式运行410 | 禁止绕过候选索引、语料签名和配置/索引同步切换 |
| /api/admin/settings PUT embedding/非chat用途 | 正式运行410，混合payload整体拒绝 | 模型字段与chat用途可保存；embedding只走候选任务；隐藏rerank/judge不再通过旧用途表直接修改 |
| MCP /mcp | 保留 | 仍走A受治理指标能力/QuerySpec/DM/授权链；不依赖企业助手页面 |
| CLI/造数/评测脚本和历史报告 | 保留，README明确历史范围 | 离线工具不等于在线产品入口；不删除原文件/企业示例库 |

正式默认策略放在product_boundary.py，与页面导航无关。请求先核对身份、写操作再核对CSRF，停用后返回410 ENTRY_RETIRED和明确的新API去向，不进入旧handler。旧POST/PUT/PATCH/DELETE和尾斜杠均由统一规则处理。Settings(...)默认关闭旧HTTP；没有环境变量可打开兼容模式。

## 测试边界

历史底层HTTP测试使用Settings.for_test构造的legacy_engineering_http=True配置，继续检验已有组件，而非宣称旧接口在正式运行中可用。新增test_refactor_f_product_boundary.py显式关闭该兼容配置，验证真实产品默认、旧入口无副作用、认证/CSRF、配置不变和新任务仍可用。本机预览也明确关闭兼容模式。

| 检查 | 结果 |
|---|---|
| 正式入口新增测试 | 18 passed，15.36秒，退出码0；red.log先观察18失败后实现 |
| 前端测试 | 35文件/295 passed，退出码0 |
| 构建 | 成功14.43秒，既有大chunk警告仍在 |
| C/D/E/F实际浏览器任务 | 25 passed，约1分钟，退出码0；正式策略预览，含旧API410和五个后台旧URL跳转 |
| 最终完整后端 | 2293 passed /1 failed，801.76秒，退出码1；唯一失败仍是test_inventory_enterprise_matches_manifest的10713/10761差异，无F新增失败 |

命令：

```text
backend: python -m pytest -q tests/test_refactor_f_product_boundary.py --tb=short
backend: python -m pytest -q --tb=short
frontend: npm test
frontend: npm run build
frontend: AIYYKF_E2E_BASE_URL=http://127.0.0.1:5187 npx playwright test tests/refactor-c-workspace.spec.ts tests/refactor-d-workspace.spec.ts tests/refactor-e-workspace.spec.ts tests/refactor-f-boundary.spec.ts --reporter=line
```

最终日志var/refactor-f/backend.log/frontend.log/build.log/e2e.log。本批14文件的独立增量var/refactor-f/incremental.patch与change-manifest.json已从原目录+A–E重建并校验基线生成，删除文件使用/dev/null目标；不包含继承改动和总包/索引进度更新。前期错误创建的backend/var/refactor-f为空目录，不包含业务数据；不做递归清理。

## 使用与剩余边界

- 现有启动方式不变，正式create_app_factory创建默认Settings；生产启动无需设置“关闭旧入口”环境变量。
- 新后台数据更新下载ZIP模板后上传、核对金额/行数再确认；失败不启用。制度发布/下线、检索连接启用均经候选验证与版本检查。
- 不自动清理旧候选/索引集合，需确认没有历史/并发读取引用再处理；不修改原库、历史manifest或既有评测证据。
- 非路由旧组件仍有投影函数测试依赖，后续可独立提取后删组件；本批不把这类保留说成零遗留代码。
- 历史工程能力不再从正式HTTP配置中心操作。未来若要重新开放，需设计可持久化、有审计与候选门禁的明确工程流程，不能用环境变量临时放开旁路。
- 未验证付费模型准确率、真实企业采纳或多服务器并发。SQLite服务当前按单进程使用，UI简洁不代表已达到生产SLA。
- 已知企业示例actual10713/manifest10761失败仍单列，不能声称全项目测试全绿。前端构建大chunk警告尚在。
- A–F改动均在隔离worktree；原工作目录与活动库未集成，未部署。验收是作者自审加自动化，不声称独立审查。

预览：http://127.0.0.1:5187 ，账号demo/demo，只有本机隔离runtime。当前产品说明位于demos/aiyykf/README.md顶部，下文旧“企业助手默认入口”等历史叙述已明确标注。

中间件请求体缓存行为查阅[Starlette官方说明与源码](https://www.starlette.io/middleware/)，本地chat保存与完整浏览器任务验证实际依赖版本的下游读取正常。

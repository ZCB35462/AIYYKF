# Refactor E：管理后台任务化验收

日期：2026-11-24（北京时间）。范围：计划32，承接A–D。结论：E批实现与验收完成；后端2275 passed /1同基线失败，前端295项与构建通过，C+D+E浏览器24项通过。未合并、未部署。

## 用户操作

| 栏目 | 本批可完成的任务 |
|---|---|
| 数据与指标 | 下载固定CSV模板、上传ZIP、查看逐行错误、核对行数/金额/覆盖期、确认切换、恢复上一版、查看当前可用指标 |
| 制度资料 | 搜索/分类、读原文、新增/替换、保存草稿、一键检查并发布、查看失败、修改重试、下线版本 |
| 问题反馈 | 四状态队列、认领、读取本轮授权依据、保存处理说明、解决/关闭、查看处理事件 |
| 系统设置 | 增停账号、三套角色模板、显式分配数据/制度范围、重置密码、保存与显式测试对话连接、候选构建后启用检索连接/索引 |

默认后台不再出现造数器、场景勾选、模板包、独立评测发布中心、重复Agent配置和占位按钮。旧URL转到对应任务页；旧工程代码/API仍保留兼容，由F继续检查依赖后清理，不能说本批已删除所有旧链路。

采用紧凑表格与详情、原生dialog、明确的错误行和业务状态。手机使用顶部导航，表格在各自容器内横向滚动，主区实际宽度大于320px；不是仅凭文档无横向滚动判断合格。界面提交时间统一按北京时间展示。

## 数据与状态

- 现金包必需cash_events/dim_region/dim_branch/dim_store四个CSV；库存可选但须inventory_events/dim_sku/dim_location三文件整组。金额为整数分，数量为非负整数，事件唯一键不自动去重；校验编码归属、时间、字段、缺文件和重复文件。ZIP只读取固定名称，不解压用户路径；限制上传8MB、展开32MB及每文件10万行。
- 失败整批保留校验报告，不静默跳行。成功只创建新候选business.sqlite，创建/检查DM，再对拍行数、支付/退款/净额与覆盖期；确认前不改活动指针。带偏移时间先转北京时间，未带偏移按契约解释为北京时间。
- maintenance_tasks保存类型、操作者、幂等键/内容指纹、阶段、状态、报告、修订和时间。请求重放返回原任务，内容变化冲突；取消后拒绝迟到成功；重启把未完成任务标中断，已提交的制度发布可从发布台账恢复。当前为单进程SQLite服务，不引入消息队列。
- 数据指针、数据修订与任务启用状态在同一应用SQLite事务内提交；重启恢复指针，漂移时失败关闭。切换前重核原活动版本、候选指纹和DM；恢复上一版也重核，禁止绕过契约启用旧库。
- 账号加enabled/admin_managed/role_template，状态迁移前保存app_state.sqlite.pre-e.sqlite，记录state_schema_e_accounts，重入不覆盖备份。权限修订CAS、变更即撤销旧会话，禁止自锁与移除最后管理员；启动不再用演示seed覆盖人工维护的账号。
- 反馈继续使用B的feedback记录，增加business_state/assignee/handling_events/submitted_at；旧技术状态独立保留，不因“已解决”自动发布共享模型或目录。旧记录没有提交时间时显示未知。
- 制度继续复用PublicationStore、原始正文和版本元数据；增加下线留痕doc_retirements。读权限与维护能力分离，资料维护员只能维护完整落在已授权范围内的文档；角色模板不自动授予全地区或全制度读取。

## 发布一致性

复核发现并修复：旧发布按doc_id覆盖，未来版本可能把今日版本移除；基线制度无法下线；目录切换成功后登记失败可能留下半发布；旧向量索引与新语料数量不符可能阻断后续问答。

新工作流保留旧有效版本，在新生效日前一天关闭被替代区间；新版本不能以冲突日期或同一版本号悄悄替代。下线在规范快照内保留retired元数据，新问答解析排除，不回落复活基线。

向量模式先在独立随机collection中构建完整候选索引，点数核对后把collection选择器随原文快照一起切换；失败不改当前collection。明确本地模式只使用本地检索，不声称向量已构建。登记提交失败恢复旧目录；切换日志让启动根据已提交修订恢复匹配的目录与台账，未提交的一侧不会被冒充成功。

已发布集合的dense查询只读，Qdrant服务端按当前授权chunk的point ID过滤，返回后再次检查成员身份；不再为单个用户重建整个集合。较窄授权查询不会删掉其他用户所需的点。新资料维护员的发布权限在旧服务调用路径也检查被替代制度原有的完整范围，不能靠把候选read_scopes改成employee越权替代敏感制度。

检索连接使用同一维护台账的新候选任务：保留旧连接，先在独立索引中构建并核验，再检查来源语料签名、配置修订和当前权限；连接配置、索引选择器、修订、任务终态在应用SQLite内一次提交。密钥不进入任务payload/report。选择器绑定实际资料签名，后续制度发布重新构建匹配索引；并发请求若持有不同provider身份则用当前provider本地向量计算，不混用不兼容向量。测试连接必须显式点击，保存对话连接不自动调用付费模型。

反馈证据读取另行核对当前业务能力、数据范围、数据/指标指纹与制度版本/hash。能处理反馈不等于自动能读取底层经营结果；无范围时只给拒绝信息。

## 实测结果

| 检查 | 结果 |
|---|---|
| E新增后端测试 | 31项：导入8、维护/账号/发布/恢复/证据18、只读索引2、检索连接3 |
| 相关后端回归 | 82 passed，81.89秒，退出码0；含旧发布、D工作台、向量服务与连接设置 |
| 前端测试/构建 | 35文件/295 passed，退出码0；最终构建成功9.22秒，既有大chunk警告仍在 |
| 浏览器C+D+E | 24 passed，47.1秒，退出码0；含预览健康检查路由、9项E维护任务 |
| 真实本机Qdrant | 2次独立collection制度发布与1次检索连接候选启用成功；一次注入写入失败保留旧快照；授权dense查询只读；发布后ask200；共享collection点数52→52；4个自建测试collection已尝试清理 |
| 机械设计检查 | Impeccable detector返回[] |
| 后端完整回归 | 2275 passed /1 failed，608.84秒，退出码1；唯一失败仍为企业CSV/manifest基线项，无E新增失败 |

验证命令：

```text
backend: python -m pytest -q tests/test_refactor_e_imports.py tests/test_refactor_e_admin.py tests/test_refactor_e_embedding.py tests/test_refactor_e_readonly_index.py tests/test_vector_server.py tests/test_m2_document_release.py tests/test_refactor_d_knowledge_workspace.py tests/test_admin_settings_api.py --tb=short
backend: python -m pytest -q --tb=short
frontend: npm test
frontend: npm run build
frontend: AIYYKF_E2E_BASE_URL=http://127.0.0.1:5187 npx playwright test tests/refactor-c-workspace.spec.ts tests/refactor-d-workspace.spec.ts tests/refactor-e-workspace.spec.ts --reporter=line
isolated probe: python var/refactor-e/probe_vectors.py
```

证据位于var/refactor-e。red-imports/red-admin/review-red/atomic-red/restart-red/evidence-red/migration-red/readonly-red/scope-red/embedding-red/embedding-ui-red/health-red记录缺能力及失败边界；complete-focused.log、complete-backend.log、delivery-frontend.log、accepted-build.log、accepted-e2e.log为最终验收依据。中途因补齐修正而停止的全量记录不计作最终成绩。真实向量探针real-vector-complete.log使用本地HashEmbedding与自建collection，不调用付费模型，不把索引测试当作语义准确率评测。预览健康检查在Vite补/health代理，与既有nginx转发一致。

本批35个文件的独立增量在var/refactor-e/incremental.patch及change-manifest.json。从原工作目录依次应用并校验A/B/C/D哈希重建基线，区分继承的未提交改动；总包和计划索引的进度更新不混入该代码增量。没有提交全部脏工作区。

## 界面证据

Playwright Chromium，桌面1440×900、手机390×844；真实登录、cookie/CSRF、ZIP上传、候选切换/恢复、全文发布/下线、持久反馈、账号会话和连接配置。模型明确标记test-double。使用var/refactor-e/runtime，不使用原活动业务库。

![数据预览](../../frontend/tests/artifacts/refactor-e/desktop-data-preview.png)

![制度原文](../../frontend/tests/artifacts/refactor-e/desktop-document.png)

![手机制度页](../../frontend/tests/artifacts/refactor-e/mobile-documents.png)

![手机账号表单](../../frontend/tests/artifacts/refactor-e/mobile-account-form.png)

## 范围与限制

- 新检索连接表单走候选构建与原子启用；旧通用设置PUT等工程API仍保留原调用兼容，F需要统一旁路和配置归属，不能把新导航隐藏旧页面等同全项目安全清理完成。
- 旧工程API、Prompt/评测/造数脚本与历史成绩保留；F仍需做入口、权限、共享配置与依赖清理。候选和不再引用的索引不自动删，避免误删仍被使用的证据；清理策略另行核对。
- 不支持Word/PDF/OCR、任意字段映射、ERP/OA、复杂RBAC、自助指标公式；无基线库存仍不开放时点库存。不是增加一个通用企业平台。
- 未执行付费真实模型质量评测、真实企业用户访谈、多进程或多服务器压力测试。当前是作者分开自审后的验证，不声称独立审查。
- 既有前端大chunk警告仍在；已知企业CSV实际10713/manifest10761基线失败继续单列，不改期望或旧manifest掩盖。
- 原retail business.sqlite的SHA256复核仍为625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb，未向原目录集成或部署。

预览：[管理后台](http://127.0.0.1:5187/admin/data)，账号demo/demo，仅localhost。原始SQLite与本机向量共享collection均未被本批探针替换。

实现依据：[SQLite事务](https://www.sqlite.org/lang_transaction.html)、[SQLite原子提交边界](https://www.sqlite.org/atomiccommit.html)、[WAI表格语义与响应式](https://www.w3.org/WAI/tutorials/tables/tips/)、[Qdrant过滤条件](https://qdrant.tech/documentation/search/filtering/)。通过项以项目实际测试为准。

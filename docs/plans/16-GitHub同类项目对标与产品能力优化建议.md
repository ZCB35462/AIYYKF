# 16 GitHub 同类项目对标与产品能力优化建议

**调研日期：**2026-11-08。**用途：**复核并优化[11 改进总计划](<./11-AI数据应用产品化改进总计划.md>)，先完成产品对标，再继续详细实施计划。本轮没有执行产品代码、安装第三方平台、克隆运行外部仓库或调用付费模型。

## 0. 结论先行

原计划的“可信核心→多视图语义层→业务闭环”方向保留。对标后真正应加强的是以下四条，而不是再增加 Agent：

1. **ChatBI 交付自适应的结果工作包，不是每个问题强制六段长文。** 一句话能回答的查值问题直接给数；趋势、比较、对账、口径解释各有合适的结果形态。
2. **语义资产不仅是视图与字段。** 还包括指标、维度、维度值别名、业务术语、时间语义、实体键、可组合限制、已审核问法和适用版本。
3. **知识库补可运营流程与诊断台。** 导入审校、原文与切块联动、元数据前置过滤、纯检索测试、生成试答、引用和历史适用要可见可验证。
4. **新增轻量 Prompt／Context 工程任务 U13。** 把真实模板、变量、组装预览、同题对照、回归、发布、回滚与运行记录串起来；不建设完整 Dify／Langfuse 克隆。

**最有价值的展示仍是：多年数据经验知道怎样定义、加工、核对和交付可信数字，现在把这些能力提供给 AI 使用。** 不采用自由 SQL／自由 JOIN，不把提示词作为授权和金额正确性的唯一保障。

## 1. 调研方法与证据边界

- 从 GitHub 仓库搜索定位，再进入项目所属组织的公开仓库和官方文档；搜索排名、stars 仅用于发现，不作为质量和维护结论。
- 主要查看 7 个项目：WrenAI、SuperSonic、SQLBot、RAGFlow、Dify、Langfuse、Promptfoo。Lightdash／MaxKB 未深读，不以未检查项目支撑具体结论。
- GitHub raw 和网页 blob 多次网络失败后，使用 GitHub Contents API 读取并在内存解码；未把请求失败内容视为证据。固定提交便于之后复核，在线文档可能随时间变化。
- **D＝官方文档／README 声明；S＝静态源码或示例支持；R＝实际运行验证。** 本轮只有 D／S，没有 R。看到公开源码不代表该能力在所有版本、套餐、部署模式下都免费可用，也不等于已验证其安全性。
- 许可证按此次具体提交文本核查。本文借鉴产品设计和工程方法，不复制代码、提示词正文、Logo 或界面素材；如果后续直接引入软件／代码，需重新审查具体路径、版本、许可义务与部署成本。

## 2. 参考项目与有效边界

| 项目及固定提交 | 实际核查内容 | 本项目可参考什么 | 不应外推什么 |
|---|---|---|---|
| [WrenAI：548eee3](https://github.com/Canner/WrenAI/blob/548eee3e864b11e7f11eee15ae82be178a295f22/README.md) | D：现行主线、legacy、open-core 边界；S：[业务规则上下文](https://github.com/Canner/WrenAI/blob/548eee3e864b11e7f11eee15ae82be178a295f22/core/wren/src/wren/context.py#L848-L905) | 结构语义、规则、已确认样例分层，运行只组装必要上下文 | 当前 OSS 是引擎、CLI／SDK 与 agent 工作流，不等于旧聊天 BI 全部还在 main |
| [SuperSonic：e3928d0](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/README_CN.md) | S：结果图表选择、业务条件重跑、指标配置、问法审核 | 中文业务语义、多形态结果、已核验问法生命周期 | 源码中的部分对象不证明完整业务日历、完整发布门禁或全部安全效果 |
| [SQLBot：a0b6145](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/README.md) | S：分阶段数据／图表事件、分析回答、执行明细、术语与示例结构 | 结果、解释和执行状态分离；术语作用域；可观察执行记录 | 不因此采纳自由 Text-to-SQL、预测能力或对所有角色展示模型思考 |
| [RAGFlow：3c6d225](https://github.com/infiniflow/ragflow/blob/3c6d2255af06164f0818d0959af10de0afd8b8fa/README.md) | D：原文／片段联动、编辑启停、元数据作用范围 | 资料审校、可定位引用、检索前约束 | 未部署；源定位受格式限制；文档不等于完整过滤实现已审计 |
| [Dify：ee98137](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/README.md) | S：检索测试、注释问答、提示词上下文块、草稿与发布接口 | 检索／生成分离、模板变量、可调试候选、内容运营 | 不把工作流发布当作自动质量门禁，不把有配额注释问答当无条件免费 |
| [Langfuse：b9529a9](https://github.com/langfuse/langfuse/blob/b9529a9336d5854d5970b7b1c91b8d92a41db5dd/README.md) | D＋S：Prompt 版本／labels、Playground、模板缓存、API 权限 | 不可变版本、活动标签、实际运行关联、同题对照 | 不复制 Redis／ClickHouse 等完整部署栈；不把营销的零延迟表述当本项目基线 |
| [Promptfoo：2a6fdf9](https://github.com/promptfoo/promptfoo/blob/2a6fdf9b2e1600ffa2a204e70e9fea7cb0c14cff/README.md) | D＋S：模板变量、多模型矩阵、自动断言、CI 方法 | 固定用例对比提示词／上下文，确定性断言与模型评分分层 | 评测工具本地运行不代表远程供应商不接收问题；不直接加依赖或照抄远程模型配置 |

### 2.1 必须修正的时效与许可认知

- **WrenAI 没有整体停更。** 现行 README 明确：2026-05-07 引擎合并入 main；旧聊天产品 GenBI Classic 保留在 `legacy/v1`／`v1-final`，不再有功能及安全修复。现行 OSS 仍有 agent 生成 browser-side GenBI app、部署到用户账号的流程；商业内置 UI、团队治理等按官方 open-core 边界区分，不能笼统说“仪表盘全付费”或“旧聊天 UI 就是当前 OSS”。
- 当前 [SuperSonic LICENSE](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/LICENSE)是 Apache 2.0 基础上附加商业使用／衍生分发条件，不简写成无附加条件 Apache。
- [SQLBot README 许可说明](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/README.md#license)列 FIT2CLOUD Open Source License，说明 GPLv3 及额外限制；不能随意拿源码改 Logo 后当自己的独立作品。
- [Dify LICENSE](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/LICENSE)有多租户服务及前端 Logo／版权等附加条件；不是普通 Apache 2.0。
- [WrenAI LICENSE](https://github.com/Canner/WrenAI/blob/548eee3e864b11e7f11eee15ae82be178a295f22/LICENSE)按路径区分 core／SDK 等和 docs 的许可；[Langfuse LICENSE](https://github.com/langfuse/langfuse/blob/b9529a9336d5854d5970b7b1c91b8d92a41db5dd/LICENSE)区分 MIT 范围与 ee 目录。RAGFlow README／仓库元数据标 Apache 2.0，Promptfoo README 标 MIT；本轮未做全传递依赖法律审计。

这些是当前文本边界，不是法律意见。本轮只采用独立设计，不迁移它们的代码和平台。

## 3. 用户问 ChatBI 后，到底应该收到什么？

### 3.1 不是“让大模型生成整页”，而是四类职责

| 产物 | 主要责任方 | 校验 |
|---|---|---|
| 指标、期间、维度、筛选、意图及解释候选 | 模型提出，语义服务确认 | 只能引用已授权发布资产，真实歧义才澄清 |
| KPI、表、比较、占比、派生金额、版本与水位 | 程序计算并返回结构化结果 | 独立核数、权限、粒度、可比性和状态 |
| 摘要、发现、限制说明、业务追问 | 模型基于结果生成，程序检查引用 | 数字和结论绑定 result／metric／comparison；不支持时降级为事实陈述 |
| 卡片、图表、步骤状态、原文与操作入口 | 前端渲染受限协议 | 不接受任意 HTML／JS／ECharts 可执行脚本；按权限投影 |

### 3.2 推荐的答案类型矩阵

| 用户问题 | 最小可见结果 | 按需增加 | 不应强加 |
|---|---|---|---|
| “2 月支付金额是多少？” | 一句直接回答＋KPI＋实际期间／范围 | 折叠口径和数据水位、可执行追问 | 只有一个数还强制柱图、长篇推演 |
| “各渠道净收款排名？” | 排名表＋合适柱图 | Top N、排序／筛选入口、总量与截断说明 | 负净收款用饼图；只查前 N 行却声称完整总额 |
| “最近几个月走势？” | 时间序列图＋数据表 | 不完整期、缺失点和口径变更标记 | 自动把无数据插值为 0；把跨版本连线当可比趋势 |
| “比上月下降多少？” | 基期／当期、差值／变化率、可比性 | 可修改的比较期间、分组贡献 | 基期为 0 给伪增长率；不可比仍给差值 |
| “为什么下降？” | 已确认变化＋统计贡献＋证据 | 清楚分开的待验证假设和核查动作 | 把贡献当根因；不查数据就出经营建议 |
| “为什么与你的报表不同？” | 可比性清单＋差额核对＋已解释／待核查 | 有权限的来源或单据证据 | 让模型编造剩余差额原因 |
| “这个指标怎么算？” | 定义、版本、纳入排除、负责人、依赖指标 | 可定位的来源和业务规则 | 不必要地执行大量 SQL 或生成数字图表 |
| 有歧义／无数据／不支持 | 可操作的澄清或限制说明 | 能合法回答的部分结果 | 固定模板里填假 KPI 或空图 |

**六段式可保留为专题报告布局，但不作为每次问数的强制协议。** 新增 `answer_type`、`facts`、`result_refs`、`comparisons`、`chart_specs`、`assumptions`、`limitations`、`followup_intents` 等受限结构时，应在详细计划统一接口；本轮不是直接增加字段到代码。

### 3.3 来源与后续动作

- 结果默认展示业务模型、实际期间与范围、口径版本、数据状态；技术角色才能看物理映射和实际编译 SQL。
- “按渠道拆分、换期间、比较上月”等追问必须携带可验证的意图和当前条件，重新执行并授权；不是把模型随意文本当命令。
- 显示“指标已识别→权限与口径检查→查询→结果核对”的真实事件、耗时和错误位置。**不展示模型隐藏思维链，也不把模型生成的思考文字伪装成真实执行日志。**
- 图表切换和数据／图切换复用同一结果。收藏／再次运行先做最小分析定义，完整分享／导出等仍后置；再次运行使用当前授权，旧结果不假称可重放快照。

**一手依据：**SuperSonic [结果类型选择](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/webapp/packages/chat-sdk/src/components/ChatMsg/index.tsx#L84-L161)及[业务条件重跑](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/chat/server/src/main/java/com/tencent/supersonic/chat/server/service/impl/ChatQueryServiceImpl.java#L218-L282)；SQLBot [数据／图表事件](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/frontend/src/views/chat/answer/ChartAnswer.vue#L168-L220)、[结果图表操作](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/frontend/src/views/chat/chat-block/ChartBlock.vue)、[执行明细](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/frontend/src/views/chat/ExecutionDetails.vue#L77-L143)。这些源码支持分层体验；本项目的安全显示边界是自己的设计，不声称已审计竞品相同权限。

## 4. 指标与语义资产管理，应从“字段登记”补到“可运营”

建议统一资产入口，内部至少分为五组：

| 资产组 | 具体内容 | 最小产品动作 |
|---|---|---|
| 数据与结构 | 视图、粒度、实体键、来源、水位、可用字段、关系基数 | 注册、授权预览、漂移提示；暂不开放自由多表 JOIN |
| 指标 | 定义、单位、版本、时间轴、聚合能力、依赖、权威来源范围 | 新建候选、业务核对、验证、发布／停用 |
| 维度及维度值 | 维度中文名、标准编码、值别名、公共映射、未知值 | “华东／东区”等映射受作用域约束，同名冲突先澄清 |
| 术语与业务规则 | 指标别名、业务术语、自然月／财务月定义、地区层级、适用限制 | 人工确认、版本化；规则从权威资产投影，避免第二份公式 |
| 已核验问法 | 问法→意图／受控计划、适用模型版本、独立核对依据、反例 | 候选→复核→启用→撤回／依赖变化失效；状态真正影响检索 |

### 4.1 当前 demo 的特殊风险

现有[例库](<../../demos/aiyykf/backend/src/aiyykf/improvement/fewshot.py>)基于“执行成功”自动收集，不能据此证明业务正确；结构中没有完善的模型版本、归属和审核状态。建议保留收集能力，但先进入候选池，只有授权范围内、依赖有效且已审核的样例进入共享 few-shot。

`list_mine` 这个函数名也不能作为“已经按用户隔离”的证据；必须按实际查询条件及授权验证。示例问题可能含客户名或隐含业务范围，分享前脱敏。点赞不等于金标，示例库不混入独立验收集。

**一手依据：**SuperSonic [指标配置表单](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/webapp/packages/supersonic-fe/src/pages/SemanticModel/Metric/components/MetricInfoCreateForm.tsx#L619-L724)、[指标／维度／值／术语契约](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/headless/api/src/main/java/com/tencent/supersonic/headless/api/pojo/DataSetSchema.java#L20-L26)、[问法状态与启停](https://github.com/tencentmusic/supersonic/blob/e3928d095035ef881c6bb0f0d5e39c5843e16de8/chat/server/src/main/java/com/tencent/supersonic/chat/server/service/impl/MemoryServiceImpl.java#L64-L109)；SQLBot [术语及作用域结构](https://github.com/dataease/SQLBot/blob/a0b6145be75d977bf8a239d406e892710816cd83/backend/apps/terminology/models/terminology_model.py#L11-L35)。业务日历及完整生命周期是本项目建议，不冒称上述源码已全部实现。

## 5. 企业知识库问答：把维护能力放到前台

### 5.1 用户答案

规则答案至少说明“适用于什么条件、缺什么条件、引用哪一版哪一条、下一步可以做什么”。引用卡区分显示摘录、完整授权证据、模型结论；Markdown 阶段给标题路径和原文行段，不假称 PDF 页码／OCR 坐标。

问题是规则咨询、办理步骤、材料核对时采用不同结构；缺发生日、主体或事件类型时指出缺项，不让知识库代替业务系统查询个人余额、审批状态或做终局审批。

### 5.2 维护者审校台

- 原文与切块并排，显示标题、正文边界、表格条件和长短块，发现解析问题可修订候选。
- 片段启停／修订必须记录来源、原因、版本和责任人；本项目不采用“直接改线上片段马上生效”，避免绕开原文与发布验证。
- 修订和父段扩展都要携带授权、版本与内容 hash；召回用小块，生成可补完整父段，但在证据预算内，不扩大到未授权文档。
- 元数据不只是列表筛选。业务主题、有效期、适用事件、权限等服务端前置过滤；旧资料字段变化需重新构建和验证，不能只改列表标签。

### 5.3 检索诊断与问答调试分开

纯检索页显示实际 query、过滤条件、profile 指纹、候选片段、得分类型、命中版本与被排除原因；不得把 BM25 分数包装成“回答准确率 95%”。先看召回与证据，再执行试答。

对同一问题归类：未召回、错误排序、块不完整、版本不对、模型不忠实、权限拒绝、真正无答案。反馈复用已有候选闭环，一次修复回到同题和反例验证。

FAQ 先作为已审核问法／知识入口，而不是高相似度直接覆盖实时证据的标准答案缓存；旧版来源失效则待复审。避免又建一套独立反馈／训练平台。

**一手依据：**RAGFlow [块预览／编辑／启停文档](https://github.com/infiniflow/ragflow/blob/3c6d2255af06164f0818d0959af10de0afd8b8fa/docs/guides/dataset/chunk_parsing_results_and_knowledge_fragment_management.md#L12-L76)、[元数据文档](https://github.com/infiniflow/ragflow/blob/3c6d2255af06164f0818d0959af10de0afd8b8fa/docs/guides/dataset/metadata_management.md#L26-L59)；Dify [检索测试的权限与实际调用](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/api/controllers/console/datasets/hit_testing_base.py#L86-L141)、[注释问答接口及配额标识](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/api/controllers/console/app/annotation.py#L329-L388)。RAGFlow 此处以官方文档为证，不称已验证运行效果；Dify 注释问答不能推定不限量免费。

## 6. 提示词工程：新增 U13，但保持轻量

### 6.1 不只是“加个提示词文本框”

首版登记三个真实任务模板即可：**指标／意图规划、分析结果解释、知识回答／材料抽取**。它们可以复用可信基础指令，但不同任务有独立输出 schema、变量和评测。

每个模板包含：稳定 ID、不可变版本、任务、可编辑业务说明、变量 schema、输出 schema、模型参数、上下文策略、作用域、负责人、变更理由和实际发布状态。

**硬安全边界不能被业务文本框关闭：**授权、SQL 白名单、金额计算、可比性、工具注册和预算上限仍在程序；业务提示词无权修改它们。禁止任意模板表达式执行或从模板读取服务器文件。

### 6.2 上下文工程

按可核验来源组装：

1. 可信基础指令与受控工具 schema；
2. 当前授权的指标／维度／规则投影；
3. 少量已审核、版本有效的问法示例；
4. 本轮规范条件与经过重新授权的结构化事实；
5. 用户问题、历史对话和文档正文等不可信输入，明确边界。

用户历史回答不能升级成权威指标或制度证据。每段显示来源、版本、敏感策略和实际长度；超预算按优先级裁剪并记录，不能直接截断 JSON 或删除关键限制却仍称完整。禁止评测金标混入运行上下文。

### 6.3 管理与验证流程

```text
当前版 → 创建候选 → 变量校验／组装预览 → 同题对照
      → 固定回归与安全断言 → 有权发布 → 运行绑定版本 → 可回滚
```

- 组装预览显示脱敏后的实际 system／user／工具／证据结构，不展示私有思维链或秘密；只有有权调试者可见。
- 缺变量、类型错、未知变量、未授权资产、schema 不兼容直接阻断；“保存候选”不改变线上。
- 同题比较尽量固定模型、数据、语义版本和检索证据，一次只改模板或上下文策略，避免同时改模型／索引／口径后无法归因。
- 分开检查意图／工具参数、结构格式、数字、引用支持、拒答、注入边界，以及耗时和 token；模型裁判只辅助文本判断，不替代金额和权限硬断言。
- 运行记录带模板 ID／版本／hash、实际模型档、上下文／工具／语义／检索指纹、用例集 hash；发布引用确切候选，不读取 mutable latest 混用半轮配置。
- 不预先安装 Langfuse 或 Promptfoo。先用已有 pytest、报告与发布能力实现最小契约；后续如有规模化追踪需要，再选择成熟工具接入，不两套平台并存。

**一手依据：**Langfuse [提示词版本与 labels](https://langfuse.com/docs/prompt-management/features/prompt-version-control)、[Playground／变量／工具和结构化输出](https://langfuse.com/docs/prompt-management/features/playground)、[实际 prompt API](https://github.com/langfuse/langfuse/blob/b9529a9336d5854d5970b7b1c91b8d92a41db5dd/web/src/features/prompts/server/prompt-api-service.ts)、[版本／标签缓存说明](https://github.com/langfuse/langfuse/blob/b9529a9336d5854d5970b7b1c91b8d92a41db5dd/web/src/features/prompts/README.md)；Promptfoo [变量与比较示例](https://github.com/promptfoo/promptfoo/blob/2a6fdf9b2e1600ffa2a204e70e9fea7cb0c14cff/examples/getting-started/promptfooconfig.yaml)、[断言与指标文档](https://www.promptfoo.dev/docs/configuration/expected-outputs/)；Dify [query／history／context 分块](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/web/app/components/app/configuration/hooks/use-advanced-prompt-config.ts#L81-L109)及[草稿与发布接口](https://github.com/langgenius/dify/blob/ee98137e7d2017d3ec2c2e5864f375310669736a/api/controllers/console/app/workflow.py#L1246-L1369)。Dify 的发布源码不等于内置了本文要求的质量门禁。

## 7. 对 11 计划的具体调整

| 调整 | 归属 | 优先级与最小验收 |
|---|---|---|
| 固定六段改为答案类型＋结构化结果工作包 | U01、U08 | M0 先统一事实协议；M1 根据查值／趋势／比较／解释渲染；同一数字同一来源 |
| 增加实际执行摘要，保留技术权限边界 | U08 | M1：真实事件有 run／step，非模型思考；失败说明哪步及下一步 |
| 补维度值别名、术语作用域、时间语义与已审核问法 | U04、U07 | M1：映射冲突可澄清；撤回样例不再注入；模型／口径变化使依赖失效 |
| 自动回收例库改为候选，治理启停真实影响召回 | U03、U07、U13 | 先做保护，后补 UI；成功执行或点赞不直接全局共享 |
| 纯检索诊断与生成试答分开 | U02、U03、U10 | M0 统一实际配置；M2 给维护者可操作诊断台 |
| 原文／片段审校、元数据前置过滤、稳定引用 | U10 | M2：Markdown 闭环，一次修订须重验；不宣称 PDF 页码 |
| 新增 Prompt／Context 工程 | U13 | M0 仅模板登记与指纹／组装契约；M1／M2 做候选预览、对照、发布回滚 |
| 保存分析定义最小版 | E01 | 仍后置；不把完整仪表盘／订阅／分享挤进 M0 |

**依赖取舍：**不让完整提示词管理 UI 阻塞金额与权限修复；先固定实际模板和上下文协议，之后逐步开放受限编辑。U13 不成为第二个 Agent 运行时，不替代 LangGraph 和现有发布服务。

## 8. 新增验收场景

这些是未来要求，不是本轮成绩。

| 编号 | 要求 | 责任 |
|---|---|---|
| AC19 | 单值问题不给无意义图表／长报告；趋势／比较／口径解释选择正确结果类型，关键来源始终可见 | U01、U08 |
| AC20 | 图、表、摘要、追问与执行摘要绑定同一 run；负数／混合单位／Top N 截断不产生误导图表；私有思维不作执行证据 | U08 |
| AC21 | 指标别名、维度值别名、业务规则冲突按作用域解析；未授权词典与样例不被检索或注入 | U04、U07 |
| AC22 | 问法候选未审核不进共享示例；撤回立即影响新请求；依赖变更后标记失效；独立验收题不泄入例库 | U03、U07、U13 |
| AC23 | 纯检索和生成诊断使用同一授权候选及实际 profile；可区分漏召回、证据不完整与生成错误 | U02、U03、U10 |
| AC24 | 资料元数据或片段修订生成新候选；未重建／验证不发布；原文定位不超出实际格式能力 | U10 |
| AC25 | 缺失／错型／未知模板变量阻断，组装预览脱敏且与实际版本一致；不可信文档不能覆盖安全基础指令 | U13 |
| AC26 | 模板候选与当前版在固定依赖下同题比较；失败不改变活动版本，回滚后下一请求实际 prompt 指纹匹配 | U03、U13 |

## 9. 交付与后续

本报告与更新后的[11 总计划](<./11-AI数据应用产品化改进总计划.md>)共同供评审。之前开始的[12 M0 草稿](<./12-M0详细实施计划总览.md>)因本次用户要求暂停继续细化；13—15 子计划尚未编写，不得把草稿当完整可执行包。下一轮应先根据本报告确认增量范围，再继续拆解，不自动执行。

**工作区变化说明：**调研期间产品源码／资产的 Git diff 指纹发生变化，说明还有并行工作；本轮自身只编辑计划与报告，没有覆盖或回滚这些变化，也不宣称整个产品工作区保持不变。计划中的源码现状属于核查时点记录，后续实施先重新校准基线。

**未做：**没有运行七个外部项目、核验全部付费功能或完整安全链，也没有复制代码／安装依赖；只读外部资料与本地已有实现。产品适配收益、质量和性能须在实际实施后验证，不能从竞品 README 推导本项目成绩。

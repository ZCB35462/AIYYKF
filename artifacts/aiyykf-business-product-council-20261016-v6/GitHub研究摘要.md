# GitHub研究摘要：业务能用的问数与知识助手

核对日期2026-10-16。通过GitHub仓库搜索及按commit固定的README/文档/代码读取完成，未clone、安装、启动或测试任何项目，未联系维护者。下述“代码可见”仅证明所读实现存在，不证明运行效果、正确率、安全性或用户任务成功。搜索结果/星数不作为质量或招聘依据。本文件作为本次评审摘要发送MiMo，不附整仓代码或完整简历。

## R1 SQLBot：问数的产物应是结果、图表和分析

仓库[dataease/SQLBot](https://github.com/dataease/SQLBot)，本次ref=`fc378c370f200840b3ac5ae23699c42b335bee05`。

README描述自然语言问数、可视化和进一步分析，术语/SQL示例帮助匹配业务。[README](https://github.com/dataease/SQLBot/blob/fc378c370f200840b3ac5ae23699c42b335bee05/README.md)

代码可见：`backend/apps/chat/task/llm.py`有生成SQL、执行查询、生成图表和分析的路径；所读范围中执行结果进入后续图表/分析处理。不能据局部方法断言全系统所有操作都无人工审批。[查询/图表/分析代码](https://github.com/dataease/SQLBot/blob/fc378c370f200840b3ac5ae23699c42b335bee05/backend/apps/chat/task/llm.py#L1307)

可借鉴：用户问业务问题→得到数值/图表→追问分析；不把“输出SQL”当任务完成。没有核验其效果，也不照搬任意代码执行、部署命令或内部推理日志做法。

## R2 SuperSonic：业务语义层与多轮下钻

仓库[tencentmusic/supersonic](https://github.com/tencentmusic/supersonic)，ref=`ce881947433f07bb8d5469c7c157991046645113`。

README明确区分业务用户ChatBI与分析工程师语义建模，说明指标/维度语义、自然语言、多轮与后续推荐。[README](https://github.com/tencentmusic/supersonic/blob/ce881947433f07bb8d5469c7c157991046645113/README.md#L14)

代码可见：下钻组件选择维度、过滤已用维度、支持二级下钻和取消。只证明所读前端交互，不推导后端计算正确性。[下钻组件](https://github.com/tencentmusic/supersonic/blob/ce881947433f07bb8d5469c7c157991046645113/webapp/packages/chat-sdk/src/components/DrillDownDimensions/index.tsx)

可借鉴：指标/维度/枚举/口径由技术维护，业务用户选择中文含义、追问筛选；语义层不等于只支持几道固定问题。

## R3 WrenAI：受治理的语义与执行原语

仓库[Canner/WrenAI](https://github.com/Canner/WrenAI)，ref=`caa23acadff17b68b0d4367be4a94238635c7dae`。

架构文档说明业务定义、schema/value上下文、歧义澄清、规划/执行/修复原语；代码可见query调用规划后通过connector取结果，规划阶段有策略校验。[架构](https://github.com/Canner/WrenAI/blob/caa23acadff17b68b0d4367be4a94238635c7dae/docs/core/reference/architecture.md)；[engine代码](https://github.com/Canner/WrenAI/blob/caa23acadff17b68b0d4367be4a94238635c7dae/core/wren/src/wren/engine.py#L117)

可借鉴：模型可编排受治理工具，可靠性由系统多层机制承担，不能把业务人员看SQL作为唯一防线。当前README区分开源引擎/SDK与商业产品边界，不把商业GenBI UI当已开源可直接复用实现。[当前README](https://github.com/Canner/WrenAI/blob/caa23acadff17b68b0d4367be4a94238635c7dae/README.md)

## R4 Vanna：SQL可只向技术角色显示

仓库[vanna-ai/vanna](https://github.com/vanna-ai/vanna)，ref=`365d0617c1a4567ffee1b19b40c27feb4206bfcf`。本次仓库元数据显示已archived，仅作历史交互/架构参考，不推荐直接作为活跃依赖。

README明确描述自然语言输入后的进度、表格、图表、摘要，并写明SQL代码块默认只给admin显示。此项是文档证据，未运行验证其角色实现。[输出说明](https://github.com/vanna-ai/vanna/blob/365d0617c1a4567ffee1b19b40c27feb4206bfcf/README.md#L57)

可借鉴：业务视图和技术审计视图分层；不应要求业务审核SQL才得到普通查询结果。

## R5 RAGFlow：引用之外，还应服务业务任务

仓库[infiniflow/ragflow](https://github.com/infiniflow/ragflow)，ref=`7d6860dde0c1815c70a8f055aeb45d5b3f10270c`。

文档区分知识问答与多步骤业务流程，Retrieval可作为工具；代码可见引用标记的稳定显示映射，不能据此宣称语义答案已正确。[Agent文档](https://github.com/infiniflow/ragflow/blob/7d6860dde0c1815c70a8f055aeb45d5b3f10270c/docs/guides/agent/agent_overview.md)；[引用显示代码](https://github.com/infiniflow/ragflow/blob/7d6860dde0c1815c70a8f055aeb45d5b3f10270c/web/src/utils/citation-utils.ts)

可借鉴：可追溯出处与跨材料任务结合，结果应让用户知道适用条件、下一步和缺什么，而不只是检索片段。

## R6 AnythingLLM：工作区、文档与对话入口

仓库[Mintplex-Labs/anything-llm](https://github.com/Mintplex-Labs/anything-llm)，ref=`d7d68e75c422d10384b8aa30f72d6d032fcc555e`。

README描述文档对话、工作区、来源引用、Agent能力和多种存储。此项只读README，未核验这些能力的实现及效果。[README](https://github.com/Mintplex-Labs/anything-llm/blob/d7d68e75c422d10384b8aa30f72d6d032fcc555e/README.md)

可借鉴：业务默认围绕任务和资料对话，检索/模型/工具配置放管理或调试层。产品宣传的“零摩擦/生产就绪/节省比例”不作为本项目事实。

## 本轮要审查的设计问题

用户认为旧Demo缺少业务价值，ChatBI让不懂SQL的业务确认SQL不合理。请讨论：普通只读汇总查询怎样在程序授权/范围/资源限制下自动执行；业务澄清只确认中文口径/范围；结果图表、比较、下钻、证据与下一步如何形成可用任务；知识助手如何给跨文档指引、版本差异和行动清单。以上借鉴模式，不复制产品营销结论，不等于本项目已实现或已获用户验证。

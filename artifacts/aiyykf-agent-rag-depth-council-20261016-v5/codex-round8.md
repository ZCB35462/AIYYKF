# Codex 第8轮：最终面试版目标与保留分歧

最终明确推荐：同一应用两个场景，核心为真实知识Agent＋受控ChatBI取数工作流。AI应用是上位概念，RAG可固定或Agent化，但本轮面试目标至少一条真实模型选工具/反馈决策/补查/终态链，不再把Agent整体选做。取数未有自主循环前诚实叫workflow；不做Agent互调。

真实向量库/embedding与E0 BM25/E1 dense/E2 RRF/E3 rerank对照为面试目标；数据库优先Qdrant单节点server，一库深入。当前Docker客户端存在但引擎未连，不称已部署；若正式采用Chroma持久化则标实际模式，不用NumPy或FAISS文件替代完整数据库实践。Server/Local索引差异按实用版本验证，小数据HNSW未生效不谎称调优。

三层context必做：导入两种分块（结构/固定token+overlap）、检索后去重/父段扩展/预算/来源、对话历史状态。不同切块使用稳定原文事实/区间作金标准；embedding输入上限、生成窗口、向量维度分别记录。源文档不改写，分块/模型/索引profile可追溯。

补充最后引用契约：IndexedChunk与实际ContextBlock分开。parent扩展/重叠合并/句段裁剪后，ContextBlock有本次block_id、实际body、来源hash/版本/起止、from_chunk_ids及token计数。标题元数据与body分开，模型引用block_id及body相对区间；后端检查ID在实际packed且区间在实际body内，再映射原文。不能仅因原chunk ID存在就允许引用没提供的部分。Agent最终回答也用受控本次证据集合，旧来源先重读或重组。

运行时汇总默认我仍选LangGraph，服务本轮状态/条件边、checkpoint/interrupt实际学习；手画伪代码理解，不维护第二引擎。MiMo默认自写loop的意见真实保留，不宣称双方在此一致；两方都不证明更快更可靠。G0固定选定版本与默认路线，后续若必须变更，记录原因/重验，不无条件要求永远不能改。

知识工具schema/白名单、原生call_id配对、服务端版本/范围绑定、预算/重试、真实trace与引用验证必须实做。自动段与人工等待分开，业务只读SQLite和可写app_state分开。LangGraph恢复重跑节点开头，批准/执行分节点，resume/thread不是鉴权；不宣称分布式exactly-once。用户在AI辅助下操作、改条件、复现失败、验证修复。

统一状态：needs_clarification映射同名run/answer；completed对应answered/insufficient_evidence/conflict，正确性另评；failed/budget_exceeded对应error。ChatBI的awaiting_confirmation和preview pending/executing/consumed分开。引用/SQL合法、图结束、都拒答不替代业务正确。

旧计划变更建议要准确区分来源：原三份文档仍未修改，QueryPlan主版是上一轮候选建议，并非源文档已实现。新增真实DB/生命周期、两分块与事实锚点、ContextManifest、E0–E3、核心知识Agent与单一runtime、状态/评测字段；共享客户端在首个请求前；ChatBI保留原安全/确认/金标准。正式修订时整体重排编号与依赖，不临时插Task2.5却保留旧校验器。旧薪资/工期只标未确认，不抹历史。

8阶段G0–G7沿上轮路线；rerank的“可选接口”仅指可选本地模型或服务，真实实验目标并非可删。依赖不可用可推进离线并交付已验基线，但不能宣布完整面试目标完成。固定/真实、库生命周期/语义/上下文/Agent/人工页面/本人能力分开留证，参数/调用成本与小样本边界明确。

当前未开发，实际接口/学习速度/测量与目标JD仍未知。八轮已覆盖能力、库、chunk/context、retrieval、Agent、评测和学习，不为凑十轮继续；若你发现必须追问的实质矛盾可具体指出，否则最终保留分歧和未验事实。

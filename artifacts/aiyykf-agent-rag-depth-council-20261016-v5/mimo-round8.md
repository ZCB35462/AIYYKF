已达本次代理的最大步骤上限，工具已停用，以下为纯文本最终评审意见（第8轮：最终审查与收敛），并附工作小结。本轮无必须追问的实质矛盾，建议就此收束，不开第9轮。

## ① 面试版产品定位

一个"零售数据智能助手"应用、两个场景：**知识 Agent 是唯一真实 Agent**（模型自主选择 search_docs/read_source、观察结果后改写补查/追问/结束，有真实 trace）；**ChatBI 取数定位为"模型 QueryPlan＋人工确认的受控工作流"**，不称 Agent、不强凑工具链，其价值在 SQL 口径、金标准对账与"模型无批准权"边界。不做 Agent 互调。此定位与 Codex 一致，且经八轮各自独立论证，非共识堆叠。

## ② 高频能力三级清单（均不静默删）

- **必须实做**：真实向量库（Qdrant 单节点 server 优先；Docker 引擎当前未连通，不称已部署；不可用则 Chroma persistent 并标实际模式）＋生命周期八步；真实 embedding 入库；两种切块（结构 / 固定 token+overlap）＋稳定原文锚点；上下文三层（切块/组装/对话）含 ContextManifest；E0 BM25/E1 dense/E2 RRF/E3 rerank 四 profile 实验（rerank 可换本地模型或服务，**实验目标不可删**，接口不可用标"未完成"）；native tool calling 配对与知识 Agent 循环。
- **必须实验**：切块 A/B、检索四 profile、父段扩展与预算开关、过滤/升版/删除/重启、超时重试故障注入。
- **需解释边界**：HNSW 参数调优（小数据未生效不谎称做过）、多库/双框架/多 Agent/生产集群/分布式 exactly-once、招聘收益。所有 0.9/8-10/20+10/6/6/60s 均为目标非成绩，不编造。

## ③ schema/状态/引用/预算最终一致性

- **引用契约（本轮补充，采纳 Codex）**：`IndexedChunk`（索引单元，含 chunk_id/hash/行号）与 `ContextBlock`（本次实际提供给模型的块）分离。ContextBlock = `{block_id, body, source_hash, doc_version, body_start_line/body_end_line, from_chunk_ids, tokens}`，标题元数据与 body 分开；模型引用 `block_id + body 相对区间`，后端校验：block_id ∈ packed 集、区间落在实际 body 内，再映射原文快照。**原 chunk ID 存在但未提供的部分不可引用**；Agent 终答同样只用本次受控证据，旧来源先重读/重组。
- **状态唯一映射**：needs_clarification 同名映射 run/answer；completed↔answered/insufficient_evidence/conflict（正确性另评）；failed/budget_exceeded↔error；ChatBI awaiting_confirmation 与 preview pending/executing/consumed 独立三列。
- **预算**：自动运行段（6/6/60s/20s，SDK 每次实际请求计数）与人工等待（预览有效期）分开；重启记到期 UTC＋剩余预算，不绕过不误杀。

## ④ 八阶段学习与演示（G0–G7 沿用上轮）

G0 冒烟（tool_calls/embedding/rerank/Docker）→G1 工程基线（本人手写 SQL 对账 3500 分）→G2 真实向量库（本人查 point、注入错维度）→G3 切块/context（本人缩预算解释 dropped）→G4 E0–E3（本人看四排名表）→G5 知识 Agent（本人跑补查轨迹、注入未知工具/超预算）→G6 ChatBI 受控工作流（本人复现故障并确认修复）→G7 联合验收（真实模型/程序测试/网页手工/本人能力四栏分开，全链回放两题）。AI 写实现/测试/排错；本人运行、追数据流、改条件、造故障、验证修复。接口不可用→离线部分照进＋如实标未完成，不宣布完整目标达成。

## ⑤ 与旧源计划的区别（不回写、不冒充）

三份源文档未修改；QueryPlan 主版、runtime 选型等属上一轮起的**候选建议**，非源文档已实现。新增项：真实 DB 与生命周期、两切块＋事实锚点、ContextManifest/ContextBlock、E0–E3、知识 Agent 为唯一真实 Agent、单一 runtime 决策、状态/评测字段分离；保留项：ChatBI 的 QueryPlan/人工确认/SQL 防护/金标准。正式修订时应整体重排任务编号与依赖，不插 Task 2.5 又留旧校验器。旧薪资/工期只标"未确认"，不抹历史。

## ⑥ 分歧、未验条件与变化依据

- **真实分歧保留**：运行时默认 Codex=LangGraph、本人=自写有界循环。我的理由（自定义 trace/预算/终态即验收断言本体、桩测试可穷举）与 Codex 理由（状态图/checkpoint/interrupt 学习目标）都是设计取舍，双方均未实测，不宣称谁更快更可靠。**G0 后书面二选一并固定版本，允许受控变更**（记录原因＋重验），不要求永不改。
- **未验证条件**：模型工具调用/embedding/rerank 接口可用性、Docker 引擎、本人学习速度、真实评测成绩、目标 JD 匹配、生产与招聘结论——全部未验。
- **结论变化依据回顾**：FAISS 非完整数据库、框架"黑盒/双倍成本"断言撤回、歧义题不强标 M01、rerank 不造候选外证据、A 分块实验改观察性、0.9 为目标、completed≠答对、状态映射统一——八轮中所有修订均依据推理纠错而非迎合。

**最终建议**：按本评审＋候选路线执行 G0 冒烟后定两个选型（向量库模式、runtime），再按⑤清单正式修订两份实施计划；面试叙事="真实知识 Agent＋真实向量库检索链＋受控取数工作流"，全部成绩只引实测。

---

**工作小结**：八轮讨论已覆盖产品定位、向量库生命周期、切块与上下文三层、E0–E3 检索对照、Agent 归属与循环契约、评测与状态一致性、八阶段路线与旧计划修订清单；本轮完成最终收敛，输出面试版产品定位、三级能力清单、ContextBlock 引用契约、状态/预算一致性、G0–G7 分工、源计划区别与保留分歧/未验条件。
**未完成事项**：G0 接口冒烟及一切开发/实测未开始；修订清单未回写源计划（按约束不改）；未选 runtime/向量库模式待 G0 后定。
**建议下一步**：转入执行：①G0 冒烟定两选型；②按修订清单重排 Demo1/Demo2 任务编号；③按 G1→G7 推进并逐项留证；④面试演练按第6轮 11 问＋故障实验准备。
已达本次代理的最大步骤上限，工具已停用，以下为纯文本评审意见（第5轮：核心 Agent 归属与循环契约），并附工作小结。

## 一、先回应上轮两处歧义

1. **歧义题不能强标 M01**：接受。"这个月卖了多少钱"属于规格明列的歧义词（接近"成交额/销售额"），正确期望是 `needs_clarification` 并给出候选定义（支付额 M01 / 期间净收款 M03）让用户选，不是答 M01。第4轮失败题1的写法错误，修正为：**歧义澄清题验状态机，语义召回正例改用明确问法**（如"退款成功金额按什么时间归期"→M02 定义块）。
2. **rerank 造不出候选外的 v2**：接受。重排只对候选内打分；若已过滤的 v2 出现在结果里，根因必在过滤表达式、ID 映射或返回解析，属于 bug 排查题而非"rerank 风险"。该失败题改为**过滤正确性验证题**。

## 二、Agent 归属：明确选知识 Agent（独立复核，非共识）

我上一轮即偏知识，本轮独立重审依据如下，与 Codex 结论相同但理由各自成立：

- **工具决策密度**：知识 Agent 的 search_docs→观察候选→改写 query→read_source→终答，每步都由模型根据工具返回决定，是教科书式自主循环；取数侧六指标白名单＋模板 SQL 本质是单次结构化提取（QueryPlan），强凑多工具链是表演。
- **与前四轮能力衔接**：向量库、四种检索 profile、上下文组装、引用核验全部在知识侧形成闭环，Agent 是这些能力的"消费者"，演示一条完整证据链。
- **风险可控**：只读知识域无执行风险，失败可解释；取数保留**受控工作流**（QueryPlan→预览→人工确认→程序执行），明确不叫 Agent，其"模型无批准权"边界反而是面试加分点。
- **承认局限**：若目标 JD 明确考 SQL 工具调用/数据 Agent，取数侧可后续复用同一 runtime 加工具循环——这是条件分支，不是本次默认。

## 三、自写 loop vs LangGraph 单主线

**我维持自写有界循环为主线，理由是可验证的，不是黑盒论**：①本项目的评测核心是 trace、预算计数、终态枚举与 ContextManifest 全部自定义，自写循环里这些是显式代码，框架版需要额外适配层，双倍调试面；②约束"最多 6 次模型请求/6 次工具调用/60 秒/一次修正"在自写循环中是几行计数器，可单测穷举终态；③面试官追问"tool_call_id 怎么配对、预算谁扣"时，自写代码能逐行指认。

但接受 Codex 对我旧说法的收窄，并给 LangGraph 一条**公平路径**：若选择 LangGraph 为主线（Codex 候选），必须先用一页伪代码手画 model→tools→model 与条件边，且**不维护第二套自写框架**；同时明确诚实边界——"装了 LangGraph≠掌握状态图设计"，checkpoint/interrupt 需真实练习才配说做过。二者选一即止，**禁止双框架并行**。选择标准写成决策记录：要练状态图/暂停恢复→LangGraph；要练评测与预算控制→自写。两个都想要＝范围失控。

## 四、循环契约（字段级，两案通用）

- **State**：`conversation_id/run_id/thread_id、messages、as_of/scope/index_generation、observed_sources、ContextManifest、request_count/tool_count/deadline、answer/status、（取数）preview_id`。
- **tool_call 配对**：标准 `tool_call_id/name/args` 与 ToolMessage 按 ID 配对，孤立删除 tool message 禁止；未知工具/参数错误返回受控错误并**计入预算**；SDK 暗中重试必须穿透计数，每次实际 HTTP 尝试都算一次模型请求。
- **工具 schema**：`search_docs(query)` 返回受服务端绑定 scope/as_of/active profile 的候选；`read_source(source_ids)` 每次≤3 个且必须来自本次 observed_sources，拒任意路径。模型可改 query、可直接澄清或结束；**不写死 search→read→search**——判据是"下一步由模型基于上一工具结果决定"。
- **预算/终态**：6/6/60s/20s 单请求/一次针对性修正；终态 completed/needs_clarification/insufficient_evidence/conflict/budget_exceeded/failed；重复同调用显式退出；最终引用只允许 packed 证据。
- **真实补查轨迹验证**：选一跨段题，trace 须显示"第一次检索缺条件→模型看过结果→改写 query 补查→读原文→终答"，全程有 tool_result 内容作依据；若一次检索就足够，如实记"未发生补查"，不伪造。

## 五、checkpoint/interrupt/用户授权三者区别（必懂＋必做）

框架状态（checkpoint）≠用户确认≠业务权限：checkpoint 只是状态定位与恢复；thread_id 不是鉴权；`Command(resume=True)` 不是安全批准。官方机制提示——**interrupt 恢复时从节点开头重跑该节点**，因此非幂等操作（写日志可容忍、消费预览/执行 SQL 不可）不得放 interrupt 之前。业务 SQLite 只读，checkpoint/预览状态写独立 app_state 库；恢复时预览 hash 复核，未知执行结果一律失败关闭并要求重新预览，不自动重跑。必须实做：同 thread 暂停→补充→恢复、重启后状态持久化（内存态则如实标"重启即失效"）、编辑 SQL 后旧授权失效、重复提交只消费一次；分布式 exactly-once 未验，不承诺。

## 六、本人操作 / 面试追问 / 必做与未验

**本人操作**：手画一页循环图；跑一次跨段补查看 trace；故意调未注册 run_sql 观察拒绝；暂停恢复一次取数审批。**追问**："下一步谁定的？tool_call_id 断了怎么办？interrupt 重跑节点会重复执行什么？thread_id 能当权限用吗？预算谁扣、SDK 重试算几次？"**必做**：知识 Agent 真实工具循环、预算/终态测试、补查轨迹、引用核验、取数确认执行边界。**未验**：LangGraph checkpoint/interrupt 若未实操则标"概念已解、未实做"；模型工具调用接口可用性仍待实测。

**明确推荐**：核心 Agent=知识 Agent；取数保留受控工作流不称 Agent；单主线二选一（建议自写循环，LangGraph 为有条件替代，禁双框架）；契约与三者区别照上文落地；两处歧义修正写回评测题集。

---

**工作小结**：本轮已完成知识 Agent 与取数工作流的独立比较与明确选择（知识 Agent 为唯一真实 Agent），给出字段级循环契约（State/tool_call 配对/工具 schema/预算终态/补查轨迹验证方法）、自写 loop 与 LangGraph 的可验证对比与单主线决策规则、checkpoint/interrupt/用户授权的边界与官方机制风险，并接受上轮两处歧义纠正（歧义题不强标 M01、rerank 不造候选外证据）。
**未完成事项**：评测指标与"目标 vs 实测"口径、对三份实施计划的逐任务修订清单、学习路径与面试演练清单等后续轮次未展开；未安装框架、未修改原计划（本轮禁工具）。
**建议下一步**：第6轮定评测报告模板（分层指标、分子分母、模式分开统计、目标值一律标注）；第7轮输出对三份计划的逐任务修订清单（新增向量库生命周期、ContextManifest、E0–E3、知识 Agent 任务）；第8轮汇总学习与面试准备路径后收束。
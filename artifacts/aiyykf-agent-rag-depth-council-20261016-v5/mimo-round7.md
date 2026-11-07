已达本次代理的最大步骤上限，工具已停用，以下为纯文本评审意见（第7轮：候选实现/学习路线与旧计划变更建议），并附工作小结。

## 一、先修正状态映射一致性（必须先统一）

我第6轮给的"completed+needs_clarification"示例与 Codex 提出的映射不同。为避免两套规范并存，本轮统一采纳**一种映射并写死**：

- run_status=`needs_clarification` ⟺ answer_status=`needs_clarification`（追问即本次运行的结论，运行在澄清处结束）；
- run_status=`completed` ⟺ answer_status ∈ {answered, insufficient_evidence, conflict}（运行正常走完，答案性质另判，**仍不等于答对**）；
- run_status=`budget_exceeded/failed` ⟺ answer_status=`error`；
- ChatBI 预览状态机 pending/executing/consumed 与 awaiting_confirmation 独立成列。

我接受 Codex 对此的纠正——该映射与前六轮"澄清为 needs_clarification 终态"的既定表述一致，第6轮示例是我引入的偏差，撤回。评测脚本输出列以本节为唯一口径。

## 二、八阶段路线（不固定天数，含依赖、分工与退出证据）

- **G0 接口/环境冒烟**：实测原生 tool_calls 往返、embedding 模型/维度、rerank 接口、生成窗口、Docker 引擎→Qdrant 固定版本（引擎不可用则明确改用 Chroma persistent 并标注实际模式）。AI 可跑探测，本人看输出定分支。退出证据=冒烟记录表（每项"可用/不可用/未验"）。**接口不可用时的推进规则：离线部分（分块、锚点、ContextManifest 结构、BM25/E0、SQL 校验、桩测试）不依赖外部接口，照常推进并留证；依赖接口的项（E1/E3、真实 Agent 调用）在报告标"未完成·接口不可用"，不删目标不冒充。**
- **G1 共享业务与工程基线**：四表六指标、金标准、只读 SQL 路径、最小 FastAPI/页面/日志。本人手写两条 SQL 对账退款 3500 分。退出=固定样本测试通过＋人工算式记录。**基线只是起点，不是目标完成。**
- **G2 真实向量库**：结构切块起步、真实 embedding 入库、profile/upsert/delete/restart/重建实验。本人查一条 point 对应原文、注入错维度被拒。退出=生命周期八步记录＋实际模式标注。
- **G3 切块与上下文**：A（token 窗口+overlap）/B（结构切块）对照、父段扩展开关、稳定锚点、ContextManifest、对话裁剪。本人缩预算解释 dropped。退出=锚点映射表＋两份 manifest。
- **G4 召回/融合/重排**：E0–E3 实测，控制数据/范围/生成配置，记预算与失败。退出=一题四排名＋对照表（实测值）＋默认模式选择依据。
- **G5 知识 Agent（核心面试目标）**：唯一 runtime 下真实工具循环、补查轨迹、预算/终态。本人跑真实轨迹、注入未知工具/错误参数/超预算。退出=trace＋测试。
- **G6 模型 ChatBI 受控工作流**：QueryPlan、预览/编辑/确认/执行/对账、可写 app_state 与只读业务库分离、同 thread 恢复与旧预览失效。本人复现一次故障并确认修复。退出=金标准对账＋确认边界证据。不称取数 Agent。
- **G7 联合验收与面试演示**：真实模型/程序测试/网页手工/本人能力四栏分开；全链回放两题（向量库→上下文→Agent 终答；意图→SQL 确认→退款对账）。退出=报告＋录屏＋能力等级表（未做/能解释/能操作/能改条件验证/能定位修复）。

每阶段 AI 写实现/测试/排错，本人必须：运行、追 DTO/数据流、改一处条件、造一次故障、验证修复。面试目标（真实 Agent、真实向量库、embedding、两种切块、ContextManifest、E0–E3）**全部在内**；缩范围只砍 UI 装饰、多库、双框架、多 Agent、自由 SQL，不砍核心。

## 三、三份旧计划任务级变更清单

**AI-Demo推荐清单.md**：①"embedding 只在二期"→改为 v1 面试目标（G2–G4）；②"本地 JSON 索引/不先部署向量库"→改为一种真实向量库（Qdrant 单节点，降级 Chroma persistent）；③技术栈增列选定向量库与 rerank 实验（可选接口）；④统一排期表改"阶段退出条件"，删 15 工作日/13K 背景；⑤新增状态映射唯一口径。

**Demo2 知识计划**：①Task 1 新增"长条文拆分子块须记 manifest、不改写原文"；②Task 2 前移真实 embedding 入库＋生命周期实验（新 Task 2.5：向量库契约与重建/重启/删除/升版），retrieve 增 E0–E3 四 profile；③Task 3 新增 ContextManifest 校验（引用仅限 packed）；④Task 5 从"共享循环"升格为**知识 Agent=唯一真实 Agent 主线**，含补查轨迹验收；⑤Task 6 二期保留对照实验性质但 E1/E3 的真实实验移入 G4，不整体推后；⑥评测脚本输出三组状态列＋候选/packed 双覆盖。

**Demo1 取数计划**：①保留 QueryPlan（新增 mode=model_plan）、模板基线、金标准、SQL 防护、人工确认——这些不删；②Task 6"取数 Agent"改名"模型 QueryPlan＋受控确认工作流"，不称 Agent；③预览状态机 pending/executing/consumed 并入 Task 4 接口契约；④运行/业务状态字段对齐唯一映射。

**共享层**：新增"单一 runtime 选型决策记录"任务（自写 loop 或 LangGraph 二选一，禁双框架）；app_state 可写库与业务只读库分离列为 Task。

## 四、默认可执行建议（与 Codex 不同，保留分歧）

**默认＝自写有界循环**。理由是可验证的项目需求而非黑盒/成本论（该断言已撤回）：本项目验收核心是自定义 trace、预算计数、终态枚举与 ContextManifest 的逐项断言，自写循环这些即代码本体，桩测试可穷举终态；LangGraph 作为**明确替代**保留——若学习目标确认要练状态图/checkpoint/interrupt，则切换为 LangGraph 单主线（届时不维护自写引擎）。决策在 G0 结束前书面定死，之后不换。未选方如实标"未做"。双方分歧记录在案，不要求共识。

**明确推荐**：状态映射按第一节唯一化；八阶段照上文作为候选路线；面试目标七项全保留；旧计划按三清单修订；默认自写循环、LangGraph 为条件替代；接口不可用走离线推进＋如实标注。

---

**工作小结**：本轮已完成八阶段候选路线（G0 冒烟→G7 联合验收，含 AI 可写/本人必操作分工、每阶段退出证据、接口不可用的离线推进规则）、三份旧计划的任务级新增/前移/替换清单（保留 QueryPlan/人工确认/金标准）、run_status/answer_status 映射的唯一口径修正（撤回第6轮示例偏差）、以及默认运行时建议（自写循环，LangGraph 为条件替代，分歧保留）。
**未完成事项**：第 8 轮学习路径与面试演练脚本汇总尚未输出；修订清单未回写源文件（按约束不改）；G0 冒烟等一切实测仍未发生，文中阈值/目标均非成绩。
**建议下一步**：第 8 轮收束：按 G0–G7 给学习顺序、本人操作留证清单与面试演示脚本；若后续转入执行，第一步做 G0 接口冒烟（tool_calls、embedding、rerank、Docker/Qdrant），据结果确定向量库模式与 runtime 选型，再按修订清单更新两份实施计划。
# Codex 第7轮：面试目标的实现与学习顺序

第6轮状态示例需统一：本方案规定answer_status=needs_clarification时run_status同为needs_clarification；completed对应answered/insufficient_evidence/conflict，仍不能证明答对；budget_exceeded/failed对应error。你给completed+needs_clarification是另一种可设计映射，但与本次已定规范不一致，最终不要同时用两套。ChatBI预览状态独立。

默认汇总运行时我仍倾向LangGraph：学习目标明确包括状态/条件边、checkpoint与Human-in-loop，计数器可在节点内保持可见；不维护另一个完整自写引擎。保留MiMo自写优先意见为真实非阻断分歧，未做比较前不能宣称任何一方更省时/更可靠。用伪代码理解循环不等于另造框架。最终先写清默认再保留替代，不回到不做Agent。

候选8阶段，不固定天数：
G0接口/环境冒烟：实际核实原生工具调用往返、embedding模型/维度、rerank模型、生成窗口；核实Docker引擎/固定版Qdrant服务（或明确改用一种持久化DB）。未通过不伪装，离线资料/程序可独立推进。
G1共享业务与小型工程基线：四表六指标、人工答案、只读SQL路径、最小FastAPI/页面/日志；本人先用SQL看参数和结果。工程基线只作教学与回归，不是面试目标终点。
G2真实知识库：固定模拟文档/长条文、源快照/版本，结构分块起步、真实embedding入数据库，filter/upsert/delete/restart/profile重建实验。本人查看一条point与出处、注入错维度。
G3分块与context对照：另一种token窗口+overlap、父段扩展开关、策略无关事实锚点、ContextManifest、对话裁剪。本人减预算并解释丢什么。
G4召回/融合/重排：E0–E3实际试验，固定数据/范围/生成配置，记录不同预算和失败；默认模式可按结果保守选择，但实验不以理论替代。
G5知识Agent核心：同一真实retriever工具化，LangGraph或选定唯一runtime，native tool_calls配对、动态补查/读源/追问/结束、预算与终态。本人跑真实轨迹、故意未知工具/错误参数与超预算。
G6模型ChatBI与人工确认：严格QueryPlan、预览/编辑/确认/执行/对账，若用状态图则练独立批准节点/执行节点、可写app_state与只读业务库分开；同thread恢复与旧预览拒绝，不称取数Agent。本人复现并确认修复一次。
G7联合验收与面试演示：真实模型成绩、程序测试、UI手工、本人能力分别记录；一题从向量库到上下文到Agent终答全链回放，一题从意图到SQL确认到退款对账。只说明实际已验部分，不编生产规模。

所有阶段AI可实现/测试/协助诊断，用户运行、追DTO、改参数、制造故障、验证修复并讲清。知识Agent/真实向量DB/语义检索/两种切块/context/混合与rerank实验属于本轮面试目标，不因只想缩范围而删掉；若环境阻碍可以交付已验工程基线，但总体面试目标仍未完成。

需要另列旧计划修订建议，不直接改：embedding/DB与context从二期/简化提升核心；Knowledge Task5有界循环明确真实Agent；加DB生命周期/切块锚点/E0–E3/context packing/评测；QueryPlan和确认路线保留；共享客户端先于首个模型调用；新增单一runtime/persistence任务；不固定15天/13K，不扩大成生产集群。

验收有能力层级：每项本人未做/能解释/能操作/能改动验证/能定位修复；目标不等于成绩。优先缩UI装饰、任意输入/文档格式、多库多框架、多Agent和自由SQL，不把用户关心的核心又降成永远后续。

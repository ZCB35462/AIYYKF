# Codex 第5轮：核心Agent、框架与暂停恢复

第4轮纠错：卖了多少钱/成交额应先澄清支付额或期间净收，不能把M01当唯一标准。语义召回正例用明确问退款成功金额的口径等，不靠歧义题刷召回。“rerank把已过滤v2拉进来”也不对：若v2不在候选，正常重排不能创造它，出现应查过滤或ID映射/返回解析。as_of用完整日期，不将未校验月份串当有效参数。

核心Agent的选择我从第1轮倾向取数调整为知识Agent优先。依据是本轮目标集中在向量库、检索、上下文与动态补查；知识Agent能把这些反馈接入真实工具循环，而受控六指标ChatBI多为单次计划提取，不必强迫多工具链。不是知识Agent普遍优于取数，也不是两模型投票。一个知识Agent＋一个受控取数工作流满足至少一条真Agent目标，不能把取数workflow也称Agent；后续QueryAgent按需要复用runtime。

两工具：search_docs(query)返回受服务端scope/as_of/active profile绑定的候选与检索摘要；read_source(source_ids)只读本次已检索及受控扩展来源，拒任意路径与未知来源。模型可以直接澄清、选择查询、观察候选后改写补查、读取原文、给结构化终答；不能固定写死search→read→search顺序再称自主。初次足够就结束，跨段证据不足题需展示至少一次真实反馈后的补查；未发生则如实记，不伪造轨迹。

框架默认候选：LangGraph显式StateGraph作为面试版主运行时，先用一页伪代码/流程图理解model→tools→model循环，不维护第二套完整自写框架。理由是需要实际学状态/条件边/checkpoint/暂停恢复；不是装库即掌握，也不宣称框架更省时。MiMo偏自写loop的观察优势可以用小函数节点与本地日志保留。若反对请按具体调试与学习动作说明，不说框架天然黑盒。

原生tool calling先做真实能力冒烟；标准tool_call_id/name/args与ToolMessage/结果配对，未知工具和无效参数返回受控错误，重试与每个实际HTTP尝试计预算。只串行执行，最多6次模型请求/6次工具调用/总60秒作为候选预算，单请求20秒，失败最多一次有针对性修正；重复同调用与预算耗尽显式终止。不能让SDK暗中多次重试却日志只算一次。

State至少包含conversation/run/thread、messages、as_of/scope/profile、observed_sources、ContextManifest、request/tool counters、deadline、answer/status、可选preview/execution引用。工具返回与历史裁剪保留协议配对；最终引用只来自实际受控提供证据。trace只保存可观察事件、脱敏参数/摘要/耗时/版本，不保存隐藏思维链。

Human-in-loop在ChatBI工作流中仍由程序掌控，图/模型没有批准权。若用LangGraph练interrupt，审批节点只暂停，SQL在独立执行节点；官方说明恢复会从节点开头重跑，不能把非幂等操作放interrupt前。checkpoint写独立app_state库，业务SQLite只读，两者不能混。thread_id是状态定位不是身份授权，API仍绑定本地会话和预览。

可实际练：同thread暂停/补充后恢复、跨会话拒绝、重启后状态持久化与过期策略、编辑SQL后旧审批失效、重复提交只消费一次。若状态只在内存，重启即失效必须明确，不能宣称持久恢复。即便持久化也不承诺分布式exactly-once；未知执行结果失败关闭/要求重新预览，不自动重跑查询。

必须区分框架状态、用户确认与业务权限；不能把Command(resume=True)当安全批准。所有这些是候选设计，尚无运行证明。

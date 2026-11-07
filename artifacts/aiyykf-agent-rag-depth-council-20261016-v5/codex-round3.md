# Codex 第3轮：文档切块、检索上下文与对话记忆分开

第2轮数据库主线倾向Qdrant服务，Chroma持久化是无法落地服务时的正式替代而非无条件低一等；两者索引/过滤能力差异需按版本核实，不能泛称Chroma不能配置HNSW。FAISS某些索引支持删除/选择器，准确区别是索引库不自带完整数据库生命周期服务，不说它完全没有删除能力。Qdrant单向量profile不混模型是本项目一致性策略，不否认named vectors可容纳多个不同向量字段。

这轮必须区分三个“上下文”：①导入时文档分块；②检索后模型上下文组装；③多轮对话历史保留/压缩。分别有目标、预算和证据，不能只回答chunk_size/overlap就算全覆盖。

分块实验至少两种：A固定token窗口+overlap作为基线，B按标题/条文/段落分块、长段再按句/可追溯子块拆分。保留标题、公式、表头、条件和原文offset；不能为适应1200字限制擅自改写收到的制度含义。len默认按字符计，不等于token；要记录长度函数/分词器、embedding最大输入与截断状态。块大小/overlap是开发题实验配置，不给万能数值。

ID需要纠正：doc@version#section不能唯一识别同一章节的多个窗口。业务chunk_id应含splitter_profile与源起止/ordinal（同一输入配置稳定），point UUID5映射包括这些字段/索引代，避免窗口互相覆盖；payload保留doc/version/section、parent_id、source_hash、start/end和index profile。不同切块产生不同ID，不能直接用某一策略的required_chunk_ids比较Recall。金标准需锚到稳定的原文段/事实/区间，再计算各策略证据覆盖。

上下文组装：已按scope/as_of/active generation过滤→多路候选/重排→按source+offset去重合并重叠→可选child命中后扩父段/邻段（只同版本与范围）→在预算内挑选完整证据块→附明确来源与片段边界→生成。父子扩展作为可开关实验，不强制所有问题都塞整篇。固定排序增K不会移除前K，但父段扩展与上下文budget可能使实际提供证据不同，应分别记录。

预算约束：系统指令、工具schema、历史、当前问题、检索证据、预留输出与安全余量之和不超模型实际窗口。embedding输入上限、生成模型上下文上限、向量维度是三回事。若token计数近似要明确。预算不足时优先去重复/过旧历史/无关片段、按完整句段缩减；若关键条件丢失需明确证据不足，不截断后假装完整。来源URL/quote由后端映射，不让模型写任意路径。

建议输出ContextManifest：profile/version、candidate_ids、expanded_ids、packed_block_ids、各块source offsets与token计数、dropped_ids/reason、actual_total与reserve。固定RAG回答只接受实际提供的证据blocks，不能因候选ID合法但没传给模型就当依据。Agent跨轮工具证据也要受控记录，最终引用若不在当前允许上下文须重新读取/组装，不能凭旧会话引用。

对话历史保留用户问题/已澄清条件与业务状态，旧回答/旧检索片段不是无条件事实。模型/索引/指标变更后标记旧引用并重查；裁剪须保留系统约束和工具调用/结果配对，不随便孤立删tool message。不记录隐藏推理，记录可观察请求、工具和出处。

本人实验：同一原文两种分块并看边界；故意把退款条件切开；开关父段扩展观察噪声/覆盖；把上下文预算减小并说明丢哪条证据；删除旧历史而保留澄清条件；换索引代看引用重查。证据是原文锚点、分块配置、ContextManifest和同题结果，不是背诵“递归切块更好”。

# Codex 第2轮：真实向量库、模式与生命周期

已读MiMo第1轮。共识是求职版至少一条真实Agent与真实embedding/检索，上下文组装必做。实质待选是Agent先放知识还是取数，以及数据库/框架主线；不能由此宣称所有AI岗位普遍要求Agent。

纠错：FAISS是向量索引/相似度搜索库，不能与带集合、payload过滤、生命周期与服务接口的数据库不加区分地并列；持久化索引文件不自动等于数据库实践。嵌入式也有数据管理/备份与限制，不说零运维。LangChain/LangGraph不是天然黑盒，Dify不是天然不可控；没有实际评估，不能让用户面试说“我评估过所以放弃”。保留20+10题与覆盖率目标，不将未测0.9写成实测值。

数据库主线候选：优先Qdrant单节点服务，一库做深入，不同时部署多库；若Docker确实不可用，可选择Chroma持久化作为正式替代，明确实际模式。Codex本地只读检查：docker.exe存在，docker version连接LinuxEngine管道失败，当前服务未连通；未启动/安装任何服务。官方Quickstart支持Docker并提示Windows命名卷，未来实施需先验证引擎、固定镜像/客户端版本、本机监听和持久化，不是假定已运行。

真实入库契约：collection绑定embedding模型/维度/距离/归一化/分块配置/index_version；point向量配payload doc_id、doc_version、section/parent_id、chunk_id、source_hash、scope、生效区间、generation。Qdrant point ID使用受支持的UUID/整数，业务chunk_id放payload，可用确定性UUID映射避免重建重复。只记录模型ID维度不够，同维度不同模型的空间也不能混用。

生命周期实验必须实际做：建集合→upsert→检索并核对payload与原文→scope/日期过滤→同数据重复导入不重复→更新文档升版→删除当前来源后不再召回→重启服务数据仍在→更换embedding/切块配置构建新索引代，验证通过再切换active manifest。失败新索引不替换可用代；向量与源快照/ID映射不同步要受控拒绝，不拿旧缓存装新成功。

业务日期筛选与来源可见范围应用于所有召回路径；payload过滤本身不等于身份认证。历史引用快照与当前候选集合分开，删除manifest候选不应自动污染历史出处定位。当前是模拟数据，不宣称真实企业文档权限治理。

小数据不必然触发服务HNSW索引，必须查看实际集合/索引状态，不能因为用了Qdrant就说做过HNSW调优。HNSW、精确/近似、召回/延迟/内存的概念要能解释；若做ef/索引参数实验，须证明索引生效并记录数据规模/版本/配置，不编性能。Qdrant Local与server模式也不能混称；不凭本地API成功声称server生命周期验证。

本人操作与面试证据：看一次写入与search结果，故意用错维度/模型profile被拒，删除一文档看召回，重启验证持久化，读一份active manifest和失败重建报告。AI可写compose/SDK/迁移/测试，本人要理解collection/point/payload、维度与距离、缓存和版本边界。当前只是拟实施，元数据和目标不是成绩。

Agent选择先保留两案到第5轮：知识Agent可以验证动态补查，取数Agent更贴SQL验证；至少一个真实循环必做，不为数量重复框架。

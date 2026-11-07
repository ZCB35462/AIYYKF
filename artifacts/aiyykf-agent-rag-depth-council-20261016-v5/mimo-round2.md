已达本次代理的最大步骤上限，工具已停用，以下为纯文本评审意见（第2轮：向量库选型与索引生命周期），并附工作小结。

## 先正面回应三点纠错

1. **FAISS ≠ 完整数据库**：接受。FAISS 是相似度搜索索引库，无 collection/payload/过滤/生命周期/服务接口；"存了 .faiss 文件"只能叫持久化索引，不能叫向量库实践。我上一轮"Chroma 或 FAISS 二选一"的提法让两者同级，是错误并列——若选 FAISS，payload 过滤、ID 映射、删除/更新都得自己手写，学习价值反而低于直接用真库。本轮修正为**只在带数据模型的向量库里选主线**。
2. **框架/低代码"黑盒"说法过绝对**：接受收窄。LangChain/LangGraph 不天然是黑盒，Dify 不天然不可控；在未实际做对比评估前，正确表述是"本次选择自写有界循环，理由是便于观察请求/状态和做评测；未对框架做实测评估，面试不说'评估过所以放弃'"。
3. **0.9 是目标不是成绩**：接受。证据覆盖率 0.9、8/10 等一律标"验收目标，未实测"，报告只填实测分子分母。

## 主线选型（明确一个，不要求装三库）

**推荐主线：Qdrant 单节点服务（Docker 或本机二进制），Docker 引擎未连通是当前事实**——本次只读检查显示 docker.exe 存在但 LinuxEngine 管道连接失败，因此不能说"已部署 Qdrant"。决策规则写死两条：实施时先验证引擎（`docker version` 可用）→ Qdrant 固定镜像版本、`127.0.0.1` 监听、命名卷持久化；引擎不可用 → **降级为 Chroma 持久化模式（PersistentClient + 本地目录）**，并在 README 明写"实际模式=Chroma persistent，未验证 Qdrant server 生命周期"。两者的边界必须能答：Qdrant server 有独立进程/HTTP API/collection 配置/snapshot 备份，Local 模式是嵌入式库，验证过 Local 生命周期不等于验证过 server 模式；Chroma 持久化同样是嵌入式目录，无独立服务，过滤能力、索引类型控制弱于 Qdrant（HNSW 参数多为内部默认），不能声称"调过 Chroma 的 HNSW"。**只实现一库一线，另一套不装。**

## 索引生命周期契约（字段级，写成学习实验）

- **collection/profile**：一次建库绑定 `embedding_model_id、dim、distance(余弦+归一化 或 点积)、chunking_profile(结构切块/定长+overlap)、index_version`。同维度不同模型的向量禁止入同一集合；入库前校验模型 ID 与 dim，不符显式拒绝。
- **point**：向量 + payload：`chunk_id、doc_id、doc_version、section_id、parent_id、source_hash、scope、valid_from、valid_to、generation`。chunk_id 用确定性 UUID5 映射（doc_id@version#section_id），业务 ID 放 payload，重复导入 upsert 幂等不重复。
- **原文对应**：payload 只存 hash 与行号，原文在受控快照目录，检索命中 → chunk_id → 快照行号定位；删除来源不销毁历史快照，历史引用仍可打开。
- **过滤**：所有召回路径（含 Agent 工具）先做 `scope + valid_from ≤ as_of < valid_to` payload 过滤再打分；强调"payload 过滤是业务范围过滤，不是身份认证"。

**必做生命周期实验（每步配失败注入）**：建库→upsert→search 核对 payload 与原文；故意用错维度/错模型 profile → 被拒；同数据重复导入 → 数量不变；升版文档 → 新版本召回、旧版本按 as_of 切换；从 manifest 移除一文档重建 → 不再召回、历史引用仍可打开；重启（服务重启或 Chroma 目录重开）→ 数据仍在；换切块配置/换 embedding 构建 `index_version=2` 新集合并行验证 → 通过后切 active manifest，失败不替换可用代。面试追问："重建时 ID 怎么保证稳定？""向量和源快照不同步怎么办？""为什么 chunk_id 不用自增整数？"

## HNSW/近似检索：理解 vs 实做过

- **必须能解释（口头）**：HNSW 分层图、ef_construction/ef、m×度数、召回率—延迟—内存三角；精确 kNN（暴力）与 ANN 的区别；小语料下暴力扫描往往更快更准。
- **必须实际索引+测量才配说"做过"**：调 ef/m 参数、跑召回@k 对比暴力基线、记录数据规模/配置/延迟分布。**诚实口径**：几百块文档大概率不触发有实际效果的 ANN 路径，正确回答是"我的语料规模下主要走小规模索引/精确对照，我没做 HNSW 调优实验"，并展示 `GET collection`/索引状态截图证明索引是否生效；绝不因用了 Qdrant 就说"做过 HNSW 优化"。可做且值得做的对照：向量检索 vs 关键词检索 vs 二者 RRF 融合，这个在小语料上就有真实差异，比调 ef 更能撑面试。

## 每块的本人操作与证据清单

本人亲手：跑一次写入+检索看 payload；注入错维度失败；删一文档看召回消失；重启验持久化；读 active manifest 与失败重建报告。AI 可写 compose/SDK/迁移脚本。证据=命令输出、集合状态、重建报告、对照表（实测值）。

**明确推荐**：主线 Qdrant 单节点服务（降级 Chroma persistent 并如实标注）；字段契约按上文落地；生命周期八步实验为必做；HNSW 只做"解释+不谎称调优"；RRF 融合对照优先于 ANN 参数调优；0.9 等阈值全部标为目标。

---

**工作小结**：本轮已完成向量库主线选型（Qdrant 单节点服务、Chroma persistent 为降级并须标注边界）、point/payload 字段与 embedding profile/index_version 契约、八步生命周期实验（含失败注入与面试追问）、HNSW"理解 vs 实做"的诚实口径，并正面接受 Codex 三条纠错（FAISS 非数据库、框架说法收窄、0.9 为目标）。
**未完成事项**：chunk/context 组装规格、retrieval/rerank 对照设计、Agent 循环契约、评测与学习路径等后续轮次未展开；尚未落到两份实施计划的任务文本（本轮禁改文件）。
**建议下一步**：第3轮细化切块与上下文组装（两种切块对照、token 预算、引用映射），随后第4轮做检索/融合/rerank 对照、第5轮定 Agent 归属（知识或取数二选一）、第6轮评测口径、第7轮修改建议汇总。
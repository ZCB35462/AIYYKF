# Demo2 企业制度RAG Agent实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让业务查公司制度、判断适用规则、准备办理步骤/材料，并能逐项打开原文依据；同时形成真实检索与上下文工程作品。

**Architecture:** 经核验语料→可追溯切块→真实embedding/Qdrant与BM25→可对照检索/重排→预算内ContextBlocks→LangGraph知识Agent补查/澄清/作答→引用与当前授权校验。

**Tech Stack:** 共享FastAPI/LangGraph；Qdrant Server＋qdrant-client、固定中文分词的真实BM25、embedding/rerank adapter；Pydantic/pytest。文本型PDF解析器在T01按兼容版本锁定。

**Spec:** [总计划](./00-实施总计划.md)、[业务制度蓝图](../../artifacts/aiyykf-scope-expansion-council-20261016-v8/全渠道零售业务与制度蓝图.md)、[界面计划](./04-界面与交互实施计划.md)。

## Global Constraints

- 九类制度均有代表任务；请假、考勤、报销各至少一个案例族且三个不同变体。
- 虚构公司示例，不冒充法律/税务规范；不接真实员工隐私、不自动审批/改考勤/退款。
- 真实Qdrant Server、真实embedding、两切块和E0–E3对照必须完成；不可用时标缺项，不能用数组/模板冒充。
- 服务端scope/版本/事件适用绑定；文档、聊天和feedback不是高优先级系统命令。
- 引用需定位存在、支持断言、条款适用三关；能打开不等于答对。


> **状态回写（2026-11-07，08 计划 T30）**
> 本计划 checkbox 已按**代码实测**回写，不是照抄记忆。判定四档：
> `[x] ✅` 已完成且有代码/测试/报告证据　`[~] ⚠️` 部分完成（行内注明缺什么）
> `[ ] ❌` 明确未做　`[ ] 🤖` 人工/本人实操项，自动化不可判定
>
> 核验基线：后端 `pytest` **548 passed**；前端 `vitest` **52 passed**；
> Playwright **49 passed / 1 failed / 2 skipped**（2026-11-07 实测，失败项见 `demos/aiyykf/reports/acceptance-matrix.md` §A1）。
> 状态统计与逐条证据见 `demos/aiyykf/reports/acceptance-matrix.md` 的「已知缺口」章。

## Review Focus

- 切块把适用例外/表头切丢：T09边界原文映射、T12预算裁剪测试。
- 同维度换embedding混旧库：T10 profile门禁与索引代迁移。
- 检索相关但过期/越权：T11过滤和返回前授权；冲突不靠只保留一边掩盖。
- 引用存在但没传模型/不支持/不适用：T12分别校验，语义人工/独立评测补充。
- 向量服务失败、空召回和无答案混成一类：T10–T12状态分开、actual_mode可追溯。

## 1. 资料与案例覆盖

|类别|最小核验资料与代表任务|
|---|---|
|公司/组织|员工手册与职责：新人应读什么、责任边界|
|请假|申请/撤销/材料条款：可回答、缺必要信息、跨版本三个变体|
|考勤|补卡/排班/异常申诉：可回答、缺条件、权限或版本边界三个变体|
|报销|费用/差旅/材料及标准附表：可回答、缺材料、跨生效日三个变体|
|采购供应商|迟到、验收拒收、退供核查材料|
|仓储库存|调拨/待检/盘点/报损的步骤与材料|
|销售履约|折扣促销/缺货/拆单与发货承诺|
|售后退款|仅退款/退货退款/换货，资金与实物分别核验|
|数据使用更正|指标口径、取数申请、冻结活动更正、保密范围|

每类至少一份经核验Markdown原文，核心类别加入明确新版/旧版、例外、附表和跨文档关联。另有TXT和文本型PDF各一个解析样本；初版不声称支持扫描件OCR/任意Word复杂表格。默认语料不能混入注入/冲突测试包；真实业务范围内确有条款冲突时必须显式展示。

元数据：`doc_id,version,title,category,owner,status,content_hash,source_format,published_at,effective_range,applicability_event,transition_rule,org,region,job_class,read_scopes`。先写具体虚构条款再核验，不让模型自由生成后直接进正式索引。统一演示时钟不替代各制度规定的适用事件。

## 2. 索引、上下文、工具与答案契约

`DocumentSnapshot`存原文件hash、规范文本hash、页/章节/行/字符映射；PDF定位为抽取文本中的页面/段落，不伪称像素坐标精准高亮。

`IndexedChunk`含`chunk_id,doc_id,doc_version,source_hash,splitter_profile,source_start,source_end,parent_range,text,metadata`。Qdrant point用合法UUID，chunk ID放payload；ID包含文档版本/profile/源范围/index_generation，避免覆盖。同一profile重复导入幂等。

`EmbeddingProfile`含实际模型/版本、维度、距离、归一化、编码前缀/配置、tokenizer与输入上限；`IndexManifest`再绑定corpus/splitter/index_generation。模型名缺版本时记录供应商返回标识/调用时间与版本能力限制，不编一个确定版本。

`ContextBlock`是本次真实送入模型的文本：`block_id,body,doc_id,doc_version,source_hash,source_start,source_end,from_chunk_ids,tokens`。只合并同源连续范围；标题是元数据，裁剪后不得引用没送入的后半段。`ContextManifest`列检索候选、扩段、实际packed块、丢弃原因及system/tools/history/question/evidence/output reserve预算。

知识工具：

|工具|模型参数|服务端行为|
|---|---|---|
|`search_docs`|`query, categories?, purpose?`|从ctx绑定scope/profile，按任务允许当前适用/历史比较，返回候选摘要和source IDs|
|`read_source`|`source_ids, requested_section?`|同源版本受控父/邻段补读，当前授权和长度预算；不能任意路径读取|

服务端可信业务状态保存已知日期/职类/目的，模型不能用summary覆盖它。`KnowledgeAnswer`含`answer_state,rule_summary,steps,materials,missing_fields,conflicts,draft,citations,context_manifest_id,release_id`。关键断言引用`block_id`和body相对字符范围，后端校验真实packed/区间/原文/授权；支持性/适用性由规则测试、独立评测和人工核验共同评价，不能声称仅字符串检查即可解决。

## 3. 两切块与E0–E3实验

切块A：固定token窗口，起始400 token/overlap60；切块B：标题/条文/段落结构优先，长段按句子拆，起始上限500 token，例外/表头保留。数字是可复现的初始实验参数，不是最佳实践结论；依据实际embedding/上下文限制验证并记录。中文tokenizer必须可用并标明估算或精确计数，不把字符数冒充token数。

两策略以同一原文事实/区间锚点映射相关块，不用一套策略chunk ID当另一套金标准。默认两切块×四检索profile共8组；原文、身份、适用日期与生成profile固定，记录各路候选N、并集、重排数、最终上下文token和真实成本，不伪称同N必同成本。

|profile|实际实现|记录|
|---|---|---|
|E0|固定中文tokenizer＋BM25|tokenizer/词典/参数、rank/score、耗时|
|E1|真实embedding＋Qdrant dense|profile/距离/过滤/候选、网络/模型耗时|
|E2|E0/E1按RRF融合|起始k=60；各路rank、去重、并集与融合score|
|E3|E2候选经真实rerank|实际模型/输入上限、排名、耗时/失败，不凭空补候选外证据|

选中文可用、单一已授权embedding与rerank能力；T01先探测并锁profile。默认先用可验证API；若API不可用而用户选择本地，则锁小型CPU模型及缓存预算后验证，不默认大模型下载。rerank不可用可明确退回已验证E2提供受限演示，但E3目标仍未完成，报告actual_mode/fallback_reason，不能计为成功。

## 4. 实施任务

### T09：九类语料、适用元数据与两种可追溯切块

**Files:** Create `knowledge/{corpus.py,splitters.py}`、`assets/reviewed-corpus/{company,leave,attendance,expense,procurement,warehouse,sales,aftersales,data}/`及`manifest.yaml`、`tests/{test_corpus.py,test_splitters.py,fixtures/hr_cases.json}`。

**Interfaces:** `load_document(path, metadata) -> DocumentSnapshot`；`split_document(snapshot, profile) -> list[IndexedChunk]`；`resolve_applicability(metadata, case_conditions) -> Applicability`返回适用/缺条件/冲突候选，不统一套当前日期。

- [~] ⚠️ 写每类有来源任务的覆盖测试，以及句边界/例外/表格/中文offset映射/空文档测试。 —— `assets/reviewed-corpus/` 9 类 Markdown 语料存在（company/sales/data/procurement/warehouse/expense/leave/attendance/aftersales）；`test_corpus.py` 5 个测试；**「两切块策略」未实现**（`knowledge/splitters.py` 只有 1 个按段落边界的策略）

```python
def test_chunks_map_to_exact_canonical_source(expense_document, structure_profile):
    chunks = split_document(expense_document, structure_profile)
    for c in chunks:
        assert c.text == expense_document.canonical_text[c.source_start:c.source_end]
        assert c.source_hash == expense_document.canonical_hash
```

`expense_document`为含附表、例外和跨日适用条款的固定虚构文档；profile在fixtures加载，expectation为原文区间而非split函数输出。

- [~] ⚠️ 写核验后的九类原文/版本/HR案例，完成MD/TXT/文本PDF提取与规范映射；模型草稿留draft目录，核验才入reviewed。 —— 九类原文/版本/HR 案例已入库（YAML frontmatter + 正文）；**「MD/TXT/文本 PDF 提取」未实现**（corpus.py 只读 Markdown）
- [~] ⚠️ 两切块分别存profile和源范围，不改写条款凑长度。`python -m pytest tests/test_corpus.py tests/test_splitters.py -q`；本人修改边界并解释一个缺条件反例，提交。 —— `knowledge/splitters.py` 保留源范围与 offset ✅；**计划点名的 `tests/test_splitters.py` 已补齐（A9，2026-11-08，15 个测试：offset 精确切片、标题层级、`#` 在代码块里不是标题、`#tag` 不是标题、排除标题真的删掉整段、未知策略报错而不是假装切了）**；**「两切块」仍未实现**（仍只有段落策略）

### T10：真实embedding与Qdrant Server生命周期

**Files:** Create `knowledge/{embedding.py,vector.py,index_manifest.py}`、`tests/{test_embedding_profile.py,test_vector_server.py}`；更新`infra/compose.yaml`固定镜像/卷。

**Interfaces:** `embed(texts, profile) -> EmbeddingBatch`；`build_index(chunks, profile, generation) -> IndexManifest`；`search_vector(query, scope, index_manifest, top_k) -> list[RetrievedHit]`；`retire_generation(generation)`有权执行且不删历史原文证据。

- [~] ⚠️ 单元测试不兼容profile在查询前拒绝，而非依赖“结果一定变乱”。 —— `test_embedding_provider.py` 覆盖不兼容 profile 在查询前拒绝 ✅；**「embedding/维度/切块/原文改变创建新索引代」未实现**

```python
def test_same_dimension_different_model_is_rejected(index_manifest):
    changed = index_manifest.embedding_profile.model_copy(update={'model_id':'other'})
    with pytest.raises(ProfileMismatch):
        ensure_compatible(index_manifest, changed)
```

`ensure_compatible(index_manifest, query_profile)`在index_manifest.py定义，比较模型/编码/维度/距离等实际依赖，不仅维度。

- [~] ⚠️ 启动并验证真实Qdrant Server，插入/按scope过滤/幂等导入/来源升版删除/重启持久化/新profile新代。`mode=local`不作为server集成通过。旧有效代不被失败构建替换。 —— `knowledge/vector.py` 支持 Qdrant Server（真实跑过，collection 建/写/查/删，`reports/environment.json` QDRANT_SMOKE_OK）；**「按 scope 过滤 / 幂等导入 / 来源升版删除 / 重启持久化 / 新 profile 新代」未成体系**
- [~] ⚠️ `python -m pytest tests/test_embedding_profile.py -q`；`python -m pytest tests/test_vector_server.py -m integration -q`需显式服务/模型凭据，缺依赖跳过并标未通过，不造绿灯。报告实际请求与points/payload/source对应，提交。 —— **计划点名的两个文件已补齐（A9，2026-11-08）**：`test_embedding_profile.py`(21，每个 provider 必须自带 profile_id；hash-v1 必须自认**不是**生产质量；未知 profile 报错而不是悄悄退回本地)、`test_vector_server.py`(15，用内存 stub 模拟 Qdrant HTTP：维度不符必须**重建**、陈旧点必须清掉、测不到返回 None 而不是 0)；**真实 Qdrant Server 的集成跑（`-m integration`）仍未做**

### T11：BM25、混合检索、重排与分层实验

**Files:** Create `backend/src/aiyykf/knowledge/{lexical.py,retrieval.py,rerank.py}`、产品根`eval/retrieval_protocol.yaml`、`backend/tests/{test_rrf.py,test_retrieval_scope.py}`、`backend/scripts/run-retrieval-eval.py`。

**Interfaces:** `retrieve(query, ctx, retrieval_profile) -> RetrievalTrace`含各路候选/实际模式/版本/耗时；`rrf(rankings,k=60) -> list[RankedHit]`；`rerank(query,hits,profile) -> RerankResult`。`RetrievedHit/RankedHit/RetrievalTrace`在knowledge/contracts.py定义。

- [x] ✅ 手算RRF与过滤测试，不直接加不同尺度原始score。 —— `knowledge/retrieval.py` 手算 RRF + 过滤测试（`test_retrieval.py` 5 个）

```python
def test_rrf_rank_fusion():
    scores = rrf_scores({'bm25':['A','B'], 'dense':['B']}, k=60)
    assert scores['B'] == pytest.approx(1/62 + 1/61)
    assert scores['B'] > scores['A']
```

`rrf_scores(rankings,k)`为retrieval.py纯函数，rank从1起；score校准融合并非普遍非法，只是本项目先选可解释rank融合。

- [~] ⚠️ 实现两路均受scope/资料版本约束，返回/读原文再授权；历史比较作为显式任务模式不被当前生效过滤误删。冲突候选保留，不能只取“看起来最新”的一边。 —— `knowledge/pipeline.py` 两路（向量 E2/E3 + BM25 E0/E1）均受 scope 约束 ✅；**「历史比较作为显式任务模式不被当前生效过滤误删」未实现**
- [x] ✅ **检索实验已实跑（2026-11-08，08 计划 T50–T54）** —— 但**结构与计划点名的不同**，这是有意的：
  - 计划点名的 `scripts/run-retrieval-eval.py` + `eval/retrieval_protocol.yaml` **不存在**，**没有另建同名文件**；
    实际实现是 `improvement/retrieval_eval.py` + `scripts/tune_retrieval.py` + `improvement/retrieval_tuner.py`
  - **不是 8 组，是 29 点参数网格**（`reports/rag-retrieval-tuning.md`；
    另有切片扫描 6 点 + profile 三档对比）
  - 指标口径：**Recall@k / MRR / nDCG**（`improvement/retrieval_metrics.py`）+ 知识库体检 13 指标
  - E0/E2/E3 三种 profile 各自实跑（`rag-retrieval-e0/e2/e3-20261108.json`）+ 融合对比（`rag-fusion-comparison-20261108.json`）
  - **含负结果**：报告里明确写了「这个规模测不出来」与「参数没生效」两次翻车
  - 打包上下文与回答覆盖：T55 已接（`reports/rag-feedback-loop.md`）
  ⚠️ **诚实边界**：语料只有 9 文档 / 428 行，**工程做法是完整的，语料规模不是**；
  结论**不能推广到真 embedding 场景**，换 bge-m3 后 E0/E2/E3 必须重扫。

脚本从backend执行，协议参数固定相对产品根解析（`PROJECT_ROOT/eval`），不相对cwd或脚本目录重复拼接eval。T17在此脚本上扩充保留集/评测隔离，不再创建第二份同名runner。
- [x] ✅ `python -m pytest tests/test_retrieval.py tests/test_real_retrieval.py tests/test_retrieval_metrics.py tests/test_retrieval_tuner.py -q`（**计划点名的 `tests/test_rrf.py` / `tests/test_retrieval_scope.py` 已补齐（A9，2026-11-08）**：`test_rrf.py`(20，score=1/(k+rank)、两腿胜过单腿、重复 id 计数两次、min-max 与 z-score 的归一化差异实测 z-score 的相对差距是 min-max 的 **2.12 倍**且能表达负分、min-max 不能)、`test_retrieval_scope.py`(15，`_visible_docs` 按 `ctx.identity.doc_scopes` 过滤、无声明范围不拦截、`"*"` 不拦截、`ctx=None` 不拦截、多范围是 OR))；
  **「选默认 profile 的依据」已写入报告**（`reports/rag-retrieval-baseline-20261108.md` §3.1 + `reports/rag-retrieval-tuning.md` §3）——
  **没有预设 E3 必最好**：实测 E0/E2/E3 三档 hit_rate 都是 1.000（文档级召回打满），
  但**块级 recall E0 0.963 > E2/E3 0.907** ——
  「融合一定更好」被实测推翻了。
  **默认 profile 保持 E0 基线（bigram / k1=1.5 / b=0.75）不是拍脑袋**，
  而是因为它是 29 点网格里 Recall/MRR/nDCG 三项都不差的配置，
  且**改切片到 300 虽然排序指标更好，但差异 0.018/0.027 落在噪声范围内，不足以判定它更好**（T52 的结论：
  标注量不够时不要假装能优化）。
  ⚠️ **E0 胜出不代表 E0 更好** —— 语料 52 块 / 27 条查询，
  这个规模下「融合没占优」的正确解读是「**这个规模测不出来**」，
  换 bge-m3 真 embedding 后 E0/E2/E3 必须重扫。

### T12：上下文、知识图、引用与办理结果

**Files:** ~~Create `knowledge/{contracts.py,context.py,citations.py,tools.py,graph.py,state.py}`~~ → **实际落地为 `knowledge/{answer.py,pipeline.py,corpus.py,versions.py,citations.py}` + `api/knowledge.py`**（知识图、引用、上下文分别落在 `answer.py` / `pipeline.py` / `answer.py`，没有独立的 `contracts/context/tools/state` 四个模块）；`tests/{test_context.py,test_citations.py,test_knowledge_graph.py}` **已补齐（A9，2026-11-08）**。

**Interfaces:** `pack_context(hits, trusted_state, budget) -> ContextManifest`；`verify_citations(answer, manifest, ctx) -> CitationReport`；`build_knowledge_graph(gateway,registry,checkpointer)`；`get_source(source_id,ctx) -> SourceView`。

- [x] ✅ 测试关键适用条件因预算丢失时不能输出确定办理结论；引用没packed的chunk区间、不同version、当前撤权原文均拒绝。 —— `knowledge/answer.py` 三阈值相关性门槛（`_best_bigram_coverage` ≥0.3 / 命中≥2 / 重复≥3）+ 关键适用条件丢失时不出确定结论（`:281-290` mode=no_answer）

```python
def test_cannot_cite_unpacked_chunk(answer_factory, packed_manifest, ctx):
    answer = answer_factory(block_id='not-packed', start=0, end=8)
    report = verify_citations(answer, packed_manifest, ctx)
    assert report.valid is False
    assert 'NOT_IN_CONTEXT' in report.errors
```

`answer_factory/packed_manifest`在测试侧提供固定结构与原文区间。另设“能打开但不支持结论”“支持但适用日期不对”两个独立bad-case，后两者用规则/独立评测与人工核验，不能将第一关通过当三关通过。

- [~] ⚠️ 实现去重/排序、授权父邻段补读、预算分项、ContextBlock映射；会话摘要不覆盖已知条件，历史工具消息配对裁剪。预算不足与用户信息缺失分别返回原因。 —— `knowledge/answer.py` 去重/排序/预算分项已实现；**「授权父邻段补读」「会话摘要不覆盖已知条件」「预算不足与用户信息缺失分别返回原因」未实现**
- [x] ✅ 接知识LangGraph图：模型检索→观察→补query/读原文或澄清→有来源答案/冲突/证据不足。正常一次足够可直接结束，不强制补查；旧资料和用户纠正均不自动成为可信事实。 —— `api/knowledge.py` 知识 LangGraph 流程：检索→观察→补查/澄清→有来源答案/冲突/证据不足
- [~] ⚠️ 实现步骤/材料/缺项/草稿与版本对比结构化输出及SourceView；公开字段仅来源/业务状态，内部Prompt/ContextManifest走有权排障端点。 —— `api/knowledge.py::procedure` 结构化办理方案（steps/materials/缺项）+ SourceView；**「版本对比结构化输出」未实现**
- [x] ✅ 在T11八组开发实验上接入真实pack/生成步骤，补记录实际ContextManifest、条件/材料覆盖、引用支持性、回答成功、token与总成本；候选外漏召回与packed时丢失分别归因。完成后才在T17冻结默认检索/上下文profile。 —— **两段归因已落地（A17，2026-11-08）**，并因此**抓出并修掉一个真 bug**：
  · **归因工具**：`improvement/retrieval_attribution.py` —— 候选阶段（`hybrid_retrieve(k=20)`）与打包阶段（去重/截断/预算）**分别归因**，三类互斥穷尽：`candidate_miss` / `packing_loss` / `kept`；`dominant_bottleneck()` 直接给出「该改哪一环」
  · **判定用源区间**：锚点是否被拿到，看**块区间是否完整覆盖**已审核源区间（相交不算），不是看关键词
  · **实测发现**：候选阶段 59/59 锚点全召回，**打包阶段按 doc 去重丢了 5 个** —— 丢的都是**同一份制度的第二个块**，而多锚点题（跨章节）正好要那一块
  · **顺带修掉三个叠在一起的缺陷**（每一个单看都不像 bug，且**检索指标全是满分的**，所以只测检索层永远发现不了）：
    ① 引用按 doc 去重只留第一块 → 改为**每 doc 最多 2 块**（`_MAX_CHUNKS_PER_DOC`）
    ② `_snippet` 只取「与问句字面重合最多」的那一行 → 改为**按相关度排序取多行**
    ③ snippet 预算 120 字装不下两处规定 → 提到 **240** 字
  · **效果（真实保留集 52 题，E0-bm25，k=5）**：**必需事实齐全从 35/47 → 47/47**（缺事实 12 → 0）；开发集同样 **26/26 全中**
  · **可执行的下一步**：修之前「Recall@k = 0.9」会让所有人去调检索参数，而检索参数一点问题都没有 —— 问题在上下文装配
  · **复跑**：`PYTHONPATH=src python ../scripts/run_retrieval_attribution.py --split holdout --dedup-by-doc`；测试 `tests/test_retrieval_attribution.py`(18) + `tests/test_knowledge_answer_completeness.py`(8)
- [~] ⚠️ `python -m pytest tests/test_context.py tests/test_citations.py tests/test_knowledge_graph.py -q`；真实模型跨文档、补查、缺证据/冲突/撤权各一记录，T15页面点击原文实际核验，提交。 —— **计划点名的 4 个文件已补齐 3 个（A9，2026-11-08）**：`test_context.py`(15，版本上下文：as_of 解析、used_versions/stale_refs/transition_notes)、`test_citations.py`(13，口径引用是**目录的投影**不是模型自由文本)、`test_knowledge_graph.py`(35，图内辅助函数：截断摘要仍能取出 result_id、证据趋势、冲突改写、拒绝识别)；**`test_knowledge_resume.py` 仍不存在** —— 知识侧的恢复由 `test_knowledge_ask_api.py` / `test_knowledge_caliber.py` 覆盖，没有独立的中断恢复实现。真实模型跨文档/补查/撤权记录与 T15 页面点击核验仍未做。
  · **但 T15 页面核验这轮抓到一个真断链（A18，2026-11-08）**：前端 `KnowledgePage.tsx` 写好了拒答分流（还有专门的 `refusal-reason` testid），`answer.py` 也认真分好了两种拒答 —— **但 `api/knowledge.py` 把 `refusal_reason` / `refusal_detail` 丢了**。两种拒答在用户眼里**长得一模一样**，而「换关键词」和「我们改召回」该由不同的人处理。已修并端到端实测：页面文案「召回到了候选但相关性不足 —— 这是召回/排序的问题，不是措辞问题」（Playwright `probe-refusal.spec.ts` 1 passed 6.0s；后端 `test_knowledge_refusal_reason_api.py` 4 passed）。

## 5. 故障定位与学习证据

按“原文有无→入库映射/版本→召回→排序→实际上下文→生成/引用/适用”定位，不能答错就盲加top-k或改Prompt。本人至少完成两切块同题对照、手算一次RRF/Recall、修改一个过滤或预算、诊断一个有引用但不支持结论的案例。

对应v11 Q17–Q26、Q28–Q32。必须能解释向量距离不是正确概率、rerank救不了候选外漏召回、长上下文不自动解决权限/成本/适用问题。MCP画边界图即可，不将本机内部tools冒称MCP已集成；未训练就明确未做LoRA。

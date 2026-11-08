# RAG 能力链总表 —— 每一环都能指到三处证据

> **这份表的用途**：简历与面试的**证据索引**。
> 每一行都能追到 **代码 + 测试 + 报告**，
> 不用「我做过」这种说法，只用「在哪一行、跑出多少」。

> **诚实边界**（写在最前面，不放在脚注里）：
> 这是一个**个人项目**，语料是演示级（9 个文档 / 428 行正文）。
> **索引构建、切片策略、召回排序、质量门禁、反馈闭环**这些工程做法是完整的；
> **语料规模不是**。

---

## 0. 一张图看懂链路

```
 文档清洗          结构感知切片           双路召回            融合与重排           引用与版本
 corpus.py   →   splitters.py     →    retrieval.py   →    fusion.py       →    answer.py
                  (S0/S1/S2/S3)       (BM25 + dense)      (RRF / weighted)      (heading_path
                  + strategies-v1.yaml                                                  + effective_range)
     │                  │                   │                   │                    │
     └──────────────────┴───────────────────┴───────────────────┴────────────────────┘
                                        ↑
                          ┌─────────────┴─────────────┐
                          │   评测与门禁（T50/T52/T53/T54/T55）│
                          │   指标 → 扫描 → 选型 → 体检 → 反馈 → 回归 │
                          └───────────────────────────────┘
```

---

## 1. 能力链总表

| # | 能力项 | 实现（文件:行） | 证据（测试 / 报告） | 可演示动作 |
|---|---|---|---|---|
| 1 | **文档清洗** | `knowledge/corpus.py:56` `_normalize` 换行归一；`:114` `load_corpus` frontmatter 解析 + 正文稳定哈希 | `tests/test_corpus.py`；`assets/reviewed-corpus/` 9 文档 | 改一个字符 → 哈希变 |
| 2 | **切片策略设计** | `knowledge/splitters.py:225` `chunk_by_strategy`；`:68` `parse_headings`；配置 `assets/chunking/strategies-v1.yaml`（S0/S1/S2/S3/S4 五档） | `tests/test_chunking_strategies.py`（23 条）；**`reports/rag-chunking-strategies-20261108.md`** | 切策略 → 对比表 |
| 3 | **分块策略** | 同上；`Chunk` 带 `heading_path` + `strategy_id`（`splitters.py:40`、`:128`） | `tests/test_chunking_strategies.py`；**`reports/rag-chunking-tuning.md`** | 看标题路径前置 |
| 4 | **标题路径前置** | `splitters.py` 的 `keep_heading_path`；`chunking_config.py:30` `ChunkingConfig` | `tests/test_chunk_tuner.py`（8 条）；**`reports/rag-chunking-tuning.md`**（探针 10 条） | 开/关对照 |
| 5 | **索引构建** | `knowledge/vector.py:64` `ensure_collection`（**维度不一致会重建**）；`:12` `_stable_id`（SHA-256，非内置 hash）；`:132` `replace_all`（**清旧点**） | `tests/test_vector_index_health.py`（5 条）；**`reports/knowledge-health-baseline.md`** | 建库 / 清库 / 看点数 |
| 6 | **双路召回** | `knowledge/retrieval.py:177` `BM25Index`（k1/b/tokenizer 可注入）；`:132` `tokenize`（bigram/unigram/maxmatch/keyword） | `tests/test_retrieval_tuner.py`（24 条）；**`reports/rag-retrieval-tuning.md`** | 换分词策略 |
| 7 | **融合与重排** | `knowledge/fusion.py:38` `weighted_fuse`；`:88` `monotone_transform_check`；`knowledge/pipeline.py:137` `hybrid_retrieve`（E0→E3 四档 profile） | `tests/test_retrieval_tuner.py`；**`reports/rag-fusion-comparison-20261108.json`** | 切 profile 重跑 |
| 8 | **RRF 尺度不变性** | `retrieval.py:229` `rrf_scores`（只看名次不看分数） | `tests/test_retrieval_tuner.py::test_monotone_transform_*`；**`reports/rag-retrieval-tuning.md` §4** | log 变换后 RRF 不变 |
| 9 | **检索层评测指标** | `improvement/retrieval_metrics.py:114` `score_case`；`:261` `aggregate`（hit/recall/mrr/ndcg/碎片率/引用精确率） | `tests/test_retrieval_metrics.py`（25 条）；**`reports/rag-retrieval-baseline-20261108.md`** | 出基线报告 |
| 10 | **块级标注** | `eval/rag_dev_cases.json`（36 条：27 可回答 + 9 拒答；**42 个 gold chunk**）；`improvement/retrieval_eval.py:99` `load_retrieval_cases` | `tests/test_retrieval_eval.py`（9 条） | 看标注 |
| 11 | **切片策略评测与调优** | `improvement/chunk_tuner.py:168` `run_grid`；`:218` `run_heading_path_probe` | `tests/test_chunk_tuner.py`；**`reports/rag-chunking-tuning.md`** | 跑网格 |
| 12 | **召回与排序调优** | `improvement/retrieval_tuner.py:93` `build_grid`（32 点）；`:212` `run_retrieval_grid` | `tests/test_retrieval_tuner.py`；**`reports/rag-retrieval-tuning.md`** | 跑网格 |
| 13 | **知识库质量评测体系** | `knowledge/health.py:687` `run_knowledge_health`；三维 **13 项**指标（`:187` 语料 / `:364` 切片 / `:540` 索引） | `tests/test_knowledge_health.py`（17 条）；**`reports/knowledge-health-baseline.md`** | 造坏语料 → 逐项检出 |
| 14 | **质量门禁** | `api/knowledge.py:102` `build_knowledge_router` —— 体检不过 → `/api/knowledge/ask` 返回 **503 KNOWLEDGE_HEALTH_FAILED** | `tests/test_knowledge_health_gate.py`（6 条） | 问一句 → 看 503 |
| 15 | **持续提升（反馈闭环）** | `improvement/eval_candidates.py:47` `FeedbackKind`（三类→三环节）；`:152` `CandidateEvalStore`；`:277` `promote` | `tests/test_feedback_to_eval.py`（20 条）；**`reports/rag-feedback-loop.md`** | 提一条反馈 → 看它进候选池 |
| 16 | **切换门禁** | `improvement/retrieval_switch.py:98` `evaluate_regression`（逐条用例对比）；`:310` `gate_config_switch` | `tests/test_retrieval_switch.py`（11 条）；**`reports/rag-feedback-loop.md` §2** | 切到差配置 → 被拒 |
| 17 | **引用溯源** | `knowledge/answer.py:261` `answer_policy_question` —— `citations[].heading_path`（T55）；`chunk_id` | `tests/test_feedback_to_eval.py::test_a_citation_carries_the_heading_path` | 看引用带章节路径 |
| 18 | **版本生效解析** | `answer.py` 的 `version_context` / `stale_refs` / `transition_rule`（T35） | `tests/test_version_context*.py`；`frontend/src/features/knowledge/versionContextView.test.ts` | 问历史时点 |
| 19 | **拒答给理由** | `answer.py` 的 `refusal_reason`（T55 两种）+ `refusal_detail` | `tests/test_feedback_to_eval.py::test_the_no_answer_path_states_which_kind_of_refusal_it_is` | 问不相干的 |
| 20 | **用户体验** | `frontend/src/features/knowledge/KnowledgeFeedbackPanel.tsx` + `knowledgeFeedbackMeta.ts` | `knowledgeFeedbackMeta.test.ts`（10 条） | 现场提一条反馈 |

---

## 2. 关键数字（全部来自实跑，可复现）

### 2.1 语料与切片

| 项 | 实测值 |
|---|---|
| 文档数 | **9** |
| 正文行数 | **428** |
| 切片产出 | **52 块**（默认 S1-heading / 600 字 / overlap 0） |
| 平均块长 | **167.23 字符** |
| 可用切片策略 | **5**（S0 段落 / S1 标题 / S2 表格 / S3 条款 / S4 语义·默认禁用） |

### 2.2 检索层基线（27 条可回答用例，k=5，profile `E0-bm25`）

| 指标 | 值 |
|---|---|
| Recall@5 | **1.0000** |
| MRR@5 | **0.9352** |
| nDCG@5 | **0.7993** |
| 引用精确率 | **未测**（`null`，不是 0） |

> **引用精确率是 `null` 而不是 0** —— 没测不等于 0。

### 2.3 切片策略对比（同一套用例，k=5）

| 策略 | 块数 | hit_rate@5 | Recall@5 | MRR@5 | nDCG@5 | top1 是元内容 |
|---|---|---|---|---|---|---|
| S0-paragraph | 33 | 1.000 | 0.907 | 0.732 | 0.715 | 19/27 |
| **S1-heading（当前默认）** | **52** | 0.963 | **0.963** | **0.926** | **0.783** | **0/27** |
| S2-table | 66 | 0.963 | 0.333 | 0.389 | 0.317 | 23/27 |
| S3-article | 52 | 0.963 | 0.963 | 0.926 | 0.783 | 0/27 |
| S4-semantic | — | 默认关闭（需 embedding，成本高） | | | | |

> **S2 不是坏策略，是用错了地方** —— 它只切表格，非表格正文全丢了。
> 这正是「**策略要按文档类型选**」的证据。
> **S0 的 hit_rate=1.000 是假阳性** —— 它唯一多召回的那条命中的是
> 「代表任务」元信息表，答案和问题原文在同一张表里，是**泄漏**不是检索做得好。

**关键发现**：

> **清掉语料里的「代表任务」元信息段，比调切片策略本身更有效** ——
> Recall 0.907 → 0.963，MRR 0.732 → 0.926。
> **语料清洗赢了策略调优。**

### 2.4 分词策略对比（同上）

| 策略 | Recall | MRR | nDCG |
|---|---|---|---|
| **bigram（当前默认）** | **1.0000** | **0.9352** | **0.7993** |
| unigram | 0.9630 | 0.9259 | 0.7833 |
| maxmatch | 0.9444 | 0.8716 | 0.7474 |
| keyword | 0.9074 | 0.8642 | 0.7330 |

> **「中文要分词」在制度 RAG 上是错的** —— 词典覆盖不到「待检」「加签」
> 这种制度里的自造词，词被切碎，召回反而更差。

### 2.5 知识库体检基线（`reports/knowledge-health-baseline.md`）

| 维度 | 指标数 | 结果 |
|---|---|---|
| 语料健康 | 4 | frontmatter 完整率 1.0 / 版本区间冲突 0 / 孤儿引用 0 / 新鲜度中位 311 天（只报不判） |
| 切片健康 | 5 | 平均块长 167.23 / 过短块率 0 / 过长块率 0 / 碎片率 0 / 标题路径覆盖 1.0 |
| 索引健康 | 4 | 向量库 **52 点 == 52 块** / BM25 索引**未测** / 空块率 0 / 双路一致**未测** |

**三个静默故障是体检当场抓出来的**：

| # | 故障 | 为什么静默 | 修法 |
|---|---|---|---|
| 1 | 旧点不清理 | 检索照常返回结果，只是 dense 腿一直拿**旧策略**的向量排序 | `replace_all()` 先 scroll 删旧点 |
| 2 | 点 ID 用 `abs(hash(pid))` | **Python 的 str hash 按进程随机加盐**，进程一重启 ID 全变，同一份内容反复灌 | `_stable_id()` SHA-256 |
| 3 | 维度不匹配被吞 | `ensure_collection` 收到 400（本意是处理「已存在」）就放过了，但 400 也可能是维度错 —— 结果 upsert 全失败，**索引从此没再更新过** | 先读 `collection_dim()`，对不上就重建 |

**这三条的共同点：全部静默失败，没有一条会抛错。**

---

## 3. 三个「做出来才发现」的故事（面试讲这三个）

### 3.1 指标全等 → 参数没生效

> T53 报了「9 组 (k1,b) 指标完全相同」，我当时的结论写的是「这个规模测不出来」。
>
> 后来写切换门禁时加了个测试：**「改 k1 必须真的改变分数」** —— 直接挂了。
> `hybrid_retrieve` 在 **E0 模式**下把 `bm25_k1`/`bm25_b`/`tokenizer` **全丢了**。
>
> **也就是说那份报告扫的是同一个配置。**
> 结论方向碰巧对，**理由是错的**。
>
> **教训：一轮扫描所有行指标完全相同时，先怀疑「参数没生效」。**

### 3.2 体检读的是原始文件，不是加载后的对象

> `load_corpus` 遇到第一个问题就抛 `CorpusError` ——
> **语料坏了，体检本身就跑不动**，那体检就没有意义了。
> 而且它强制 doc_id 唯一，所以「同一制度两版本区间重叠」**在正常加载路径下不可能存在**。
>
> 所以体检自己扫原始文件：能解析的解析，解析不了的记成一条发现。
> **真正的冲突源是磁盘上的文件，不是加载后的对象。**

### 3.3 候选 ≠ 回归

> 反馈直接进回归集，「回归集越大越可信」这条性质就废了 ——
> **没有金标的用例算出来的分是假的。**
>
> 所以转正要两道门槛：人工确认 + 标了金标。

---

## 4. 复现方式（每条都能自己跑）

```bash
cd demos/aiyykf/backend

# 全部后端测试（959 条）
PYTHONPATH=src python -m pytest -q

# 检索层基线
PYTHONPATH=src python ../scripts/run_holdout_eval.py

# 切片策略网格
PYTHONPATH=src python ../scripts/tune_chunking.py

# 召回排序网格（32 点）
PYTHONPATH=src python ../scripts/tune_retrieval.py

# 知识库体检
PYTHONPATH=src python ../scripts/knowledge_health.py

cd ../frontend
npm test -- --run          # 107 条
npm run build
```

---

## 5. 明确不做（诚实边界）

1. **不做大规模语料** —— 9 个文档 / 428 行。
   话术：「**语料规模是演示级，但索引构建、切片策略、召回排序、**
   **质量门禁这些工程做法是完整的。**」
2. **不做语义切分的默认启用** —— S4 需 embedding 且成本高，
   列为可选策略、默认禁用（**这是有依据的取舍，不是没做**）。
3. **不引入外部 rerank 服务的强依赖** —— 保留 `lex-overlap-v1` 离线基线，
   API rerank 留插拔位（**不为了跑通而绑定外部服务**）。
4. **不做多轮问答改写/查询扩展** —— 检索优化优先于查询侧花样。
5. **不宣称「生产级 RAG」** —— 无并发压测、无真实用户反馈规模。
6. **embedding 是 `hash-v1` 本地兜底（128 维），不是 bge-m3 真跑** ——
   **E0 优于 E2 是因为 dense 腿是噪声**，
   这个结论**不能推广到真 embedding 场景**。

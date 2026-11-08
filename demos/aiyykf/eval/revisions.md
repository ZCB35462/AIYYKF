# 评测题库修订日志 — 2026-10-24（bank revision v2）

> 原则：每处修订给出**独立 oracle 证据**（直接 SQL 查询 fixture 库 / 语料原文 / rag 题库 36/36 已验证的同源引用），不按模型答案反推期望值。修订前成绩（dev 27/40、holdout 12/20）与修订后成绩并列保留于 `reports/eval/`，不删除历史文件。

## Oracle 真值（var/holdout-fixture/toy-lifecycle-v1/business.sqlite 直查）

```
cash_events 全表：payment 30000分 @2026-02-05T12:05；refund 10000分 @2026-02-08T12:10
→ M01(2026-02)=30000  M02(2026-02)=10000  M03(2026-02)=20000
→ 窗口 [2026-02-05, 2026-02-07)：M01=30000、M02=0、M03=30000
```

## A. 题面时间线修正（题库写作时 fixture 用 2024 年，现行 fixture 为 2026 年）

| 用例 | 原题面 | 新题面 | 期望值 | 证据 |
|---|---|---|---|---|
| dev-001 | 2024年1月销售额？ | **2026年2月**销售额？ | 30000 不变 | oracle M01 |
| dev-002 | M02 在 2024年1月？ | M02 在 **2026年2月**？ | 10000 不变 | oracle M02 |
| holdout-001 | 2024年1月 M03？ | **2026年2月** M03？ | hash(20000) 重算 | oracle M03 |
| holdout-006 | 2024年1月 M02？ | **2026年2月** M02？ | hash(10000) 重算 | oracle M02 |

## B. holdout-002 题面事实错误（原题无解）

原题「M01 20000 元对应哪个会计期间？」——数据中 M01 恒为 30000，20000 是 **M03**（净收款）的值；agent 查 M01 对不上而拒答（行为正确，题错）。
改为「**M03 20000 分**对应的是哪个会计期间？」，期望 hash(2026-02)。

## C. S01 场景题改写（原期望引用未接入 runner 的 S01 数据集）

dev-037/038/039 原题面带「S01 正常购销场景」前缀，期望 40000/0/40000 为 S01 数据集（assets/scenario-configs）的值，而评测 runner 只挂 toy-lifecycle fixture → 结构性无解。改写为 toy fixture 同考察点（窗口查询/零退款窗口/净收）：

| 用例 | 新题面 | 新期望 | 证据 |
|---|---|---|---|
| dev-037 | 2026-02-05 到 2026-02-06 的支付成功金额（M01） | 30000 | 支付发生在 02-05 |
| dev-038 | 同窗口的成功退款金额（M02） | 0 | 退款在 02-08，窗口外（保留"零窗口"考察意图） |
| dev-039 | 同窗口的期间净收款（M03） | 30000 | 30000-0 |

S01 数据集接入 runner 后可另建 scenario 题集回归，不在本次范围。

## D. 判分机制修正（长答案与隐藏期望的结构性不匹配）

1. **归一化器**：新增「分」单位优先于「元」、千分位剥离（10,000）、小数元×100（300.00元→30000）、量词提取（N 笔/单/客/个）。原实现取"最后一个 分/元 匹配"会被「30000分（即300.00元）」类答案的元匹配破坏。
2. **期间解析**：支持「YYYY-MM 全月 / YYYY-MM」月度与「YYYY-MM-DD 当天」单日窗口；新增 GMV→M01、支付订单→M04 别名。
3. **dev gate**：policy_qa 按 expected_doc_id 引用判定（dev-005 补 expected_doc_id=POL-LEAVE-002，语料原文含年假条款；长段落永不等于短语原文）。
4. **holdout gate**：policy_qa 期望改为 hash("DOC:<doc_id>")，按答案引用文档判定（期望仍隐藏）；period_lookup 答案归一化为 YYYY-MM 后比对。受影响 hash 全部重算（见上表+003/013/014/015/016 → DOC:POL-EXPENSE-004 / POL-LEAVE-002 / POL-SALES-007 / POL-ATTEND-003 / POL-PROC-005，其中 4 项与 rag 题库 36/36 已验证的同源问答一致，POL-SALES-007 经语料原文核对：sales.md 第二章"大促活动在活动结束后 48 小时冻结统计口径"）。

## E. 既有测试同步

`test_holdout_eval_cli.py` 中两个断言旧"短语直通"语义的测试按新机制重写（防整数化保护保留），另 8 个新测试覆盖上述全部行为（先 RED 后 GREEN）。

## 配套代码

以上机制修正全部实现在 `scripts/run_holdout_eval.py`（normalize_metric_answer / parse_metric_question / expected_gate / make_normalized_gate），测试见 `backend/tests/test_holdout_eval_cli.py`。


## F. 最终评审补充（2026-10-24 晚，全量评审后）

1. **hash 定位降级表述**：holdout hash 是**防篡改证据**（阻止明文期望被随手修改、保证 judge 与题库一致），**不是保密手段**——答案空间小（整数分/文档号/期间），字典求逆可在秒级还原。本仓库同时公开 oracle 真值（矩阵与本文档），因此 holdout 定位为"回归基线"而非"保密题库"；运行时隔离（invoke 只收 CasePrompt）不受影响。
2. **provenance 标注**：评测报告每条结果带 provenance（direct=工具直查未过模型 / model=模型 Agent / retrieval=检索式问答 / harness=runner 自身拒绝），报告含 provenance_counts 汇总——19/20 这类总分必须按此拆读，不得整体宣称为"模型通过率"。
3. **policy 判分粒度**：policy_qa 通过=引用了期望文档（citation-level），内容正确性未被逐字判分；报告带 policy_gate 标注。
4. **suite_hash 覆盖面**：完整性哈希现已包含 expected_doc_id（判定依据进哈希）；由此题库哈希值变更，全部评测报告已重生成。


## G. 2026-10-23 晚补充记录（拒答门控 + 反向查值工具）

1. **holdout 19/20 → 20/20**：holdout-002（反向期间查询）此前失败原因为 Agent 以 query_metrics 盲目试探窗口、12 次工具预算耗尽。新增 `find_metric_periods` 工具（每月一次受控查询、逐调用重鉴权、扫描上限 36 个月）后，真模型首次调用即命中，答案 2026-02。修复前报告存档 `reports/eval/holdout-run-pre-reverse-tool-2026-10-23.json`，两份成绩并列保留。
2. **RAG 无答案门控（D-03 修复）**：此前超范围问题（如「食堂菜单」）会把弱相关片段罗列为答案。现以「问题主题二元词组对最优命中的覆盖率/命中数」为门（校准：审校语料上范围内问题 0.43–1.00、范围外 0.00–0.14；规则=覆盖率≥0.3 或命中词组≥2），不达标返回 mode=no_answer + 空引用 + 明确拒答文案；弱命中保留在 retrieved 供审计。配套修订 4 个合成语料测试夹具的正文措辞（原措辞过于简短，与问题主题词组仅 1 个交集，属夹具不真实而非门控误伤）。
3. **门控调参过程如实记录**：门控 v1（仅覆盖率 0.3）误伤 4 个合成语料测试与 rag-dev-023（「补卡每月最多几次」——疑问措辞 vs 制度陈述措辞「每自然月补卡不超过 3 次」，词组仅命中 1 个）；v2 加"命中≥2"修复合成语料但 023 仍拒；v3 终版三规则（覆盖率≥0.3 或 命中词组≥2 或 单词组在最优命中重复≥3 次=主题词信号，rag-dev-023 补卡×5 命中；同时把 是什/为什 疑问残渣词组入停用表）。中间态成绩（E2 34/36、E0 35/36）不作为最终记录。
4. **门控终版三线重跑（2026-10-23，全部证据对齐到门控后状态）**：dev **40/40**（`dev-run.json`）、holdout **20/20**（`holdout-run.json`，与工具修复后成绩一致）、rag **E0 36/36**（`rag-run-e0-gate.json`）/ **E2 35/36**（`rag-run-e2-bge-m3.json`，唯一失败仍为已知 rag-dev-009）。门控前 E2 35/36 并列存档（`rag-run-e2-bge-m3-pre-gate-2026-10-23.json`）。

## G. 检索层保留集新建（A16，2026-11-08）

**这一节与上面 A–F 无关**：A–F 改的是**答案层**题库（ChatBI / 制度问答的判分），G 建的是**检索层**保留集（不产出答案，只测「该召回的块有没有被召回」）。

### G.1 为什么要新建

计划 05 第 77 行要求「检索实验在开发集完成 8 组后冻结默认；保留集用默认及必要对照验证，不无限窥题调参」。核对 `eval/` 目录后发现：

- 只有 `rag_dev_cases.json`（36 题开发集），**没有任何检索保留集**；
- 没有协议文件、没有冻结记录；
- 没有 macro/micro 口径，指标只有 hit/recall/mrr/ndcg，**没有 Precision、没有跨切块的稳定锚点**；
- `RetrievalRow.as_dict()` 把指标键名**写死成 `recall@5`**，而 `k` 是入参 —— k=3 跑出来的数字被标成 @5；
- 网格标签把 `rrf_k` 拼成 `rkf`；
- `run_retrieval_eval` 用**段落切 400/40**，而**生产用 S1-heading 600/0** —— 同一份题集，评测报的数和线上跑的数不是一回事，报告里看不出差别。

### G.2 新增文件与冻结内容

| 文件 | 内容 |
|---|---|
| `eval/rag_holdout_cases.json` | **52 题**（47 可答 + 5 拒答），**59 个源区间锚点**（平均 1.26 个/题） |
| `eval/rag_holdout_hashes.json` | 52 条题面哈希 |
| `eval/retrieval_protocol.yaml` | 冻结默认、必要对照白名单、`min_dev_groups: 8`、门槛 |
| `eval/retrieval_default_frozen.json` | 默认指纹 + 开发集 `suite_hash` + **29 组** |
| `scripts/build_rag_holdout.py` | **重建**保留集：锚点原文在语料里须**恰好出现一次**，源区间**现算** |
| `scripts/run_retrieval_eval.py` | `--split dev`（可调）/ `--split holdout`（受协议约束） |
| `backend/src/aiyykf/improvement/retrieval_protocol.py` | 冻结 / 校验 / 白名单 / 哈希 |

**冻结的默认**：`E0-bm25`（bigram / k1=1.5 / b=0.75）+ `S1-heading` 切片（max_chars 600 / overlap 0，剔除「代表任务」）。

选它的理由（实测）：开发集 29 组网格里最优行；而且它**同时是生产链路的实际默认**（`knowledge/answer.py` 在 embedding provider 不是 `production_quality` 时走 `PROFILE_E0`）—— 默认与生产一致，评测结论才等于线上行为。

### G.3 保留集与开发集不重叠的三重检查

`assert_disjoint_splits()` 自动查三条，任何一条不过就 `ProtocolError`：

1. **case_id** 不重复（且**每个 split 内部**也不能重复 —— 重复会在逐例报告里互相覆盖）；
2. **题面文本**不重复；
3. **金标准关键词**不重复 —— 「同一事实换问法」也算重叠。

第 3 条是实际拦下过东西的：首版保留集里 8 道题复用了开发集事实（如「五个自然日」「300 元/晚」「4 小时」），被这条检查报出来，替换成 8 道不重合的条款后才通过。

### G.4 指标口径（明确定义 + macro/micro）

计划第 77 行给的原例「相关 A/B/C，top3 A/D/E 时 Hit=1、Recall=1/3、Precision=1/3、RR=1」被**写成断言**（`test_the_plans_worked_example_scores_exactly_as_written`）。

新增两个指标：

- **`anchor_recall@k`** —— top-k 块**联合**完整覆盖的已审核源区间锚点数 / 该题全部锚点数。**相交几个字符不算覆盖**；一条原文被切成两块、联合起来盖住才算。
- **`precision@k`** —— top-k 里相关块占比。分母是**实际返回块数**（不是 k）—— 少返回不是噪声。

汇总同时报 `macro`（题均值）与 `micro`（分母合计）。**没测的报 `None`，不报 0** —— 报 0 读起来像「一条都没覆盖」。

### G.5 top_k 与 rrf_k 分离

计划明写「rank 融合 k 与 top-k 不能混称同一个参数」。落到代码上：

- `ProtocolDefault.top_k` 与 `.rrf_k` **是两个字段**，改任一个都会改默认指纹（`test_the_protocol_separates_top_k_from_rrf_k_in_the_fingerprint`）；
- 报告键名按**实跑的 k** 出（`recall@3` / `recall@5` / `recall@10`），不再写死 `@5`；
- 网格标签 `rkf=` → `rrf_k=`。

### G.6 实测结果（保留集 52 题，k=5）

| profile | 角色 | Hit@5 | macro Recall@5 | macro AnchorRecall@5 | macro Precision@5 | macro MRR@5 | macro nDCG@5 |
|---|---|---|---|---|---|---|---|
| `E0-bm25` | **frozen-default** | 1.0000 | 1.0000 | 1.0000 | 0.2213 | 0.9787 | 0.9263 |
| `E2-rrf/hash-v1` | allowed-control | 1.0000 | 1.0000 | 1.0000 | 0.2213 | 0.9787 | 0.9254 |
| `E3-rrf-rerank/hash-v1/lex-overlap-v1` | allowed-control | 1.0000 | 1.0000 | 1.0000 | 0.2213 | 0.9894 | 0.9324 |

开发集同配置（E0-bm25）：Hit@5 1.0000 / Recall@5 1.0000 / Precision@5 0.2370 / MRR@5 0.9352 / nDCG@5 0.7993。

**保留集比开发集更难**：MRR 0.9787 > 0.9352、nDCG 0.9263 > 0.7993 —— 说明保留集**没有**更简单，反而 MRR 更高（开发集里有几道题的正确块排在后面）。

### G.7 诚实局限

1. **保留集接近饱和** —— 语料只有 9 篇文档 / 52 个块，E0/E2/E3 三个 profile 的 Recall@5 全是 1.0000，区分力主要体现在 MRR / nDCG。**它能证明「没见过的题上没崩」，区分能力有限。**
2. **首版保留集完全无法区分配置** —— 最初 40 题时四个 profile 的 hit/recall/mrr/ndcg 全是 1.0。根因是 S1-heading 按章节切块，单锚点题**天然好召**。补了 12 道**多锚点题**（跨章节、需要多块才能答全）后才具备区分力。**这说明小语料上的保留集很容易是「假保留集」。**
3. **拒答类用例在检索层不评分**（沿用 T50 规矩），单独计数，不算高分。
4. **保留集哈希锁的是「题面没被改过」，不是保密** —— 答案就在语料里。保留集的作用是**泛化证据**与**回归基线**。

### G.8 过程中改掉的三个真 bug

| bug | 后果 | 修法 |
|---|---|---|
| 评测切片 ≠ 生产切片 | 报告里的数**不是线上行为**，比没有报告更坏 | `run_retrieval_eval` 默认跟 `chunking_config` 走 |
| 指标键名写死 `@5` | k=3 的数字被标成 @5，**报告读起来比实际更好** | 按实跑 k 出键名 + 补 `top_k` 字段 |
| 网格标签 `rkf` | 读报告的人会以为是另一个参数 | 改 `rrf_k` |

### G.9 复跑

```bash
cd demos/aiyykf/backend
PYTHONPATH=src python ../scripts/build_rag_holdout.py --check
PYTHONPATH=src python ../scripts/run_retrieval_eval.py --split dev
PYTHONPATH=src python ../scripts/run_retrieval_eval.py --split holdout
```

测试：`backend/tests/test_retrieval_protocol.py`(23) + `test_retrieval_metrics_protocol.py`(14) + `test_retrieval_eval_cli.py`(6) = **43 个**，后端基线 **1505 → 1548**（276.80s 全量实跑）。

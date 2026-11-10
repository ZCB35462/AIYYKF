# rag-dev-009 排查与修复记录（POL-WH-006 未被引用）

- 日期：2026-11-10（Asia/Shanghai）
- 环境：master `D:\Program Files\AI\AIYYKF\demos\aiyykf`，真模型 rag 套件
  （embedding=openai-compatible/bge-m3；policy_qa 路径为确定性抽取式作答）

## 结论（一句话）

**检索命中但被窗口挤出**：E2（RRF 融合）下 POL-WH-006#1（库存状态表：
待检/退回或到货待质检）排 rank 6（BM25 单腿 rank 4 —— 融合把它从 4 挤到 6），
而 k=5 的打包窗口被**同一份售后文档 4 连块**（rank 1/2/4/5）占满 →
仓储块进不了上下文/引用 → 引用级门禁报「POL-WH-006 not cited」。
打包阶段的「每份制度最多 2 块」只约束了**引用列表**，没约束**进入上下文的
窗口** —— 同一 doc 的连续高分块合法地吃掉了全部窗口。

## 证据（三段诊断 + 引用装配）

| 段 | 结论 | 证据 |
|---|---|---|
| retrieval | 命中但在窗口边缘 | E2 全排：POL-WH-006#1 **rank 6**（0.0301）；E0 单腿 rank 4（6.83）——RRF 融合挤位（与历史 E2 轮结论一致）。WH-006 其余块 rank 22/23/28/42/48 |
| packing | **丢在窗口装配** | packing_manifest 5 块 = AFTER-008#1/#4/#3/#5 + PROC-005#3（一个 doc 占 4/5）；staged_diagnostics：bottleneck=packing，「命中但打包丢失（按 doc 去重/条数上限/预算截断）」 |
| generation | 无辜 | 引用 = AFTER-008×2 + PROC-005×1（引用层每 doc ≤2 的上限只剩 3 条）；答案文本缺 POL-WH-006 |

引用装配参数：_MAX_CHUNKS_PER_DOC=2、_MAX_CITATIONS=6 —— 引用层的 per-doc
上限早已存在（A17 修），但打包窗口（context_manifest）按原始 top-k 装满，
没有文档多样性约束。

## 修复（knowledge/answer.py，最小产品修复）

两步装配修正（**不改检索默认参数**：profile/k1/b/rrf_k/k 全不动，无需 K03 链）：

1. **候选深度 > 打包窗口**：hybrid_retrieve 取 `k*3` 候选 —— 与
   improvement/retrieval_attribution 的「candidate_k > packed_k」同一口径
   （该模块文档本就要求候选深度大于最终窗口）；
2. **打包窗口做文档多样性选择**：按排名取、每 doc ≤ 2 块（沿用 A17 的
   打包口径，注释原话即「同一 doc 的十几块会挤掉其它文档的证据」）、
   收满 k 为止。

性质论证（零回归面）：窗口按排名顺序填充，任何 rank ≤ k 且未被本 doc
前 2 块挤掉的块都先于 rank > k 的块获得席位 —— **旧引用集合是新集合的
子集**（每 doc 的 top-2 不变），只新增了被挤出的其它文档块；A17 的
同文档两条款场景不受影响（上限就是 2）。未改题、未放宽断言、未动 holdout。

## 前后数字

| 项 | 前 | 后 |
|---|---|---|
| rag-dev-009 单例（--cases 复现） | 0/1（POL-WH-006 not cited） | **1/1（score 1.0）** |
| 真模型 rag 全量（36 题） | 35/36（0.9722，009 缺口） | **36/36（score 1.0）** |
| 确定性试答 | cited: AFTER/PROC/SALES…（无 WH-006） | cited 含 **POL-WH-006**（4 文档多样化引用） |
| 拒答护栏（食堂/天气/电影） | 全拒 | **仍全拒**（0 大段共享） |
| rag-dev-017（上一修复） | — | 仍引用 POL-ATTEND-003 ✓ |

单测（修复后全绿）：test_knowledge_answer_completeness / test_retrieval_attribution /
test_m2_knowledge_diagnostics / test_knowledge_ask_api / test_retrieval_scope /
test_m0_rag_answer_completeness → **82 passed**。

## 产物

- 复现（前）：`reports/eval/rag-dev009-before.json`（0/1）
- 修复后单例：`reports/eval/rag-run.json`（1/1，runner 默认输出名）
- 修复后全量：`reports/eval/rag-real-20261110c.json`（**36/36**）

## 已知限制

1. 候选深度取 k*3 是打包层参数（不是检索默认参数）；若未来出现
   rank > 3k 的锚点再议深度策略，届时若动检索默认需走 K03 候选→验证→发布。
2. 同一 doc 的第 3+ 块按 A17 口径让位给其它文档 —— 若未来出现确实需要
   同文档 3 块的题型，需要先改 A17 的打包口径（_MAX_CHUNKS_PER_DOC）并重校准。
3. RRF 融合仍会把词面精确命中的块往后挤（本修复在打包层兜住而非改融合）；
   融合权重/rrf_k 属检索默认参数，未触碰。未 commit、未改 tests 断言、未打印 .env。

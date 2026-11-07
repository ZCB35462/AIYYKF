# 真实模型评测证据摘要 — 2026-10-24

运行环境：本机 demo（127.0.0.1），文本模型 deepseek-flash（OpenAI 兼容），
embedding bge-m3（Ollama，E2 混合检索），数据集 retail-demo-v1。
评测执行：`scripts/run_holdout_eval.py`（与后台"评测与发布→运行验证"同一机制，
`backend/src/aiyykf/improvement/eval_suites.py`）。

## 结果（profile=real，0 跳过 0 错误）

| 题集 | 规模 | 门禁 | 通过 | 得分 | candidate_hash |
|---|---|---|---|---|---|
| holdout-v1 | 20 例 | 答案哈希（明文期望不入库不入报告） | 20/20 | 1.000 | real:deepseek-flash |
| dev-v1 | 40 例 | 内填期望（整数规约/引用） | 40/40 | 1.000 | real:deepseek-flash |
| rag-dev-v1 | 36 例 | 引用判定（须引用期望制度文档） | 35/36 | 0.972 | real:deepseek-flash |

证据文件：`reports/eval/holdout-run-real-20261024.json`、`dev-run-real-20261024.json`、
`rag-run-real-20261024.json`（重启后由 load_eval_evidence 自动重放为验证证据）。

## 执行路径分布（holdout）

direct（受控查数直取）8 · retrieval（制度检索问答）5 · harness（越权/不支持的拒绝判定）6 ·
model（需真实模型推理的查询）1。九类任务中凡可解析为受控查询的均走工具直取，
不冒称"全靠模型推理"；拒绝类用例验证的是权限边界行为。

## 检索修复（同日晚间追加）

rag-dev-009 已修复：E2 混合检索新增"腿部保底"（各腿前 2 名保底进入 top-k 候选池，
`retrieval.py::rescue_leg_tops`）——修复了 RRF 弱点：BM25 断层第一的块被 dense 腿
（该 QA 式问句块排 14/42）稀释出结果。修复后重跑：**rag 36/36 = 1.000**、holdout
20/20 无回归（rag-run-real-20261024-v2.json / holdout-run-real-20261024-v2.json）。
单测：tests/test_retrieval.py::test_rescue_keeps_single_leg_dominant_docs_in_topk。

## 诚实记录

1. ~~rag-dev-009 未通过~~（已修复，见上）
2. **证据污染事故与修复**：首轮 holdout 曾得到 candidate `real:draft-probe-*`（19/20）——
   T16 草案门禁测试把探针模型名写进了共享运行配置且未恢复。已修复：恢复模型名后重跑
   得到本摘要结果；T16 测试已改为"记录原模型名→探针→恢复"并在断言中验证恢复成功。
3. **分数声明纪律**：`can_claim_high_score` 仅在 profile=real、非全拒绝、score≥0.85 时
   为真；stub 档全跳过时门禁判 fail（no_case_executed），界面明确显示"验证未通过"。
   本页所有分数可由报告文件与套件哈希复核（防挑选子集）。

## 复核方式

```bash
python scripts/run_holdout_eval.py --suite holdout --profile real --output holdout-run-real-20261024.json
# 或在 评测与发布 页：题集=holdout / 档位=real → 运行验证
```

# Report: eval-bank — 评测题库扩充

## Status
complete

## Goal
Grow toward plan-05 ChatBI 40 / RAG 36 without claiming full bank until content is real.

## Deliverables

| # | Item | Result |
|---|------|--------|
| 1 | `eval/dev_cases.json` ≥20 ChatBI-style (M01–M06 + reject) | **21** cases；M01–M06 tags 齐；≥3 reject |
| 2 | `eval/holdout_cases.json` + `holdout_hashes.json` ≥15 with hashes | **20** cases；**14** hash / **6** reject 无明文 |
| 3 | `eval/rag_dev_cases.json` ≥10 policy Q with expected doc_id / expect_reject | **14** cases；11 条 expected_doc_id（9 个 POL-*）+ 3 reject |
| 4 | Tests: JSON schema, hash consistency, no plaintext in holdout | `tests/test_eval_bank.py` **10** tests RED→GREEN |
| 5 | Update acceptance-matrix: bank size factual; if <40/36 say so | 矩阵 §总览/§2/§4/§10/不宣称 均写实数并标注 **未达 40/36** |

## Bank sizes (factual, < plan 40/36)

| suite | file | n | notes |
|-------|------|---|-------|
| dev-v1 | `eval/dev_cases.json` | **21** | 5 原 fixture 保留 + 16 新增；M01–M06 全覆盖；reject 5 |
| holdout-v1 | `eval/holdout_cases.json` | **20** | 6 原 fixture 字节级保留 + 14 新增 |
| holdout hashes | `eval/holdout_hashes.json` | **14** | 仅非拒答 case；SHA-256(strip(expected)) |
| rag-dev-v1 | `eval/rag_dev_cases.json` | **14** | expected_doc_id=`POL-*` 或 expect_reject |

**未达 plan-05 ChatBI 40 / RAG 36。** 题库为手工核对的有限样本，不是全量验收分。

## Hand-check basis
- ChatBI 金额题：`toy-lifecycle-v1` cash_events（payment 30000 @ 2026-02-05, refund 10000 @ 2026-02-08, ord-1）→ M01=30000 / M02=10000 / M03=20000 / M04=1 / M06=30000 分；窗口左闭右开。
- 空窗/边界：2026-03 月 M01=0；2026-02-05~02-06 M02=0；同日空窗=0。
- M05：简化 schema 无 customer_id → **reject**（`test_query_tools` 已证伪可查）。
- RAG：`assets/reviewed-corpus/*/## 代表任务` 表逐条对齐 doc_id；个人余额 / 写操作 / 全量导出 → reject。
- 政策短答案 key（holdout hash 用）：`医疗机构证明或挂号/缴费凭证`、`48小时`、`5个自然日`、`2个工作日`。

## Tests
- New: `backend/tests/test_eval_bank.py` — schema ×3、规模/焦点、holdout 无明文、hash 一致性、EvalCase 可加载、UTF-8 JSON。
- TDD：先写测试 RED（6 failed）→ 扩数据 → GREEN（10 passed）。
- Full suite: **324 passed**（基线 314 + 10 new）。

## Files touched
1. `demos/aiyykf/eval/dev_cases.json` — expand 5→21
2. `demos/aiyykf/eval/holdout_cases.json` — expand 6→20（001–006 保留）
3. `demos/aiyykf/eval/holdout_hashes.json` — 4→14 hashes（原 4 条不动）
4. `demos/aiyykf/eval/rag_dev_cases.json` — new
5. `demos/aiyykf/backend/tests/test_eval_bank.py` — new
6. `demos/aiyykf/reports/acceptance-matrix.md` — bank size factual + <40/36
7. `.superpowers/sdd/01-共享底座与数据实施计划/progress.md` — ledger

## Concerns / honest gaps
1. **未达 40/36**：dev 21 / holdout 20 / rag 14，矩阵已写明。
2. **fixture 历史答案**：`holdout-006` hash 对应 fixture 值（非 toy-lifecycle M02=10000）；`dev-001/002`、`holdout-001/002` 的 2024 年窗口为 fixture 窗，不是业务库区间。原 hash **未改**以保稳定。
3. holdout 仍**未**接真实 `invoke_fn` 全量跑；无 plaintext 所以无法在 CI 内重算 hash 对 expected——一致性测试只保证「非拒答 ⇔ 有 64-hex hash」。
4. RAG expected_doc_id 为引用键，不是完整答案文本；检索失败时 gate 仍需自定义。
5. M05 在简化 schema 不可查，已用 reject case 显式登记，避免虚报覆盖。

## Ledger line
`Task eval-bank: complete (eval bank dev 21 + holdout 20/14-hash + rag_dev 14; test_eval_bank 10 RED→GREEN; suite 324/324; acceptance-matrix factual <40/36; fixture hashes 001-006 kept)`

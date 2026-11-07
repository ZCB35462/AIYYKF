# Report: eval-bank-4036 — 题库补满 ChatBI 40 / RAG 36

## Status
complete

## Goal
Grow eval banks to plan-05 counts with hand-checked honesty. Prefer quality reject cases over padding.

## Deliverables

| # | Item | Result |
|---|------|--------|
| 1 | `eval/dev_cases.json` ChatBI-related **40** total | **40** cases（21 原样 + 19 新增）；M01–M06 + period/scope/grain + 9 reject |
| 2 | `eval/holdout_cases.json` + `holdout_hashes.json` keep no plaintext; ~20+ consistent | **20** cases / **14** hash 保持不动；001–006 fixture hash 字节级未改 |
| 3 | `eval/rag_dev_cases.json` **36**（9 类 + reject + version/as_of） | **36** cases；9 个 POL-* 全覆盖；8 条 version/as_of；9 reject |
| 4 | TDD bank schema/hash tests; suite green | `test_eval_bank.py` 10→**14** tests RED→GREEN；suite **347/347** |
| 5 | Update acceptance-matrix to new counts | 矩阵总览/§2/§4/§10/不宣称 均改为 40/20/36，并区分「题库规模」≠「评测得分」 |

## Bank sizes (factual)

| suite | file | n | notes |
|-------|------|---|-------|
| dev-v1 | `eval/dev_cases.json` | **40** | 001–021 保留 + 022–040 新增；reject 9 |
| holdout-v1 | `eval/holdout_cases.json` | **20** | 未改动；6 fixture + 14 hashed |
| holdout hashes | `eval/holdout_hashes.json` | **14** | 仅非拒答 case；SHA-256(strip(expected))；原 4+10 条不动 |
| rag-dev-v1 | `eval/rag_dev_cases.json` | **36** | 001–014 保留 + 015–036 新增；reject 9；version/as_of 8 |

**题库规模已达 plan-05 ChatBI 40 / RAG 36。仍无评测得分**（未接真实 `invoke_fn` 全量跑）。

## Hand-check basis
- ChatBI 金额题：`toy-lifecycle-v1` cash_events（payment 30000 @ 2026-02-05T12:05, refund 10000 @ 2026-02-08T12:10, ord-1, CN-ALL）→ M01=30000 / M02=10000 / M03=20000 / M04=1 / M06=30000 分；窗口左闭右开。
- S01 金额题：`S01-normal` cash_events（payment 40000 @ 2026-02-05T12:05, ord-s01）→ M01=40000 / M02=0 / M03=40000。
- period 规则：`[2026-02-05, 2026-02-06)` 含 02-05 支付；`[2026-02-05, 2026-02-08)` 不含 02-08 退款；`[2026-02-08, 2026-02-09)` 仅退款 → M03=0−10000=**−10000**。
- scope 规则：toy/S01 仅 `CN-ALL`；CN-ALL 过滤后金额不变。
- grain 规则：M04=`COUNT(DISTINCT payment source_ref)`；M06=M01/M04 整除；混 grain（M01 交易 + M14 快照）与缺 period / period+as_of 同查 → reject（对应 QuerySpec 校验）。
- RAG：`assets/reviewed-corpus/*/## 代表任务` 表 + 版本附表逐条对齐 doc_id；version/as_of 覆盖 attendance v1.0/v1.1、expense v2.0/v2.1、leave v1.0/v2.0、warehouse v1.1/v1.2 边界。
- 政策短答案 key（holdout hash 用，未改）：`医疗机构证明或挂号/缴费凭证`、`48小时`、`5个自然日`、`2个工作日`。

## Tests
- 强化 `backend/tests/test_eval_bank.py`：DEV_MIN 20→**40**、RAG_MIN 10→**36**、HOLDOUT_MIN 15→**20**；新增 4 个覆盖测试：
  - `test_dev_cases_cover_period_scope_grain_rules`
  - `test_rag_dev_covers_nine_corpus_categories`
  - `test_rag_dev_has_version_and_as_of_cases`
  - `test_rag_dev_reject_share`
- TDD：先改断言 RED（6 failed）→ 扩数据 → GREEN（14 passed）。
- Full suite: **347 passed**（基线 343 + 4 new）。

## Files touched
1. `demos/aiyykf/eval/dev_cases.json` — expand 21→40
2. `demos/aiyykf/eval/rag_dev_cases.json` — expand 14→36
3. `demos/aiyykf/backend/tests/test_eval_bank.py` — counts + 4 coverage tests
4. `demos/aiyykf/reports/acceptance-matrix.md` — bank size 40/20/36；规模≠得分
5. `.superpowers/sdd/01-共享底座与数据实施计划/progress.md` — ledger
6. `.superpowers/sdd/01-共享底座与数据实施计划/task-eval-bank-4036-report.md` — 本报告

## Concerns / honest gaps
1. **规模 ≠ 得分**：dev 40 / rag_dev 36 是题库条数，不是通过率；矩阵与本报告均明确「无 40/36 评测得分」。
2. **S01 混库**：dev-037–039 标注 `S01-normal`，若评测 `invoke_fn` 只挂 toy-lifecycle-v1，这三条会错——需要按 tag 分库跑。
3. **负值 M03**（dev-030 = −10000）：数学正确（0−10000），若展示层格式化为「-10,000」会 exact-match 失败；属被测系统格式问题。
4. holdout 仍**未**接真实 `invoke_fn` 全量跑；一致性测试只保证「非拒答 ⇔ 有 64-hex hash」。
5. RAG expected_doc_id 为引用键，不是完整答案文本；version/as_of 题只锁定 doc_id，版本结论文本仍需 gate 自定义。
6. M05 / customer 维度在简化 schema 不可查，已用 reject 登记，避免虚报覆盖。

## Ledger line
`Task eval-bank-4036: complete (dev 40 + holdout 20/14-hash + rag_dev 36; period/scope/grain + version/as_of + 18 rejects; test_eval_bank 10→14 RED→GREEN; suite 347/347; acceptance-matrix bank size 40/36 but no eval score; fixture hashes 001-006 kept)`

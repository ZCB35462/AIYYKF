# Report: S10-policy-version — 制度跨生效日建模

## Status
complete

## Goal
Model S10 policy effective dates so retrieval/answer can show version applicability.

## Deliverables

| # | Item | Result |
|---|------|--------|
| 1 | `knowledge/versions.py` — parse `effective_range` / `applicability_event` / `transition_rule`; `resolve_applicable(docs, as_of, event) -> list` | **done** — `EffectiveRange`/`ApplicabilityEvent`/`TransitionRule`/`ApplicableVersion`；`resolve_applicable` 返回全部命中（冲突不静默取舍） |
| 2 | Tests: cross-version leave at boundary dates; conflict shown not hidden | **18 tests** `tests/test_versions.py` RED→GREEN |
| 3 | Wire optional `as_of` into `answer_policy_question` citations (`version`, `effective_range`) | **done** — citations 含 `version`+`effective_range`；`as_of`/`event` 过滤适用版本；冲突时 answer 注明并列展示 |
| 4 | retail-v1.json S10 status → partial with pointer to tests | **done** — `status: "partial"`，`coverage_note` 指向 `tests/test_versions.py` |

## Semantics

- `effective_range`: `YYYY-MM-DD/YYYY-MM-DD` 闭区间（起止日均含）；支持 `YYYY-MM-DD/`（开右）与 `/YYYY-MM-DD`（开左）。
- 边界：`as_of=2026-01-01` 落入 v2.0 首日，不落入 v1.0；`as_of=2025-12-31` 仍是 v1.0 末日。
- `applicability_event`: 按 `或`/`/` 拆备选；`event=None`/空串 = 不过滤。
- `transition_rule`: 可选 frontmatter 字段；空 → `None`。
- **冲突不隐藏**：生效区间重叠时 `resolve_applicable` 返回全部版本；`answer_policy_question` 在 answer 文首注入「多个同时生效的制度版本（版本冲突）…并列展示，未做静默取舍」。

## Tests
- New: `backend/tests/test_versions.py` — 18 tests（parse ×5、边界 ×4、event 过滤 ×1、冲突 ×2、answer as_of ×3、corpus 字段 ×1、transition ×2）。
- TDD：先写测试 RED（`ModuleNotFoundError: versions`）→ 实现 → GREEN。
- Full suite: **342 passed**（基线 324 + 18 new）。

## Files touched
1. `demos/aiyykf/backend/src/aiyykf/knowledge/versions.py` — new
2. `demos/aiyykf/backend/src/aiyykf/knowledge/corpus.py` — `DocumentMeta.transition_rule` optional
3. `demos/aiyykf/backend/src/aiyykf/knowledge/answer.py` — `as_of`/`event` params + citations `effective_range` + conflict note
4. `demos/aiyykf/backend/tests/test_versions.py` — new
5. `demos/aiyykf/backend/tests/test_scenarios.py` — S10 status allowlist + partial pointer assert
6. `demos/aiyykf/assets/reviewed-corpus/leave.md` — frontmatter `transition_rule`
7. `demos/aiyykf/assets/scenario-configs/retail-v1.json` — S10 `status: partial` + coverage_note
8. `.superpowers/sdd/01-共享底座与数据实施计划/task-S10-report.md` — this report
9. `.superpowers/sdd/01-共享底座与数据实施计划/progress.md` — ledger

## Concerns / honest gaps
1. **真实语料仅 leave v2.0 单版本**：跨版本测试用合成双版本 DocumentMeta；真实 corpus 若要端到端跨版本检索需补历史版本文件（如 POL-LEAVE-001）。
2. **事件匹配为子串/备选宽松匹配**，非严格事件词典；中文同义词（「提交日」vs「申请日」）不会自动对齐。
3. **冲突检测粒度 = category**：同 category 多版本命中即标注冲突；同 category 内无关文档（如 stub）也可能误标——生产语料按 doc_id 族细分可再收紧。
4. `test_scenarios.py` S10 status allowlist 已扩为含 `partial`，并要求 coverage_note 指向 tests/versions。
5. HTTP `/api/knowledge/ask` 尚未暴露 `as_of` 参数（deliverable 只要求 answer_policy_question）；如需 API 透传可后续加 KnowledgeAskIn.as_of。

## Ledger line
`Task S10-version: complete (knowledge/versions.py resolve_applicable 边界/冲突不隐藏; answer_policy_question as_of→citations version+effective_range; test_versions.py 18 RED→GREEN; suite 342/342; retail-v1 S10 partial)`

## Follow-up: API as_of/event passthrough

- KnowledgeAskIn accepts optional s_of / vent; POST /api/knowledge/ask passes them to nswer_policy_question.
- New API test 	est_knowledge_ask_as_of_filters_versions RED (422 extra fields) → GREEN.
- Full suite: **343 passed** (342 + 1).
- Files: `demos/aiyykf/backend/src/aiyykf/api/knowledge.py`, `demos/aiyykf/backend/tests/test_knowledge_ask_api.py`.

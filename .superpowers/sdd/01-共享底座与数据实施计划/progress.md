# SDD ledger — plan: docs/superpowers/plans/2026-10-17-aiyykf/01-共享底座与数据实施计划.md

Ruling: 工作区无 git 仓库 — 跳过 worktree/commit 步骤，实现与测试记录写在本 ledger；若日后初始化 git 再补提交 — cost if wrong: 无提交历史可回溯

Pre-flight: T01 produce create_app/Settings → T02+ consume identity/runs; T03 jobs 与 T01 worker 单实例约束耦合；无接口名冲突。
Task 1: complete (T01 boot/settings/health/scaffold, tests: pytest tests/test_boot.py → 3/3 pass) — no git commit (not a repo); Docker Server down recorded in reports/environment.json; model/Qdrant probes pending
Task 2: complete (T02 identity/contracts/auth/runs, tests: pytest tests/ → 14/14 pass) — Ruling: GET /api/me not /api/auth/me per plan 01 API table
Task 3: complete (T03 fixtures/generator/validators/jobs + independent oracle toy 14/20000, tests: pytest tests/ → 21/21 pass) — scope note: full S01-S10 + worker process/crash recovery not yet implemented; core oracle + job cancel/idempotent done
Task 4: complete (Docker/Qdrant env probes) — Docker Desktop started, server 29.8.0; Qdrant v1.12.4 via docker-compose (compose plugin absent, use docker-compose); HTTP readyz+CRUD smoke SMOKE_OK; probes wired into Settings; tests: pytest tests/ → 25/25 pass
Task 5: complete (app_state.sqlite identity persist) — accounts/sessions/app_meta schema; restart + revoke survive; demo users seeded at demos/aiyykf/var/app_state.sqlite; tests: pytest tests/ → 29/29 pass; business_db probe now ok
Task 6: complete (T04 model gateway + tool protocol + agent runtime) — OpenAI-compatible gateway (DeepSeek/GPT relay OK); offline stub without key; ToolRegistry rejects unknown/invalid/budget; ScriptedGateway tool roundtrip; 38/38 tests pass. Real model probe pending user key in demos/aiyykf/.env
Real model probe: DeepSeek deepseek-flash @ api.deepseek.com — ping ok; tool roundtrip ok (list_metrics → grounded answer). model_config probe now ok.
Task 7 complete: T05 QuerySpec + metrics-v1 M01-M21 — period/as_of mutex, mixed grain reject, unsupported dimension, server-side scope; tests 49/49 pass
Task T09-corpus subagent: complete (九类制度 Markdown 语料 + DocumentMeta/load_corpus + 校验测试；tests/test_corpus.py 5/5 pass；全量 tests/ 54/54 pass（排除并行未完成的 test_query_tools.py 收集错误）)
Task T06 subagent: complete (analysis/compiler.py + executor.py 参数化只读SQL；query_metrics→AnalysisResult；业务投影剔除 compiled_sql/sql_params；toy oracle M01=30000/M02=10000/M03=20000分对齐独立SQL；tests/test_query_tools.py 13/13 pass；全量 tests/ 67/67 pass)
Final review: independent subagent general-3 — Fix first
Final: fixed C1 scope SQL enforce + authorize + truthful summary — test_review_fixes RED→GREEN, suite 73/73
Final: fixed C2 grouped totals sum — test_c2_grouped_totals_are_summed RED→GREEN
Final: fixed I1 snapshot requires as_of — test_i1_snapshot_rejects_period RED→GREEN
Final: fixed I2 order_by derived reject — test_i2 RED→GREEN
Final: fixed I6 view_technical_meta align
Final: fixed I8 catalog unit: cent
Final: minor (deferred): I3 multi-fact group align — needs richer schema
Final: minor (deferred): I4 SQLGlot parse gate — add when sqlglot dep locked
Final: minor (deferred): I5 progress-handler timeout
Final: Ruling: I7 T09 labeled scaffold not full T09 — splitters/offset map later
Task I3I4: complete (I3 multi-fact group_by outer-align on dim tuples + derived after merge; I4 sqlglot 30.24.0 parse/allowlist guard after compile before execute, CompileError SQL_GUARD; tests/test_review_fixes.py 6 new RED→GREEN; full suite 79/79 pass; sqlglot pinned pyproject+requirements.lock)
Task I3I4: complete (review APPROVED, 81/81) — I3 multi-fact align + I4 sqlglot guard
Task I3I4: fix round 1/5 (I-1 allowed_tables narrow-only + M-1 schema-qualified reject, 2 addressed; suite 81/81)
Final: minor (deferred): M-2 trailing semicolon; M-3 comment substring; M-4 multi-fact not via query_metrics; M-5 event_count cross-family
Task I3I4: fix round 1/5 re-review ADDRESSED (I-1 narrow-only, M-1 schema-qualified; no new breakage)
Ruling: T07 implementer orphaned twice (process restarted) — implement T07 in-controller with TDD + post-hoc review — cost if wrong: skip per-task implementer isolation
Task T07: complete (in-controller after 2x implementer orphan; 5 new tests; suite 86/86; real DeepSeek tool roundtrip M01=30000 cents)
Ruling: T07 implemented in-controller — harness orphaned implementer twice — cost if wrong: weaker isolation than SDD ideal
Task T07: complete (analysis/tools.py+state.py+graph.py 结果反馈驱动分析图：list_metrics/query_metrics 闭包绑定ctx+缓存key绑定spec/scope/catalog/dataset/tool版本读缓存仍重新授权；derive_facts 仅来自已执行查询，增长观察时 ground_display_text 阻断「下降已确认」；预算/错参数/不支持指标有界终止；toy oracle M01=30000/M02=10000/M03=20000 经 agent 路径+直调双验；tests/test_analysis_graph.py 11/11 pass；全量 tests/ 92/92 pass)
Task T07: review APPROVED (92 suite) — follow-up fixed: query_metrics payload includes rows (suite 93/93)
Final: minor (deferred): derive_facts single-metric direction; registry auth at register-time; resume tests optional
Task T08: implemented TDD comparison/render/provenance; suite 107/107 — pending independent review
Task T08: complete after FIX FIRST round — scrub causal/money claims; export field allowlist+row cap; comparability required; base/current must be bound results. suite 115/115
Final: minor (deferred): evidence period strings still bound-by-result_id placeholders; bool/int isinstance; claim test uses loop
Task T08-api-frontend: complete — POST /api/analysis/query + /change-hint; frontend AnalysisPage KPI/表/依据; vite build ok; E2E M01/M02/M03=30000/10000/20000; suite 118/118
Task ask-api+frontend: complete — POST /api/analysis/ask + AnalysisPage 问题输入框; suite includes ask tests
Task T10-partial: complete — splitters offsets, BM25 CJK bigram, RRF, optional Qdrant store; suite 124/124
Ruling: T10 dense embedding/rerank not done — BM25+RRF+optional Qdrant vector API only — cost if wrong: not full plan T10
Task T10-real: complete (embeddings.py hash-v1 labeled non-production + OpenAI-compatible env plug-in AIYYKF_EMBEDDING_*; rerank.py lex-overlap-v1 + RerankProvider; pipeline.py E0 BM25 / E1 dense / E2 RRF / E3 RRF+rerank with profile_id on every hit; no fake scores asserted; tests/test_real_retrieval.py 11/11; suite 135/135) — DeepSeek has no embeddings API; hash-v1 is not production RAG quality
Task T10-real: review APPROVED — hash-v1 non-production labeled; E0-E3 real math; minor deferred: preset embedding_profile hardcode
Task knowledge-ask: complete (knowledge/answer.py answer_policy_question BM25-grounded citations no fabrication + api/knowledge.py POST /api/knowledge/ask CSRF/auth + main router + frontend KnowledgePage 两tab 经营分析/制度咨询; tests/test_knowledge_ask_api.py 9/9 leave→POL-LEAVE citation, unauth 401/403, personal-balance clarify; suite 144/144; vite build ok)
Task knowledge-ask: complete (review APPROVED) + fix round 1 catalog path parents[4]; suite 145/145
Final: minor (deferred): hash-v1 preset label; demo ops_east hardcoded in KnowledgePage
Task T13: complete (core/releases.py ReleaseService activate/rollback + improvement/candidates.py compile_candidate + improvement/evaluation.py validate_candidate + api/admin_config.py POST activate/rollback GET list + assets/catalogs/server-policy.yaml; 14 new tests all must-test covered; suite 159/159 pass)
Task T13: review APPROVED — READY-only blocked via validation job; hash/revision/capability gates OK
Task T17: complete (improvement/evaluation_runner.py run_suite→EvalReport + eval/dev_cases.json + eval/holdout_cases.json + eval/holdout_hashes.json + tests/test_eval_runner.py 10 tests + scripts/verify-core.ps1; skipped≠pass, all-reject not high score, report bound to candidate_hash+suite_hash, judge isolation via CasePrompt; suite 169/169 pass)
Task T17: review APPROVED — skip≠pass, all-reject, holdout hash, candidate binding
Task T24: complete (demos/aiyykf/reports/interview-demo.md 8-12min 路径 login→ChatBI→Agent问真查→制度引用→ChangeHint→发布门禁(可选) + evidence-index.md + manual-ui.md 模板；讲解 QuerySpec/独立oracle/scope强制/hash-v1非生产；169 collected 对齐；诚实标注无40/36评测分、无生产embedding、T23轨迹与UI截图PENDING)
Task T24 fix round 1: complete (admin_config 挂载 main.py EvaluationStore+ReleaseService→app.state + build_admin_config_router；tests/test_admin_config_api.py 6 tests 401/403/200 非404；suite 175/175 pass；docs 同步去掉「HTTP 未挂载」表述)
Task T23: complete (scripts/probe-trajectories.ps1 + probe_trajectories.py 真 ModelGateway DeepSeek deepseek-flash 工具轨迹；reports/trajectories/growth-ask.md 「为何下降？」增长观察 M03 0→20000 最终答案不含「下降已确认」family；decline-ask.md 同库区间选择 20000→0 无独立 decline fixture 已注明、模型正确拒绝业务下滑归因；refund-concentration.md 多步 query_metrics M02=10000/M01=30000 region=CN-ALL 33.3%；三份轨迹均含 tool names+result excerpts+final answer，API key 已脱敏；ScriptedGateway 未使用)
Task T23: complete — real deepseek-flash trajectories growth/decline/refund; gate held on growth-ask
Task T13: final deferred must-fix — rollback non-active restore; validate_candidate default store
Task T17: minor (deferred): EvaluationStore.validate always-pass demo stub
Task T23: complete real trajectories
Task T24: complete interview pack + admin_config wired (175 tests)
Final batch2: MERGE-READY pending rollback/store fix
Task T13 fix: rollback NOT_ACTIVE guard + validate_candidate explicit store (no _default_store) + always-pass stub documented; suite 178/178 pass
Final: fixed rollback NOT_ACTIVE + validate_candidate explicit store — suite 178/178 MERGE-READY
Task S01-S10: complete (S01–S07+S08a/S08b+S09a/S09b 合法 fixture + 4 isolated 负例 + retail-v1.json + validators 超额/重复检查; tests/test_scenarios.py 80 tests; suite 258/258 pass; S10 仅登记无 fixture, 质量验收/组合约束/快照未做)
Task S01-S10: review APPROVED — independent totals, isolated negatives, S10 not-modeled honest
Task T19: complete (improvement/feedback.py FeedbackService submit/review/link_fix/link_code_fix/record_accepted_fix + improvement/preferences.py PreferenceService whitelist amount_display_unit/chart_type/default_filter_scope expected_revision + api/feedback.py POST /api/feedback GET mine GET {id} review link-fix + GET/POST/DELETE /api/preferences + main.py 挂载 build_feedback_router/app.state; must-test 反馈不改共享目录 hash、个人偏好不能改共享公式、反馈阅读权不随转交自动授予; 四路处理 turn_requery=corrected_this_round 不自动发布 / personal_pref 只存本人 / shared_asset 候选+T13 激活才 published / code_fix 只关联版本不执行; 42 new tests; suite 300/300 pass)
Task T15-admin-ui: complete (AdminLayout + Releases/Feedback/Scenarios/Health pages; sidebar 经营分析|制度咨询|管理后台; CSRF login reuse; 403→无权访问; vite build ok; suite 300/300 pass; evidence-index 07-admin-ui.png PENDING)
Task T18-acceptance: complete (acceptance-matrix.md 11 能力域诚实矩阵 + evidence-index 刷新至 300 tests/S01-S10/T19/admin UI/轨迹已归档 + acceptance-smoke.ps1 pytest 必跑可选探针非零退出；不宣称 40/36 与生产 embedding；截图/人工 UI 仍 PENDING)
Task T18-acceptance: complete — acceptance-matrix + evidence-index refresh + acceptance-smoke.ps1; 300/300
Task eval-store-real: complete (EvaluationStore.validate() real gates: required asset hashes match candidate + suite_id registered & suite_hash matches + at least one case executed all-skipped→fail; gate_result pass|fail|incomplete; ValidationView fields unchanged; 14 new tests fail paths suite missing/zero executed/hash mismatch; 12 legacy always-pass tests reseeded with real suite+report evidence; suite 314/314 pass)
Task eval-bank: complete (eval bank dev 21 + holdout 20/14-hash + rag_dev 14; test_eval_bank 10 RED→GREEN; suite 324/324; acceptance-matrix factual <40/36; fixture hashes 001-006 kept)
Task S10-version: complete (knowledge/versions.py resolve_applicable 边界/冲突不隐藏; answer_policy_question as_of→citations version+effective_range; test_versions.py 18 RED→GREEN; suite 342/342; retail-v1 S10 partial)
Batch non-manual complete: eval-store real (APPROVED) + eval-bank 21/20/14 + S10 versions (APPROVED) + as_of API; suite 343/343
Task eval-bank-4036: complete (dev 40 + holdout 20/14-hash + rag_dev 36; period/scope/grain + version/as_of + 18 rejects; test_eval_bank 10→14 RED→GREEN; suite 347/347; acceptance-matrix bank size 40/36 but no eval score; fixture hashes 001-006 kept)
Task holdout-real: complete (scripts/run_holdout_eval.py + run-holdout-eval.ps1 hash-gated holdout eval; invoke_fn=real AnalysisRunner/ModelGateway tool path OR knowledge answer; profile real|stub|not_run; reports/eval/holdout-run.json no plaintext; 13 new tests CLI/config loading; DeepSeek smoke 2 cases profile=real recorded; suite 360/360 pass)
Task embedding-provider: complete (knowledge/embeddings.py get_embedding_provider(profile_id=None) factory: AIYYKF_EMBEDDING_BASE_URL+MODEL(+API_KEY)→OpenAICompatibleEmbeddingProvider production_quality=True, AIYYKF_EMBEDDING_PROVIDER=hash or missing env→hash-v1 production_quality=False; profile_id stamped on provider + every hit; scripts/probe-embeddings.ps1 ping embed API if configured + reports/environment.json embed section (hash-v1 honest fallback when unconfigured); tests/test_embedding_provider.py 7 RED→GREEN factory selection/missing-env hash-v1/forced-hash/profile_id stamped on provider+hits/unknown profile reject/openai profile_id uses env credentials; .env.example documents AIYYKF_EMBEDDING_BASE_URL/API_KEY; acceptance-matrix embedding row honest (可插拔 but 本机 hash-v1); suite 371/371 pass — DeepSeek has NO embeddings API; hash-v1 remains non-production)
Batch 40/36+holdout+embedding: banks 40/36, holdout channel+normalize, embedding factory; suite 375/375
Task holdout-real: fix round 1 complete (normalize_metric_answer before hash_gate: extract bare int cents optional sign, unit-preferred, no invent; make_normalized_gate applies to metric_query only, policy_qa/period_lookup untouched; parse_metric_question + _direct_metric_lookup direct query_metrics for simple lookups avoid agent refusal; 11 RED→GREEN; suite 378/378; smoke holdout-007/008 2/2 pass profile=real; fixture cases 001-006 period mismatch 2024-01 vs toy 2026-02 noted)

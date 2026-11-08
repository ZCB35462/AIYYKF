# 验收矩阵 — AIYYKF 交付诚实验收（T18-acceptance）

> 原则：**能自动的写清怎么复跑；不能自动的写清谁来验；没做的写清缺口。**  
> 测试基线：**1073/1073 passed**（2026-11-08 实跑，237.43s；基线 **589**（T31，实跑 `589 passed in 84.67s`）+ T44 新增 25 + T40 新增 35 + T41 新增 18 + T42 新增 23 + T42b 新增 20 + T43 新增 19 + T32 新增 41 + T33 新增 15 + T42 后端 +5 + T42b 后端 +3 + T45 新增 3 + T35 新增 11 + T37 新增 4 + T50 新增 34 + T51 新增 23 + T52 新增 8 + T53 新增 24 + T54 新增 28 + T55 新增 31 + T36 新增 20 + T34 新增 61 + T53 复核 新增 2 + **分层加工门禁 7 + 线程安全 4 + 摘要恒为合法 JSON 15 + API 层摘要 JSON 契约 5**）。  
> **干净环境复现**：仅用 `backend/requirements.lock` 新建 venv 安装后全量 **575 passed**（2026-11-08 实测，83.1s）——证明 CI 不是靠开发机热环境蒙对的。  
> 历史基线：300→314→324→343→347→360→367→412→427→430（2026-10-24 收尾轮）→**548**（2026-11-07）→**589**（2026-11-08，T31）→**614**（T44）→**979**（T36 后）→**1042**（T53 复核后）→**1068**（2026-11-08，分层门禁 + 线程安全 + 摘要 JSON 化）→**1073**（2026-11-08，补 API 层摘要 JSON 契约 5 个）→**1099**（2026-11-08，A8 策略文件变成真控件，+26）→**1485**（2026-11-08，A9 补齐计划点名的 11 个测试文件 + 8 个按实际模块名补的，共 +386，289.74s 实跑）→**1486**（2026-11-08，A13 运行层数字接地闸门，365.13s 实跑）→**1505**（2026-11-08，A14 偏好开关竞态 + A15 截断闸门 + A10 worker，+19，272.13s 实跑）。  
> **分解式逐条实测核过**（2026-11-08）：每个增量 = 该提交前后 `pytest --collect-only` 实测数之差；`589` 与 `614` 均由 `pytest -q` 全量实跑确认，不是推算。  
> 关联：`evidence-index.md`（证据路径索引）、`manual-ui.md`（人工勾选模板）、`interview-demo.md`（演示路径）。

## 状态图例

| 记号 | 含义 |
|------|------|
| ✅ | 有可复跑证据，本次按证据记通过 |
| ⚠️ | 部分覆盖 / 仅 fixture / 仅模板，**不得当成全量通过** |
| ❌ | 明确未做或未达标 |
| 未验 | 人工项：模板存在，尚未实操勾选 |
| n/a | 该域无「真模型」或「人工」验收形态 |

## 总览矩阵

| 能力域 | 自动化 | 人工 | 真模型 | 证据路径 | 已知缺口 |
|--------|--------|------|--------|----------|----------|
| env 环境与运行时 | ✅ 探针落盘 + `check-environment`；health 端点有测试 | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §1，⚠️1.1 未重跑脚本/1.6 模板数字过时；本人待做） | ✅ `model_probe` DeepSeek tool roundtrip | `reports/environment.json`；`scripts/probe-environment.ps1`；`scripts/probe-embeddings.ps1` | Qdrant/Docker 依赖本机服务；人工健康页未签 |
| ChatBI 结构化查询 | ✅ QuerySpec/编译/独立 oracle/API；M01/M02/M03=**30000/10000/20000** 分 | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §3 全过 ✅；本人待做） | ✅ dev 40 题 **40/40=1.0**、holdout 20 题 **20/20=1.0**（2026-10-23 `find_metric_periods` 反向查值工具修复 holdout-002 后；修复前 19/20 与题库修订前 27/40、12/20 并列保留，旧报告 `holdout-run-pre-reverse-tool-2026-10-23.json`） | `backend/tests/test_query_spec.py`、`test_oracle.py`、`test_query_tools.py`、`test_analysis_api.py`；`eval/dev_cases.json`（40） | holdout-002（反向期间查询）已修复：专用工具 `find_metric_periods`（按月扫描、每调用重鉴权，+5 tests），真模型一次调用即答 2026-02 |
| Agent 分析图 / 问真查 | ✅ 工具闭包、缓存重授权、增长护栏、有界终止；**反向查值工具 find_metric_periods（2026-10-23，+5 tests，真模型一次调用答对期间反查）**；**2026-10-23 签核后修复**：`/ask` tool_summaries 死分支(D-01)+`use_real_model` 死参数(D-02)，+3 回归测试，实机复验工具事件可见、显式 stub 生效 | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §4：4.3/4.5 ✅、4.4 ⚠️；4.1/4.2 签核时 ❌(D-01) → **签核后已修复并实机复验**；本人待做） | ✅ 三份真 DeepSeek 轨迹（工具名+摘录+最终答案） | `tests/test_analysis_graph.py`；`reports/trajectories/`；`scripts/probe-trajectories.ps1` | decline-ask 无独立 decline fixture（轨迹内已注明）；轨迹不覆盖知识/ChangeHint |
| RAG 制度问答 | ✅ 语料加载、引用、scope、E0–E3 profile 标签；embedding 工厂选择/回落测试；**管理后台可配置 embedding+模型密钥（2026-10-24，E0↔E2 热切换实机验证）**；**结构化办理方案（2026-10-23 P3）：`/api/knowledge/procedure` 检索一次+模型抽取 steps/materials+程序侧引用校验（越界即弃、解析失败回退摘录），stub 不伪装抽取（8 tests + 真模型实机 structured 验证）****；无答案拒答门控 D-03（2026-10-23）：问题主题二元词组覆盖率/命中数校准门（范围内 0.43–1.00 vs 范围外 0.00–0.14，阈值 0.3 或命中≥2），超范围问题 mode=no_answer 空引用不硬凑（+7 tests，实机验证）** | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §5：5.1/5.2/5.4/5.5/5.6/5.7 ✅、5.3 ❌(D-03 无「未检索到」分支，未修)；本人待做） | ✅ rag 36 题真模型全量对比（门控后 2026-10-23 终版）：**E0-bm25 36/36=1.0**（`rag-run-e0-gate.json`）；**E2-rrf/bge-m3 35/36=0.972**（`rag-run-e2-bge-m3.json`，本地 Ollama，dim=1024）；embedding 实测 `openai-compatible/bge-m3`（production，2026-10-23 探针）⚠️ **当前 `.env` 的 embedding 配置为空 → 回落 `hash-v1`（128 维，非生产）** | `tests/test_corpus.py`、`test_knowledge_ask_api.py`、`test_real_retrieval.py`、`test_embedding_provider.py`、`test_e2_retrieval_switch.py`；`assets/reviewed-corpus/`；`eval/rag_dev_cases.json`（36）；`reports/environment.json` embed 节 | 门控后重跑（2026-10-23）**E0 36/36**（`rag-run-e0-gate.json`）/ **E2 35/36**（`rag-run-e2-bge-m3.json`，唯一失败仍为 rag-dev-009「退回的商品放哪里」；门控前 E2 35/36 并列存档）：RRF 融合把词面精确命中的 POL-WH-006 挤出引用窗——小语料上混合检索 vs 纯 BM25 的真实代价，两轮成绩并列记录不择优 |
| **RAG 质量闭环（T50-T56）** | ✅ **检索层 6 指标**（hit/recall/mrr/ndcg/碎片率/引用精确率）+ 36 条块级标注评测集（42 gold chunk）；**5 档切片策略配置化**（S0/S1/S2/S3/S4）+ 13 点网格扫描 + 10 条标题路径探针；**29 点召回排序网格**；**知识库体检三维 13 指标**（语料/切片/索引）+ 接进问答门禁（503 KNOWLEDGE_HEALTH_FAILED）；**反馈 → 候选评测集 → 人工标金标 → 转正回归**闭环 + **检索配置切换回归门禁**（逐条用例对比） | ⚠️ 人工项未做：体检报告页前端未建、候选集人工确认流程未实操 | n/a（离线评测，不依赖真模型） | `tests/test_retrieval_metrics.py`(25)、`test_retrieval_eval.py`(9)、`test_chunking_strategies.py`(23)、`test_chunk_tuner.py`(8)、`test_retrieval_tuner.py`(26)、`test_knowledge_health.py`(17)、`test_knowledge_health_gate.py`(6)、`test_vector_index_health.py`(5)、`test_feedback_to_eval.py`(20)、`test_retrieval_switch.py`(11)；`reports/rag-*.md`、`reports/knowledge-health-baseline.md`；`docs/rag-capability-map.md` | **本轮抓到四个静默 bug**：① 向量索引点数 33≠52（旧点不清理 + 点 ID 用带进程盐的 `hash()` + 维度不匹配被静默吞掉）；② `hybrid_retrieve` E0 模式丢弃 k1/b/tokenizer —— **T53「参数无差别」结论是假象**；③ 拒答未区分「没检索到」与「相关性不足」；④ **2026-11-08 复核再抓两个**：`param_fingerprint` 漏 `mode`/`fusion_weights`（E0 与 E2-rrf/k=60 指纹相同、4 个加权融合权重指纹全同）、网格 31 点里有 3 行与其它行配置完全相同（已去重，**31→29**） |
| **T36 工具面补齐与旧账清理** | ✅ `compare_periods`（两期口径版本不同 → 不给差值，给 DriftWarning + 三条出路；基期为 0 → ratio 为 null）；`get_records`（`record_refs` 真填充，越权字段**根本不进 SELECT**）；MCP 补 `find_metric_periods` + **两份清单一致性测试** | n/a（全部可自动复跑） | n/a | `analysis/compare.py`；`analysis/compiler.py` `compile_record_ref_query`；`tests/test_compare_periods.py`(15)、`test_mcp_surface.py`(5)；`reports/tool-surface-t36.md` | ⚠️ 无前端下钻面板；⚠️「退款改按支付期归属后下钻明细与总数一致」这条端到端场景**还没测**（只验证了期间列选对这个结构事实） |
| **T34 口径变更治理** | ✅ 口径变更 = candidate（含 change_log diff）→ 评测 → 有权者激活 → 可回滚；**change_log 五字段缺一即拒**（major 还需 migration_note）；**反馈产出候选口径变更**（解除 T19「永不改目录」死限制）；**目录 hash 跟随版本链**（不再构造时冻结） | n/a（全部可自动复跑） | ✅ 两条真模型轨迹（`caliber-drift` 跨版本同比拒绝给差值 / `caliber-ambiguity` 显式声明期间而非静默假设） | `analysis/caliber_governance.py`；`improvement/feedback.py::propose_caliber_change`；`tests/test_caliber_release.py`(22)、`test_caliber_drift_golden.py`(13)、`test_feedback_caliber_candidate.py`(6)、`test_caliber_gate.py`(7)；`tests/oracles/caliber_drift.py`（独立 oracle，**不 import 编译器**）；`reports/caliber-demo-script.md`；`reports/trajectories/caliber-*.md` | ✅ **口径质量门禁已内建**（`eval_suites.run_caliber_gate` 四项检查，激活服务自己跑，调用方传 `passed=True` 也绕不过）；⚠️ 无前端「口径治理」页面；✅ `excludes` 有**可执行的结构化条款**（`caliber.excludes_rules` → DWS/ADS 的 WHERE），
专项 fixture `retail-excludes-v1` 实测「排除前后两个数」；
⚠️ 但「未支付订单」这类**没有对应事件**的排除项仍是声明性文本；⚠️ 只有 M02/M03 有版本链，其余 19 个指标仍单版本 |
| ChangeHint 对比提示 | ✅ 阈值、可比性、导出白名单、业务投影剔除 SQL | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §6 全过 ✅；本人待做） | ⚠️ 无专门真模型 ChangeHint 轨迹 | `tests/test_comparison.py`、`test_t08_review_fixes.py`、`test_analysis_api.py` | 端到端真模型变更解读未归档 |
| release gate 发布门禁 | ✅ 服务层 activate/rollback/validation + HTTP 401/403/200；**启动时从 `reports/eval/*.json` 装载真实评测证据（2026-10-24）**：全过套件可激活、失败/全跳过不放行、重启稳定 | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §8：8.1–8.4 ✅、8.5–8.8 ⚠️(服务层测试覆盖)；本人待做） | n/a | `core/releases.py`；`api/admin_config.py`；`improvement/evaluation.py::load_eval_evidence`；`tests/test_release.py`、`test_admin_config_api.py`、`test_correction_release.py`、`test_eval_evidence_boot.py` | 原矩阵「always-pass 演示桩」表述不准：validate() 一直有三道真门禁，缺的是运行时证据落账；现已闭环 |
| feedback 反馈/偏好/共享修复 | ✅ T19 四路处理 + 偏好白名单 + 修复证据四元组；**复核人工作台（2026-10-23 P4）：GET /api/feedback/reviews（review_feedback 能力门禁，+2 tests，权限矩阵实机验证 reviewer 200/admin 403/ops 403）+ 前端复核列表/就地评审/身份切换** | ✅ 代理实机走查（提交→复核全链路含状态推进；截图 14） | n/a | `improvement/feedback.py`、`preferences.py`；`api/feedback.py`；`tests/test_feedback.py`（25）、`test_preferences.py`（11）、`test_correction_release.py`（6） | 人工闭环（转交/采纳）未签；场景记录在 T19 report 非真模型评测 |
| scenarios 业务场景 | ✅ S01–S07+S08a/b+S09a/b fixture + 4 负例；`test_scenarios.py` 80 tests | n/a | n/a | `data/generator.py`；`assets/scenario-configs/retail-v1.json`；`tests/test_scenarios.py` | **质量验收/组合约束/快照未做**；**S10 仅登记无 fixture**；business-story 规模库未做 |
| admin UI 管理后台 | ⚠️ 无组件/E2E 自动化，但纯函数层有 vitest（markdown/chartSpec/conversations/feedbackMeta **20 tests**，2026-10-23）；**多会话工作台（会话按首问自动命名、localStorage 持久化、历史回填）与反馈复核对比视图（状态时间线+原始vs复核对照+accepted_fix 修复前后对照）已上线**；**知识页三栏化（左咨询上下文含材料核对进度/中问答与办理方案/右原文依据+检索片段折叠，P4）与管理后台演示身份切换（管理员/复核员）**；`tsc -b && vite build` ✅；ChangeHint 卡片已接通；非法 QuerySpec 400 修复；**UI 收敛 P1+P2（2026-10-23，用户批准）**：ECharts 真渲染替换 JSON 倾倒、MarkdownText 消除片段语法残留、Badge 状态徽章、Agent tool_summaries 前端渲染（D-01 后半）、分析页三栏工作台（左上下文/历史回填、中查询+对话、右 KPI/图表/明细看板，<1200px 塌单列，1280/1440 无溢出） | 截图 **10/10 + 1**（01-07 + 08-knowledge-markdown/08a-analysis-p1/09-analysis-workbench，2026-10-23 新增 3 张）；**代理签核 2026-10-23 完成**（`manual-ui-2026-10-23.md`：有条件通过；D-01/D-02 已修；D-07 样式层已收敛 5/10→7.5/10，剩余 polish 项见附录 A 后记）；本人实操签核待做 | n/a | `frontend/src/features/`；`frontend/src/app/{Badge,MarkdownText,ChartCard}.tsx`、`markdown.ts`、`chartSpec.ts`；`frontend/dist/` | 仍差效果图的功能区块（制度页结构化输出、反馈复核对比、会话列表）=范围差距，P3 另立计划；KPI 数字层级/图例/空态为已知 polish 项；本人实操未做 |
| eval 评测 runner | ✅ skip≠pass、全拒不高分、hash 绑定、judge 隔离；题库 schema/hash/无明文测试；`--suite {holdout,dev,rag}` 三套可跑 | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §9 全过 ✅；`interview-demo.md` 陈旧表述同日订正)；本人待做） | ✅ 三套真模型全量（2026-10-24 修订+评审修复后）：dev **40/40**、rag E0 **36/36**（E2 bge-m3 35/36 并列）、holdout **19/20**；报告含 embedding_profile + provenance + policy_gate 标签（总分须拆读：如 holdout 19=直查8+模型1+检索5+harness6） | `improvement/evaluation_runner.py`；`eval/dev_cases.json`（40）、`holdout_cases.json`（20）+`holdout_hashes.json`（14 hash）、`rag_dev_cases.json`（36）；`tests/test_eval_runner.py`、`test_eval_bank.py`；`scripts/run_holdout_eval.py` | holdout hash=防篡改证据**非保密**（答案空间可求逆，见 revisions.md §F）；报告带 provenance/policy_gate 标注，总分须拆读；holdout-002 失败=Agent 反向查询预算耗尽（已知缺口） |
| trajectories 真模型轨迹 | ✅ `probe_trajectories.py` 检查项全过（run-summary **4/4** ok） | 代理已验 2026-10-23（`manual-ui-2026-10-23.md` §4.5 引用核验 ✅；逐篇人工阅读仍归本人） | ✅ growth / decline / refund / **change-hint（程序化规则出事实+真模型解读）** 四份，DeepSeek deepseek-flash，非 ScriptedGateway | `reports/trajectories/*.md`、`run-summary.json` | 仅分析域问句；decline 为期间选择式（无独立 fixture，轨迹内注明）；API key 已脱敏但仍属演示数据 |
| **perf 性能与成本基线** | ✅ 分段埋点（model/TTFB/SQL 编译/SQL 执行）+ usage 归一化 + JSONL sink，**41 tests**（埋点 27 + 渲染 14） | n/a（全部可自动复跑） | ✅ **N=20 真实模型实测**（`deepseek-flash`（provider=openai-compatible，地址 `https://api.deepseek.com`），20/20 completed，**2026-11-08 摘要压缩改造后重测**）；端到端 p50 **9909 ms** / p95 **27128 ms**，TTFB p50 **1292 ms**，SQL 编译 p50 0.06 ms，SQL 执行 p50 1.27 ms；token 均值 prompt 11878 / completion 1157 / total 13035 | `backend/src/aiyykf/core/metrics.py`；`scripts/perf_baseline.py`、`scripts/perf_report.py`；`reports/performance-baseline.md`；`reports/eval/perf-baseline.json`；`tests/test_t31_metrics.py`、`tests/test_t31_perf_report.py` | 单机单进程、无并发压测、无 QPS 宣称；数据集仅 233+5 条演示级；未接价格表故只报 token 不报金额；**本轮数据集 sha256 = `625252b5…`（seed 2），与上一版文档的 `5ed246d2…`（seed 42）不是同一份**，两轮数字不可直接比较；**摘要压缩改造的 A/B 实测（同数据集同模型，仅切换摘要实现）：旧 2000 字符截断 prompt 13091 / total 14343，新值层压缩 prompt 11878 / total 13035 —— 截断不是省 token，而是逼模型多跑一轮**；重跑一致性见报告 §5.1 |
| **T44 交付形态（Docker + 一键演示）** | ✅ 后端/前端双 Dockerfile + nginx 反代 + compose 三服务（healthy 依赖顺序）| n/a（全部可自动复跑） | ✅ **本机实跑 `scripts/demo-one-command.sh` exit 0**：三容器 healthy → 两个账号分别登录 → 造数 → 激活 → 真模型答出 **53,050 元**（= 2026-02 CN-EAST 5,305,000 分，与数据集事实一致）；无密钥时打印 `[!] stub` 提示，不谎称成功 | `backend/Dockerfile`、`frontend/Dockerfile`、`frontend/nginx.conf`、`infra/compose.yaml`、`scripts/demo-one-command.sh`、`scripts/print_demo_answer.py`、`backend/src/aiyykf/core/assets.py`；`tests/test_t44_assets.py`(9)、`test_t44_docker_wiring.py`(16) | 镜像用 `nginx:1.27-bookworm`（本机无 alpine 缓存）；host 端口可配（5173 被本地 vite 占用时需 `AIYYKF_FRONTEND_PORT`）；**未在全新 Windows 机器/干净 Linux CI 上从零拉镜像实测**（本机有镜像缓存）；T44 修掉的 3 个真实缺陷见 09 计划 §T44 |
| **T40 四层数仓分层落地** | ✅ `schema.sql` 新增 ods_/dwd_/dws_/ads_ 四层表 + 统一 `business_date` 分区键 + 16 个分层索引；新建 `data/transform.py` 分层加工链；`generator.py` 改为分层造数 | n/a（全部可自动复跑） | ✅ **口径已从代码搬进数据**：编译器生成的 SQL 只出现 `ads_cash_metric` / `ads_inventory_metric`，不再出现 `ods_`/`dwd_`（有测试硬断言）；ADS == DWD 重算 == DWS 预聚合 == 原始事实表，四路分毫不差；换退款归属期口径重算后 DWD 233 行 / ODS 233 行纹丝不动 | `backend/src/aiyykf/data/schema.sql`、`data/transform.py`（新建）、`data/generator.py`；`analysis/compiler.py`（编译目标改 ADS）、`analysis/executor.py`（按层执行+降级留痕）、`analysis/sql_guard.py`（白名单放行 ads_/dwd_）；`tests/test_warehouse_layers.py`(17)、`tests/test_caliber_consistency.py`(18) | 快照类指标（M14/M15）是"截至某时点余额"而非期间聚合，ADS 无对应物，**仍走 DWD 明细**；老数据集（toy-v1 / S01–S10）无 ads_ 表时回落明细表并留 warning（`limitations` 里明说"非标准口径路径"）；ADS 口径版本目前只有 `caliber-v1` 一版，版本链待 T32；**目录口径与实现曾分叉**（M08/M09/M12/M20/M21 写"事件数量"但实现是 `SUM(qty)`），已改口径文字 + 加测试防再分叉 |
| **T41 指标口径卡 + 主题域 + 归口** | ✅ 21 个指标各加一张口径卡（主题域/归口/审批人/业务定义/纳入排除/单位/粒度/去重规则/血缘/上游/刷新）；`MetricDef` 加字段全部带默认值（旧 YAML 兼容）；`MetricCatalog` 加 `domains()` / `domain_owners()`；新增 `GET /api/analysis/semantic/domains` | n/a（全部可自动复跑） | ✅ **口径卡 21/21 完整**（`has_full_card` 全 True）；5 个主题域各带归口 + 审批人；**域级归口显式声明 `domain_gov`** —— 从指标推导会让售后域显示成履约组的归口（兼属域 M11/M12）；血缘链终点 100% 是 `ads_` 表（T40 分层收口在目录层被断言）；旧格式 YAML 仍能加载 | `assets/catalogs/metrics-v1.yaml`（+517 行纯新增）；`backend/src/aiyykf/analysis/catalog.py`（`CaliberCard`/`Lineage`/`MetricDef`/`MetricCatalog`）；`backend/src/aiyykf/api/analysis.py`（新端点 + `/semantic` 带 domains）；`tests/test_metric_cards.py`(18) | **前端主题域导航未做**（`AnalysisPage.tsx` 先选业务域再问数的交互）—— 后端契约已实，前端与 T33 答案卡一起做；口径版本链（谁定的、何时生效、变了为什么）待 T32 挂载 |
| **T42 数据标准与质量规则库** | ✅ 新建 `assets/standards/data-standards-v1.yaml`（数据标准 7 条 STD-xxx + 质量规则 12 条 QR-xxx，每条带 category/severity/expression/rationale/on_fail）；新建 `backend/src/aiyykf/data/quality.py`（`QualityRule`/`DataStandard`/`QualityRuleLibrary`/`load_quality_rules`/`severity_weight`）；改写 `backend/src/aiyykf/data/validators.py` 为规则驱动（`RuleFinding`/`QualityReport.findings`/`by_code`/`severity_counts`/`blocking_codes`/`score`）；改 `backend/src/aiyykf/api/admin_datasets.py`（报告按规则编号分组 + 激活拒绝带 `blocking_codes`/`blocking_rules`） | n/a（全部可自动复跑） | ✅ 规则库 12 条规则元数据齐全且编号唯一；**6 条既有不变量全部保留**（QR-REF-001/QR-AMT-002/QR-DUP-003/QR-DUP-004/QR-TRF-006 各自注入违规并断言命中）；激活门禁实测：违反 QR-REF-001 → 400 `VALIDATION_FAILED` + `blocking_codes` + `rationale`；干净数据集质量分 **99**（1 条 info 级观察项），违规后质量分 **70**；报告含分级统计与总分 | `assets/standards/data-standards-v1.yaml`（新建 202 行）；`backend/src/aiyykf/data/quality.py`（新建 167 行）；`backend/src/aiyykf/backend/src/aiyykf/data/validators.py`（+462/-82）；`backend/src/aiyykf/api/admin_datasets.py`（+65）；`tests/test_quality_rules.py`（新建 23） | 前端质量报告页未改（`frontend/src/features/admin/` 展示规则编号/级别/rationale）—— 后端契约已实，前端留到与 T54 体检门禁一起做；QR-TRF-006 曾被误降级为 warning，已改回 blocker 并加回归测试守住（规则分级不能改变既有门禁语义） |
| **T42b 数据模型对外供给（数据产品卡）** | ✅ 新建 `assets/catalogs/data-products-v1.yaml`（4 张卡：dp-payment-daily / dp-supply-purchase / dp-fulfillment / dp-inventory-stock，每张带 domain/layer/serving_table/grain/metrics/contract(freshness+quality_gate+caliber_version+access+unit)/consumers/sla）；新建 `backend/src/aiyykf/core/data_products.py`（`DataProduct`/`DataProductContract`/`DataProductRegistry`/`ContractViolation`/`load_data_products`）；`api/analysis.py` 加 `/semantic/products` + `/semantic/products/{id}` 且 `/query` 响应挂 `data_products`；`api/mcp.py` 加 `list_data_products` 工具 | n/a（全部可自动复跑） | ✅ **悬空引用即拒**（引用不存在的指标 M99 → 抛 `ContractViolation`；引用不存在的 QR-NOT-EXIST → 抛 `ContractViolation`，两条独立用例）；21 个指标 **100% 被数据产品覆盖**；MCP 返回的数据产品 id 集合与 `/semantic/products` **完全一致**；`/query` 响应实测带出 `caliber_version` + `quality_gate` + `freshness`；跨消费者口径版本一致性通过 | `assets/catalogs/data-products-v1.yaml`（新建 125 行）；`backend/src/aiyykf/core/data_products.py`（新建 222 行）；`backend/src/aiyykf/api/analysis.py`（+83）；`backend/src/aiyykf/api/mcp.py`（+53）；`tests/test_data_products.py`（新建 20）；`tests/test_oss_adopted.py`（MCP 工具集断言 +1） | 前端答案卡展示数据产品元信息未做（与 T33 可解释性答案卡一起做）；口径版本链（`caliber_version` 现为固定 `1.0.0`）待 T32 挂载版本链；修掉一个隐蔽 bug：MCP 分支内重复 `import load_catalog` 造成局部变量遮蔽，`list_metrics` 报未绑定 |
| **T43 交付追溯链（需求→口径→查询→验收）** | ✅ 新建 `assets/requirements/reqs-v1.yaml`（7 张需求单，每张带 title/domain/requester/owner/metrics/acceptance(可勾选验收项+证据)/status）；新建 `backend/src/aiyykf/core/requirements.py`（`Requirement`/`AcceptanceItem`/`RequirementRegistry`/`RequirementViolation`/`load_requirements`/`trace`/`coverage`/`verification_summary`）；`api/analysis.py` 加 `/semantic/requirements` + `/semantic/requirements/{id}` 且 `/query` 响应挂 `requirements` | n/a（全部可自动复跑） | ✅ 需求单可加载（7 张逐条字段校验）；**查询可追溯到需求**（查 M01/M04 → 命中 REQ-001；`/query` 响应实测带出 `requirements`）；**验收视图能列出已验证/待验证**（`acceptance_verified` 与 `acceptance_pending` 都 > 0）；悬空引用即拒（引用 M99 → 抛 `RequirementViolation`）；覆盖率区分全用/部分用（只用 M11 命中 REQ-005 但 `fully_covered=False`，coverage 1/2）；"已验证"必须有证据（逐条断言） | `assets/requirements/reqs-v1.yaml`（新建 157 行）；`backend/src/aiyykf/core/requirements.py`（新建 261 行）；`backend/src/aiyykf/api/analysis.py`（+74）；`tests/test_requirements_trace.py`（新建 19） | 前端需求/验收视图未做（`RequirementsPage.tsx`）—— 与 T33 答案卡一起做；**REQ-002 的 AC-002-3「每个数能说清按哪一版口径算的」刻意标 `pending`**，待 T32 口径版本链落地后回填 |
| **T32 指标口径版本链（口径是业务决策）** | ✅ 新建 `analysis/caliber.py`（`MetricVersion`/`CaliberChange`/`CaliberError`/`CaliberOverlap`/`CaliberNotYetEffective`/`resolve_version`）；新建 `analysis/drift.py`（`check_drift`/`DriftWarning`/`DriftOption`）；`analysis/catalog.py` 加 `MetricDef.versions` + `MetricCatalog.version_at()` + 旧 YAML 自动包装；`assets/catalogs/metrics-v1.yaml` 给 M02/M03 建版本链（变更点 2026-02-01）；`data/transform.py` 把 `caliber_version` 从全局占位符改成**该指标该日期实际生效的那一版** + `caliber_rules_from_catalog()`；`analysis/state.py`+`tools.py` 的 `cache_key` 绑定 `metric_versions`；`analysis/query_spec.py` 加 `ValidatedSpec.metric_versions`；`analysis/comparison.py` 加 `Comparability` 第 6 门 `same_metric_version`；`api/analysis.py` 加 `/semantic/versions` + `/caliber/drift-check` 且 `/query` 响应带 `metric_versions`；`api/mcp.py` 加 `list_caliber_versions`；`core/data_products.py` 校验卡片的 `caliber_version` | n/a（全部可自动复跑） | ✅ **as-of 命中正确版本**（M02 2026-01-15→1.0.0 / 2026-02-15→2.0.0）；**区间重叠报 CALIBER_OVERLAP 且冲突全量返回**（conflicts 长度 2）；**旧 YAML 兼容**（无 versions 段 → 单版本 1.0.0）；**change_log 缺 approved_by 加载即拒**；**跨版本对比返回 DriftWarning 而非两个裸数字**（`drift=True`/`comparable=False` + 三选一 recompute_new/recompute_old/annotate）；**越界拒绝**（CALIBER_NOT_YET_EFFECTIVE）；**缓存失效**（同 spec 下 1.0.0 vs 2.0.0 键值不同）；**ADS 层物理携带两版**（M02：2026-01 的 116 行 1.0.0 / 2026-02 的 100 行 2.0.0，边界与变更点严格对齐，无交叉无空洞） | `analysis/caliber.py`（新建 225 行）；`analysis/drift.py`（新建 146 行）；`analysis/catalog.py`（+80）；`assets/catalogs/metrics-v1.yaml`（+96）；`data/transform.py`（+168）；`analysis/state.py`（+13）；`analysis/tools.py`（+44）；`analysis/query_spec.py`（+45）；`analysis/comparison.py`（+16）；`api/analysis.py`（+172）；`api/mcp.py`（+57）；`core/data_products.py`（+8）；`data/generator.py`（±6）；`tests/test_caliber_versions.py`（新建 41）；`tests/test_oss_adopted.py`（MCP 工具集 +1）；`tests/test_warehouse_layers.py`（旧 `caliber-v1` 断言改为真实 semver + 新增边界断言） | **excludes 结构化条款 → 参数化 WHERE 注入未做** —— excludes 仍是口径卡的文本描述，不是可执行约束，面试时不能说「excludes 已落到 SQL 里」；前端答案卡展示口径版本未做（与 T33 一起做） |
## 分域摘要
| **T33 可解释性答案卡（口径不是模型写的）** | ✅ 新建 `analysis/citation.py`（`build_caliber_citations()` 从指标目录投影口径，版本按查询期间解析）；`core/contracts.py` 加 `CaliberCitation` + `AnalysisResult.metric_versions`/`caliber`（全部带默认值）；`analysis/executor.py` 组装口径引用；`analysis/tools.py` 的 `_compact_result` 把 `caliber`/`metric_versions` 一起给模型；`analysis/graph.py` 六段式 prompt 第⑤⑥段加硬约束「口径只能来自工具返回的 caliber 字段」；`api/analysis.py` 的 `/query` 响应新增 `caliber`；前端新增 `app/CaliberCard.tsx` + `features/analysis/caliberView.ts`（口径卡 + 漂移警告横幅 + 版本徽章） | n/a（全部可自动复跑） | ✅ **答案卡同时显示指标名 + 版本号 + 口径原文 + 纳入/排除清单**；**版本随查询期间变化**（M02 查 1 月 → v1.0.0，查 2 月 → v2.0.0）；**口径是结构化投影不是模型文本**（prompt 硬约束 + 工具侧字段）；**业务投影纪律不破**（口径是业务字段业务角色看得见，SQL 是技术字段无能力位就看不到）；**半截口径不上卡**（没有版本号的口径不上卡）；**漂移警告有横幅 + 三选一**（recompute_new 推荐）；**旧构造路径不炸**（新字段全带默认值） | `analysis/citation.py`（新建 138 行）；`core/contracts.py`（+34）；`analysis/executor.py`（+24）；`analysis/tools.py`（+4）；`analysis/graph.py`（+4）；`api/analysis.py`（+7）；`tests/test_caliber_citation.py`（新建 15）；`frontend/src/app/CaliberCard.tsx`（新建 186）；`frontend/src/app/contracts.ts`（+40）；`frontend/src/features/analysis/AnalysisPage.tsx`（+19）；`frontend/src/features/analysis/caliberView.ts`（新建 54）；`frontend/src/features/analysis/caliberView.test.ts`（新建 9 tests） | ① 第⑥段「统计口径」现在是**结构化渲染 + 模型补充说明**，但模型的补充文字仍在回答里 —— 它可能说错，只是被结构化字段压住；② 漂移警告的三选一按钮目前只有 UI，没有接后端的重算动作（`recompute_new` 等选项未真正执行） |
| **T41 前端 主题域导航（先划域再问数）** | ✅ 新增 `frontend/src/features/analysis/domainNav.ts`（纯函数：`domainMetricIds`/`metricsForDomain`/`domainsOfMetric`/`toggleMetric`/`domainOwnerLabel`/`sortedMetrics`）；新增 `domainNavView.tsx`（按域切换 chips + 域内指标勾选 + 归口/审批人 + 纳入排除）；`AnalysisPage.tsx` 拉取 `/api/analysis/semantic/domains` 并挂载导航 | n/a（全部可自动复跑） | ✅ **先选业务域再问数**（5 个主题域 chips）；**域头显示归口 + 审批人**（选完域，问出来的数是有人负责的）；**域内指标带业务定义 + 纳入项（绿）+ 排除项（红）**；**勾选指标直接改写查询条件**；**兼属指标出现在多个域**（M12 兼属供应链域与售后域，归口各自独立）；**归口回退顺序** owner → steward → 未声明归口；**排序确定且不修改原数组** | `domainNav.ts`（新建 84 行）；`domainNavView.tsx`（新建 155 行）；`domainNav.test.ts`（新建 8 tests）；`AnalysisPage.tsx`（+31） | 域导航只是**指标选择入口**，不做域级分析模板（比如「按营销域出同比」的一键视图）—— 那是 T37 跨模块联动的范围 |
| **T42 前端 质量报告页（规则编号/级别/理由）** | ✅ 后端新增 `GET /api/analysis/semantic/quality-rules`（从 `assets/standards/data-standards-v1.yaml` 加载真实规则库，每条带 code/name/category/severity/expression/rationale/on_fail/blocks_activation + severity_counts）；新增 `frontend/src/features/admin/QualityRulesView.ts`（纯函数：`severityView`/`blockingRules`/`rulesBySeverity`/`ruleCategories`/`ruleSummary`）；新增 `QualityRulesPage.tsx`（按级别分组展示 + 规则四列 + 数据标准表）；`DataScenariosPage.tsx` 删掉硬编码的 `QUALITY_CHECKS` 常量，「质量与对账」标签页换成真实页面 | n/a（全部可自动复跑） | ✅ **界面上每条规则都能追到 YAML 里的规则定义**；**编号/级别/理由三者缺一即不可审计**（有断言）；**阻断语义暴露**（`blocks_activation` + `on_fail`，非 blocker 一律不声称阻断）；**未知级别不当成阻断**（宁可漏拦也不误拦）；**级别分组顺序固定** 阻断→告警→提示；**severity_counts 与规则实际一致**；**未登录读不到规则库**（401/403） | `api/analysis.py`（+59）；`tests/test_quality_rules_endpoint.py`（新建 5）；`frontend/src/features/admin/QualityRulesView.ts`（新建 97）；`QualityRulesPage.tsx`（新建 181）；`QualityRulesView.test.ts`（新建 7 tests）；`DataScenariosPage.tsx`（−34/+0，删硬编码常量） | 页面只展示**规则定义**，不展示某个候选数据集的**实际执行结果**（哪条规则触发了、命中多少行）—— 后者要走 `validation.json` 报告，目前只在「数据集」标签页按 job 拉取 |
| **T42b 前端 数据产品卡 + 契约漏洞修复** | ✅ 新增 `frontend/src/app/DataProductCard.tsx`（折叠卡 + 契约三项缺项告警 + 门禁规则编号 chips + 消费方）；新增 `frontend/src/app/dataProductView.test.ts`（`contractComplete()`）；`core/data_products.py` 的 `DataProductContract` 新增 `caliber_versions`；`load_data_products` 新增 `metric_versions` 参数与**漏声明版本检查**（抛 `ContractViolation("未声明的口径版本")`）；`assets/catalogs/data-products-v1.yaml` 的 dp-payment-daily 声明 `["1.0.0","2.0.0"]`；`api/analysis.py` 的 `/query` 响应新增 `caliber_versions` | n/a（全部可自动复跑） | ✅ **答案卡展示数据产品元信息**（域/层/服务表/粒度/口径版本/新鲜度/门禁/消费方）；**契约三项缺任一项 → 橙色告警**（半截契约比没有契约更危险）；**漏声明口径版本的卡被拒**（`ContractViolation`）；**承诺不存在版本的卡被拒**；**真实目录每张卡都声明齐了它服务的全部版本**（dp-payment-daily 实测 `[1.0.0, 2.0.0]`，其余三张 `[1.0.0]`） | `core/data_products.py`（+27）；`api/analysis.py`（+6）；`tests/test_data_products.py`（+110，3 个新测试）；`assets/catalogs/data-products-v1.yaml`（+6）；`frontend/src/app/DataProductCard.tsx`（新建 103）；`frontend/src/app/contracts.ts`（+20）；`frontend/src/app/dataProductView.test.ts`（新建 5 tests）；`frontend/src/features/analysis/AnalysisPage.tsx`（+6） | **本次修复的是「契约声明的版本集合 ⊇ 实际服务的版本集合」**；反过来（声明了但实际没有该版本的行）目前不校验 —— 因为服务表是按业务日期分段的，契约层面无法静态断言某版本在某天一定有数 |
| **T35 制度 RAG 版本上下文（废止制度不再被当现行引用）** | ✅ 改 `knowledge/answer.py`（`_resolve_as_of()` None→今日；`_version_context()` 返回 resolved_as_of/used_versions/stale_refs/transition_notes；`_why_not_applicable()`）；`api/knowledge.py` 的 `/ask` 透出 `version_context`；引用卡新增 `transition_rule`；新增 `frontend/src/features/knowledge/versionContextView.ts` + `VersionContextCard.tsx`；新建 `backend/tests/test_knowledge_caliber.py`（11）。**修掉一个真缺陷**：修复前 `as_of=None` 返回全部版本（11 份含已废止 POL-TEST-001），修复后只引用现行版本、废止版本进 `stale_refs` 并附「该版本已于 2026-03-31 失效」。 |
| **T37 跨模块联动与作品集收口（两个模块一条主线）** | ✅ 新增 `frontend/src/features/analysis/policyLink.ts`（`buildPolicyLink`/`policyHref`/`readPrefill`，`prefill=1` 才算预填、不编造问题）；`AnalysisPage.tsx` 加「📚 查相关制度」按钮；`KnowledgePage.tsx` 接收预填并显示蓝色条；`app/VersionBadge.tsx` 加 `title`，`CaliberCard.tsx` 与 `VersionContextCard.tsx` 改为**共用同一组件**；`README.md` 开头重写为「一套加工好的数仓，供多个 AI 应用消费」；`docs/interview-pack.md` 新增 90 秒连贯脚本；`reports/interview-demo.md` 新增 §0.5；新建 `backend/tests/test_cross_module_link.py`（4）守边界（跳转不等于越权、不带 CSRF 豁免）。端到端真跑：uvicorn 8792 → login 200 → ask 200 → mode=answered → resolved_as_of=2026-11-08。 |

### 1. env — 环境与运行时
- 自动：`reports/environment.json` 六探针均为 ok（business_db / docker / qdrant / model_config / model_probe / app_state）；`embed` 节记录 embedding 选择（`scripts/probe-embeddings.ps1`）。
- 真模型：`model_probe` 记录 `api.deepseek.com` tool roundtrip。
- 复跑：`powershell -File demos/aiyykf/scripts/probe-environment.ps1`；`powershell -ExecutionPolicy Bypass -File demos/aiyykf/scripts/probe-embeddings.ps1`。
- 人工：§1 已由代理签核（1.2 端口冲突实测通过）；Qdrant/Docker 为可选依赖，失败时应报缺失而非静默。
- **T44 后**：整套栈可用一条命令拉起（`scripts/demo-one-command.sh`），只需 Docker；
  compose 三服务（qdrant / backend / frontend）健康依赖顺序为 qdrant → backend → frontend。

### 2. ChatBI
- 自动：独立 oracle 不 import generator/compiler 期望值；数字单位为**分**（30000/10000/20000）可手算对账。
- 题库：`eval/dev_cases.json` **40** 条（M01–M06 + period/scope/grain 规则 + reject；toy-lifecycle-v1 与 S01-normal 手核）。题库规模已达 plan 40。
- 真模型：`environment.json` model_probe 验证 M01=30000；**dev 40 题真模型全量 40/40**（2026-10-24 题库修订后，`reports/eval/`；修订前 27/40 并列保留于 `eval/revisions.md`）。
- 缺口：表述须带口径——dev 40/40 是开发集调参集成绩，不作泛化结论；holdout 19/20 必须拆 provenance（直查8+模型1+检索5+harness6）；禁止混合总分。

### 3. Agent
- 真模型轨迹检查（`run-summary.json`，2026-10-23）：
  - growth-ask：增长数据问「为何下降？」→ 最终答案**不含**「下降已确认」族。
  - decline-ask：区间 20000→0，模型正确拒绝业务下滑归因（第二期 no_data）。
  - refund-concentration：多步 `query_metrics`，M02/M01 region=CN-ALL 33.3%。
- 缺口：轨迹脚本默认需 `.env` 模型密钥；无密钥走 `not_run` 而非假通过。

### 4. RAG
- 自动：九类制度语料 doc_id 可索引；空证据路径不编造；每 hit 带 `profile_id`。
- 工厂：`get_embedding_provider()` — 配置 `AIYYKF_EMBEDDING_BASE_URL`+`MODEL`（+`API_KEY`）→ `OpenAICompatibleEmbeddingProvider`（`production_quality=True`）；未配置或 `AIYYKF_EMBEDDING_PROVIDER=hash` → `hash-v1`（`production_quality=False`）。DeepSeek 无 embeddings API，不得指向 `api.deepseek.com`。
- 题库：`eval/rag_dev_cases.json` **36** 条（9 类 POL-* 引用 + version/as_of + reject）。题库规模已达 plan 36。
- 生产质量：已配置真实 embedding（本地 Ollama bge-m3，dim=1024，E2 RRF 在线、管理后台可配）；小语料 + 未做向量质量基准，仍不宣称生产级。
- 缺口：不宣称生产级 RAG 质量；rag 36 题两轮真模型成绩**并列**记录（E0 36/36、E2 35/36，不择优）；5.3 无「未检索到」拒答分支=D-03 未修。

### 5. ChangeHint
- 自动：10000 分 & 20% 阈值可手算；base/current 必须绑定已执行结果。
- 真模型轨迹：`reports/trajectories/change-hint.md`（程序化规则出事实+真模型解读，4/4 之一）。
- 缺口：反向期间查询（holdout-002 类）烧工具预算，未修。

### 6. release gate
- 自动：无验证不得激活；revision/capability 门禁；回滚保反馈；HTTP 已挂载（401/403/200 测试）。
- 缺口（已闭环 2026-10-24）：启动装载真实评测证据，validate 三道门禁作用于真实报告；全过套件（dev-v1 40/40、rag-dev-v1 36/36）的 candidate `real:deepseek-flash` 可激活。

### 7. feedback
- 自动（T19 +42 tests）：`turn_requery` 不自动发布；`personal_pref` 只存本人；`shared_asset` 需候选+激活；`code_fix` 只关联版本不执行。
- 缺口：人工管理闭环未本人签字（代理走查过管理后台主路径，反馈处理闭环未逐项实操）。

### 8. scenarios
- 自动：合法 fixture + 独立 totals 断言 + 超额/重复等四类脏数据校验。
- 缺口：plan 全量「质量验收」（组合约束、状态机、快照、隐藏 oracle、故事库）**未做**；S10 制度跨生效日**无事件 fixture**。

### 9. admin UI
- 自动：构建通过（T15：`✓ built in 386ms`）；CSRF 复用登录；403→无权访问。
- 人工/截图：8 张已归档（`reports/screenshots/`）；代理签核 2026-10-23 完成（`manual-ui-2026-10-23.md`，有条件通过）；本人实操待做。
- 缺口：无 Playwright/组件测试，**不能**用 build 成功冒充 UI 验收。

### 10. eval
- 自动：runner 语义测试 + 题库 schema / hash 一致性 / holdout 无明文（`test_eval_bank.py` 14 tests，含 40/36 规模、period/scope/grain、九类 doc、version/as_of、reject 覆盖）。
- 题库实数（规模已达 plan 40/36，**仍不是评测得分**）：
  - ChatBI/dev：**40**（M01–M06 + period/scope/grain + reject；toy-lifecycle-v1 / S01-normal 手核 + fixture 窗）
  - holdout：**20** 条，其中 **14** 条非拒答有 hash、**6** 条拒答无明文（fixture hash 001–006 未改动）
  - RAG dev：**36**（9 类 expected_doc_id + version/as_of + reject）
- 缺口：**不宣称** 40/36 评测通过率；holdout 未接真实 `invoke_fn` 全量跑。

### 11. trajectories
- 真模型：3/3 归档且检查项通过；密钥已脱敏。
- 缺口：人工阅读签核未做；覆盖面仅 Agent 分析问句。

## 复现入口

```powershell
# 必跑：确定性回归（pytest）
powershell -File demos/aiyykf/scripts/acceptance-smoke.ps1

# 可选：环境探针 / 真模型探针 / 前端构建
powershell -File demos/aiyykf/scripts/acceptance-smoke.ps1 -WithEnvironmentProbe
powershell -File demos/aiyykf/scripts/acceptance-smoke.ps1 -WithModelProbe
powershell -File demos/aiyykf/scripts/acceptance-smoke.ps1 -WithFrontendBuild

# 真模型轨迹（需 demos/aiyykf/.env）
powershell -File demos/aiyykf/scripts/probe-trajectories.ps1

# 前端 E2E（需先起 backend 8765 与 vite 5173；**50 passed / 2 skipped / 0 failed**，见 §A1）
cd demos/aiyykf/frontend
npx playwright test --reporter=line
```

```powershell
# T31 一键全链路（装依赖→起 Qdrant→生成数据集→全量测试→前端构建→起服务→冒烟问一句）
powershell -ExecutionPolicy Bypass -File demos/aiyykf/scripts/verify-all.ps1
# Linux / CI 用同一套逻辑：
bash demos/aiyykf/scripts/verify-all.sh

# T31 性能与成本基线（N=20 真实模型实测；--stream 用于测首 token 延迟）
cd demos/aiyykf
python scripts/perf_baseline.py --runs 20 --stream
```

## 已知缺口（诚实清单）

> 本节是 08 计划 T30 要求的「缺口」列：只记**当前确实没做到**的事，不记推测、不记将来时。
> 每条都给出可复跑的核对方式，引用本矩阵即视为已知。

### A. 自动化缺口

| # | 缺口 | 证据 | 核对方式 |
|---|------|------|----------|
| ~~A1~~ | **已解决（2026-11-08 实测）** —— 原记「Playwright 有 1 个真实失败」经复跑是**两个不同的根因**，都已修掉；修完 **Playwright 52 个用例 = 50 passed / 2 skipped / 0 failed**（最新一轮 8.1m，全量实跑；A14/A15 修复后复跑同样 0 失败）：① **共享 sqlite 连接不是线程安全的** —— `AccountStore`/`RuntimeConfigStore` 共用一个 `sqlite3.Connection`（`check_same_thread=False` 只解除了 Python 的线程检查，不让 sqlite3 变得并发安全），FastAPI 线程池下实测 **8 线程 × 200 次 = 532 个异常**（InterfaceError 312 + IndexError 220），HTTP 层 **6 个并发查询 = 5 个失败**；改用 `threading.RLock` 后 → **0 异常 / 6×200 全通**。② **摘要按字符切断产出非法 JSON** —— `json.dumps(...)[:2000]` 把 JSON 从字符串中间切断（实测 `len=2000`，`JSONDecodeError: Unterminated string starting at line 1 column 1995`），前端拿不到 `period_or_as_of` → 归因管道选不出当期 → **归因卡从未出现过**；后端已有正则回退、前端没有，同一处截断打穿两层。改成按值压缩（`agents/summary.py`）后摘要恒为合法 JSON（实测 `query_metrics` 摘要 **2803/2829/2945 字符，0 个解析失败**），前端另加 `features/analysis/toolSummary.ts` 统一回退解析 | `backend/src/aiyykf/agents/summary.py`、`core/identity.py`、`core/runtime_config.py`、`api/analysis.py`；`frontend/src/features/analysis/toolSummary.ts`；`backend/tests/test_tool_summary_json.py`(15)、`test_store_thread_safety.py`(4)、`test_layer_population_gate.py`(7)；`frontend/src/features/analysis/toolSummary.test.ts`(8) | `cd frontend && npx playwright test` |
| ~~A3~~ | **已解决（T50）** —— 检索层指标已建立：hit_rate@k / recall@k / mrr / ndcg / 块碎片率 / 引用精确率；36 条评测集含 42 个 gold chunk | `improvement/retrieval_metrics.py`；`tests/test_retrieval_metrics.py`(25)、`test_retrieval_eval.py`(9)；`reports/rag-retrieval-baseline-20261108.md` | `grep -rni "ndcg\|mrr\|recall@" backend/src/` → 6 个文件 |
| ~~A4~~ | **已解决（T40）** —— `schema.sql` 已有 ODS/DWD/DWS/ADS 四层 + 统一 `business_date` 分区键 + 16 个分层索引；`data/transform.py` 加工链 | `backend/src/aiyykf/data/schema.sql`；`data/transform.py`；`tests/test_transform*.py` | 读 schema.sql |
| ~~A5~~ | **已解决（T32）** —— 已有 `analysis/caliber.py`（`MetricVersion`/`CaliberChange`/`resolve_version`）+ 口径版本链 + 口径卡（T41） | `analysis/caliber.py`、`analysis/citation.py`、`core/contracts.py`；`tests/test_caliber*.py` | `grep -rn "caliber" backend/src/` → 20 个文件 |
| ~~A6~~ | **已解决（T36）** —— `compare_periods`（跨期对比 + 口径漂移拦截）、`get_records`（单据下钻，授权字段投影）、`record_refs` 真正填充；MCP 补 `find_metric_periods` 并加**防漂移测试**（两份清单必须一致） | `analysis/compare.py`；`tests/test_compare_periods.py`(15)、`test_mcp_surface.py`(5)；`reports/tool-surface-t36.md` | `grep -rn "compare_periods\|get_records" backend/src/` → 有实现 |
| ~~A7~~ | **已解决（T35）** —— `as_of=None` 现在意为**今日**（`_resolve_as_of`），不再返回全版本；`version_context` 声明所用版本 + `stale_refs` 警告过期引用 + `transition_rule` 上卡 | `knowledge/answer.py` `_resolve_as_of` / `_applicable_docs`；`tests/test_knowledge_caliber.py`；`frontend/.../versionContextView.test.ts` | 问一条跨版本生效日问题，观察引用版本 |
| ~~A8~~ |
**已解决（A8，2026-11-08）** —— `server-policy.yaml` 现在是**唯一真相源**：`core/policy.py` 读 YAML → `Budget.from_policy()` → 运行时预算；`Settings.budget` 与所有 `Budget()` 调用点改为 `policy_budget()` |
`backend/src/aiyykf/core/policy.py`（新建）；`core/settings.py`（`Budget.from_policy`）；`agents/registry.py`（白名单拦截）；`analysis/graph.py`（时长/证据预算）；`analysis/executor.py`（SQL 时长）；`agents/model_gateway.py`（输出预留 + 外呼计数）；`assets/catalogs/server-policy.yaml` |
`grep -rn "server_policy\|policy_budget" backend/src/` → 有实现；`tests/test_server_policy_enforced.py`(13)、`test_policy_caps_enforced.py`(13) |

**这次改的不是一个文档不一致，是「策略文件变成了控件」**：

1. **预算对上了** —— 策略文件说模型 8 / 工具 12 / 总时长 90s，运行时就是这组数（原来跑的是 `Budget()` 默认的 12 / 20 / 120s）。
2. **白名单开始拦人** —— 不在白名单的工具返回 `TOOL_NOT_ALLOWED`；白名单里的工具没注册返回 `UNKNOWN_TOOL`，两层分得清。
3. **白名单本身是错的，一起修了** —— 策略文件里写着 `derive_facts`（**从来不存在的工具**），而真正存在的 `compare_periods` / `get_records` / `find_metric_periods` 一个都没列。没人读的文件就会烂掉；被人读的文件必须被维护。现在有测试断言「白名单 == 实际注册的工具」。
4. **5 个只写在文件里、代码从不检查的上限，现在真的被检查了** —— `max_turn_duration_seconds`（每轮调模型前看表）、`max_sql_duration_seconds`（SQLite progress handler 打断长查询）、`max_evidence_tokens`（证据塞满就停）、`max_external_requests_per_turn`（外呼**在发出去之前**被拒，不是发完再算）、`output_token_reserve`（真的发给 provider 的 `max_tokens`）。

**教训**：没人读的政策文件比没有政策文件更糟 —— 它看起来像个存在的控件。
| ~~A9~~ | **已解决（A9，2026-11-08）** —— 计划点名但一直不存在的 11 个测试文件**全部补齐**（共 **+386 个测试**，后端基线 **1099 → 1485 passed / 1 xfailed**，4m49s 实跑）：`test_generator.py`(14)、`test_compiler.py`(12)、`test_executor.py`(12)、`test_sql_guard.py`(26)、`test_splitters.py`(15)、`test_rrf.py`(20)、`test_rerank.py`(17)、`test_citations.py`(13)、`test_context.py`(15)、`test_eval_isolation.py`(14)、`test_eval_metrics.py`(16)。另按实际模块名补了 6 个计划外但同样缺的：`test_retrieval_scope.py`(15)、`test_embedding_profile.py`(21)、`test_vector_server.py`(15)、`test_knowledge_graph.py`(35)、`test_caliber_drift.py`(13)、`test_source_ingest.py`(31)、`test_resume.py`(20)、`test_query.py`(9)、`test_cross_module.py`(10)。**过程中查出 1 个真实缺陷（A13，见下）** | `backend/tests/` 实际文件清单；本轮新增 19 个测试文件 | `cd backend && python -m pytest -q` → 1485 passed, 1 xfailed |
| A2 | **CI hosted-runner 绿灯 —— 本地等价步骤已全绿，但「托管 runner 上真的绿」仍缺一次真实 push 记录** —— `.github/workflows/ci-backend.yml` + `ci-frontend.yml` 是齐的（干净环境按 `requirements.lock` 装、起 Qdrant 等 readiness、跑 pytest；前端 `npm ci` + vitest + `tsc -b && vite build`；另加 `verify_plan.py` 校验计划产物）。**本轮在本地按 CI 的每一步实跑了一遍**：
  · 新建**全新 venv**，只按 `backend/requirements.lock` 装 → `INSTALL_EXIT=0`
  · 在这个干净 venv 里跑全量 → **1505 passed**（290.96s）—— 证明 CI 不是靠开发机热环境蒙对的
  · `python docs/plans/verify_plan.py` → `exit 0`（`core_task_count=19`、`python_example_syntax_checked=17`、`source_files_and_mockups_unchanged=true`）
**仍然缺的是**：本仓库**没有 GitHub remote**，所以「托管 runner 上跑出绿灯」这件事本身无法在这里发生 —— 只能由本人 push 后看 Actions。**本地能验的都验了，剩下的不是代码问题** | `.github/workflows/ci-backend.yml`、`ci-frontend.yml`；`backend/requirements.lock`；`docs/plans/verify_plan.py` | `新建干净 venv → pip install -r requirements.lock → pytest -q` → 1505 passed；`python docs/plans/verify_plan.py` → exit 0 || A10 | **部分解决（2026-11-08）** —— 计划引用的脚本/协议：`scripts/verify-delivery.ps1` **已存在**（早前补齐）；`scripts/run-retrieval-eval.py` / `eval/retrieval_protocol.yaml` **仍不存在**，但**没有另建同名文件** —— 实际实现是 `improvement/retrieval_eval.py` + `scripts/tune_retrieval.py` + `improvement/retrieval_tuner.py`（计划 03 T11 已如实记录这个差异，不是遗漏而是**有意的结构不同**）。**`backend/src/aiyykf/data/worker.py` 本轮补齐**（T03 点名的 `python -m aiyykf.data.worker --job-id UUID` 入口）：任务行落 SQLite（进程间共享状态，内存态跨不了进程边界）+ **owner token / CAS**（同一 job 只能被认领一次）+ **一个活动任务**（UNIQUE partial index，数据库层保证）+ **短事务 / 有限 busy 重试** + **启动失败写 failed**（不留悬空的 running）+ **崩溃遗留的 READY 不可发布**（`reclaim_orphaned_jobs` 先确认 owner 进程已死才撤销 owner 并标 `interrupted`，owner 还活着绝不回收） | `backend/src/aiyykf/data/worker.py`（新）；`backend/tests/test_data_worker.py`(11) | `cd backend && python -m pytest tests/test_data_worker.py -q` → 11 passed；`python -m aiyykf.data.worker --job-id <uuid>` 实跑 → succeeded |
| ~~A11~~ | **已解决（2026-11-08 实测）** —— 「分层表存在」不等于「分层表里有数」：校验器只查 ADS 表**有没有列**，不查**有没有行**，编译器又优先查 ADS 层 → 空表让每次查询静默返回空，报表上看着像「这期间没业务」，实际是数仓没加工。已加 `QR-LAYER-012`（blocker：贴源非空时 ODS/DWD/DWS/ADS 四层必须有数据）+ 运行期护栏（命中空层表时 `limitations` 写明「0 结果不等于业务为 0」） | `assets/standards/data-standards-v1.yaml`（`QR-LAYER-012`）；`backend/src/aiyykf/data/validators.py`；`backend/src/aiyykf/analysis/executor.py`；`backend/tests/test_layer_population_gate.py`(7) | 空层表数据集：校验 `ok False, score 19, blocking ['QR-LAYER-012']`（修前 `ok True, score 99`）；查询 `status=no_data` + limitations 指名空表 |
| A15 | **网关从不看 `finish_reason` —— 半截答案被当成完整答案返回** —— 实测（真实模型，2026-11-08）：`max_tokens=2048`，`finish_reason=length`，`completion_tokens=2048`、其中 **`reasoning_tokens=1860`** —— 留给正文的只有约 190 token，六段式答案在第二节就断了。而网关**从来不读 finish_reason**，于是 `status=completed`，半截答案原样返回：用户看到摘要和表格，然后**没了** —— 既没有④推演，也没有⑤追问，也没有⑥口径，更没有任何「这里被截断了」的提示。**Playwright `probe-sixcard` 就是这么失败的**：等 180 秒等不到 ⑤ | `backend/src/aiyykf/agents/model_gateway.py`（`ModelReply` 加 `truncated`/`finish_reason`；流式与非流式两条路都读 `finish_reason`）；`backend/src/aiyykf/analysis/graph.py`（`select` 节点：截断 → `status=truncated`，**半截内容不返回**）；`core/contracts.py` + 前端 `statuses.ts`/`contracts.ts`（新状态 `truncated`）；`assets/catalogs/server-policy.yaml`（`output_token_reserve` 2048 → **8192**，实测六段式完整率 **1/4 → 6/6**） | `cd backend && python -m pytest tests/test_model_truncation.py tests/test_analysis_truncation.py -q` → 8 passed；真实模型六段式完整率 6/6（8192）vs 1/4（2048） || A14 | **偏好开关的乐观并发把前端自己锁死了** —— 偏好保存用 `expected_revision`（后端会拒过期修订号，409）。前端从 **React state** 读修订号，而 state **只在响应回来后才更新**：上一次保存还在飞的时候再点一次 → 带着旧修订号发出去 → 后端 409 → 前端 catch 里回滚 → 复选框又变回未勾选。**实测（Playwright `probe-dedoff`）**：同一浏览器紧接着 `POST 200 OK` 然后 `POST 409 Conflict`，最后一次「恢复开启」断言失败，整轮 **49 passed / 2 skipped / 1 failed**。**「乐观并发」用在客户端要配「修订号从 ref 读 + 保存串行化」，只改一半就是 bug** | `frontend/src/features/analysis/AnalysisPage.tsx`（`onToggleDeduction`：修订号改用 `deductionRevRef`；加 `deductionSavingRef` 保存闸门，后一次切换等前一次保存完成） | `frontend/tests/probe-dedoff.spec.ts` 隔离复跑 | `cd frontend && npx playwright test tests/probe-dedoff.spec.ts` → 1 passed (24.3s)；API 日志里该轮 POST 全 200 OK、无 409 || ~~A13~~ | **已解决（2026-11-08 实测）** —— **模型不调用任何工具就能编出数字，运行层不拦截**：系统提示词里写了「必须根据查询观察结果作答，禁止编造数字」，但**代码从不检查**。实测（脚本化模型直接回答「2月净收是 999999 元」）：运行层返回 `status=completed`、编造的数字原样透传、`evidence` 为空。**这和 A8 是同一个病**：提示词/文档里写了约束 ≠ 代码检查了约束 —— **提示词不是控件，代码才是**。修法：运行层新增 `_is_grounded()` —— 答案里有**业务数字**（排除指标编号 M01 / 版本号 v1.0.0 / 日期 / 章节序号）但没有任何查询证据 → `status=ungrounded`，**拒绝返回那个数**并说明原因；没有数字的答案（目录类、澄清类）不受影响。判别器 11 个用例全过 | `backend/src/aiyykf/analysis/graph.py`（`_is_grounded` / `_states_a_business_number` / `_ungrounded_content` / `finish` 节点）；`core/contracts.py`（`RunStateLiteral` 加 `ungrounded`）；`frontend/src/app/statuses.ts` + `contracts.ts`（前端状态矩阵同步）；`backend/tests/test_query.py`（原来是 `xfail(strict=True)`，修复后自动 XPASS 报错 → 已摘标记转正） | `cd backend && python -m pytest tests/test_query.py -q` → 9 passed | —— 系统提示词里写了「必须根据查询观察结果作答，禁止编造数字」，但**代码从不检查**。实测（`backend/tests/test_query.py::test_a_model_that_answers_without_querying_is_not_grounded`）：脚本化模型直接回答「2月净收是 999999 元」，运行层返回 `status=completed`、内容原样透传，`evidence` 为空。**A8 的同一个病**：提示词/文档里写了约束 ≠ 代码检查了约束 —— 系统提示词不是控件，代码才是 | `backend/src/aiyykf/analysis/graph.py`（`finish` 节点只判断「是不是提问句」，不判断「有没有证据」）；`backend/tests/test_query.py`（`xfail(strict=True)`，修好后自动转红提醒摘标记） | `cd backend && python -m pytest tests/test_query.py -q` → 1 xfailed（复现：模型不调工具直接作答 → `status == "completed"`） |
| ~~A12~~ | **已解决（2026-11-08 实测）** —— 「共享一个连接」不等于「可以并发用」：`check_same_thread=False` 只解除 Python 的线程检查，不让 sqlite3 变得并发安全。`AccountStore`/`RuntimeConfigStore` 在 FastAPI 线程池下实测 **8 线程 × 200 次 = 532 个异常**（InterfaceError 312 + IndexError 220），HTTP 层 **6 个并发查询 = 5 个失败（403/500/401）**，401 来自并发 `revoke_session` 删掉了别人的活会话。改用 `threading.RLock`（`RLock` 而非 `Lock`，因为 `identity_for_session` 会重入 `get_session`/`_load_identity`/`revoke_session`；慢的 scrypt 校验刻意放在锁外）→ **0 异常 / 6×200 全通** | `backend/src/aiyykf/core/identity.py`；`core/runtime_config.py`；`backend/tests/test_store_thread_safety.py`(4) | `pytest tests/test_store_thread_safety.py`；把锁改成空操作后该文件复现 **441 个并发错误** |

### B. 人工缺口（本人未签）

| # | 缺口 | 证据 |
|---|------|------|
| B1 | **全部 UI 人工签核未做**：`manual-ui-2026-10-23.md` 每一节都标「本人待做」 | `reports/manual-ui-2026-10-23.md`、`manual-ui-2026-10-24.md` |
| B2 | **学习进度 50/50 单元全空**：`docs/learning/04-进度记录与面试衔接.md` A01–H04 状态均为「未记录」 | 该文件表格全文 |
| B3 | **影刀 RPA 扩展完全未做**（06 计划）：无真实客户端操作记录 | `docs/plans/06-影刀数据来源扩展计划.md` 全部 checkbox 未勾 |

### C. 文档缺口（2026-11-07 T30 已修，记录修复动作）

| # | 已修问题 | 修法 |
|---|---------|------|
| C1 | README 自相矛盾：「233 条现金事件」与「231 条」同文并存 | 统一为 **233**（实测 `GeneratorConfig(seed=20261024)` 生成 `cash_events=233`、`inventory_events=5`） |
| C2 | README 模型示例与实际配置不符：写 `Anthropic-flash` / `api.Anthropic.com`，实际 `.env` / `.env.example` / 评测报告均为 `Anthropic-flash` / `api.Anthropic.com` | 统一为实际在用的 provider |
| C3 | interview-pack 数字过期：「231 条」「524 个测试」 | 改为 **233 条** / **548 个测试**（本次实测） |
| C4 | 本矩阵测试基线过期：430/430 | 更新为 **548/548**（本次实测，`acceptance-smoke.ps1` RESULT: OK） |

## 明确不宣称（引用本矩阵即视为已知）

1. **无** ChatBI 40 题 / RAG 36 题**评测得分**的**本次复跑**。历史存档报告（`reports/eval/*-20261024*.json`）记录 dev 40/40、holdout 20/20、rag 36/36（E0-bm25）与 E2-bge-m3 35/36，**均为 2026-10-24 的历史跑分**，引用即视为该日期证据，不得当作 2026-11-07 当日复跑。
2. **无** 生产 embedding 或生产 RAG 质量（当前实测 `hash-v1` 非生产；OpenAI-compatible 已可插拔但本机未配置真实供应商）。
3. **无** 全量 S01–S10 质量验收（fixture 层 only；S10 无 fixture）。
4. UI 截图与人工 UI 表在勾选/归档前保持 PENDING / 未验。
5. 演示数据为虚构制度与合成业务数据。

（完）

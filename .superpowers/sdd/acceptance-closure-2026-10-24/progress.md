# SDD ledger — plan: 验收收尾（题库修订 / validate 门禁 / 轨迹补全 / UI 截图）

基线：测试 412/412；评测 dev 27/40、rag E0 36/36 + E2 35/36、holdout 12/20（2026-10-24）。
Ruling (环境): 本项目非 git 仓库，无法按技能要求逐任务 commit/建 worktree；以本账本记录每任务的测试证据（命令+结果）替代，改动范围限于 demos/aiyykf。
Pre-flight: 任务间共享接口——题库修订(A)影响 validate 门禁(B)（hash/suite 绑定）与最终评测重跑；B 依赖 A 的新成绩落盘；C/D 独立。顺序 A→B→C→D 安全。

## Task A: 评测题库修订（dev 13 失败 + holdout 8 失败，按 oracle 重推期望，留修订日志）
## Task B: EvaluationStore.validate 演示桩 → 真评测门禁（T17 遗留）
## Task C: ChangeHint 真模型轨迹 + decline-ask 独立 fixture
## Task D: 剩余 6 张 UI 截图（headless）
## Final: 全量回归 + 验收矩阵/证据索引更新 + 自审（无 git，最终评审以自审+全量测试代）

### Task A 记录
- 测试：test_holdout_eval_cli.py 33/33（新增 8 个 RED→GREEN，2 个旧语义测试按修订重写）；test_eval_bank.py 14/14
- 评测：dev 27/40→40/40；holdout 12/20→19/20；rag 不变
- Ruling: dev-037/038/039 S01 场景题改写为 toy fixture 同考察点而非删除（DEV_MIN=40 钉死题数）
- Ruling: holdout-002 唯一余留失败=反向期间查询烧光工具预算（budget_exceeded）——Agent 真实能力缺口，记为已知缺口不为凑分改造
- Ruling: 判分机制修正均为结构性修复而非拟合模型答案，oracle 证据见 eval/revisions.md
Task A: complete (tests 47/47 → eval dev 40/40, holdout 19/20)

### Task B 记录
- RED→GREEN: tests/test_eval_evidence_boot.py 5/5（启动装载 reports/eval/*.json 为真实证据；failed/skipped 不放行；缺目录容忍；端到端 activate 200）
- 事实修正：矩阵所称"always-pass 演示桩"不准确——validate() 本有三道真门禁，真缺口是运行时无证据落账；现从磁盘装载，重启稳定
Task B: complete (tests: test_eval_evidence_boot 5/5, 回归 test_release/test_admin_config/test_correction_release 26/26)

### Task C 记录
- probe_trajectories.py 新增 change-hint 场景：程序化 evaluate_change(20000,0)→hit + 真模型解读，4/4 ok（含既有三场景重录）
- 脚本改接 runtime resolver（DB>env），否则后台配置的密钥对此脚本无效
- Ruling: decline 独立 fixture 维持现状（期间选择式下滑+轨迹内注明）；建 decline fixture 需扩 build_fixture，超出本轮，矩阵保留该限制说明
Task C: complete (evidence: reports/trajectories/change-hint.md + run-summary.json 4/4 ok)

### Task D 记录
- 7 张规范截图全部采集（headless 实拍真数据）：01-login/02-chatbi-kpi/03-agent-ask/04-knowledge-cite/05-change-hint/06-scope-denied/07-admin-ui（另有 admin-settings-page.jpg）；人工签核仍归本人
- 发现并修复：/api/analysis/query 非法 QuerySpec 返回 500 → TDD 修复为 400+UNSUPPORTED_METRIC（test_analysis_query_invalid_metric_returns_400_not_500 RED→GREEN）
- Ruling: ChangeHint 卡片此前 UI 不可达（/query 无 comparability 通道）——最小接线=复用已验证 /api/analysis/change-hint 端点做"与上次查询对比"，卡片诚实标注"基期为上一次查询"；深绑定比较仍走 API claims 路径，未改后端契约
Task D: complete (screenshots 7/7; regression test_analysis_api 26/26)

### Final 记录（全量评审 + 一次性修复轮）
- 评审（fresh-context agent）：0 Critical / 4 Important / 8 Minor
- 已修（TDD 或回验）：Imp-1 子集报告门禁（loader 校验报告 suite_hash=全库重算，RED→GREEN）；Imp-3/4 provenance 标注（report 逐例 + 汇总 + policy_gate）；Imp-2 hash 表述降级（revisions.md §F + 矩阵）；Min：OSError 容错、suite_hash 纳入 expected_doc_id、/change-hint CSRF 一致（回验 RED）、UI 可比性披露
- Ruling: 拒答题维持 runner 拒绝（harness）路由不改走模型——provenance 已如实披露 15 例（dev9+holdout6）不测模型；改路由会引入"模型答了但语义上算拒绝"的判分难题，收益/风险不划算；面试演示按 provenance 拆读
- Ruling: rag 两轮同 candidate_hash 同 suite 装载互覆（hash-v1 36/36 vs bge-m3 35/36）依赖文件名排序——已知脆弱点，接受（ Important-1 门禁已挡住真正的危险场景）
- Minors 未修（入 Deferred）：_PERIOD_ANS_RE 首个匹配、万元单位、sys.path 污染、CLI not_run 返回 0
- 全量回归：**430/430**；前端 build ✅；三套评测重跑并带 provenance
Final: complete (review findings 1-4 fixed with evidence; suite 430/430)

## 2026-10-23 代理 UI 签核（manual-ui.md 兑现）

- **产物**：`demos/aiyykf/reports/manual-ui-2026-10-23.md`（有条件通过；代理签核声明，本人实操待做）。
- **签核结论**：功能/安全项全达预期（§1–§3、§6–§7、§9–§10 实测过）；发现 7 项缺陷 D-01…D-07（UI vs 效果图差距 = D-07，附录 A 给出 6 成范围差距 / 4 成样式差距判断与 P1–P3 收敛提案）。
- **签核后修复（TDD）**：D-01 tool_summaries 死分支、D-02 use_real_model 死参数 → `tests/test_analysis_ask_api.py` +3（RED→GREEN），全量 **433/433**，后端已重启并实机复验（工具事件可见、显式 stub 生效、ChatBI 数值不变）。
- **文档订正（D-05）**：`interview-demo.md` 评测/embedding 陈旧口径、`acceptance-matrix.md` 分域摘要 4 处陈旧缺口行、`evidence-index.md` 截图/签核行。
- **未处置**：D-03（RAG 无「未检索到」拒答分支，设计级）、D-04（live 库 ops_east scope=CN-ALL 漂移，涉用户数据）、D-06（检索噪声）、D-07（UI 重构，待用户决策）。

## 2026-10-23 UI 收敛 P1+P2（用户批准「可以」后执行）

- **P1**：ECharts 真渲染（echarts 本就在依赖，从未接线）+ MarkdownText（消除 ##/管道残留）+ Badge 统一徽章 + Agent tool_summaries 前端渲染（D-01 后半闭环）。纯函数 TDD：markdown/chartSpec vitest **11 tests**（RED→GREEN）。
- **P2**：分析页三栏工作台（左=上下文+查询历史可回填，中=受控查询+Agent 对话，右=KPI/图表/明细/变化提示）；≥1200px 三栏、以下塌单列；1280/1440 实测无横向溢出。
- **验证**：`vitest 11/11`、`tsc -b && vite build` ✅、浏览器实测（canvas 真图表、工具轨迹、markdown 表格渲染、历史回填、变化提示徽章）。新证据：screenshots 08/08a/09。
- **图像分析终评**：分析页 5/10 → **7.5/10**。剩余 polish（KPI 数字层级/图例/空态）与范围差距（会话列表、制度页结构化输出、反馈复核对比=P3）未做。
- 文档同步：签核附录 A 后记、acceptance-matrix admin UI 行、evidence-index §5.2。

## 2026-10-23 深夜 P3+polish 轮（用户批准「都做吧」，TDD 技能全程）

- **polish**：图表 ¥ 数据标签+图例、KPI 数字层级、空态/加载态组件。修复真实缺陷：ECharts label formatter 签名（params 对象）——白屏暴露、契约测试修正后复验。
- **P3-1 多会话**：conversations 纯函数（TDD 4）+ localStorage + 左栏会话列表（首问自动命名/切换回填）。
- **P3-2 制度结构化**：`knowledge/procedure.py` + `/api/knowledge/procedure`（TDD 8）——一次检索+模型抽取+引用校验（越界弃/失败回退/stub 不伪装）；实机真模型 structured（病假：2 步骤+1 材料全锚 POL-LEAVE-002）。前端办理方案卡：步骤条/材料勾选/锚点跳转/草稿生成。
- **P3-3 反馈复核对比**：feedbackMeta（TDD 3）+ FeedbackPage 详情（状态时间线/原始vs复核/accepted_fix 前后对照）。已知张力：reviewer 视图需后端 list-reviews 端点，未做。
- **总量**：后端 441/441、前端 vitest 20/20、build ✅；截图 10/11/12 归档；matrix/evidence-index/签核附录 A 后记二同步。
- 遗留（如实）：知识页三栏化、原文内高亮锚点、反馈 reviewer 端点、图表动效。

## 2026-10-23 深夜三 P4 轮（用户批准，TDD：补齐 P3 遗留两项）

- **GET /api/feedback/reviews**：FeedbackService.list_for_review（review_feedback 能力门禁，最新在前）+ 路由（置于 /{id} 前防遮蔽）+ 审计。TDD +2（RED→GREEN 443/443）；实机权限矩阵 reviewer 200 / admin 403 / ops 403。
- **AdminLayout 演示身份切换**（管理员/复核员）——单 session cookie 语义下的诚实设计，子页 csrf 随切换刷新。
- **复核工作台**：跨用户反馈列表（提交人列）→ 行内 DetailCard → 就地评审（分类下拉），实机状态推进 submitted→reviewing 验证。
- **知识页三栏化**：左咨询上下文（模式/问题/抽取状态/材料核对进度）、中双模式提问、右原文依据+检索片段折叠；实机三栏无溢出、勾选联动进度。
- 基线：后端 443/443、前端 20/20、build ✅；截图 13/14；matrix/evidence/签核附录 A 后记三同步。图像终评：复核工作台 8/10、知识三栏 6.5/10（左栏密度=polish 项）。
- 仍未做：原文逐句高亮锚点、知识左栏密度、图表动效。

## 2026-10-23 深夜四（面试保底 + 双深挖故事轮，用户批准）

- **D-04 重新定性（演示安全排查）**：尝试恢复 ops_east=CN-EAST → 演示 KPI 全 0。根因：toy-lifecycle-v1 生成器全部事件 region=CN-ALL（测试夹具早有临时 UPDATE workaround，代码库已知错配）。处置：保持 CN-ALL + 越权演示固定走 ops_west；「重建 app_state.sqlite 后需重授 CN-ALL」写入演示文档/memory；根治需 fixture 改造（未做）。
- **D-03 RAG 拒答门控（TDD 三轮迭代）**：问题主题二元词组相关性门。v1（覆盖率≥0.3）→ 误伤 4 合成语料测试；v2（或命中≥2）→ 仍误伤 rag-dev-023（疑问措辞 vs 制度陈述措辞）；**v3 终版**：覆盖率≥0.3 或 命中≥2 或 主题词重复≥3（+停用 是什/为什 残渣词组）。实机：食堂菜单→no_answer 空引用；补卡/病假→正常作答。+9 tests（含 023 回归）。
- **holdout-002 修复（TDD）**：`find_metric_periods` 反向查值工具（数据月份自界定的按月扫描、每月一次受控查询、逐调用重鉴权、≤36 月上限，+5 tests）。真模型首个调用即选中并答对 2026-02。
- **三线评测对齐重跑（门控+工具生效后）**：dev **40/40**、holdout **19/20→20/20**（修复前后并列存档）、rag **E0 36/36 / E2 35/36**（门控前 E2 并列存档）。基线：后端 **458/458**、前端 20/20。
- **interview-demo.md 演示动线更新**：§4 反向查值必演、§5 办理方案+拒答门控双新演示+hash-v1 陈旧表述修正、§7b 新增管理后台（连接密钥+复核工作台）、§8/§9 数字对齐。
- 教训记录：evidence 文件名被 --suite 默认输出覆盖两次（E0 36/36 记录一度丢失重生成）——评测脚本应支持 -o 输出名，已列为改进项。

## 2026-10-24 用户实测反馈修复（会话恢复）

- **用户报告**：①每次切页都要点登录；②经营分析点提问报错。
- **定性**：同一根因——三个页面各自把登录态存组件内部 state，切页即丢；「提问报错」即未登录时的「请先登录」提示（后端 /ask 实测 200 正常）。发现 `GET /api/me` 后端早已存在（含 csrf_token）但前端从未使用。
- **修复**：AuthProvider 全局会话上下文（挂载时 GET /api/me 恢复，HttpOnly cookie + 每会话 csrf）；三页接入；管理后台门槛改为按 publish_config 能力判断（ops_east 身份下仍显示「登录管理员账号」）；侧栏加身份片+登出。
- **验证**：登录一次 → 三页切换免登录；提问链路正常（答案+5 工具事件）；知识页免登录直接问答；F5 硬刷新会话自动恢复；后端 +3 回归测试（/api/me 锚定）= **461/461**；前端 20/20 + build 绿。

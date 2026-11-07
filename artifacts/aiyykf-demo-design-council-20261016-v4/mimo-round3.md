已达本次代理的最大步数限制，工具已停用；以下为第 3 轮（ChatBI 专项）评审意见全文，仅依据三份 AIYYKF 文档、五轮方向汇总、前两轮意见与本轮 Codex 原稿作出，纯文本输出，未调用工具、未修改任何文件。

## 第 3 轮评审：ChatBI 候选设计

### 先接受三处修正

① **RAG 日期错误修正，接受。** POLICY-MKT v1 有效期自 2026-01-01 至 2026-03-01，as_of=2026-02-15 检出 v1 是"当时有效规则"，不是过期；2026-03-15 仍引用 v1 才是版本错误。我第 2 轮失败案例 B 的表述把"命中 v1"与"命中过期版本"混为一谈，撤回该措辞；正确失败样本应构造 as_of=2026-03-15 仍返回 v1，或冲突样本在非 conflict-demo 的 retail 范围内被检索到。同 rule_key 多来源只是元数据歧义信号，不宣称识别一切语义矛盾。② **"低代码讲不清"的绝对表述继续撤回**，第 2 轮已改为设计偏好＋待验证，本轮维持。③ **重复实验修正，接受**：固定索引上关键词检索是确定性评测，重复三次无意义；三轮重复用于观察真实模型生成波动，不机械重跑相同检索。embedding 对照若检索确定、生成随机，也应分开报告"检索层结果"与"生成层波动"。

### 1. 四表六指标与人工金标准进入模块的路径

先手算固定样本（2026-02：M01=60000、M02=3500、M03=56500、M04=3、M05=2、M06=20000 分，含 A00 负净收款 −500）写入 golden_cases.json，**禁止用待测 SQL 生成期望值**；再由 schema.sql/fixture.sql 建金标准库（仅固定样本），固定种子 100–300 行另建展示库，两路径分开记录。指标唯一来源 shared/metrics.json（M01–M06 含 formula/time_field/filters/dimensions/aliases/version），metrics.md 只读生成，供 RAG 切块引用。对账同时核对字段、分组、金额、去重计数与空值；M03 必须支付/退款各自按时间聚合后合并，不做订单×多退款原始连接——O01 双退款（R01/R02）就是防重复计金额的活样本。

### 2. 接口与状态机

主链：`POST /api/query/preview`（question/reference_time/mode=template|model_plan，可选 edited_sql＋source_preview_id）→ 服务端 resolve_range 解析日期（模型只给 time_expression，参考时间由服务器绑定）→ QueryPlan{metric_ids, start/end 或 time_expression, group_by, filters} 由共享目录校验枚举 → build_template 生成 SQL＋命名参数 → SQLGlot 校验 → 存预览 → 页面人工确认 → `POST /api/query/execute`（**只接 preview_id**）→ 结果表＋口径说明＋CSV。预览字段：preview_id、sql、params、metric_ids、metric_version、catalog_hash、database_hash、expires_at（10 分钟内存、重启失效）。失效条件：不存在/过期、已消费、旧编辑版本、catalog_hash/database_hash 变化、跨会话引用。编辑 SQL 生成新预览并使旧 ID 失效，固定标注"手动 SQL：口径待人工复核"。execute 状态：ok|truncated|query_timeout|invalid_preview|query_error，错误类别与空结果/0/null/截断分别显示，不用空表掩盖失败。双击并发：单进程内对预览做原子状态转换（pending→executing→consumed），第二次消费失败返回 invalid_preview；这是本地单用户工具，不宣称多租户鉴权。mode 命名变化（原计划 template 单模式）须在候选方案中显式列出，不偷偷改旧文档。

### 3. 四类能力区别与推荐层级

①确定性模板：无模型、可离线回归，是金标准对账的地基；②模型 QueryPlan＋受控模板：模型只决定"指标/时间/维度/过滤"的意图，SQL 由确定性代码生成——**推荐为面试主版本**；③自由 SQL（受支持子集）：延后，仅作"可控自由度"加分项，须过同一 SQLGlot/只读/超时路径；④Agent：模型自主选择 get_metric_def/get_table_schema/prepare_query 三工具的有界循环，是独立维度，模板也可被 Agent 调用。同意"不必升级链、自由 SQL≠Agent"的判断；②为主、①为回归基线、③延后、④按需（仅在要展示工具决策时加，RAG 不必 Agent 化）。理由：②把模型错误限制在意图层，SQL 正确性可确定性保证，学习与面试证据最清晰；且不预设"越自由越好"。

### 4. 最小版执行防护（必做，非增强）

mode=ro＋关闭扩展加载＋authorizer 限制四表读取与 SUM/COUNT/MIN/MAX/AVG/COALESCE/NULLIF/ROUND/ABS；SQLGlot SQLite 方言解析完整输入、单语句（尾随单分号允许，不数分号字符串）；实际执行时限用 progress handler 2000ms——**connect timeout 是锁等待不是查询超时**；读 1001 行返回 1000 行标 truncated——**行数上限不等于扫描上限**；AST 只证语法与支持范围，EXPLAIN 只做字段解析检查，都不证业务口径；写库、PRAGMA、ATTACH、递归 CTE、系统表、未知表列全部拒绝，测试中断言拒绝后库文件哈希不变。

### 5. 两类错数、两类流程失败

**错数 A：一单多退款重复计支付**——O01×R01/R02 若原始连接会把 10000 分计两次；发现：金标准断言 M01=60000 且分渠道 30000/30000 对账，人工算式比对。**错数 B：退款按支付时间过滤**——R03（3-02 退款 2-15 订单）会被漏掉，M02 变 500 而非 3500；发现：M03 人工算式与"本期无支付但有历史退款"分组（A00 负净收款）暴露。**流程 C：编辑后旧预览被执行**——用旧 ID 执行应返回 invalid_preview，测试＋手工双击/旧 ID 两次实操验证。**流程 D：歧义词被静默映射**——问"成交额"应 needs_clarification 并列出候选定义，若返回数字即流程失败；发现：歧义题集与状态断言。

### 6. 本人操作、学习与面试追问

手算退款样本并写金标准 → 亲写正确 SQL 与 reference.sql 对照 → 输入"GMV/成交额"看追问 → 改区域/日期观察 params → 编辑后用旧 ID 执行应失败 → 双击看执行次数 → 触发超时与无 Key（模板模式）→ 解释模型 QueryPlan 何处会错（如把"退款率"映射 M02/M01 而非追问）。学到：AST 与业务正确性的边界、参数化与表名白名单、预览即授权令牌、只读与资源限制。追问要点："模型能执行 SQL 吗？"——不能，只有预览产出权，执行权在服务器核对预览 ID 后由用户按钮触发；"语法过了为什么还错？"——AST 不查口径，靠人工金标准与对账；"模板和自由 SQL 差别？"——模板 SQL 确定性生成可回归，自由 SQL 须同一护栏且延后。

所有阈值（2000ms、1000 行、10 分钟）是设计目标非实测成绩；本轮仅候选设计，未改旧计划。

---

**状态说明**：已达本代理最大步数限制。已完成：第 1 轮总体结构、第 2 轮 RAG 专项、第 3 轮 ChatBI 专项（含三处修正接受、六项要求逐条回应）。未完成：学习/实现路径、面试审查、最终收敛共 3 轮。建议下一步：第 4 轮聚焦学习与实现路径（AI 辅助边界、验证与排错动作清单），并核实 QueryPlan 枚举校验与日期解析的边界题集覆盖。
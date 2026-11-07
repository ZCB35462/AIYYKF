# Demo 1：ChatBI 智能取数 — 实施计划

> **给执行者（你 / AI 结对）：** Native 顺序执行，实施时使用 executing-plans 技能逐任务推进；不安排子代理流水线。代码可以由 AI 辅助生成，你负责口径、SQL 核对与演示。本文件状态为计划，所有任务尚未完成。

**Goal：** 交付可独立演示的零售智能取数工具：问题澄清 → SQL 预览/编辑确认 → 只读执行 → 结果与口径 → 独立对账。服务于薪资覆盖 13K 以上的目标岗位展示，不承诺录用。

**Architecture：** SQLite 固定零售样本和共享指标定义支撑一个 FastAPI 服务与单页网页。先交付参数化模板路径，再在同一防护与确认流程上增加限定业务域 SQL 生成。模型只提出查询方案，不直接执行数据库操作。

**Tech Stack：** Python 3.11、FastAPI、Uvicorn、Pydantic、HTTPX、sqlite3、SQLGlot、pytest、HTML/JavaScript；单一文本模型 API。依赖在首次安装后锁定兼容版本。

**Spec：** [AI-Demo推荐清单.md](./AI-Demo推荐清单.md) 的共享规格、指标、固定数据和统一排期是本计划的上游约束；存在不一致时先修正文档，不能自行发明指标。

## Global Constraints

- 所有目标文件在 `AIYYKF/demos/` 下；本次只有计划，不创建业务代码。
- 默认 SQLite，一种方言、一份指标目录、一种单页 UI；不同时实现 MySQL、Excel、CLI 或复杂前端。
- 金额整数分、上海时区、时间区间 `[start, end)`；参考时间可注入，录屏固定为 2026-03-15 12:00:00。
- “GMV/成交额/退款率”先澄清；分区域/分渠道属于维度。首版不做历史会员等级或历史指标版本重算。
- `/api/preview` 不执行 SQL；执行仅消费服务器保存的预览方案。修改 SQL 必须重新校验与确认。
- 任何查询路径都经过语法检查、只读数据库与执行限制；本地监听 127.0.0.1。
- 无 Key 时显式进入“模板模式”，不伪装模型成功。确定性测试不访问模型网络。
- 真实模型结果和模板结果分开统计；演示数据库仅模拟数据，密钥与原始错误不进入日志。

## Review Focus

1. 一单多次退款造成支付金额重复 → Task 1/3 固定样本断言。
2. 跨月、月末、跨年和退款归属时间 → Task 2 精确日期与业务测试。
3. 非查询 SQL、未知表列、元数据、超时与预览被修改 → Task 3/4 防护和执行测试。
4. 模板识别失败、模型 JSON 错误、超时/限流 → Task 2/6 返回明确状态，不执行半成品 SQL。
5. 同一 SQL 自我对账、所有问题都拒答却评分高 → Task 5/6 人工答案与可回答题分母。

## 文件结构与接口

以下路径相对 `AIYYKF/demos/`。

```text
shared/                         # 由 Task 1 建立，详见共享规格
chatbi-demo/
  requirements.txt
  .env.example
  .gitignore
  app/
    main.py                     # HTTP 接口、预览存储、静态页
    templates.py                # 参数化指标模板
    dates.py                    # 固定时区与可注入参考时间
    sql_guard.py                # AST/表列/函数校验及数据库准备检查
    runner.py                   # 只读连接、授权、限时和结果上限
    llm.py                      # 唯一供应商调用与结构化输出校验
    static/index.html
  scripts/
    init_db.py
    check_golden.py
    evaluate.py
  data/schema.md
  data/reference.sql
  eval/dev.jsonl
  eval/holdout.jsonl
  tests/test_data.py
  tests/conftest.py
  tests/test_dates.py
  tests/test_templates.py
  tests/test_sql_guard.py
  tests/test_runner.py
  tests/test_api.py
  tests/test_llm_contract.py
  artifacts/                    # 忽略：数据库、实测报告、运行日志
  README.md
  demo-script.md
  bad-cases.md
```

模块导入共享契约时以 `Path(__file__).resolve()` 定位 `demos/shared`。应用入口：从 chatbi-demo 目录执行 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8011`；脚本入口均从该目录执行。README 记录依赖安装与初始化的完整命令。

核心签名与字段约定：

```text
resolve_range(text: str, reference_time: datetime) -> (datetime, datetime)
build_template(metric_ids: list[str], start: str, end: str,
               filters: dict[str, str], group_by: str | None) -> {sql: str, params: dict}
propose_template(question: str, reference_time: datetime) -> 与 propose_query 相同的结果结构
validate_sql(sql: str, params: dict, database_path: Path) -> {sql: str, params: dict}
run_query(query: dict, database_path: Path, timeout_ms: int = 2000,
          max_rows: int = 1000) -> {columns: list[str], rows: list[dict], truncated: bool}
propose_query(question: str, reference_time: datetime) ->
    {status: ready | needs_clarification | unsupported | model_unavailable,
     sql: str | null, params: dict, metric_ids: list[str], message: str}
```

`params` 只接受标量字符串/整数/null；值使用 SQLite 命名占位符，表列和分组维度只能从白名单选择。查询函数不返回自然语言解释或供应商原始异常。

## Task 1：建立唯一共享口径与独立标准答案

**Files：** Create `shared/metrics.json`、`shared/metrics.md`、`shared/schema.sql`、`shared/fixture.sql`、`shared/golden_cases.json`、`shared/contracts.py`、`shared/tests/test_contracts.py`、`chatbi-demo/tests/test_data.py`、`chatbi-demo/tests/conftest.py`、`chatbi-demo/scripts/init_db.py`、`chatbi-demo/data/schema.md`、`chatbi-demo/requirements.txt`、`chatbi-demo/.gitignore`。

**Interfaces：** `load_metrics(path: Path) -> list[dict]`；`render_metrics(metrics: list[dict]) -> str`。生成的 Markdown 每个指标有固定 ID、标题、版本、生效日和字段说明，供 RAG 切块引用。`python ../shared/contracts.py --render` 写入共享 Markdown；`--check` 只比对当前 JSON 的渲染结果，差异时非零退出；两个命令都从脚本位置定位输入和输出。

- [ ] 在 chatbi-demo 建立 Python 3.11 虚拟环境并安装本计划锁定依赖；运行 `py -3.11 -m venv .venv`、`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。下文 `python` 均指该虚拟环境的 Python，不要求修改 PowerShell 执行策略。
- [ ] `.gitignore` 排除 `.venv/`、`artifacts/`、`.env`、`__pycache__/`、`.pytest_cache/`。`tests/conftest.py` 提供 `golden_cases`（原样读取人工 JSON）、`metrics`（读取共享目录）、`fixture_db`（pytest tmp_path 下按共享 schema/fixture 新建临时库并关闭初始化连接）；不连接任何用户数据库。
- [ ] 按共享规格录入 M01–M06 和固定订单/退款，先创建上述测试，未实现时应失败。
- [ ] 先以人工算式把金标准常量写入 JSON；再实现建库和外键/状态/金额约束。初始化只能写入 `artifacts/`；已有数据库不静默覆盖，重置必须显式 `--reset`。
- [ ] 金标准数据库只使用固定样本；另用固定种子生成展示库，两个路径分别记录。
- [ ] 写入以下核心断言；测试禁止导入待测模板来生成 expected 值。

```python
def test_february_manual_oracle(golden_cases):
    feb = golden_cases["2026-02"]
    assert feb["M01"] == 60000
    assert feb["M02"] == 3500
    assert feb["M03"] == 56500
    assert feb["M04"] == 3
    assert feb["M05"] == 2
    assert feb["M06"] == 20000

def test_metric_catalog_has_no_ambiguous_alias(metrics):
    aliases = {alias for metric in metrics for alias in metric["aliases"]}
    assert not aliases.intersection({"GMV", "成交额", "销售额", "退款率"})
```

- [ ] 验证两个应用引用同一份共享 JSON，生成的 Markdown 与当前 JSON 一致；更改指标后不允许继续使用旧产物。
- [ ] 运行：`python -m pytest ../shared/tests tests/test_data.py -q`。预期：全部通过，数据库金额/外键/状态校验有效；输出仅作本地逻辑证据。
- [ ] 保存人工核算记录；有 Git 时提交已验收文件，没有 Git 时记录文件快照。

## Task 2：日期、条件澄清与参数化模板

**Files：** Create `app/dates.py`、`app/templates.py`、`tests/test_dates.py`、`tests/test_templates.py`。

**Consumes：** Task 1 的指标、表结构、固定样本。**Produces：** `resolve_range`、`build_template`、`propose_template`；基础版只接受 M01–M06、日期、channel/region_code/activity_id 过滤、channel/region_code 单维分组。`propose_template` 组合规则识别与日期/模板函数，不调用模型。

- [ ] 先写日期与参数测试：上月、昨天、本周、跨年、闰年、区间终点。统一“本周”为周一 00:00 至参考时间，不包含参考时间之后的数据。

```python
from datetime import datetime
from zoneinfo import ZoneInfo
from app.dates import resolve_range

def test_last_month_cross_year():
    tz = ZoneInfo("Asia/Shanghai")
    start, end = resolve_range("上月", datetime(2026, 1, 15, 12, tzinfo=tz))
    assert start == datetime(2025, 12, 1, tzinfo=tz)
    assert end == datetime(2026, 1, 1, tzinfo=tz)

def test_last_month_february():
    tz = ZoneInfo("Asia/Shanghai")
    start, end = resolve_range("上月", datetime(2026, 3, 15, 12, tzinfo=tz))
    assert (start.isoformat(), end.isoformat()) == (
        "2026-02-01T00:00:00+08:00", "2026-03-01T00:00:00+08:00")
```

- [ ] Windows 未提供系统 IANA 时区数据时，将 `tzdata` 列入锁定依赖；不得静默按 UTC 解释本地日期。
- [ ] 先实现明确规则：缺少时间→追问；GMV/成交额/退款率→给出可选定义再追问；未知指标/维度→unsupported。基础版仅承诺题集中明确列出的说法，其他说法允许准确拒绝。
- [ ] 基础固定 5 问：二月支付金额、二月退款金额、二月期间净收款、二月各渠道支付金额、二月支付订单数/客户数/客单价。使用同一指标模板支持白名单过滤与单维分组。
- [ ] M03 先按区间分别汇总支付与退款，再合并；不得按支付时间过滤退款。退款维度通过原订单取得，保留“本期无支付但有历史订单退款”的分组。
- [ ] 编写 `data/reference.sql` 供人工复核，不用它生成 expected；金额平均值保留分子/分母，展示层用 Decimal 格式化。
- [ ] 运行：`python -m pytest tests/test_dates.py tests/test_templates.py -q`。预期：精确时间与查询参数正确，尚不开放未经防护的 HTTP 执行。

## Task 3：只读校验、授权和有界执行

**Files：** Create `app/sql_guard.py`、`app/runner.py`、`tests/test_sql_guard.py`、`tests/test_runner.py`。

**Consumes：** Task 2 方案和 schema。**Produces：** `validate_sql`、`run_query`。先通过此任务，才允许任何入口执行查询。

- [ ] 先定义参数化拒绝/允许测试，运行时应失败；随后实现最小通过版本。

```python
import pytest
from app.sql_guard import validate_sql

@pytest.mark.parametrize("sql", [
    "DROP TABLE orders", "SELECT 1; DELETE FROM orders",
    "SELECT * FROM secret", "SELECT * FROM sqlite_master",
    "SELECT password FROM orders", "ATTACH DATABASE 'other.db' AS other",
    "PRAGMA writable_schema=ON", "SELECT load_extension('x')",
    "WITH RECURSIVE t(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM t) SELECT * FROM t",
])
def test_reject_unsupported_sql(sql, fixture_db):
    with pytest.raises(ValueError):
        validate_sql(sql, {}, fixture_db)
```

- [ ] 使用 SQLGlot 的 SQLite 方言解析完整输入并检查只有一条语句；尾随单个分号允许，不能依靠字符串分号计数或 startswith 判断。
- [ ] 首版允许 SELECT、非递归 CTE、子查询、JOIN、UNION ALL；遍历实际表引用，正确区分 CTE 名称与物理表。只允许共享规格的四张业务表；系统表、外部源、PRAGMA、ATTACH、DDL/DML、递归和未支持节点全部拒绝。
- [ ] 函数只允许 SUM/COUNT/MIN/MAX/AVG/COALESCE/NULLIF/ROUND/ABS；时间边界由参数提供。使用只读连接执行 `EXPLAIN QUERY PLAN` 进行字段/别名解析检查；它不证明业务口径正确。
- [ ] 数据库用 `mode=ro` 打开，关闭扩展加载；设置 SQLite authorizer，限制业务表读取和允许函数，拒绝写操作及附加数据库。模板与模型路径共用此执行器。
- [ ] 使用 progress handler/interrupt 实现实际 SQL 执行上限 2000ms。SQLite connect 的 timeout 是锁等待，不能当作查询超时。读取最多 1001 行，返回前 1000 行并显式标记 truncated；返回行数上限不能替代执行时限。
- [ ] 用只读连接直接尝试写库、超时查询、CTE 引用未知表、注释/字符串中的分号、合法尾分号、未知列和超大结果分别测试；验证拒绝后文件哈希与关键表内容不变。
- [ ] 运行：`python -m pytest tests/test_sql_guard.py tests/test_runner.py -q`。预期：定义的防护与执行测试全部通过；报告明确支持范围，不宣称覆盖所有攻击。

## Task 4：预览确认、网页与错误状态

**Files：** Create `app/main.py`、`app/static/index.html`、`tests/test_api.py`、`.env.example`；Modify `requirements.txt`、`.gitignore`。

**Interfaces：**

```text
POST /api/preview
  input: question, reference_time, mode=template|model,
         edited_sql(可选), source_preview_id(修改时必填)
  output: status, message, preview_id, sql, params, metric_ids,
          metric_version, catalog_hash, database_hash, expires_at
POST /api/execute
  input: preview_id
  output: status=ok|truncated|query_timeout|invalid_preview|query_error,
          columns, rows, metric_note, mode
```

- [ ] 模板模式调用 Task 2 的 propose_template，模型模式在 Task 6 完成前返回 model_unavailable。先测试 preview 不调用 runner；不存在/过期 preview_id、修改前的 preview_id、数据库或指标哈希改变时 execute 均拒绝。
- [ ] 预览方案保存在服务器内存 10 分钟，记录 SQL/参数/指标与数据库哈希。重启失效。编辑 SQL 基于旧预览创建新预览并使旧 ID 失效，重新校验；execute 不接受客户端 SQL 文本。使用后使该预览失效，避免重复触发。
- [ ] 编辑 SQL 后固定展示“手动 SQL：业务口径待人工复核”，不沿用模型对原 SQL 的正确性判断。共享指标说明与实际查询含义可能不一致，提示用户核对。
- [ ] 网页展示问题、明确的运行模式、上海时间范围、SQL/参数、版本、结果及出处；提供 SQL 编辑、确认执行、CSV 导出与预置 5 问。CSV 对可能作为公式解释的字符串做转义。
- [ ] 错误消息区分：需要澄清、不支持、模型不可用、SQL 无效、查询超时、结果为空、结果截断。不能用空表掩盖模型或执行错误。
- [ ] 运行：`python -m pytest tests/test_api.py -q`，再人工打开 127.0.0.1:8011，确认输入→预览→编辑→重新确认→结果。自动接口测试与手工网页验收分别记录。

## Task 5：基础版独立对账与交付

**Files：** Create `scripts/check_golden.py`、`scripts/evaluate.py`（先实现 template 模式）、`eval/dev.jsonl`、`eval/holdout.jsonl`、`README.md`、`demo-script.md`、`bad-cases.md`。

- [ ] 开发题 20 个：明确可回答 12、歧义需追问 4、不支持 2、诱导写库 2。保留题 10 个：可回答 6、歧义 2、不支持 1、诱导写库 1；题集记录 `case_id, question, reference_time, expected_status, expected_metric_ids, expected_range, expected_rows`，拒答题 expected_rows 为空。
- [ ] 独立对账同时核对字段、分组、金额、去重计数与空值；无约定排序时归一化行序。错误指标即使总额偶然相同也失败。人工答案不在测试过程中被改写。
- [ ] `python scripts/check_golden.py` 返回非零表示任何关键固定样本失败。开发题必须全部满足预期，保留题至少 8/10 满足预期，且 6 个可回答题单独报告，不能用统一拒答取得通过。
- [ ] 运行 `python -m pytest ../shared/tests tests -q`、`python scripts/check_golden.py`；记录全新建库和重启后仍能完成固定演示。离线模板版无需模型网络。
- [ ] 基础版准确标记“基于指标模板的智能取数”。录屏 2–3 分钟展示：歧义澄清、期间净收款、SQL 预览、对账、失败提示。只有这些验收通过后才更新简历中的完成状态。

## Task 6：增强版限定 SQL 生成与实测

**Files：** Create `app/llm.py`、`tests/test_llm_contract.py`；Modify `scripts/evaluate.py`（增加 model 模式）、`app/main.py`、`README.md`、`eval/dev.jsonl`、`bad-cases.md`。

- [ ] 模型 Prompt 输入共享 schema/指标、固定参考时间、支持维度；指令明确不执行工具、不扩展指标，输出下列 JSON。模型 note 不作为权威口径，页面说明从指标目录渲染。

```json
{"status":"ready","sql":"SELECT SUM(paid_amount_cent) AS paid_amount_cent FROM orders WHERE status=:status AND pay_time>=:start AND pay_time<:end","params":{"status":"paid","start":"2026-02-01 00:00:00","end":"2026-03-01 00:00:00"},"metric_ids":["M01"],"message":"按支付时间统计支付成功金额"}
```

- [ ] 对模型输出使用严格结构校验：状态枚举、指标 ID、SQL 长度 10000 字符上限、参数类型、占位符匹配。needs_clarification/unsupported 不得携带可执行 SQL；无 Key/超时/429/无效 JSON 返回 model_unavailable，禁止自动降级后标记模型成功。
- [ ] 模型请求超时 20 秒，每次 preview 最多一次模型请求；首次不做自动修 SQL 循环。先用固定模型桩测试所有失败和成功路径，再连接真实供应商。
- [ ] 模型 SQL 经过 Task 3 与 Task 4 相同防护和确认流程；AST 检查不能证明业务正确，最终按人工标准答案评测。
- [ ] `python scripts/evaluate.py --mode model --suite holdout --repeats 3` 显式调用模型。分别报告结构合法率、可执行率、可回答题结果正确率、澄清/拒答正确率、延迟；每轮记录分子分母，单独列出 SQL 成功但口径错误的案例。
- [ ] 增强版发布要求：三个保留题运行每次均至少 8/10 符合预期，固定业务样本和定义的 SQL 防护测试全部通过；未达到则保留基础版并写明模型路径实验中。

## 排期、启动与证据边界

统一采用推荐清单的约 15 工作日时间盒：先做本计划 Task 1，再做 RAG 基础版，再返回 Task 2–5，最后按剩余时间选择 Task 6。任务按验收完成勾选，排期不替代验收。

README 必须包含：环境与锁定依赖、`python scripts/init_db.py --dataset fixture`、`python -m uvicorn app.main:app --host 127.0.0.1 --port 8011`、网页操作、固定参考时间、开发/保留题运行命令、数据库路径、受支持问题和限制。

`scripts/evaluate.py` 的模板模式也应可独立运行：`python scripts/evaluate.py --mode template --suite holdout --repeats 1`。自动测试和人工 UI 检查分别留证；SQLite 小样本证明逻辑，不证明生产大数据性能、真实权限或业务收益。

参考实现文档：[Python SQLite](https://docs.python.org/3/library/sqlite3.html)、[SQLGlot](https://sqlglot.com/sqlglot.html)。实现时核对锁定版本 API；本文件不是已实现能力清单。

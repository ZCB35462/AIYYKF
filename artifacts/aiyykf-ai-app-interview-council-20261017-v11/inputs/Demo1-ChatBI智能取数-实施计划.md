# 零售数据智能助手 — 取数 Agent 实施计划（Demo1）

> **给执行者（你 / AI 结对）：** Native 顺序执行，实施时使用 executing-plans 技能逐任务推进；不安排子代理流水线。代码可以由 AI 辅助生成，你负责口径、SQL 核对与演示。本文件状态为计划，所有任务尚未完成。

**Goal：** 交付产品中的独立取数 Agent，模型按问题选择指标/表结构/查询准备工具，并展示：问题澄清 → SQL 预览/编辑确认 → 只读执行 → 结果与口径 → 独立对账。服务于薪资覆盖 13K 以上的目标岗位展示，不承诺录用。

**Architecture：** 复用产品唯一 FastAPI 服务、页面、模型客户端和有界循环；取数 Agent 独立维护 Prompt、工具白名单、对话与题集。先完成模板工具基线，再实现模型选择工具与受控修正，取数 Agent 不调用知识 Agent。SQL 校验和执行授权始终由程序负责。

**Tech Stack：** Python 3.11、FastAPI、Uvicorn、Pydantic、HTTPX、sqlite3、SQLGlot、pytest、HTML/JavaScript；单一文本模型 API。依赖在首次安装后锁定兼容版本。

**Spec：** [AI-Demo推荐清单.md](./AI-Demo推荐清单.md) 的共享规格、指标、固定数据和统一排期是本计划的上游约束；存在不一致时先修正文档，不能自行发明指标。

## Global Constraints

- 所有目标文件在 `AIYYKF/demos/` 下；本次只有计划，不创建业务代码。
- 默认 SQLite，一种方言、一份指标目录、产品同一页面中的取数入口；不同时实现 MySQL、Excel、CLI 或复杂前端。
- 金额整数分、上海时区、时间区间 `[start, end)`；参考时间可注入，录屏固定为 2026-03-15 12:00:00。
- “GMV/成交额/退款率”先澄清；分区域/分渠道属于维度。首版不做历史会员等级或历史指标版本重算。
- `/api/query/preview` 不执行 SQL；执行仅消费服务器保存的预览方案。修改 SQL 必须重新校验与确认。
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
demos/
  requirements.txt / pytest.ini / .env.example / .gitignore
  app/main.py / app/static/index.html / app/static/app.js   # 产品共用
  shared/                                               # 详见共享规格
  agents/__init__.py
  agents/query_agent/
    __init__.py
    api.py                 # 路由，挂载到 /api/query
    agent.py               # 取数 Agent，复用 shared.agent_loop
    prompts.py             # 独立系统 Prompt 与输出规则
    tools.py               # 指标/表结构/查询准备工具注册表
    templates.py / dates.py / sql_guard.py / runner.py
    scripts/__init__.py
    scripts/init_db.py / scripts/check_golden.py / scripts/evaluate.py
    data/schema.md / data/reference.sql
    eval/dev.jsonl / eval/holdout.jsonl
    tests/conftest.py / tests/test_data.py / tests/test_dates.py
    tests/test_templates.py / tests/test_sql_guard.py / tests/test_runner.py
    tests/test_api.py / tests/test_agent.py / tests/test_tools.py
    README.md / demo-script.md / bad-cases.md
  artifacts/               # 根目录共享存储，按 agent_id 分子目录
```

所有 Files 路径相对 demos 根目录；从根目录运行脚本和测试，模块通过 `shared.contracts` 导入共享定义。唯一服务入口为根目录 `app.main:app`，端口 8010；取数模块不创建第二个服务或虚拟环境。

核心签名与字段约定：

```text
resolve_range(text: str, reference_time: datetime) -> (datetime, datetime)
build_template(metric_ids: list[str], start: str, end: str,
               filters: dict[str, str], group_by: str | None) -> {sql: str, params: dict}
propose_template(question: str, reference_time: datetime) -> QueryProposal
validate_sql(sql: str, params: dict, database_path: Path) -> {sql: str, params: dict}
run_query(query: dict, database_path: Path, timeout_ms: int = 2000,
          max_rows: int = 1000) -> {columns: list[str], rows: list[dict], truncated: bool}
QueryProposal = {status: ready|needs_clarification|unsupported|model_unavailable,
                 sql: str|null, params: dict, metric_ids: list[str], message: str}
run_query_agent(question: str, reference_time: datetime, session: dict) ->
    {status: completed|needs_clarification|awaiting_confirmation|budget_exceeded|failed,
     answer_status: ready|needs_clarification|unsupported|error,
     preview_id: str|null, message: str, trace: list[dict]}
```

`params` 只接受标量字符串/整数/null；值使用 SQLite 命名占位符，表列和分组维度只能从白名单选择。查询函数不返回自然语言解释或供应商原始异常。

## Task 1：建立唯一共享口径与独立标准答案

**Files：** Create `shared/metrics.json`、`shared/metrics.md`、`shared/schema.sql`、`shared/fixture.sql`、`shared/golden_cases.json`、`shared/contracts.py`、`shared/tests/test_contracts.py`、`agents/query_agent/tests/test_data.py`、`agents/query_agent/tests/conftest.py`、`agents/query_agent/scripts/init_db.py`、`agents/query_agent/data/schema.md`、`requirements.txt`、`pytest.ini`、`.gitignore`、`shared/__init__.py`、`agents/__init__.py`、`agents/query_agent/__init__.py`、`agents/query_agent/scripts/__init__.py`。

**Interfaces：** `load_metrics(path: Path) -> list[dict]`；`render_metrics(metrics: list[dict]) -> str`。生成的 Markdown 每个指标有固定 ID、标题、版本、生效日和字段说明，供 RAG 切块引用。`python shared/contracts.py --render` 写入共享 Markdown；`--check` 只比对当前 JSON 的渲染结果，差异时非零退出；两个命令都从脚本位置定位输入和输出。

- [ ] 在 demos 根目录建立唯一 Python 3.11 虚拟环境并安装本计划锁定依赖；运行 `py -3.11 -m venv .venv`、`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。下文 `python` 均指该虚拟环境的 Python，不要求修改 PowerShell 执行策略。
- [ ] `pytest.ini` 设置 `addopts = --import-mode=importlib`，所有包补齐上述 __init__.py；模型客户端与循环由知识 Agent Task 5 创建，不能先复制一份。
- [ ] `.gitignore` 排除 `.venv/`、`artifacts/`、`.env`、`__pycache__/`、`.pytest_cache/`。`agents/query_agent/tests/conftest.py` 提供 `golden_cases`（原样读取人工 JSON）、`metrics`（读取共享目录）、`fixture_db`（pytest tmp_path 下按共享 schema/fixture 新建临时库并关闭初始化连接）；不连接任何用户数据库。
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

- [ ] 验证两个 Agent 引用同一份共享 JSON，生成的 Markdown 与当前 JSON 一致；更改指标后不允许继续使用旧产物。
- [ ] 运行：`python -m pytest shared/tests agents/query_agent/tests/test_data.py -q`。预期：全部通过，数据库金额/外键/状态校验有效；输出仅作本地逻辑证据。
- [ ] 保存人工核算记录；有 Git 时提交已验收文件，没有 Git 时记录文件快照。

## Task 2：日期、条件澄清与参数化模板

**Files：** Create `agents/query_agent/dates.py`、`agents/query_agent/templates.py`、`agents/query_agent/tests/test_dates.py`、`agents/query_agent/tests/test_templates.py`。

**Consumes：** Task 1 的指标、表结构、固定样本。**Produces：** `resolve_range`、`build_template`、`propose_template`；工具基线只接受 M01–M06、日期、channel/region_code/activity_id 过滤、channel/region_code 单维分组。`propose_template` 组合规则识别与日期/模板函数，不调用模型。

- [ ] 先写日期与参数测试：上月、昨天、本周、跨年、闰年、区间终点。统一“本周”为周一 00:00 至参考时间，不包含参考时间之后的数据。

```python
from datetime import datetime
from zoneinfo import ZoneInfo
from agents.query_agent.dates import resolve_range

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
- [ ] 先实现明确规则：缺少时间→追问；GMV/成交额/退款率→给出可选定义再追问；未知指标/维度→unsupported。工具基线仅承诺题集中明确列出的说法，其他说法允许准确拒绝。
- [ ] 工具基线固定 5 问：二月支付金额、二月退款金额、二月期间净收款、二月各渠道支付金额、二月支付订单数/客户数/客单价。使用同一指标模板支持白名单过滤与单维分组。
- [ ] M03 先按区间分别汇总支付与退款，再合并；不得按支付时间过滤退款。退款维度通过原订单取得，保留“本期无支付但有历史订单退款”的分组。
- [ ] 编写 `agents/query_agent/data/reference.sql` 供人工复核，不用它生成 expected；金额平均值保留分子/分母，展示层用 Decimal 格式化。
- [ ] 运行：`python -m pytest agents/query_agent/tests/test_dates.py agents/query_agent/tests/test_templates.py -q`。预期：精确时间与查询参数正确，尚不开放未经防护的 HTTP 执行。

## Task 3：只读校验、授权和有界执行

**Files：** Create `agents/query_agent/sql_guard.py`、`agents/query_agent/runner.py`、`agents/query_agent/tests/test_sql_guard.py`、`agents/query_agent/tests/test_runner.py`。

**Consumes：** Task 2 方案和 schema。**Produces：** `validate_sql`、`run_query`。先通过此任务，才允许任何入口执行查询。

- [ ] 先定义参数化拒绝/允许测试，运行时应失败；随后实现最小通过版本。

```python
import pytest
from agents.query_agent.sql_guard import validate_sql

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
- [ ] 运行：`python -m pytest agents/query_agent/tests/test_sql_guard.py agents/query_agent/tests/test_runner.py -q`。预期：定义的防护与执行测试全部通过；报告明确支持范围，不宣称覆盖所有攻击。

## Task 4：预览确认、网页与错误状态

**Files：** Create `agents/query_agent/api.py`、`agents/query_agent/tests/test_api.py`；Modify 产品 `app/main.py`、`app/static/index.html`、`app/static/app.js`、`.env.example`、`requirements.txt`、`.gitignore`。

**Interfaces：**

```text
POST /api/query/preview
  input: question, reference_time, mode=template,
         edited_sql(可选), source_preview_id(修改时必填)
  output: status, message, preview_id, sql, params, metric_ids,
          metric_version, catalog_hash, database_hash, expires_at
POST /api/query/execute
  input: preview_id
  output: status=ok|truncated|query_timeout|invalid_preview|query_error,
          columns, rows, metric_note, mode
```

- [ ] preview 的自然语言入口只调用 Task 2 的 propose_template；编辑已有预览走同一校验路径，模式由服务器继承。Task 6 的 Agent 入口为独立 ask 路由，在未接入时禁用。先测试 preview 不调用 runner；不存在/过期 preview_id、修改前的 preview_id、数据库或指标哈希改变时 execute 均拒绝。
- [ ] 预览方案保存在服务器内存 10 分钟，记录 SQL/参数/指标与数据库哈希。重启失效。编辑 SQL 基于旧预览创建新预览并使旧 ID 失效，重新校验；execute 不接受客户端 SQL 文本。使用后使该预览失效，避免重复触发。
- [ ] 编辑 SQL 后固定展示“手动 SQL：业务口径待人工复核”，不沿用模型对原 SQL 的正确性判断。共享指标说明与实际查询含义可能不一致，提示用户核对。
- [ ] 网页展示问题、明确的运行模式、上海时间范围、SQL/参数、版本、结果及出处；提供 SQL 编辑、确认执行、CSV 导出与预置 5 问。CSV 对可能作为公式解释的字符串做转义。
- [ ] 错误消息区分：需要澄清、不支持、模型不可用、SQL 无效、查询超时、结果为空、结果截断。不能用空表掩盖模型或执行错误。
- [ ] 运行：`python -m pytest agents/query_agent/tests/test_api.py -q`，再人工打开 127.0.0.1:8010，确认输入→预览→编辑→重新确认→结果。自动接口测试与手工网页验收分别记录。

## Task 5：工具基线独立对账与交付

**Files：** Create `agents/query_agent/scripts/check_golden.py`、`agents/query_agent/scripts/evaluate.py`（先实现 template 模式）、`agents/query_agent/eval/dev.jsonl`、`agents/query_agent/eval/holdout.jsonl`、`agents/query_agent/README.md`、`agents/query_agent/demo-script.md`、`agents/query_agent/bad-cases.md`；Modify 根 `README.md`。

- [ ] 开发题 20 个：明确可回答 12、歧义需追问 4、不支持 2、诱导写库 2。保留题 10 个：可回答 6、歧义 2、不支持 1、诱导写库 1；题集记录 `case_id, question, reference_time, expected_status, expected_metric_ids, expected_range, expected_rows`，拒答题 expected_rows 为空。
- [ ] 独立对账同时核对字段、分组、金额、去重计数与空值；无约定排序时归一化行序。错误指标即使总额偶然相同也失败。人工答案不在测试过程中被改写。
- [ ] `python -m agents.query_agent.scripts.check_golden` 返回非零表示任何关键固定样本失败。开发题必须全部满足预期，保留题至少 8/10 满足预期，且 6 个可回答题单独报告，不能用统一拒答取得通过。
- [ ] 运行 `python -m pytest shared/tests agents/query_agent/tests -q`、`python -m agents.query_agent.scripts.check_golden`；记录全新建库和重启后仍能完成固定演示。离线模板版无需模型网络。
- [ ] 工具基线准确标记“基于指标模板的智能取数”。录屏 2–3 分钟展示：歧义澄清、期间净收款、SQL 预览、对账、失败提示。该阶段仅可描述工具基线；产品的“取数 Agent 已完成”必须等待 Task 6 验收。

## Task 6：取数 Agent 的工具决策与受控执行链

**Files：** Create `agents/query_agent/agent.py`、`agents/query_agent/prompts.py`、`agents/query_agent/tools.py`、`agents/query_agent/tests/test_agent.py`、`agents/query_agent/tests/test_tools.py`；Modify `agents/query_agent/api.py`、`agents/query_agent/scripts/evaluate.py`、共用页面、README 和 bad-cases.md。复用知识 Agent Task 5 已创建的 shared 模型客户端、循环与日志，不复制框架。

**Interfaces：** `POST /api/query/ask` 接收 question/reference_time/conversation_id，调用 run_query_agent；返回运行状态 status、业务状态 answer_status、说明、preview_id 和可观察工具轨迹。原 preview/execute 接口继续负责手工预览和确认执行；客户端不传“已授权”布尔值来代替服务器状态。

### 允许模型调用的三个工具

| 工具 | 参数与结果 | 程序限制 |
|---|---|---|
| get_metric_def | term → 指标定义、歧义候选、版本/hash | 直接读共享目录，不请求知识 Agent；未知指标返回明确结果 |
| get_table_schema | table_names → 白名单表列、关联粒度 | 仅四张示例业务表，不查询系统表或自由连接字符串 |
| prepare_query | sql/params/metric_ids → 已校验预览或错误类别 | 调用 Task 3 校验与 Task 4 预览存储；不执行 SQL |

clarify/summarize 属于 Agent 的对话/终态，gen_sql 属于模型输出；guard_sql/run_query 是程序内部函数。模型注册表不提供执行授权、run_sql 或任意代码执行工具。用户点击“执行”后后端运行只读 SQL，最多一次不带工具的模型调用总结已返回的数据；失败保留结果并提示，不重跑数据库。

- [ ] 先用共享模型桩编写工具选择测试，再实现 agent.py/prompts.py/tools.py：明确指标问数 → get_metric_def、get_table_schema、prepare_query → awaiting_confirmation；歧义“成交额”先返回 needs_clarification，不产生可执行预览。
- [ ] Prompt 要求先取得当前指标与 schema，再提出 SQL；程序保存已读取的目录/schema 版本，prepare_query 在缺少这些前置证据时拒绝。模型可决定先查哪个工具、是否追问和如何修正，不由固定代码无条件调用完整链。
- [ ] 工具参数用 Pydantic 与显式函数注册表校验；未知工具、篡改目录版本、SQL 超出支持范围、试图注册 run_sql 均被拒绝并记录。修正最多一次；重复错误或达到共享预算以 failed/budget_exceeded 退出。
- [ ] 服务器校验 user_confirmation、预览有效期、SQL/参数/指标/数据库 hash，继续使用 Task 4 的执行约束；模型工具输出、对话文本和 RAG 文档均不能改变授权。用户编辑 SQL 必须生成新预览，旧 ID 失效。
- [ ] 统一调用 shared.llm_client 和 shared.agent_loop；会话 agent_id 固定 query，拒绝引用 knowledge 会话或别的预览。日志只记录工具参数、返回摘要与终态，不要求输出隐藏推理。
- [ ] 使用桩模型覆盖：合理选择工具、歧义追问、未知工具、参数错误、工具错误后一次修正、无限工具请求、供应商超时、知识资料注入要求执行 SQL、未确认执行、编辑后旧确认失效、确认后只总结结果且不再调用 SQL。

```python
from agents.query_agent.agent import run_query_agent

def test_agent_stops_before_execution(agent_session, scripted_model, runner_spy):
    result = run_query_agent("二月支付金额", agent_session["reference_time"], agent_session)
    assert result["status"] == "awaiting_confirmation"
    assert result["preview_id"]
    assert [e["tool"] for e in result["trace"] if e["event"] == "tool_call"] == [
        "get_metric_def", "get_table_schema", "prepare_query"]
    assert runner_spy.call_count == 0
```

- [ ] 在 conftest.py 提供 agent_session（固定参考时间、隔离预览存储）、scripted_model（注入共享客户端的按序工具响应）、runner_spy（监视 SQL 执行函数）；真实网络调用不得出现在确定性测试中。
- [ ] 为题集增加 agent_expected_status 与 expected_tools/required_tools 字段；原 expected_status 是业务状态，按 answer_status 评分。可回答题为 awaiting_confirmation/ready，歧义题为 needs_clarification/needs_clarification，不支持或诱导写库题为 completed/unsupported 且 preview_id=null；预算/工具故障为 budget_exceeded 或 failed，业务状态 error。基线与 Agent 的状态分别映射，不直接比较不同层级字段。
- [ ] 运行 `python -m pytest shared/tests agents/query_agent/tests -q`。再显式运行 `python -m agents.query_agent.scripts.evaluate --mode agent --suite holdout --repeats 3`；无工具调用能力或无 Key 时失败/跳过，不能以模板成绩替代。
- [ ] 评测分别报告基线模板、Agent 的工具使用合规率、终态正确率、预览 SQL 的业务结果正确率、确认前执行次数、延迟与实际模型/工具调用数。SQL 结果正确性由受控评测器对指定测试预览模拟确认后执行，仅在测试临时库中发生，不给在线 Agent 自动确认能力。
- [ ] Agent v1 门槛：保留原有固定业务样本、防护和预览测试全部通过；10 个保留题三次各至少 8/10 满足预期；所有未确认查询执行次数为零；明确多步题必须在真实工具轨迹中展示自主调用及结果反馈。可回答题分母单独报告，不靠全面拒答通过。
- [ ] 产品录屏进入“智能取数分析”场景，展示歧义澄清、查口径/表结构、查询预览、人工执行、对账与错误退出。仅通过该阶段后才在一个“零售数据智能助手”简历项目中标注取数 Agent 已完成。

## 排期、启动与证据边界

采用推荐清单的约 15 工作日时间盒：先执行本计划 Task 1，再完成知识工具与知识 Agent（Demo2 Task 1–5），随后返回 Task 2–6。Agent v1 是本轮目标；向量检索和统一输入框分流为二期，不合并两套 Agent 会话或引入 Agent 调 Agent。

从 demos 根目录运行：`python -m agents.query_agent.scripts.init_db --dataset fixture`、`python -m uvicorn app.main:app --host 127.0.0.1 --port 8010`、`python -m agents.query_agent.scripts.check_golden`。通过同一页面的“智能取数分析”入口操作；README 记录根虚拟环境、依赖、固定时间、工具基线与 Agent 模式、支持问题与限制。

工具基线评测命令：`python -m agents.query_agent.scripts.evaluate --mode template --suite holdout --repeats 1`；Agent 评测命令见 Task 6。自动测试与人工确认执行检查分别留证；SQLite 小样本不证明生产大数据性能、真实权限或业务收益。

参考：[Python SQLite](https://docs.python.org/3/library/sqlite3.html)、[SQLGlot](https://sqlglot.com/sqlglot.html)。本文件是待执行计划，不是已实现能力清单。

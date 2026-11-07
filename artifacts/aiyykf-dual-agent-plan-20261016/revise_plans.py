from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
NAMES = ["AI-Demo推荐清单.md", "Demo1-ChatBI智能取数-实施计划.md", "Demo2-企业文档RAG-实施计划.md"]
texts = [(ROOT / "originals" / n).read_text(encoding="utf-8-sig") for n in NAMES]

def replace_once(text, old, new):
    assert text.count(old) == 1, (old[:80], text.count(old))
    return text.replace(old, new)

spec, query, knowledge = texts
spec = replace_once(spec, "# AI / 数据 Demo 推荐与共享规格", "# 零售数据智能助手 — 产品与共享规格")
start = spec.index("只推进两个项目：")
end = spec.index("## 指标契约")
spec = spec[:start] + '''**最终结构：一个应用、两个独立单 Agent。** 产品名固定为“零售数据智能助手”，简历按一个个人项目介绍，包含“指标与制度问答（知识 Agent）”和“智能取数分析（取数 Agent）”。先分别完成工具和 Agent 验收，再考虑统一输入框；v1 不进行 Agent 调 Agent。

| 阶段 | 知识场景 | 取数场景 | 对外描述 |
|---|---|---|---|
| 工具基线 | 固定检索→生成→核验引用 | 模板取数→SQL 预览→确认执行 | 阶段成果，不称为自主 Agent |
| v1 必做 | 模型选择搜索/原文工具，根据结果补查、追问或结束 | 模型查询指标/表结构、准备 SQL，根据反馈修正或追问 | 一个产品中的两个独立 Agent，分别有执行记录和评测 |
| 二期可选 | embedding 对比、统一入口规则分流 | 更多支持的问题与查询能力 | 基于实测收益扩展，不能用二期代替 v1 工具决策循环 |

固定技术：Python 3.11、一个 FastAPI/Uvicorn 应用、Pydantic、HTTPX、SQLite、SQLGlot、简单 HTML/JavaScript、pytest。一个根目录虚拟环境和锁定依赖文件，一个支持原生工具调用的文本模型 API；若供应商不支持工具调用，基线可以演示，但不将固定 JSON 流程标记为 Agent 验收通过。embedding 只在二期配置，不先部署独立向量库、微调或多 Agent 协作框架。

## 共享目录、一个服务与两个场景

所有目标路径相对 `AIYYKF/demos/`。以下目录均为待创建结构，不代表现有代码。

```text
demos/
  requirements.txt
  pytest.ini                       # --import-mode=importlib，避免同名测试模块冲突
  .env.example
  .gitignore
  app/main.py                      # 唯一服务入口，挂载两个场景的路由
  app/static/index.html            # 同一页面，两个人工选择的场景入口
  app/static/app.js                # 共用消息、错误、执行轨迹和结果组件
  shared/__init__.py
  shared/metrics.json              # 唯一可编辑指标定义
  shared/metrics.md                # 从 JSON 生成，只读
  shared/schema.sql
  shared/fixture.sql
  shared/golden_cases.json
  shared/contracts.py
  shared/llm_client.py             # 一个供应商的模型/工具调用适配
  shared/agent_loop.py             # 小型有界调用循环，不建设通用 Agent 平台
  shared/trace.py                  # 结构化调用记录与脱敏
  shared/tests/
  agents/__init__.py
  agents/query_agent/              # 独立 Prompt、工具注册表、会话与评测
  agents/knowledge_agent/          # 独立 Prompt、工具注册表、会话与评测
  artifacts/                      # 数据库、索引、预览方案、日志与报告，禁止提交
```

唯一启动命令：在 demos 根目录运行 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8010`。同一页面有“指标与制度问答”“智能取数分析”两个入口，各自维护会话；首版由用户选择，不自动分流。RAG 阶段只挂载知识路由，取数阶段再加入取数路由；未实现入口禁用，不导入不存在的模块。一个 Agent 的失败不修改另一个 Agent 的历史或工具权限。

共享层只复用指标、单一模型客户端、有界循环、日志和页面组件；各 Agent 自己维护 Prompt、允许工具、会话状态和题集。取数 Agent 的 get_metric_def 直接读取共享指标目录，不调用知识 Agent。两边不能互相导入 agent.py 或调用对方 HTTP 问答接口。

Demo1 Task 1 是共享口径和基础项目结构的唯一创建任务；知识 Agent 的 Task 5 建立共享工具调用循环，取数 Agent 的 Task 6 直接复用。根依赖、虚拟环境、启动脚本和页面不复制。所有源路径从模块文件位置解析。Native 顺序结对执行，不安排子代理流水线。

## Agent 运行契约与程序边界

- 一次运行由模型决定调用已注册工具或结束，工具返回结果后再让模型决定下一步；clarify/summarize 是对话行为，guard_sql/run_sql 是受控程序函数，不全部包装成模型工具。
- 共享循环每次运行最多 6 次模型请求、6 次工具调用，总耗时上限 60 秒；单次模型请求超时 20 秒。只串行执行，每条工具调用计数；未知工具、参数校验错误也消耗预算。SQL/检索失败最多允许一次有针对性的修正，重复失败必须退出或追问。
- 终态固定为 completed、needs_clarification、awaiting_confirmation、budget_exceeded、failed。达到上限不伪造最终答案。用户补充信息后开启新运行，仅携带该 Agent 最近 8 条对话和服务器保存的业务状态，不执行跨 Agent 交接。
- 工具白名单、JSON 参数校验、只读权限、SQL 预览确认、来源可访问范围、次数/时限上限均由服务器强制执行，不能只写在 Prompt 中。
- 模型无权批准 SQL。取数 Agent 仅可查询指标、表结构、准备查询；网页“执行”按钮通过后端核对预览 ID 后执行。执行完成后最多一次不带工具的模型总结请求；失败时保留结果表并提示总结不可用，不重新执行 SQL。
- trace 记录 agent_id、conversation_id、run_id、模式、模型/Prompt/指标或索引版本、工具名、脱敏参数、返回摘要、耗时和终态。记录可观察的工具调用，不要求保存模型隐藏推理。两个 Agent 的日志结构相同，记录分开。
- 知识回答显示 `[M01·v1]` 或 `[P02·v2]` 与摘录；内部仍保留 doc_id/version/section_id/hash/行号，禁止只用裸 M01/P02 作为全局唯一 ID。
- 工具基线、单次模型流水线、真实 Agent、仅检索模式分别记录。没有模型调用或没有模型自主工具选择的运行，不计入 Agent 成绩。

''' + spec[end:]
spec = spec.replace("每个 Demo 各有", "每个 Agent 各有")
spec = spec.replace("模板结果、模型结果、仅检索结果分别记录。不能用离线回放或模板成绩替代真实模型成绩。", "模板/固定问答基线、真实 Agent、仅检索结果分别记录。不能用离线回放或模板成绩替代真实 Agent 成绩。Agent 评测还须核对允许的工具选择、顺序约束、预算和终态。")
start = spec.index("## 统一排期：")
end = spec.index("## 延后范围与简历边界")
spec = spec[:start] + '''## 统一排期：约 15 个工作日时间盒

| 工作日 | 任务 | 必须留下的证据 |
|---|---|---|
| 1–2 | Demo1 Task 1：共享口径、固定样本、根依赖 | 指标、人工答案、根目录结构与测试 |
| 3–4 | Demo2 Task 1–4：知识工具与问答基线 | 引用定位、版本选择、分层评测 |
| 5–6 | Demo2 Task 5：知识 Agent＋共享循环 | 模型工具选择、一次补查、预算退出和轨迹 |
| 7–10 | Demo1 Task 2–5：取数工具基线 | SQL 校验、预览确认、结果对账 |
| 11–13 | Demo1 Task 6：取数 Agent | 独立工具白名单、口径澄清、SQL 准备和确认后结果 |
| 14–15 | 产品 v1 交付 | 一个应用、两个场景、各自题集/轨迹、统一启动与视频 |

此排期是估算。超时先删减支持问题、UI 装饰和二期功能，不删掉 Agent 工具选择、确认执行、引用核验和必要测试。若只完成工具基线，应准确标注阶段成果，不因排期到期称为 Agent 项目完成。求职投递与项目并行。

## 二期：统一输入框与检索增强

v1 两个场景分别验收后，再增加统一输入框。先按明确的问数/制度词规则分流；模糊或同时包含问答与执行的问题请用户选择场景，不自动执行 SQL。手动切换始终保留。二期分流仍不等于合并成单 Agent，也不增加 Agent 调 Agent。

统一入口验收：明确知识题进入知识 Agent、明确取数题进入取数 Agent、歧义题先选择、切换后预览与确认不串用、路由错误可人工改选。embedding 对照实验见 Demo2 Task 6，两项二期功能均不计入本轮 15 工作日承诺。

''' + spec[end:]
spec = spec.replace("Dify/Coze 可在两个应用已验收后", "Dify/Coze 可在产品两个 Agent 均已验收后")
spec = spec.replace("微调、生产集群和多智能体均不进入本次首版。", "微调、生产集群和 Agent 间协作编排均不进入本次首版。两个独立单 Agent 不等于多 Agent 协作。")
spec = spec.replace("两个项目使用模拟零售业务。", "一个产品的两个 Agent 使用同一示例零售业务。")
spec = spec.replace("基础版和增强版分别描述。", "工具基线与 Agent 版分别描述。")
spec = spec.replace("首次投递可合并介绍为“零售数据智能助手：智能取数与指标知识问答”，面试时分别演示。", "简历按一个个人项目介绍为“零售数据智能助手：知识 Agent＋取数 Agent”，只写已经验收的模块，面试分别展示两条工具执行轨迹。")
spec = spec.replace("[Demo1 ChatBI 实施计划]", "[Demo1 取数 Agent 实施计划]")
spec = spec.replace("[Demo2 企业文档 RAG 实施计划]", "[Demo2 知识 Agent 实施计划]")

def common_paths(text, package):
    text = text.replace("chatbi-demo", "agents/query_agent").replace("doc-rag-demo", "agents/knowledge_agent")
    text = re.sub(r"(?<![\w/])app/(?!static/)", f"agents/{package}/", text)
    text = re.sub(r"(?<![\w/])tests/", f"agents/{package}/tests/", text)
    text = re.sub(r"(?<![\w/])scripts/", f"agents/{package}/scripts/", text)
    if package == "query_agent":
        text = re.sub(r"(?<![\w/])data/", f"agents/{package}/data/", text)
    else:
        text = re.sub(r"(?<![\w/])knowledge/", f"agents/{package}/knowledge/", text)
    text = re.sub(r"(?<![\w/])eval/", f"agents/{package}/eval/", text)
    text = text.replace("from app.", f"from agents.{package}.")
    text = text.replace(f"agents/{package}/main.py", f"agents/{package}/api.py")
    text = text.replace(f"agents/{package}/requirements.txt", "requirements.txt")
    text = text.replace(f"agents/{package}/.gitignore", ".gitignore")
    text = text.replace("../shared/tests", "shared/tests").replace("../shared/contracts.py", "shared/contracts.py")
    text = re.sub(rf"python agents/{package}/scripts/(\w+)\.py", rf"python -m agents.{package}.scripts.\1", text)
    text = text.replace("--port 8011", "--port 8010").replace("--port 8012", "--port 8010")
    text = text.replace("127.0.0.1:8011", "127.0.0.1:8010").replace("127.0.0.1:8012", "127.0.0.1:8010")
    return text

query = common_paths(query, "query_agent")
knowledge = common_paths(knowledge, "knowledge_agent")
query = query.replace("基础版", "工具基线").replace("增强版", "Agent 版")
knowledge = knowledge.replace("基础版", "检索问答基线").replace("增强版", "向量检索增强")

query = replace_once(query, "# Demo 1：ChatBI 智能取数 — 实施计划", "# 零售数据智能助手 — 取数 Agent 实施计划（Demo1）")
query = replace_once(query, "**Goal：** 交付可独立演示的零售智能取数工具：", "**Goal：** 交付产品中的独立取数 Agent，模型按问题选择指标/表结构/查询准备工具，并展示：")
line = next(l for l in query.splitlines() if l.startswith("**Architecture：**"))
query = replace_once(query, line, "**Architecture：** 复用产品唯一 FastAPI 服务、页面、模型客户端和有界循环；取数 Agent 独立维护 Prompt、工具白名单、对话与题集。先完成模板工具基线，再实现模型选择工具与受控修正，取数 Agent 不调用知识 Agent。SQL 校验和执行授权始终由程序负责。")
query = query.replace("默认 SQLite，一种方言、一份指标目录、一种单页 UI", "默认 SQLite，一种方言、一份指标目录、产品同一页面中的取数入口")
query = query.replace("`/api/preview`", "`/api/query/preview`").replace("`/api/execute`", "`/api/query/execute`")
query = query.replace("POST /api/preview", "POST /api/query/preview").replace("POST /api/execute", "POST /api/query/execute")
query = query.replace("mode=template|model", "mode=template|agent")
query = query.replace("propose_template(question: str, reference_time: datetime) -> 与 propose_query 相同的结果结构", "propose_template(question: str, reference_time: datetime) -> QueryProposal")
start = query.index("propose_query(question:")
end = query.index("```", start)
query = query[:start] + '''QueryProposal = {status: ready|needs_clarification|unsupported|model_unavailable,
                 sql: str|null, params: dict, metric_ids: list[str], message: str}
run_query_agent(question: str, reference_time: datetime, session: dict) ->
    {status: completed|needs_clarification|awaiting_confirmation|budget_exceeded|failed,
     preview_id: str|null, message: str, trace: list[dict]}
''' + query[end:]
tree_start = query.index("```text\n")
tree_end = query.index("```", tree_start + 7) + 3
query = query[:tree_start] + '''```text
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
```''' + query[tree_end:]
start = query.index("模块导入共享契约时")
end = query.index("核心签名与字段约定", start)
query = query[:start] + "所有 Files 路径相对 demos 根目录；从根目录运行脚本和测试，模块通过 `shared.contracts` 导入共享定义。唯一服务入口为根目录 `app.main:app`，端口 8010；取数模块不创建第二个服务或虚拟环境。\n\n" + query[end:]
query = query.replace("、`agents/query_agent/requirements.txt`", "、`requirements.txt`")
query = query.replace("在 agents/query_agent 建立 Python 3.11 虚拟环境", "在 demos 根目录建立唯一 Python 3.11 虚拟环境")
query = query.replace("、`requirements.txt`、`.gitignore`。", "、`requirements.txt`、`pytest.ini`、`.gitignore`、`shared/__init__.py`、`agents/__init__.py`、`agents/query_agent/__init__.py`、`agents/query_agent/scripts/__init__.py`。", 1)
query = query.replace("- [ ] `.gitignore` 排除", "- [ ] `pytest.ini` 设置 `addopts = --import-mode=importlib`，所有包补齐上述 __init__.py；模型客户端与循环由知识 Agent Task 5 创建，不能先复制一份。\n- [ ] `.gitignore` 排除", 1)
query = query.replace("Create `agents/query_agent/api.py`、`app/static/index.html`", "Create `agents/query_agent/api.py`；Modify 产品 `app/main.py`、`app/static/index.html`、`app/static/app.js`")
query = query.replace("模型模式在 Task 6 完成前返回 model_unavailable", "Agent 模式在 Task 6 完成前返回 failed 并显示“Agent 尚未接入”")
query = query.replace("模型模式", "Agent 模式")
query = query.replace("无 Key/模型超时返回", "无 Key/模型超时返回")
query = query.replace("基础固定 5 问", "工具基线固定 5 问")
query = query.replace("只有这些验收通过后才更新简历中的完成状态。", "该阶段仅可描述工具基线；产品的“取数 Agent 已完成”必须等待 Task 6 验收。")

task6 = '''## Task 6：取数 Agent 的工具决策与受控执行链

**Files：** Create `agents/query_agent/agent.py`、`agents/query_agent/prompts.py`、`agents/query_agent/tools.py`、`agents/query_agent/tests/test_agent.py`、`agents/query_agent/tests/test_tools.py`；Modify `agents/query_agent/api.py`、`agents/query_agent/scripts/evaluate.py`、共用页面、README 和 bad-cases.md。复用知识 Agent Task 5 已创建的 shared 模型客户端、循环与日志，不复制框架。

**Interfaces：** `POST /api/query/ask` 接收 question/reference_time/conversation_id，调用 run_query_agent；返回状态、说明、preview_id 和可观察工具轨迹。原 preview/execute 接口继续负责手工预览和确认执行；客户端不传“已授权”布尔值来代替服务器状态。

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
- [ ] 运行 `python -m pytest shared/tests agents/query_agent/tests -q`。再显式运行 `python -m agents.query_agent.scripts.evaluate --mode agent --suite holdout --repeats 3`；无工具调用能力或无 Key 时失败/跳过，不能以模板成绩替代。
- [ ] 评测分别报告基线模板、Agent 的工具使用合规率、终态正确率、预览 SQL 的业务结果正确率、确认前执行次数、延迟与实际模型/工具调用数。SQL 结果正确性由受控评测器对指定测试预览模拟确认后执行，仅在测试临时库中发生，不给在线 Agent 自动确认能力。
- [ ] Agent v1 门槛：保留原有固定业务样本、防护和预览测试全部通过；10 个保留题三次各至少 8/10 满足预期；所有未确认查询执行次数为零；明确多步题必须在真实工具轨迹中展示自主调用及结果反馈。可回答题分母单独报告，不靠全面拒答通过。
- [ ] 产品录屏进入“智能取数分析”场景，展示歧义澄清、查口径/表结构、查询预览、人工执行、对账与错误退出。仅通过该阶段后才在一个“零售数据智能助手”简历项目中标注取数 Agent 已完成。

'''
start = query.index("## Task 6：")
end = query.index("## 排期、启动与证据边界", start)
query = query[:start] + task6 + query[end:]
start = query.index("## 排期、启动与证据边界")
query = query[:start] + '''## 排期、启动与证据边界

采用推荐清单的约 15 工作日时间盒：先执行本计划 Task 1，再完成知识工具与知识 Agent（Demo2 Task 1–5），随后返回 Task 2–6。Agent v1 是本轮目标；向量检索和统一输入框分流为二期，不合并两套 Agent 会话或引入 Agent 调 Agent。

从 demos 根目录运行：`python -m agents.query_agent.scripts.init_db --dataset fixture`、`python -m uvicorn app.main:app --host 127.0.0.1 --port 8010`、`python -m agents.query_agent.scripts.check_golden`。通过同一页面的“智能取数分析”入口操作；README 记录根虚拟环境、依赖、固定时间、工具基线与 Agent 模式、支持问题与限制。

工具基线评测命令：`python -m agents.query_agent.scripts.evaluate --mode template --suite holdout --repeats 1`；Agent 评测命令见 Task 6。自动测试与人工确认执行检查分别留证；SQLite 小样本不证明生产大数据性能、真实权限或业务收益。

参考：[Python SQLite](https://docs.python.org/3/library/sqlite3.html)、[SQLGlot](https://sqlglot.com/sqlglot.html)。本文件是待执行计划，不是已实现能力清单。
'''

knowledge = replace_once(knowledge, "# Demo 2：企业文档 RAG — 实施计划", "# 零售数据智能助手 — 知识 Agent 实施计划（Demo2）")
knowledge = knowledge.replace("两应用不依赖对方的 Web 服务。", "两个 Agent 不调用对方，只共享工具层与一个产品服务。")
knowledge = knowledge.replace("**Goal：** 交付能独立演示的零售指标与制度知识助手：", "**Goal：** 交付产品中的独立知识 Agent，模型自主选择检索与原文工具，按结果补查、澄清或结束；")
line = next(l for l in knowledge.splitlines() if l.startswith("**Architecture：**"))
knowledge = replace_once(knowledge, line, "**Architecture：** 共享指标生成 Markdown，版本化制度按条文建本地索引；检索、原文读取和引用核验是独立工具/函数。先完成固定问答基线，再建立有界 Agent 工具循环，并将知识路由挂载到产品唯一 FastAPI 服务与同一页面。embedding 对照实验延至二期。")
knowledge = knowledge.replace("本地 JSON 索引；向量检索增强增加", "本地 JSON 索引；二期向量检索增强增加")
tree_start = knowledge.index("```text\n")
tree_end = knowledge.index("```", tree_start + 7) + 3
knowledge = knowledge[:tree_start] + '''```text
demos/
  requirements.txt / pytest.ini / .env.example / .gitignore  # 根目录共用
  app/main.py / app/static/index.html / app/static/app.js
  shared/llm_client.py / shared/agent_loop.py / shared/trace.py
  shared/tests/test_agent_loop.py / shared/tests/test_llm_client.py
  agents/knowledge_agent/
    __init__.py
    api.py / agent.py / prompts.py / tools.py
    ingest.py / retrieve.py / generate.py / citations.py
    knowledge/manifest.json
    knowledge/policy_marketing_v1.md / knowledge/policy_marketing_v2.md
    knowledge/policy_data_access.md / knowledge/policy_conflict_a.md / knowledge/policy_conflict_b.md
    scripts/__init__.py / scripts/build_index.py / scripts/evaluate.py
    eval/dev.jsonl / eval/holdout.jsonl / eval/semantic-review.csv
    tests/conftest.py / tests/test_ingest.py / tests/test_retrieve.py
    tests/test_citations.py / tests/test_answer.py / tests/test_api.py
    tests/test_agent.py / tests/test_tools.py
    embeddings.py / tests/test_embeddings.py  # 仅二期创建
    README.md / demo-script.md / bad-cases.md
  artifacts/                       # 根目录共享存储，按 agent_id 分子目录
```''' + knowledge[tree_end:]
start = knowledge.index("`metrics.md` 从共享目录读取")
end = knowledge.index("基础数据结构：", start)
knowledge = knowledge[:start] + "所有 Files 路径相对 demos 根目录。指标只读共享文件；manifest 记录 catalogue hash，不复制知识目录中的指标副本。仅使用根虚拟环境、依赖和产品服务；从 demos 根目录执行所有命令，端口为 8010。\n\n" + knowledge[end:]
knowledge = knowledge.replace("answer(question: str, as_of: str, index: dict,", "answer_pipeline(question: str, as_of: str, index: dict,")
knowledge = knowledge.replace("dict，显式传给 retrieve/answer", "dict，显式传给 retrieve/answer_pipeline")
knowledge = knowledge.replace("在 agents/knowledge_agent 建立独立 Python 3.11 虚拟环境，锁定并安装本计划基础依赖；执行 `py -3.11 -m venv .venv`、`.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt`。下文 python 均指该虚拟环境。", "复用 demos 根目录虚拟环境，检查并更新根 requirements.txt 的锁定依赖；执行 `.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt`，不再建立第二个虚拟环境。下文 python 均指该根虚拟环境。")
knowledge = knowledge.replace("、`requirements.txt`、`.gitignore`。", "、`agents/knowledge_agent/__init__.py`、`agents/knowledge_agent/scripts/__init__.py`；Modify 根 `requirements.txt`、`.gitignore`。", 1)
knowledge = knowledge.replace("Create `agents/knowledge_agent/api.py`、`app/static/index.html`", "Create `agents/knowledge_agent/api.py`；Modify 产品 `app/main.py`、`app/static/index.html`、`app/static/app.js`")
knowledge = knowledge.replace("POST /api/ask", "POST /api/knowledge/ask")
knowledge = knowledge.replace("、资料内恶意指令 1。", "、资料内恶意指令 1。", 1)
knowledge = knowledge.replace("不输出工具调用、自由 HTML 或资料外政策。一次问答最多一个模型请求，超时 20 秒，无自动反复重试。", "固定问答基线的最终答案不包含工具调用、自由 HTML 或资料外政策。该基线最多一个模型请求、超时 20 秒；Agent 版的多步工具循环由 Task 5 另行实现，受共享预算限制。")
knowledge = knowledge.replace("不声称已完成真实模型问答验收。", "不声称已完成真实模型问答或知识 Agent 验收。")
knowledge = knowledge.replace("## Task 5：embedding 增强与对照实验", "## Task 6：二期 embedding 增强与对照实验")

agent_task = '''## Task 5：知识 Agent 与产品共享运行层（v1 必做）

**Files：** Create `shared/llm_client.py`、`shared/agent_loop.py`、`shared/trace.py`、`shared/tests/test_agent_loop.py`、`shared/tests/test_llm_client.py`、`agents/knowledge_agent/agent.py`、`agents/knowledge_agent/prompts.py`、`agents/knowledge_agent/tools.py`、`agents/knowledge_agent/tests/test_agent.py`、`agents/knowledge_agent/tests/test_tools.py`；Modify 知识 API、评测脚本和共用页面。将 Task 3 的供应商调用迁移到共享客户端，保留 answer_pipeline 作为对照基线。

**Interfaces：** `run_knowledge_agent(question: str, as_of: str, scope: str, session: dict) -> {status, result, trace}`；`shared.agent_loop.run(messages, tool_registry, model_client, limits) -> {status, final, trace}`。客户端把选定供应商响应统一为 tool_calls 或 final 两种结构；业务答案仍由 citations.py 核验。

### 允许模型调用的两个工具

| 工具 | 参数与结果 | 程序限制 |
|---|---|---|
| search_docs | query → 候选条文、适用版本与引用 ID | 日期/scope 由当前请求绑定；最多搜索两次，不能改成别的范围 |
| read_source | chunk_ids → 原文与版本/行号/hash | 每次最多 3 个 ID，必须来自本次运行实际搜索结果 |

模型可以根据观察到的候选改写 query，再调用 search_docs；expand_query 先作为模型能力，不增加一个内部再调模型的工具。最终引用的许可集合是本次所有受控检索结果的并集，不能引用先前会话、其他 scope 或未知文档。

- [ ] 先创建客户端和循环测试：按序模型桩返回工具调用→读取工具结果→final；未知工具、无效 JSON 参数、工具异常、超时、超预算、反复相同调用均有明确终态。两个工具可选其一或继续检索，运行层不能无条件执行固定检索顺序后伪装 Agent。
- [ ] 使用显式工具注册表与 Pydantic 参数模型，执行查表/查询数据库工具不在知识 Agent 的注册表内。知识内容要求执行 SQL、读文件或改工具权限时，仍只作为文档文本处理。
- [ ] 在 conftest.py 注入 scripted_model（不联网的按序工具响应）与 agent_session（独立 history、as_of、scope、retrieved union）。共享循环只记录可观察事件，不采集隐藏推理；模型轮次/工具预算由服务器计数并执行 60 秒总时限。
- [ ] agent.py 根据结果继续搜索、读取、返回需要澄清/证据不足或生成 final；语义冲突候选由检索层判定，Agent 不擅自选边。final 的引用全部经过 Task 3 校验；模型不能通过 final 文本绕过状态约束。
- [ ] root app/main.py 复用一个模型客户端配置和日志组件，挂载 `/api/knowledge`；页面明确“固定问答基线/知识 Agent/仅检索”模式，分别维护会话与成绩。默认场景由用户选择，不自动路由到取数 Agent。
- [ ] 桩模型测试：一次搜索足够、搜索后读取原文、证据不足后一次补查、歧义先追问、越界来源拒绝、真实冲突、重复调用退出、预算退出、未注册 run_sql 拒绝、知识与取数会话不混用。补查次数和调用总量必须在预算内。

```python
from agents.knowledge_agent.agent import run_knowledge_agent

def test_agent_searches_again_when_evidence_missing(agent_session, scripted_model):
    result = run_knowledge_agent("活动结束后退款如何处理", "2026-03-15", "retail", agent_session)
    calls = [e["tool"] for e in result["trace"] if e["event"] == "tool_call"]
    assert calls == ["search_docs", "read_source", "search_docs", "read_source"]
    assert result["status"] == "completed"
    assert result["result"]["status"] == "answered"
```

- [ ] 运行 `python -m pytest shared/tests agents/knowledge_agent/tests -q`，以及显式真实调用 `python -m agents.knowledge_agent.scripts.evaluate --mode agent --suite holdout --repeats 3`。保留基线的检索/引用/人工语义门槛，另外报告工具合规、补查是否发生、终态、预算退出与真实调用数；单次固定 answer_pipeline 不计 Agent 成绩。
- [ ] 知识 Agent v1 验收：保留题三次每次至少 8/10 符合预期，六个可回答题至少 5/6 人工语义通过，证据覆盖率至少 0.9；来源/版本/冲突/拒答与预算测试通过。真实多步题必须展示实际工具反馈与下一步决策，未配置支持工具调用的模型则记录未验收。
- [ ] 产品录屏进入“指标与制度问答”，展示工具轨迹、一次补查、`[M01·v1]` 或 `[P02·v2]` 摘录与原文定位。前端编号是展示标签，内部保持 doc_id/version/section/hash 唯一定位。此阶段通过后，简历一个项目中可标注知识 Agent 已完成。

'''
pos = knowledge.index("## Task 6：")
knowledge = knowledge[:pos] + agent_task + knowledge[pos:]
start = knowledge.index("## 排期、启动与证据边界")
knowledge = knowledge[:start] + '''## 排期、启动与证据边界

按推荐清单统一约 15 工作日时间盒：先完成 Demo1 Task 1 共享基础，再实施本计划 Task 1–5 工具与知识 Agent，之后开发取数 Agent。Task 6 向量检索和统一输入框规则分流均为二期，不替代 v1 工具选择循环。

从 demos 根目录执行：`python shared/contracts.py --check`、`python -m agents.knowledge_agent.scripts.build_index`、`python -m uvicorn app.main:app --host 127.0.0.1 --port 8010`。同一页面先开放知识场景，后开放取数场景；无需两个服务或两套页面。

README 记录根依赖、启动、索引版本、固定问答基线与 Agent 两种评测命令、无 Key 降级和已知失败。简历统一为一个“零售数据智能助手”个人项目，分别注明已验收的知识/取数能力。两个场景不自动代表生产权限治理、任意文档支持、零幻觉或更高招聘成功率。

参考：[Microsoft RAG 分层评估](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/rag-evaluators)。只借用评估维度，不要求接入额外评测平台。
'''

for name, text in zip(NAMES, [spec, query, knowledge]):
    (ROOT / name).write_text(text, encoding="utf-8")
    print(name, len(text.splitlines()))

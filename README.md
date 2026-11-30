# AIYYKF — 求职材料与作品集工作区

> **当前重构状态（2026-11-24）**：AIYYKF为两个业务入口与四项后台任务。操作流程见[产品说明](demos/aiyykf/README.md)，验证与限制见[F验收](demos/aiyykf/reports/refactor-f/acceptance.md)。以下旧方案与评测记录保留其原日期含义。

一个受控查询的中文 ChatBI（模型不写 SQL，只产出查询意图）+ 企业制度 RAG 助手。
本仓库同时是**求职材料库**和**作品集工作区**：目标岗位是
「AI 数据工程师 / AI 应用开发（数据方向）」，把 9 年大数据开发经验落到可演示的代码上。

> 主项目见 [`demos/aiyykf/`](demos/aiyykf/) —— 完整 README 在那里。
>
> **定位口径（2026-11-22 终态）**：作品集叙事是「明细宽表 + 口径定义 + 查询时聚合
> + AI 消费应用」——真实企业给 ChatBI 供数的主流形态（明细宽表供自由聚合与下钻、
> 指标目录作语义层防瞎算、聚合查询时现算、口径只按当前版出数）；DM 行级视图是
> 唯一消费入口（fail-closed），受控编译器按口径定义生成 GROUP BY SQL。

## 本机已部署入口

正式页面：<http://127.0.0.1:5173>。日常使用先启动Docker Desktop，再双击 [启动入口](demos/aiyykf/start-serving.vbs)；另有 [状态检查](demos/aiyykf/status-serving.vbs) 和 [停止入口](demos/aiyykf/stop-serving.vbs)。这些入口保留现有数据，不执行模型提问。详见 [日常使用说明](demos/aiyykf/README.md) 和 [启停验证记录](docs/plans/66-本地启停入口与运行验证.md)。

## 新环境开发

按 [当前开发启动说明](demos/aiyykf/README.md#新环境本机开发) 安装 Python 3.12、Node 24 和依赖，启动后用 `demo` / `demo` 登录。
在管理后台通过“数据与指标”下载模板、上传CSV、校验预览并确认切换；在“系统设置”配置自己的模型连接，实际提问正常计费。

`demo-one-command.sh` 和旧生成/激活HTTP示例属于历史演示流程，调用的旧写入口已返回410，不用于当前版本上手。仓库不包含本机运行数据、模型密钥或正式数据卷；`start-serving.vbs` 仅控制已完成本机部署的环境。

## 目录结构

| 路径 | 内容 |
|---|---|
| [`demos/aiyykf/`](demos/aiyykf/) | **主项目**：FastAPI + LangGraph + React 的 ChatBI / RAG 双 Agent 系统 |
| [`docs/plans/`](docs/plans/) | **全部计划文档的唯一编辑源**，当前目录与执行状态见其中索引 |
| [`docs/learning/`](docs/learning/) | 通用知识主线与学习计划（含历史版本存档） |
| [`求职材料/`](求职材料/) | 简历、市场分析、冲刺计划、真实业务场景设计 |
| [`artifacts/`](artifacts/) | 各次方案评审（council）产出、UI 效果图集 v1/v2 |

## 三条改造主线（`docs/plans/`）

| 计划 | 覆盖 | 任务 |
|---|---|---|
| [08 岗位驱动的能力补强与作品集收口](docs/plans/08-岗位驱动的能力补强与作品集收口修改计划.md) | 工程化收口、口径版本链、可解释性答案卡 | T30–T37 |
| [09 把 9 年数据工程经验装进 demo](docs/plans/09-把9年数据工程经验装进demo-经验映射与改造计划.md) | **供数侧**：口径卡、质量规则库、数据产品供给（T40 管道定位为造数脚本） | T40–T45 |
| [10 企业知识库 RAG 模块深化](docs/plans/10-企业知识库RAG模块深化计划-切分策略与检索调优闭环.md) | **知识库侧**：切片策略、召回排序调优、知识库质量评测 | T50–T56 |
| [25 查询时聚合与口径单版化改造](docs/plans/25-查询时聚合与口径单版化改造计划.md) | **供数形态收敛**：明细宽表 + 口径定义 + 查询时聚合（DM 行级化、聚合移入编译、口径只出最新版、前端口径语义同步） | **已执行**（2026-11-22） |

00–07 是更早的实施计划，保留作历史依据。

**执行顺序**：08 是技术线，09/10 是内容线。09 的核心三件（T40 数仓分层 / T41 口径卡 /
T42 质量规则库）必须先做，08-T32 口径版本链才能落在 DWD→ADS 上；10 与 09 无代码依赖、
可并行。收口一律是 T45 经验映射表 —— 在代码到位前写映射表等于写愿望清单。

## 当前检查

后端在 `demos/aiyykf/backend` 运行 `python -m pytest -q`；前端在 `demos/aiyykf/frontend` 运行 `npm test` 和 `npm run build`。仓库CI还包含Windows启停控制器的隔离检查。

`docs/plans/verify_plan.py` 仅用于旧规划快照，含本机路径和历史冻结基线，不是当前产品的便携校验或CI门禁。历史证据及限制见 [`docs/plans/README.md`](docs/plans/README.md)。

## 仓库约定

- **单一仓库**：2026-11-07 起由原先的两仓库 + 镜像 + 同步脚本合并而来。
  计划文档曾分散在三处靠手工复制同步，导致 09 计划静默丢失一整节；
  现在只有 `docs/plans/` 一个计划目录，这类事故从结构上消失。
- **换行符统一**：`.gitattributes` 统一以 LF 存储，避免 Windows/Linux 协作产生整文件伪 diff。
- **忽略项**：虚拟环境、`node_modules`、构建产物、缓存、运行时数据（`var/`、`*.sqlite`）、密钥（`.env`）。

## 目标岗位

广州 / 深圳市场调研见
[`demos/aiyykf/docs/职业前景分析_大数据开发_vs_AI应用开发.md`](demos/aiyykf/docs/职业前景分析_大数据开发_vs_AI应用开发.md)。

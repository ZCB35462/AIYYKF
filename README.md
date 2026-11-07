# AIYYKF — 求职材料与作品集工作区

一个受控查询的中文 ChatBI（模型不写 SQL，只产出查询意图）+ 企业制度 RAG 助手。
本仓库同时是**求职材料库**和**作品集工作区**：目标岗位是
「AI 数据工程师 / AI 应用开发（数据方向）」，把 9 年大数据开发经验落到可演示的代码上。

> 主项目见 [`demos/aiyykf/`](demos/aiyykf/) —— 完整 README 在那里。

## 五分钟跑起来

```bash
cd demos/aiyykf
cp .env.example .env      # 填入模型密钥（不填也能跑，Agent 会明说用的是 stub）
bash scripts/demo-one-command.sh
```

脚本会起三个容器（backend / frontend / qdrant）、生成演示数据、激活数据集，
并真问一句「2月的支付成功金额是多少？」把答案原文打出来。
打开 <http://127.0.0.1:5173> 用 `ops_east` / `demo-ops-east` 登录。

只需要 Docker，不需要装 Python 和 Node。

## 目录结构

| 路径 | 内容 |
|---|---|
| [`demos/aiyykf/`](demos/aiyykf/) | **主项目**：FastAPI + LangGraph + React 的 ChatBI / RAG 双 Agent 系统 |
| [`docs/plans/`](docs/plans/) | **全部计划文档的唯一编辑源**（00–10） |
| [`docs/learning/`](docs/learning/) | 通用知识主线与学习计划（含历史版本存档） |
| [`求职材料/`](求职材料/) | 简历、市场分析、冲刺计划、真实业务场景设计 |
| [`artifacts/`](artifacts/) | 各次方案评审（council）产出、UI 效果图集 v1/v2 |

## 三条改造主线（`docs/plans/`）

| 计划 | 覆盖 | 任务 |
|---|---|---|
| [08 岗位驱动的能力补强与作品集收口](docs/plans/08-岗位驱动的能力补强与作品集收口修改计划.md) | 工程化收口、口径版本链、可解释性答案卡 | T30–T37 |
| [09 把 9 年数据工程经验装进 demo](docs/plans/09-把9年数据工程经验装进demo-经验映射与改造计划.md) | **ChatBI 侧**：数仓分层、口径卡、质量规则库、数据产品供给 | T40–T45 |
| [10 企业知识库 RAG 模块深化](docs/plans/10-企业知识库RAG模块深化计划-切分策略与检索调优闭环.md) | **知识库侧**：切片策略、召回排序调优、知识库质量评测 | T50–T56 |

00–07 是更早的实施计划，保留作历史依据。

**执行顺序**：08 是技术线，09/10 是内容线。09 的核心三件（T40 数仓分层 / T41 口径卡 /
T42 质量规则库）必须先做，08-T32 口径版本链才能落在 DWD→ADS 上；10 与 09 无代码依赖、
可并行。收口一律是 T45 经验映射表 —— 在代码到位前写映射表等于写愿望清单。

## 计划文档校验

```bash
python docs/plans/verify_plan.py
```

校验计划里的 Python 代码块可编译、引用的 UI 资产真实存在、产品源码文件未被改动。
详见 [`docs/plans/README.md`](docs/plans/README.md)。

## 仓库约定

- **单一仓库**：2026-11-07 起由原先的两仓库 + 镜像 + 同步脚本合并而来。
  计划文档曾分散在三处靠手工复制同步，导致 09 计划静默丢失一整节；
  现在只有 `docs/plans/` 一个计划目录，这类事故从结构上消失。
- **换行符统一**：`.gitattributes` 统一以 LF 存储，避免 Windows/Linux 协作产生整文件伪 diff。
- **忽略项**：虚拟环境、`node_modules`、构建产物、缓存、运行时数据（`var/`、`*.sqlite`）、密钥（`.env`）。

## 目标岗位

广州 / 深圳市场调研见
[`demos/aiyykf/docs/职业前景分析_大数据开发_vs_AI应用开发.md`](demos/aiyykf/docs/职业前景分析_大数据开发_vs_AI应用开发.md)。

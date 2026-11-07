# AIYYKF 开源同类项目对标报告

> 调研日期：2026-10-25 ｜ 方法：GitHub REST 搜索 API 关键词矩阵（chatbi/chat-bi/text-to-sql/text2sql/nl2sql/natural-language-to-sql/semantic-layer/data-agent/chat-with-your-data/问数，共 97 个仓库、63 个 ≥500★，原始数据 `oss-github-sweep.json`）+ 两路并行深度调研（中文生态 / 国际生态）+ 13 个核心仓库 LICENSE 原文逐一核验。
> 工具说明：按要求安装了 Agent-Reach（Panniantong/Agent-Reach，MIT）；本发行版通道索引仅含 rss/youtube（其 GitHub 通道依赖未安装的 gh CLI），宽域检索由等效的 GitHub REST API 直扫完成。

## 一、对比总表（核心同类，全部实测 ≥500★）

| 项目 | ★ | License（原文核验） | 维护 | 实现路线 | 与 AIYYKF 的关键差异 |
|---|---|---|---|---|---|
| **Chat2DB** (OtterMind) | 28,333 | ⚠️ 5.3.0+ 修改版 Apache-2.0（禁 OEM/白标/对外托管，非 OSI） | 活跃 | AI 数据库客户端（NL→SQL 编辑器，无语义层/指标/行权限） | 定位不同：单机客户端 vs 多人受控问数；**代码不可复制** |
| **PandasAI** (Sinaptik) | 23,901 | MIT 核心 + ee/ 目录商业授权；**停滞（2025-10 起）** | 停滞 | 生成代码 → Docker 沙箱执行 → 回述 | 它执行生成代码，AIYYKF 执行受控 SQL；沙箱思路可借 |
| **Vanna** (vanna-ai) | 23,813 | MIT；**已归档（2026-03，转向商业 2.0 无继任开源）** | 死 | RAG few-shot：DDL/文档/QA对 三类语料 + 成功 SQL 自动回收 | AIYYKF 的指标目录≈它的"文档"语料；它的训练飞轮 AIYYKF 没有 |
| **Cube** (cube-js) | 21,072 | Apache-2.0（EE 部分商业） | 极活跃 | 语义层事实标准：YAML 建模 → REST/GraphQL/SQL API + 预聚合缓存 | AIYYKF 指标目录未 API 化、无缓存层 |
| **DB-GPT** (eosphoros) | 20,190 | MIT | 极活跃 | agentic 数据助手：自由生成 SQL+代码 + 沙箱 + SMMF 多模型；DB-GPT-Hub 微调（Spider 13B EX 0.764） | 路线相反：它放权给 agent，AIYYKF 收权到受控查询；评测方法论可借 |
| **WrenAI** (Canner) | 17,967 | 按路径 Apache-2.0（预留 AGPL 模块；legacy/v1 停维） | 极活跃 | MDL 语义层 + dry-plan 校验 + 行数上限 + 结构化错误自愈 + LanceDB 记忆 | 最接近的对标；AIYYKF 的 SQL 守卫≈其护栏子集，缺 plan 前置校验 |
| **SQLBot** (飞致云/DataEase) | 6,960 | ⚠️ 修改版 GPLv3（Logo/版权不可动，衍生品须 GPL） | **最活跃（月度发版）** | FastAPI+LangGraph+pgvector 三路 RAG（schema/术语/SQL示例）+ sqlglot 校验 + MCP 化 | **架构最同构**；缺指标目录 = AIYYKF 的差异化空间 |
| **SQL Chat** (Bytebase) | 5,848 | MIT | 活跃 | 极简：schema 直通 prompt，人工审核执行 | AIYYKF 评测套件的 baseline |
| **SuperSonic** (腾讯音乐) | 5,139 | ⚠️ 修改版 Apache-2.0（衍生品商用需授权）；两年无 tagged release | 活跃但发版停滞 | **NL→语义 DSL→SQL 两段式** + 规则/LLM 双路 Semantic Corrector + Chat Memory few-shot + 三级权限 | 唯一产品级"指标目录+语义层"同类；Java 栈 |
| **JimuReport/ChatBI** (jeecgboot) | 8,546 | GPL-3.0 | 活跃 | Java 报表 + ChatBI | 报表型，思路参考 |
| **MetricFlow** (dbt) | 1,845 | Apache-2.0（**仅 ≥0.209；旧版 AGPL/BSL 有传染风险**） | 活跃 | 指标定义→查询计划→方言 SQL 编译式生成 | 受控查询的"编译式"正统路线参考 |
| **OpenChatBI** (zhongyu09) | 670 | MIT | 活跃 | LangGraph + 数据目录双路检索 + Adtributor 多维下钻归因 | 技术栈同款，小而精，最易"抄设计" |
| Dataherald | 3,650 | Apache-2.0 | **死亡（2024-07 未打标）** | golden records + 列描述管理 + 评测模块内建 | 历史参考 |
| SQLCoder (defog) | 4,046 | Apache-2.0 | 停滞 | 微调模型 + sql-eval 概念分组评测法 | 评测方法学参考 |

其余 ≥500★ 相关：Rill（Apache-2.0，metrics views 双端同源）、Lightdash（MIT+ee 商业）、TableGPT-agent（Apache-2.0，LangGraph+realtabbench 基准随仓发布）、Superset（Apache-2.0，v6.1 内置 MCP server）、FalkorDB/QueryWeaver（AGPL）、XiYan-SQL（Apache-2.0，阿里多生成器集成）、Aix-DB（LangGraph+MCP 多智能体）、dataline（GPL-3.0）、saiku（Apache-2.0）。全文见 `oss-github-sweep.json`。

## 二、与 AIYYKF 的能力维度差异

| 能力 | AIYYKF 现状 | 同类最佳实践 | 差距结论 |
|---|---|---|---|
| 语义层/指标建模 | 指标目录（YAML）+ NL2Metrics 受控查询 | WrenAI MDL 进 Git 可 PR 评审；Cube 语义层 API 化；MetricFlow 编译式计划 | **同路线，无落后**；缺"目录即代码"的评审流与 API 化 |
| 防幻觉 | sqlglot 白名单守卫 + 只读 + 结果校验回喂（ground 节点）+ 六段式隔离 | Wren dry-plan 执行前校验；SuperSonic 规则+LLM 双路纠错；SQLBot 三路 RAG；DB-GPT 报错回喂 | 守卫已是同类水准；**缺执行前 plan 校验与 few-shot 召回** |
| 多轮/追问 | history 注入 + 追问 chips | SuperSonic Chat Memory（成功轨迹作 few-shot）；Vanna 成功 SQL 自动入库 | 有追问、**缺轨迹飞轮** |
| 归因 | 确定性归因管道（6 受控查询） | OpenChatBI Adtributor 多维下钻 | 已达标，Adtributor 可作升级参考 |
| 图表 | ECharts + 柱/折/表切换 + 点击下钻 | 各家用 AntV/plotly，无推荐算法先例 | 持平 |
| 评测 | holdout（哈希门禁）/dev/rag 三套真实评测 | defog sql-eval 概念分组；TableGPT 基准随仓发布；Wren golden runner | **领先于多数同类**；可加概念分组 |
| 权限 | capabilities + data_scopes 行级 SQL 过滤 | SuperSonic 三级权限挂语义层；Cube access rules 进模型 | 同思路 ✓ |
| 数据资产 | 维度表（中文）+ 生成→验证→激活 | Dataherald 列描述一等公民；Vanna 三类语料分离 | 同构；**缺列级描述管理** |

## 三、可采纳清单（按优先级；均为设计/思想借鉴，规避协议风险）

**P0（低改动高收益，1-2 天级）**
1. **成功查询自动回收为 few-shot 库**（Vanna 自学习 + SuperSonic Chat Memory）：评测通过/用户采纳的问句-SQL 对入库，ask 时向量/BM25 召回注入——AIYYKF 已有 bge-m3 与评测套件，闭环现成。
2. **执行前 dry-plan 校验**（WrenAI）：对编译产物做 EXPLAIN 级干跑 + 行数上限断言，把"执行期 500"进一步左移。
3. **结构化错误带修复提示回喂**（WrenAI/DB-GPT）：ground 节点的纠错消息升级为结构化错误码+修复建议。

**P1（中期）**
4. **指标目录即代码**（WrenAI/Cube）：目录 YAML 支持变更 diff 审查 + 与发布门禁联动（已有 release 流程可挂）。
5. **sql-eval 式概念分组评测**（defog）：holdout 用例按 join/where/聚合/排序打标签，分项报告弱点。
6. **列级描述管理**（Dataherald）：维度表的列描述进目录，喂给 schema linking。
7. **MCP 化问数接口**（SQLBot fastapi-mcp / Superset v6.1）：把 ask 暴露为 MCP server，演示"任意 agent 可调用"。

**P2（加分项）**
8. Adtributor 多维下钻归因算法（OpenChatBI）接入确定性归因管道。
9. 语义层 API 化（Cube 式 REST/GraphQL 消费指标口径）。
10. 预聚合缓存（Cube pre-aggregations）降低多轮追问延迟。

## 四、协议风险清单（"不要复制不兼容代码"落点）

- **禁止复制代码**：Chat2DB 5.3.0+（修改版 Apache-2.0，非 OSI）、SQLBot/jimureport（GPL-3.0 传染）、dataline/QueryWeaver（AGPL-3.0）、pandas-ai 的 `pandasai/ee/`、Lightdash 的 `ee/`、MetricFlow ≤0.208（AGPL/BSL）。
- **可复制但须保留版权声明**：MIT——DB-GPT、Vanna（归档仍 MIT）、SQL Chat；Apache-2.0——Cube、Dataherald、SQLCoder、TableGPT、Rill、Superset、MetricFlow ≥0.209、SuperSonic（注意其附加商用条款，衍生品商用需授权）。
- **按路径确认**：WrenAI 主仓当前全 Apache-2.0，但其 legacy/v1 分支（wren-ai-service）借鉴代码前必须先核该分支 LICENSE。
- **结论**：AIYYKF 若以 MIT/Apache-2.0 开源，代码级借鉴限定在上表安全清单即可；本项目目前**零外部代码复制**（sqlglot 为 pip 依赖、Apache-2.0），合规。

## 五、三条行业共识（验证了 AIYYKF 的路线）

1. **语义层/指标目录是准确率第一杠杆**——Wren 官方论证 + Cube/MetricFlow/Lightdash/Rill 全部收敛于此；AIYYKF 的 NL2Metrics 路线与行业共识一致，且"指标目录+维度表+LangGraph 受控查询"的 Python 全栈组合在活跃开源项目中**没有直接同类**（SQLBot 无语义层、SuperSonic 无 Python 栈），生态位清晰。
2. **防幻觉靠管线不靠提示词**——检索→生成→执行前校验→报错回喂→行数限制的纵深是标配；AIYYKF 已有其中三段，补 dry-plan 与 few-shot 召回即完整。
3. **示例资产要"活"**——golden QA 对检索、成功查询自动回收、评测基准随仓发布，三者可组合成"评测→few-shot→准确率"的正反馈闭环，这是 AIYYKF 下一步最能讲出差异化的方向。

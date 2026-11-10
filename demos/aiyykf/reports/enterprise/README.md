# 企业知识包与多主题数据：实施总览（2026-11-10）

方案：[docs/plans/24-企业全景制度库与业务数据双入口方案计划.md](../../../docs/plans/24-企业全景制度库与业务数据双入口方案计划.md)
本目录汇总各阶段真实产物与数字；各阶段细节见 `reports/enterprise-p0…p3/`。

## 阶段与产出

| 阶段 | 内容 | 关键数字 | 证据 |
|---|---|---|---|
| P0 | 旧资产只读审计 | 100 篇 / 12 类；60 CSV（58 表 + 2 元表）/ 10,946 行；13 冲突族；25 条登记异常复核；389 条新异常 / 28 族；建议新增 3 个 scope | [enterprise-p0/README.md](../enterprise-p0/README.md) |
| P1 | 100 篇制度改造为候选知识包 | 0 解析失败；10 篇会议纪要留候选区（不改写历史正文）；13 冲突族逐条裁决 | [enterprise-p1/README.md](../enterprise-p1/README.md) |
| P2 | CSV 清洗导入管线 | 58 张 ent_* + 58 张隔离表；10,946 = 入库 10,761 + 隔离 185；清洗后可发布主题 8 | [enterprise-p2/README.md](../enterprise-p2/README.md) |
| P3 | 知识包接入产品 + 受控查询 | 权限词表扩 tech/legal/security；`AIYYKF_CORPUS_PACK=enterprise-demo` 切换；16 主题 96 指标 | [enterprise-p3/README.md](../enterprise-p3/README.md) |
| P4 | 统一助手编排 + HTTP 接口 | 路由 5 类；`POST /api/assistant/ask`；partial 语义；零泄漏 | [eval/enterprise-eval-20261110.md](../eval/enterprise-eval-20261110.md) |
| P5 | 前端企业助手 + 后台用途分组 | `/assistant` 页；模型用途 chat/embedding/rerank/judge 独立指纹 | [e2e/e2e-20261110c.md](../e2e/e2e-20261110c.md) |
| P6 | 评测 + 加固 + 后台主题浏览 | kb 60/60、data 24/24、combined 12/12；E2E probe-assistant 2/2 | 同上 |

## 修掉的真实缺口（都来自评测/ E2E，不是猜的）

| 缺口 | 现象 | 修复 |
|---|---|---|
| 点名受限文档顶答 | 问《印章细则》却不可读时用相近文档作答 | 点名检测 → `no_access` / `not_found` 明确拒绝，citations 空 |
| 弱词误命中 | 「年度旅游」被「年度」命中而顶答 | D-03 弱词表 + 接缝剔除，证据只计内容词 |
| 话题 ≠ 动作 | 「停车位怎么分配」用「停车登记」制度作答 | 动作词覆盖判定，须同块共现内容词 + 动作词 |
| 模型空应答 | 静默「（无回答）」并回落非六段卡片 | 有界重试 1 次；仍空 → `MODEL_EMPTY_ANSWER` + 可重试提示 |
| 指标显示英文 id | 前端显示 `received_amount` | 16 主题 / 96 指标中文 name+label |

## 对外可讲的口径

- 制度：**100 篇 / 12 类**候选包，带 doc_id/version/effective_range/read_scopes，发布前经冲突裁决
- 数据：**16 主题 / 96 指标**，整数分、左闭右开、非权威表自动标注「仅展示/质量」
- 助手：一次提问返回**业务数据 + 制度依据 + 限制**，`partial` 明确哪一侧不可用
- 评测：企业 kb 60/60、data 24/24、combined 12/12；原有 dev 40/40、holdout 20/20、rag 36/36 未回归

## 边界

- 数据源是旧项目**合成演示数据**（脚本固定种子生成），不是真实业务数据
- 清洗掉 185 行异常（隔离保留可追溯），仍有 158 行/13 类「语义级」问题只作质量展示
- 12 张表不可作权威对账来源，已在查询 `limitations` 与后台页面标注
- 未接外部数据库（U05）、未做增量补跑与血缘（U11/O05），均为用户明确不做
- **上下文策略已接线（P9-A，2026-11-10）**：打包（packing）消费 `effective_context()`，生效点为 ①每文档块上限 `per_doc_cap`（打包窗口 + 引用装配两处，替代原硬编码常量，默认 2 = 原常量）②`token_budget` 截断打包上下文并写 `limitations`（原因+丢弃块数）③`dedupe` 按内容哈希去重（默认关 = 现状不去重）④`layers` 控制 history/fewshot 层注入（关即不注入）。默认策略**描述现行行为**：无发布 = 与接线前逐字一致（`test_context_policy_packing` 六问零变化快照钉住）。可观察性：应答结果带 `limitations` 与 `context_policy.fingerprint`（运行记录可追溯策略指纹）；发布→生效→回滚全链路由 `test_admin_knowledge_settings` + 打包测试覆盖
- **可视化形态**：当前图表是柱状 + 表格（前端 `chartSpec` 单形态：行 → 柱图，形状不符退回表格）；**未做地理地图渲染**（仓库无 geojson 资产），地区维度以「区域排行柱图」呈现，不冒充地图
- **E2E 真模型抖动**：全量 61 passed / 4 failed / 2 skipped（4 条复验 4/4 绿），已用 fail-loud（MODEL_NO_ANSWER / MODEL_EMPTY_ANSWER + retryable）替代静默「（无回答）」，但模型偶发空输出仍会让单次运行抖动
- **后端测试已全绿（2026-11-10）**：原先 `tests/test_data_worker.py` 两条失败根因为测试 harness 子进程未继承 `PYTHONPATH=src`（非产品 bug）；`conftest` 新增 `cli_env` fixture 注入路径修复，断言未放宽，现 2054 passed / 0 failed

# Task T24 report — 面试演示脚本与证据包

## Status
complete

## Goal
Portfolio-ready 面试演示脚本 + 证据索引（plan 05 / v11 32 题上下文），8–12 分钟可走完的 live demo 跻径，并诚实标出失败边界。

## Deliverables

| # | 路径 | 说明 |
|---|------|------|
| 1 | `demos/aiyykf/reports/interview-demo.md` | 8–12 分钟演示脚本：开场边界声明 → 登录 → ChatBI 查询 → Agent 问真查 → 制度引用 → ChangeHint → 发布门禁（可选）→ 评测证据 → 失败边界；含讲解要点（QuerySpec 安全、独立 oracle、scope 强制、hash-v1 非生产）与 32 题备用追问速答、节奏卡 |
| 2 | `demos/aiyykf/reports/evidence-index.md` | 证据索引：测试 169、环境探针、业务数字锚点、语料 doc_id、检索 profile、轨迹/UI 截图 PENDING 占位、面试话术↔证据对照、边界声明 |
| 3 | `demos/aiyykf/reports/manual-ui.md` | 人工 UI 验收表模板（可选交付，已做）：12 组检查项 + 缺陷表 + 签署栏 |

（brief 允许 `docs/面试演示脚本.md` 或 `reports/interview-demo.md`；为与 evidence-index / manual-ui 同目录，选用 `reports/`。）

## Grounding（写入前核对）

- ledger progress.md 至 T17：suite **169/169**；`pytest tests/ --co` 复核 **169 collected**。
- toy oracle：M01=30000 / M02=10000 / M03=20000（分），`tests/test_oracle.py` 独立 SQL、不 import generator/compiler 期望值。
- QuerySpec：`TIME_MUTEX`/`TIME_REQUIRED`/`MIXED_GRAIN`/`UNSUPPORTED_*`/`BAD_LIMIT`/`BAD_ORDER`；snapshot 必须 as_of。
- SQL guard：单 SELECT、禁 UNION/注释/模式限定表名/`SELECT *`、表白名单、`:name` 参数。
- Scope：`compiler.py` C1 将 `data_scopes` 下推 region 过滤；无 region 列 → `SCOPE_NOT_ENFORCEABLE` 拒绝执行。
- ChangeHint：D≥10000 分 且 100D≥20×base → hit；不可比 → not_applicable。
- RAG：九类 `assets/reviewed-corpus/`，POL-COMPANY-001…POL-DATA-009；answer 仅摘录 snippet+citations。
- E0–E3：每 hit 带 profile_id；`hash-v1` `production_quality=False`；`AIYYKF_EMBEDDING_*` 为插槽。
- 发布：`ReleaseService` 验证/revision/capability 门禁；HTTP 路由已挂 `main.py`（round 1 修复）。
- 评测：dev 5 + holdout 6 fixture；skip≠pass；全拒不高分；CasePrompt judge 隔离；hash gate。

## 诚实边界（文档内已强制表述）

1. 不宣称 40 题 ChatBI / 36 题 RAG 评测分数——题库未建，现有 5+6 为 fixture。
2. 不宣称生产 embedding / 生产 RAG 质量——默认 hash-v1 显式非生产。
3. 不宣称全量 S01–S10——当前 toy-lifecycle-v1。
4. 发布门禁 HTTP **已挂载**（round 1）；hash-v1 / 无 40/36 / S01–S10 仍未完成。
5. T23 真模型轨迹与 UI 截图标 PENDING，不拿测试轨迹冒充。

## Verification

- 文档三份已落盘于 `demos/aiyykf/reports/`。
- 测试计数：`pytest tests/ --co` → 169 collected（与 ledger T17 一致）。
- 关键代码点已按文件行号级内容核对（query_spec / sql_guard / compiler C1 / comparison / answer / pipeline / embeddings / releases / evaluation_runner / main.py 路由列表）。
- 未改产品代码；纯文档任务，故未重跑全量 pytest（最近 ledger 记录 169/169）。

## Residual / follow-ups

- ~~admin_config 未挂 `main.py`~~ → **FIXED (round 1)**，见下方 Fix note。
- T23 `reports/trajectories/` 与 `scripts/probe-trajectories.ps1` 仍缺（证据索引已留位）。
- UI 截图目录 `reports/screenshots/` 待采集（1280/1440）。
- plan 05 的 40/36 题库与 `DeliveryManifest`（T18）不在本任务范围。

## Fix note (round 1) — admin_config HTTP 挂载

**问题：** `api/admin_config.py` 的 activate/rollback/releases 路由实现且有服务层测试，但 `main.py` 未 `include_router`，HTTP 404。

**修复：**
1. `main.py` `create_app`：创建共享 `EvaluationStore` + `ReleaseService`，挂 `app.state.evaluation_store` / `app.state.release_service`，`include_router(build_admin_config_router(store, audit_log, release_service))`。
2. 新增 `backend/tests/test_admin_config_api.py`（6 tests，TestClient 薄覆盖）：
   - `POST /api/admin/config/activate` 未登录 → **401** `UNAUTHORIZED`（非 404）
   - `GET /api/admin/config/releases` 未登录 → **401**
   - `POST /activate` ops_east（无 `publish_config`）→ **403** `ACCESS_DENIED`
   - `GET /releases` ops_east → **403**
   - `GET /releases` permission_admin → **200** `{"releases": []}`
   - `POST /activate` permission_admin + 预 validate → **200** state=active revision=1
3. 全量 pytest：**175 passed**（169 + 6），0 failed。

文档同步：`interview-demo.md` / `evidence-index.md` / `manual-ui.md` 中「HTTP 未挂载 / 预期 404」表述已改为「已挂载，见 test_admin_config_api.py」。

## Ledger
`Task T24: complete (interview-demo.md 8-12min path + evidence-index.md + manual-ui.md 模板；hash-v1/无40-36 诚实标注；round1: admin_config 挂载+test_admin_config_api 6 tests；suite 175/175；轨迹与截图 PENDING)`

# P1 数据连接与语义模型闭环验收

日期：2026-12-04

结论：内置 SQLite 数据连接、schema/视图/字段选择、结构化指标与维度定义、校验发布和运行时装载已打通。后续 P2 已补充 PostgreSQL 真实只读连接，见文末。

## 已实现

- 系统设置新增“数据连接”，展示内置 SQLite、只读状态、测试连接和结构同步。
- 数据与指标默认进入“数据范围 → 指标与维度 → 校验发布”流程。
- 原 ZIP 数据包导入、版本切换和恢复收进“数据包与版本”。
- `dm_cash`、`dm_inventory` 可以被发现和开放；普通表只能展示，不能绕过 DM 视图直接交给 Agent。
- 管理员可以勾选受控视图允许 Agent 使用的字段。
- 指标和维度支持启用、停用、业务名称修改及并发 revision 校验。
- 可以新增固定算子指标（求和、计数、去重计数）和分类/日期维度，并定义来源视图、字段、纳入事件、单位、同义词和可用维度。
- 发布前检查来源开放、算子绑定、维度依赖、业务名冲突和静态语义约定。
- 发布记录冻结字段与计算目录快照，应用重启后恢复最后安装的语义模型。
- 经营分析、直接查询、MCP、历史恢复和导出按当前已发布模型校验，未发布字段不进入 Agent 范围。
- 视图范围同样使用 revision CAS；发布采用运行时预准备和数据库提交后的单次内存切换。

## 控制面数据

- `data_connections`
- `data_assets`
- `data_columns`
- `semantic_models`
- `semantic_fields`
- `semantic_releases`

## 接口

- `GET /api/admin/workspace/semantic-catalog`
- `POST /api/admin/workspace/data-connections/{id}/test`
- `POST /api/admin/workspace/data-connections/{id}/discover`
- `PATCH /api/admin/workspace/semantic-catalog/assets/{name}`
- `PATCH /api/admin/workspace/semantic-catalog/assets/{name}/columns/{column}`
- `POST /api/admin/workspace/semantic-catalog/fields`
- `PATCH /api/admin/workspace/semantic-catalog/fields/{field_key}`
- `POST /api/admin/workspace/semantic-catalog/publish`

## 验证

| 检查 | 结果 |
|---|---|
| 后端完整回归 | `2316 passed`，1 条既有 Pydantic 弃用警告 |
| 新增语义建模闭环定向测试 | `20 passed` |
| 前端单元测试 | 36 文件、`298 passed` |
| 前端构建 | 成功；仅保留既有大 chunk 警告 |
| 浏览器完整组合 | C/D/E/F + 数据连接 + 自定义指标/维度 `27 passed / 0 failed` |
| 发布恢复 | 重新创建应用后活动语义模型与维度范围仍恢复 |

## 未实施

- MySQL、SQL Server、Snowflake 等真实外部数据库（PostgreSQL 已由 P2 补齐）。
- 凭据保险箱、TLS、连接池和跨库 schema discovery。
- 其他外部数据库的方言编译；PostgreSQL 真实只读权限负例已由 P2 补齐，数据水位可在受控 DM 字段上配置。
- 任意 SQL/公式表达式；当前只开放固定安全算子。
- 多连接、多视图 join、Cube/dbt/Snowflake Semantic View 导入和回滚产品流程。

以上项目属于计划中的 P2/P3，当前状态仍为未实施。

---

# P2 PostgreSQL 只读数据连接验收

日期：2026-12-04

结论：首个真实外部数据库 PostgreSQL 已打通“新增连接 → 测试 → 同步结构 → 选择取数视图 → 校验发布 → 经营分析取数”的完整闭环。数据库密码只保存在服务端环境变量中，前端和接口只显示密钥引用是否已配置。

## 已实现

- `PostgresConnector` 使用只读事务连接真实 PostgreSQL（测试环境为 `postgres:17-alpine`，schema `analytics`）；负例确认同一连接执行 `UPDATE` 会被数据库拒绝。另用 `aiyykf_readonly` 受限角色验证物理事件表不可发现、SELECT 被数据库拒绝，DM 视图和治理维表可正常取数。
- 系统设置支持新增 PostgreSQL 连接、测试连接、发现表/视图/字段、记录数据库版本和最后测试时间。
- 数据与指标页可以选择当前语义模型使用的数据连接；顶部连接详情跟随当前模型连接，不再固定显示内置 SQLite。
- 数据范围提供“检查来源结构”：对比现场 DM 视图与最近同步指纹，提前提示结构变化、对象缺失或权限不可见，不自动覆盖目录。
- 来源检查结果持久化；重新进入数据范围可看到上次检查时间、状态和变化对象。
- 系统设置提供连接健康概览：连接数、已启用连接、来源检查问题、模型/对象/范围规则数量；设置 `AIYYKF_HEALTH_INTERVAL_SECONDS` 后可启用后台定时来源检查。
- 健康策略可配置超时/升级小时阈值，当前通知范围明确为应用内。
- 来源漂移生成持久化问题单，可认领和关闭；来源恢复后再次检查自动解决问题单。
- 问题单打开、认领、关闭、重开和自动解决都会写入事件历史，后台可追溯最近处理人和动作。
- 来源问题超过 24 小时未解决时，健康概览标记为高优先超时项。
- 数据连接可配置数据水位视图和日期/时间字段；经营分析上下文和查询证据会显示真实 `data_cutoff`，未配置或查询失败时保持 `null`。
- 校验发布页比较草稿与活动发布，展示新增/移除/变化的指标、维度、视图、连接和受影响历史会话；支持回滚到上一发布。
- 数据连接支持影响预览、停用/启用和安全删除；内置连接受保护，被模型或历史发布引用的连接不能删除。
- PostgreSQL 连接支持 `disable`、`prefer`、`require`、`verify-ca`、`verify-full` SSL 模式，并把模式作为非秘密配置保存。
- 字段支持普通/敏感/高敏等级；标记敏感后自动停止向 Agent 开放，不能通过普通字段开关或导出重新开放。
- 敏感字段可单独设置脱敏策略；开放单据下钻返回 `***`，不返回原值。
- 数据与指标可选择模型的数据权限维度字段；受控编译、下钻和上下文覆盖范围使用该字段，默认保持 `region`。
- 支持用 `data_scope_rules` 把账号范围值映射到多个维度字段值；未匹配任何规则时查询在 SQL 中 fail closed。
- 多账号范围保持独立授权组合，按 grant 的 OR、字段的 AND、同字段值的 OR 计算；独立样本验证两个 grant 不会授权交叉组合，主查询、上下文、语义计划、MCP、下钻和导出一致。
- 发现结果保存对象定义、字段顺序、类型、可空性和视图 DDL 归一化指纹；同步先把旧对象标记为缺失，再回写现存对象，已删除的对象不会继续留在可选择范围。
- 发布快照包含当前连接、视图范围和对象指纹。经营分析查询前会校验来源视图的字段结构与定义指纹，漂移时返回 `409 DM_VIEW_DRIFT`，不继续出数。
- 执行器支持 PostgreSQL：只读事务、`SET LOCAL statement_timeout`、LIMIT、命名参数转换、`LIKE` 中 `%` 转义、日期/Decimal 结果归一化。
- 能力判断、上下文覆盖范围、反向找数月份边界、单据下钻和历史依赖均改用当前已发布连接，不再固定打开本地 SQLite。
- 物理表不能直接作为指标来源；未勾选字段会使发布校验返回 `COLUMN_NOT_EXPOSED`；未发布指标不在经营分析目录中。
- 外部连接没有水位的真实来源时，`data_cutoff` 和批次时间保持 `null`，不拿查询时间冒充新鲜度。历史依赖使用连接身份和语义发布版本，不再用本地 SQLite 文件哈希代表外部数据。

## 真实环境

| 项 | 值 |
|---|---|
| 容器 | `aiyykf-pg-e2e`，`postgres:17-alpine` |
| 端口 | `127.0.0.1:55432` |
| 数据库 / Schema | `retail` / `analytics` |
| 视图 | `dm_cash`、`dm_inventory` |
| 维表 | `dim_region`、`dim_branch`、`dim_store`、`dim_sku`、`dim_location` |
| 受限角色 | `aiyykf_readonly`：仅 `dm_cash`、`dm_inventory` 和治理维表 SELECT；物理事件表不可见/不可读 |
| 样例数据 | 支付 `10000 + 5000` 分，退款 `2000` 分，`test-` 前缀支付 `9999` 分被口径排除 |
| Oracle | `M01=15000`、`M02=2000`、`M03=13000` 分 |
| 可重建夹具 | `demos/aiyykf/backend/tests/fixtures/postgres_e2e.sql` |

验收完成后隔离容器已删除；正式演示服务 `5173/8765` 仍为健康状态。需要复验时按夹具 SQL 重新创建一次性 PostgreSQL 并设置 `AIYYKF_TEST_POSTGRES_DSN`。

## 验证

| 检查 | 结果 |
|---|---|
| PostgreSQL 定向测试 | `7 passed`：连接/发现、只读写入拒绝、受限角色物理表拒绝、真实发布取数、受限角色发布取数、水位证据、物理表与未选字段拒绝、视图定义漂移阻断 |
| 语义目录 + PostgreSQL 定向测试 | 语义目录 `18 passed`，真实 PostgreSQL `7 passed` |
| 后端完整回归（当前树，含真实 PostgreSQL） | `2349 passed`，1 条既有 Pydantic 弃用警告 |
| 前端单元测试 | 36 文件、`304 passed` |
| 前端构建 | 成功；仅有既有大 chunk 警告 |
| 浏览器 PostgreSQL 流程 | `1 passed`：受限只读角色下新增连接、测试、发现、切换、来源检查、数据水位、校验发布、分析页覆盖范围与更新至、真实结构化取数、切回本地 |
| 浏览器发布安全流程 | `2 passed`：发布影响预览、两次发布、回滚上一发布；连接影响预览、停用/启用、安全删除 |
| 浏览器本地语义流程 | `1 passed`：新增指标与维度、发布、真实计算和结果页显示 |
| C–F 浏览器套件 | 本次 25 条中 `16 passed / 9 failed`；9 条失败均为隔离环境无 `model_config`/Qdrant，自然语言规划与“服务就绪”用例不具备运行条件，不是 PostgreSQL 取数失败 |

## 未实施

- MySQL、SQL Server、Snowflake 等其他外部引擎。
- 数据库密码保险箱、TLS、连接池和连接级 RBAC。
- 外部批次水位适配器和自动采集；当前支持手动配置字段水位，未配置时如实留空。
- 行级数据范围规则配置、自动字段脱敏展示和多连接/跨库 join；Cube/dbt/Snowflake Semantic View 导入仍待后续。

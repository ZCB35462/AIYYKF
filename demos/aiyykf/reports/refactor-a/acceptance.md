# Refactor A：数据契约与指标能力验收

日期：2026-11-23（北京时间）。范围仅为计划 28 的第一批；经营分析/制度问答/后台 UI 重构与持久会话属于后续批次。

结论：A 批代码与定向验收已完成；后端最终全量 2196 passed / 1 failed，与开工前相比仅保留同一基线失败。不能宣称项目全绿，未进入合并或部署。

## 工作区与基线

- 工作区：`E:/AI/worktrees/refactor-a-capabilities/AIYYKF`，由 Codex 原生工具创建并附在当前聊天。
- 来源：`D:/Program Files/AI/AIYYKF`，HEAD `e44d0c9` 加既有未提交改动。复制了本批依赖的 81 个文件并逐文件校验字节；保留原有 transform.py 删除。未复制密钥、活动库或 node_modules。
- 部分未改文件在两个 checkout 的换行字节不同；检查新增逻辑时使用规范化文本与来源工作区比较，不把这些差异当成本批改动。
- 原工作目录未修改；未激活或替换原数据集，未提交、推送或部署。
- 执行方式：当前会话直接实施；按批准计划未使用子代理，最终审查为作者单独一轮自审，未声称独立审查。

## 已实现

| 工作项 | 实际行为 | 证据 |
|---|---|---|
| 企业主题边界 | 非零售企业主题在线返回 SUBJECT_NOT_ENABLED，显式请求、全地区范围与月序列均不能绕过；制度块保留 | `test_refactor_a_enterprise_boundary.py` |
| 能力投影 | 根据权限、视图指纹、列契约、地区归属、度量定义、派生依赖、订单引用计算可用能力；门店存在未映射 ALL 编码时不开放门店维度，地区/分公司汇总不受影响 | `analysis/capabilities.py`、`test_refactor_a_capabilities.py` |
| 库存前提 | 无地点/商品/地区契约时不开放流量，无期初依据不开放快照；现金与库存分开判定 | 同上；原库存独立 oracle 夹具补真实地点/商品映射，不放宽金额或数量期望值 |
| 执行与缓存 | 直接问数、受控语义执行、查询工具在执行/缓存读取前检查；缓存绑定数据库及 WAL 内容指纹 | `test_refactor_a_execution_gate.py`、`test_m1_semantic_release.py` |
| 发现入口 | HTTP 目录、业务域导航、在线 list_metrics、语义候选、MCP 共用可用能力；发现后文件变化会重查 | `test_refactor_a_discovery_api.py`、`test_m1_asset_discovery.py` |
| 单据下钻 | 当前地区范围在 SQL 中强制过滤，视图缺失或改写有明确错误；旧 refs 不赋予新权限 | `test_refactor_a_execution_gate.py`、`test_d0_dm_query_boundary.py` |
| 技术元数据 | 普通业务 query 不再返回 SQL；域目录不返回物理 lineage；有技术元数据能力的 HTTP 调用仍可核对 | `test_refactor_a_discovery_api.py`、`test_analysis_api.py` |
| 候选适配 | SQLite backup 从只读源创建新文件，拒绝同路径/目标覆盖，适配并验证 DM，源变化阻断发布，不激活 | `data/compatibility.py`、`test_refactor_a_candidate_migration.py` |

新测试共 45 项，已实际运行并全部通过。包含 WAL 未 checkpoint 内容、源变化、无效 schema、已有目标、空权限、依赖缺失、缓存变化、引用越权等反例。

## 实际验证命令

以下在 `demos/aiyykf/backend` 执行：

```text
python -m pytest -q
python -m pytest -q --tb=short
python -m pytest -q tests/test_refactor_a_enterprise_boundary.py tests/test_refactor_a_capabilities.py tests/test_refactor_a_execution_gate.py tests/test_refactor_a_discovery_api.py tests/test_refactor_a_candidate_migration.py --tb=short
```

以下在 `demos/aiyykf/frontend` 执行：

```text
npm ci --ignore-scripts
npm test
npm run build
```

| 检查 | 结果 |
|---|---|
| 原基线后端 | 2151 passed，1 failed；490.61 秒，退出码 1 |
| 原基线前端 | 31 文件、270 passed，退出码 0 |
| 本批新增测试 | 45 passed，15.78 秒，退出码 0 |
| 相关兼容与业务范围回归组合 | 一组 129 passed；另一组 64 passed；HTTP/目录/C05 组合 41 passed |
| 本批前端 | 31 文件、270 passed，退出码 0 |
| 本批前端构建 | 成功，6.20 秒；有既有大 chunk 提醒，不作为性能优化完成的证据 |
| 最终后端全量 | 2196 passed / 1 failed，478.72 秒，退出码 1；失败为下述开工前同一基线项，无本批新增失败 |

日志留在工作区 `var/refactor-a/`，属于忽略的本地证据；正式验收结果在本文件保留。`red.log` 记录首轮 22 failed/1 passed，后续针对缓存内容、下钻范围、发现入口等分别观察 RED 再修复。

最终整套日志为 `var/refactor-a/acceptance-backend.log`；最终前端结果为 `final-frontend.log` 和 `frontend-build.log`。中间回归用于定位问题，其中一轮因测试夹具期望已调整而中止；不将中间日志计为最后成绩。

已生成相对原工作目录的 `var/refactor-a/incremental.patch` 与 `change-manifest.json`，区分本批增量和继承的工作区改动；未将这些改动自动提交为一个混合提交。

## 已知基线失败

`tests/test_l1_admin_real_data.py::test_inventory_enterprise_matches_manifest`：企业示例库实际行数 10713，与 manifest 记录的 10761 不一致。隔离工作区未包含忽略的原企业 SQLite，测试在该工作区从现有 CSV 重建后复现此差异。

该失败在产品改动前已出现，未通过修改断言或重写历史 manifest 隐藏；本批也没有对原目录的企业示例库做任何修复或替换。此项不影响现金 DM 的新增测试，但意味着不能宣称整个项目全绿或可以直接部署。

## 旧零售库实测

执行候选脚本（`PYTHONPATH=demos/aiyykf/backend/src`）：

```text
python demos/aiyykf/scripts/prepare_dataset_candidate.py --source <原目录>/demos/aiyykf/var/retail-demo-v1/business.sqlite --destination var/refactor-a/legacy-candidate.sqlite
```

- 输出 `ok=true`，`validation_errors=[]`，`activated=false`。
- source_sha256：`625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb`。
- candidate_sha256：`e66688afea41370a3ee5fd0141d92510fb4a332cb1aeddf736336e6c9d801d8f`。
- 候选保留旧分层表及原事件，只补受控 DM；没有原地 drop 或重新生成业务金额。
- “可通过 DM 适配检查”不等于已经发布到服务；也不意味着库存缺失的地点/期初依据已补齐。

## 决策与自审

1. 计划只授权当前会话执行，不使用子代理；自审不等同独立代码审查。
2. 继承的大量未提交改动不自动提交；交付在附属 worktree 中，源目录保持原状。后续集成应只选择本批增量。
3. 现金与库存能力独立。库存缺地点/期初依据时关闭相应产品能力，低层编译测试和独立 oracle 继续保留。
4. 全局合成夹具仅用于全局身份，不再把非空地区范围当成读取全局合成行的授权；C05 结果身份测试改用显式全局夹具身份，结果身份断言不放宽。
5. 结构化源引用非空是当前订单计数前提，原数据源对订单标识稳定性的业务保证仍属于数据契约责任；本批不编造 customer_id、原支付关联或 SKU 金额分摊。
6. 内容指纹为演示规模读取数据库/WAL；未做生产大库性能验证。发布阶段仍应使用不可变版本化候选库，不支持直接并发修改活动库的承诺。

逐项自审检查了不可用指标绕过、目录/工具一致性、派生依赖、授权收窄、缓存、原库不变、WAL、覆盖目标与失败报告。发现并修复了下钻当前范围缺失、SQL 元数据未区分身份、缓存只绑 dataset_id、库存故障影响现金、只读 SQLite 连接未及时关闭等问题，覆盖测试已运行。

## 本批未做

后续 B–F 尚未实施；未启动 UI、未截图、未接触线上/容器活动卷、未调用付费模型、未合并或部署。既有审计/反馈/会话持久化问题在后续批次解决，不能用本批的能力门禁替代这些工作。

# D0 独立评审（review）—— 治理维度与 DM 消费视图

- 评审人：d0-review（独立只读评审，2026-11-09）
- 范围：`git diff` 与 D0 新增文件；对照 [18-D0 计划](../plans/18-D0治理维度与DM消费视图实施计划.md) 的 Global Constraints / Review Focus / Task 1–5 Interfaces
- 结论：**有条件 PASS → 必修项已修（commit cc3d81c），现为 PASS（带少量不阻断建议）**

## 必修（已修复）

1. **未加工降级提示泄漏物理表名**（`analysis/executor.py` limitation 文本 + `core/contracts.py` 对 limitations 原样透出）
   - 影响：违反「普通业务账号的业务投影里不出现物理表名/内部 SQL」
   - 修复：limitation 改业务语言「应用指标层未加工」；新增
     `test_d0_dm_release.py::test_unprocessed_dataset_limitation_leaks_no_table_names`；
     同步改 `test_executor.py`、`test_layer_population_gate.py` 的旧断言（明确断言不含 ads_ 表名）
2. **指标↔视图绑定缺失，release 测试名不副实**（`core/data_products.py` 只校验视图名在集合内）
   - 影响：`metrics:[M02]` 却挂 `dm_payment_daily` 的卡可通过全部门禁 —— 计划明令禁止的「伪装」
   - 修复：`data/dm_views.py` 新增 `view_for_metric` 映射；加载期逐指标校验其服务视图必须在卡上；
     `test_every_chatbi_metric_is_covered_by_a_dm_view` 改为逐条绑定校验；
     新增 `test_ai_card_with_wrong_view_for_its_metric_is_rejected`

## 建议（不阻断，未处理）

- 指纹归一化抹平所有空白，字符串字面量内部空白差异不可见（当前五视图无此风险；未来可改 sqlglot AST 规范化）
- 已发布指纹取 schema.sql DM 段原文，注释增删会翻转哈希 → 建议生成时把指纹写进 dataset manifest，或提供重建入口
- AI 消费判定只认 `ai-application:` 前缀，`mcp-client:` 同样是模型消费者（当前 4 张卡两类都有，未产生漏洞）
- MCP 的 `list_data_products` 未传 known_versions/metric_versions，T32 版本校验在 MCP 面是关的
- `sql_guard` 结构白名单仍保留 `exp.Join/exp.Subquery`（旧 DIM LEFT JOIN 设计遗留，编译器已不产生 JOIN）
- 退款归属子查询在两笔支付共用 source_ref 时取值任意（不放大，但非确定）

## 已确认没问题的点

1. 无绕过 DM 读物理表的 ChatBI 路径：编译产物表名只来自 DM 常量；`execute_queries`/record_refs 每条 SQL 过 `guard_chatbi_compiled`（DM∩caller，caller 不能放宽）；下钻只读 `dm_cash_records`；反向找数只内省 DM 视图；`/query`、`/ask`、MCP 全部汇入 `query_metrics`；无 fallback 分支。
2. DIM 真来自 ODS：生成器只 INSERT `ods_dim_*`，`dim_*` 仅由 `build_dimensions` 生成；QR-DIM-013 治理孤儿父级与事实维度覆盖。
3. 无 JOIN 放大、M03 未固化成第三视图：五条 DM 视图纯投影；M01/M04 落支付视图、M02 落退款视图；M03 在程序里算 M01−M02。
4. 门禁有牙：同时校验 dm_ 前缀、白名单成员、`sqlite_master type=view`；大小写改动判 DM_VIEW_DRIFT，空白差异不误报；旧库先命中 DM_UNAVAILABLE 不被 DRIFT 误伤。
5. DM_VIEW_DRIFT 只对本次真正用到的视图生效；BI-only 卡不受 AI 门禁影响。实跑 `tests/test_d0_dm_release.py` → 11 passed（当时版本；定稿 13 passed）。

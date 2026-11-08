# T36 工具面补齐与旧账清理

> 2026-11-08 实测。**后端 979 passed**。

## 一、这笔旧账是怎么被发现的

不是自己想起来补的 —— 是**翻计划文档时对不上的**。

02 计划（ChatBI 经营分析实施计划）当初承诺了 4 个工具，实际只实现 3 个：

| 工具 | 计划承诺 | 实测状态 |
|---|---|---|
| `list_metrics` | ✅ | ✅ 有 |
| `query_metrics` | ✅ | ✅ 有 |
| `find_metric_periods` | ✅ | ✅ 有（但 MCP 侧没暴露） |
| `compare_periods` | ✅ | ❌ **全库零命中** |
| `get_records` | ✅ | ❌ **全库零命中** |
| `record_refs` | — | ⚠️ **只在 `core/contracts.py:80` 声明，无任何填充路径** |

最后一条最典型：`AnalysisResult.record_refs` 这个字段一直存在于业务契约里，
**但没有任何代码往里写东西** —— 也就是说「点数字看单据」这个下钻入口，
从第一天起就是**死的**，而契约看起来完全正常。

> **一个字段存在于契约里，不等于它有实现。**
> 这是「计划与实现一致」这条质量线最容易漏的地方。

## 二、`compare_periods` —— 跨版本对比的正确载体

### 为什么它必须存在

口径在 2026-04-01 变过一次（M02）。这时候问「今年 vs 去年」，
两个数是**在不同定义下算出来的** —— 差值没有意义。

**这种失败模式很安静**：系统返回两个看着都合理的数，
用户把差值读成业务信号。在 BI 里这是**最贵的一种错**。

### 规则

| 情况 | 行为 |
|---|---|
| 两期口径版本一致 | 给 `delta` + `ratio` |
| 两期口径版本不一致 | **不给差值**，给 `DriftWarning` + 三条出路 |
| 基期为 0 | `ratio` 为 `null`（除零没有意义），`delta` 照给 |
| 基期与当期是同一区间 | 拒绝（`SAME_PERIOD`） |
| 身份缺 `run_analysis` 能力 | `AccessDenied` |

三条出路固定是：

1. `recompute_new` —— 按新口径重算历史（推荐）
2. `recompute_old` —— 按旧口径重算当期
3. `annotate` —— 分别标注口径后并列展示

**替用户选不是这个工具的事，警告才是。**

### 实测

27 条用例里最关键的一条是
`test_a_caliber_drift_blocks_the_delta_and_offers_three_ways_out`：

```
comparable  = False
delta       = None        ← 不是 0，是 None
ratio       = None
drift_warnings = 1
options     = 3
```

> **`delta = None` 而不是 `delta = 0`。**
> 差值「算不出来」和「差值是 0」是两件事 —— 混起来就是又一次静默说谎。

## 三、`get_records` —— 让 `record_refs` 真正能下钻

### 下钻不可能超出授权范围

这是本任务**最需要小心的一处**。

下钻查询**复用主查询完全相同的 `_where_clause`** —— 期间、筛选条件、
身份数据范围，一字不差。所以：

> 如果主查询只能看到自己区域的数据，下钻也只能看到那些事件的 id。

实现上落成两个机制：

1. **编译器**：`compile_record_ref_query()` 复用 `_where_clause()`
2. **字段投影**：越权字段**根本不进 SELECT 列** —— 不是查出来再过滤

第二条值得强调：**查出来再过滤的风险是过滤逻辑写漏了**。
而「根本不查」是物理上不可能漏的。

| 字段 | 谁能看 |
|---|---|
| `event_id` / `event_type` / `amount_cent` / `occurred_at` / 维度列 | 所有人 |
| `source_ref`（单据来源引用） | 仅 `view_technical_meta` 能力 |

### 实测

- `test_a_query_result_now_carries_record_refs` —— record_refs 不再是空列表
- `test_get_records_does_not_leak_the_source_ref_without_the_capability` ——
  运营身份拿到的记录里**没有** `source_ref` 这个键
- `test_get_records_reveals_the_source_ref_to_a_technical_reviewer` ——
  技术评审身份**能**拿到
- `test_the_drill_down_cannot_exceed_the_authorized_region` ——
  限定地区的身份下钻出来的每一条单据，`region_code` 都在授权范围内
- `test_get_records_refuses_a_result_from_another_run` ——
  别人的 `result_id` 拿不到（`RESULT_NOT_OWNED`）

## 四、MCP 工具面 —— 一条防漂移测试

### 漂移是怎么发生的

MCP 侧的工具清单是**手写的**（`api/mcp.py` 里一份 dict），
内部注册表是**另一份**（`analysis/tools.py` 里 `registry.register`）。
两份各写各的，必然漂移。

实测漂移结果：

| | 内部注册表 | MCP 侧 |
|---|---|---|
| 改之前 | 5 个 | **4 个**（缺 `find_metric_periods`） |
| 改之后 | 5 个 | **5 个** |

### 防漂移的做法

`test_mcp_surface.py` 断言的是**两个集合的关系**，而不是「某个工具在不在」：

```python
not_exposed = internal - listed
assert not_exposed == set(NOT_EXPOSED_VIA_MCP)
```

`NOT_EXPOSED_VIA_MCP` 是一张**显式的豁免表**，每条写明理由：

| 工具 | 不暴露的理由 |
|---|---|
| `compare_periods` | MCP 是单次无状态调用，跨期对比需要同一 run 的两个结果上下文 |
| `get_records` | 同上 —— 下钻必须绑定本次 run 的 `result_id` |

> **豁免必须显式且写明理由。**
> 否则以后有人想暴露，得改这张表 —— 而不是默默改 MCP 端造成新一轮漂移。

反向也断言了：MCP 暴露了但内部注册表没有的，只有
`list_caliber_versions` / `list_data_products` 两个
（它们是给外部客户端的只读目录接口，不走模型工具循环）。

还有一条 `test_the_mcp_find_metric_periods_tool_actually_runs` ——
**不只检查列出来了，而是真的调一次**，确认它能跑。

## 五、途中修掉的三个真 bug

### ① `_where_clause` 硬编码 `occurred_at`，但 ADS 用的是归属日

**这是最值钱的一个。**

数仓分层（T40）之后，现金侧的 **ADS `business_date` 是归属日**
（`attributed_date`），不是发生日 —— 因为退款归属期就是一个口径点
（T32 的 `refund_attribution`）。

而 `_where_clause` 里写的是：

```python
conds.append("occurred_at >= :period_start")
```

ADS 查询路径另有 `business_date` 分支，明细路径用 `occurred_at`。
**默认口径下两者同值，所以一直没人发现。**
一旦退款改按支付期归属，`occurred_at` 与 `attributed_date` 就分叉了 ——
明细加总对不上总数。

修法：新增 `PERIOD_COLUMNS` 按表声明期间列：

```python
PERIOD_COLUMNS = {
    CASH_TABLE: "occurred_at",
    INVENTORY_TABLE: "occurred_at",
    DWD_CASH_TABLE: "attributed_date",     # ← 归属日
    DWD_INVENTORY_TABLE: "occurred_at",
}
```

> **这个 bug 之所以能活这么久，是因为它「默认口径下是对的」。**
> 口径类缺陷的共性：**只在口径真的变了的时候才暴露**。
> 所以口径链路上的每一层都必须能被单独测 —— 光测端到端永远测不出来。

### ② `DWD_CASH_TABLE` 不在 `_DIM_META` / `FILTER_COLUMNS` 里

下钻要用 DWD 明细层，但它压根没登记：

- `_DIM_META` 里没有 → 维度列取不到
- `FILTER_COLUMNS` 里没有 → **`SCOPE_NOT_ENFORCEABLE`**：
  「无法按身份范围过滤；拒绝执行以免越权」

第二个报错其实是**好设计** —— 编译器发现无法保证范围，
宁可拒绝执行也不放行越权查询。但它暴露了一个真实缺口：
DWD 层从来就没被登记过。

补上之后，DWD 层的期间列是 `attributed_date`（与 ADS 口径一致）。

### ③ `authorize(ctx, ...)` 传错了对象

`authorize` 的签名是 `authorize(identity, capability)`，
但新代码里两处写成了 `authorize(ctx, ...)` —— 传的是 `RequestContext`。

好在 `RequestContext` 是 pydantic 模型，
`ctx.has_capability` 会抛 `AttributeError` —— **报错及时，没被静默吞掉**。
如果它是个普通对象，`hasattr` 检查会静默返回 False，
**所有能力检查全部失效**。

## 六、测试

新增 **20 项**（`test_compare_periods.py` 15 + `test_mcp_surface.py` 5），
全部通过，无 skip。

| 测试 | 守的是什么 |
|---|---|
| `test_compare_periods_matches_the_independent_oracle` | 差值 = 测试侧 SQL 独立算出的差值 |
| `test_a_caliber_drift_blocks_the_delta_and_offers_three_ways_out` | 版本不同 → 不给差值，给三条出路 |
| `test_compare_periods_refuses_an_identity_without_the_capability` | 能力检查 |
| `test_compare_periods_rejects_the_same_period_twice` | 同一区间不算对比 |
| `test_a_zero_base_period_yields_no_ratio` | 基期 0 → 无 ratio，有 delta |
| `test_a_query_result_now_carries_record_refs` | record_refs 真被填充 |
| `test_get_records_returns_the_underlying_documents` | 下钻拿到真实单据 |
| `test_get_records_does_not_leak_the_source_ref_without_the_capability` | 越权字段不存在 |
| `test_get_records_reveals_the_source_ref_to_a_technical_reviewer` | 有能力就能看到 |
| `test_get_records_refuses_a_result_from_another_run` | 跨 run 拿不到 |
| `test_get_records_refuses_an_unknown_result` | 未知 result_id |
| `test_get_records_pages_with_a_cursor` | 游标分页稳定 |
| `test_the_drill_down_cannot_exceed_the_authorized_region` | **下钻不越权** |
| `test_the_internal_registry_exposes_every_promised_tool` | 内部 5 个工具都在 |
| `test_the_mcp_surface_lists_exactly_the_promised_tools` | MCP 5 个工具 + 都有 schema |
| `test_the_mcp_surface_covers_the_internal_registry` | **两份清单一致**（防漂移） |
| `test_the_mcp_tool_descriptions_match_the_internal_parameter_contracts` | 参数契约一致 |
| `test_the_mcp_find_metric_periods_tool_actually_runs` | 不只列出来，真能跑 |

**Oracle 规则**：期望值来自测试侧 SQL（`sqlite3` 直查 `cash_events`），
不 import 编译器/执行器 —— 否则就是拿被测代码验被测代码。

## 七、诚实边界

- **`compare_periods` / `get_records` 没有暴露到 MCP** ——
  有意为之，理由写在 `NOT_EXPOSED_VIA_MCP` 里，不是漏了。
- **`get_records` 一次最多 100 条**，硬上限；超出的用游标翻页。
- **下钻返回的是摘要，不是完整单据** —— 单据本身不在这个 demo 的数据模型里。
- **`record_refs` 的上限是 200 个 id**（编译期 `row_limit`），
  真实业务里这是个需要按需分页的量级问题，这里用固定上限兜住了。
- **没有前端 UI** —— 这两个工具目前只能通过工具循环或 MCP 侧调用，
  前端要接还需要一个下钻面板。
- **`attributed_date` 的分叉场景没有单独的端到端用例** ——
  我验证的是「期间列选对了」这个结构事实，
  「退款改按支付期归属后下钻明细与总数一致」这条**还没测**。

## 八、复跑

```bash
cd demos/aiyykf/backend
PYTHONPATH=src python -m pytest tests/test_compare_periods.py tests/test_mcp_surface.py -q
```

全量：

```bash
PYTHONPATH=src python -m pytest -q     # 979 passed
```

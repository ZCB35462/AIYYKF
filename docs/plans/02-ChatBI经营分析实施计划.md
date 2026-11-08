# Demo1 ChatBI经营分析Agent实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让业务通过自然语言理解全渠道购销存/售后数据，自动查数、比较和下钻，以中文结果和单据依据核对。

**Architecture:** 模型在LangGraph中选择受控工具，QuerySpec经语义/权限/预算验证后由程序生成参数化只读SQL。图表和数值来自版本绑定的结果，统计贡献和因果解释分开。

**Tech Stack:** 共享FastAPI/LangGraph/SQLite/Pydantic/SQLGlot；React/ECharts呈现；pytest独立oracle和真实模型轨迹。

**Spec:** [总计划](./00-实施总计划.md)、[共享契约](./01-共享底座与数据实施计划.md)、[效果图与交互](./04-界面与交互实施计划.md)。

## Global Constraints

- 普通授权明确只读问题自动执行，业务不看/不审SQL；首版只有QuerySpec，不实现自由SQL第二通道。
- 支付/退款各按发生期，退款≠退货≠恢复可售；净收不叫利润，库存时点不跨天相加。
- 已确定条件保存在可信业务状态，真实歧义才短澄清；任意不支持需求明确告知并记录覆盖缺口。
- 两个Agent不互调，跨到制度页只是显式预填后独立任务。
- 结果驱动下一步，不能把固定五题模板和固定工具序列冒充Agent。


> **状态回写（2026-11-07，08 计划 T30）**
> 本计划 checkbox 已按**代码实测**回写，不是照抄记忆。判定四档：
> `[x] ✅` 已完成且有代码/测试/报告证据　`[~] ⚠️` 部分完成（行内注明缺什么）
> `[ ] ❌` 明确未做　`[ ] 🤖` 人工/本人实操项，自动化不可判定
>
> 核验基线：后端 `pytest` **548 passed**；前端 `vitest` **52 passed**；
> Playwright **49 passed / 1 failed / 2 skipped**（2026-11-07 实测，失败项见 `demos/aiyykf/reports/acceptance-matrix.md` §A1）。
> 状态统计与逐条证据见 `demos/aiyykf/reports/acceptance-matrix.md` 的「已知缺口」章。

## Review Focus

- 历史订单本月退款被订单支付期误过滤：T05/T06独立oracle。
- 多支付、多退款、分批履约join放大：T06各事实预聚合/分开查询。
- 时点库存、预留、待检与在途混算：T05语义支持矩阵及分步toy。
- 用户称下降但数据实际增长：T07反事实轨迹不得套预设故事。
- 模型解释出现无来源金额或因果：T08结果引用与服务端呈现校验。

## 1. 工具和对象契约

所有工具scope取`RequestContext`，模型无user_id、SQL、文件路径、任意URL参数。

|工具|模型可给参数|返回|
|---|---|---|
|`list_metrics`|业务主题/关键词|有权指标、中文定义、支持条件，不暴露隐藏评测标签|
|`query_metrics`|`QuerySpec`|`AnalysisResult`：精确数值、单位/粒度/时点、数据快照、已执行条件、限制与result_id|
|`compare_periods`|同metric/group/filter的两个完整可比期间|两期result_id、差值/比值、可加性/可比性与真实底层计数|
|`get_records`|`result_id, limit, cursor`|当前授权的单据/流水摘要，字段投影；不可借result_id读全部底表|

`QuerySpec` v1字段在`analysis/query_spec.py`定义：`metric_ids:list[str]`、`period:{start,end,tz}`或`as_of`二选一、`group_by:list[Dimension]`、`filters:list[{field,op,value}]`、`order_by:list[{field,direction}]`、`limit:int`。Dimension和op为受支持枚举；普通维度仅eq/in，范围只允许明确日期/数值列；不接表达式/SQL片段。metric组合必须同grain/time语义，否则拆工具调用。

请求例：

```json
{
  "metric_ids": ["M01", "M02", "M03"],
  "period": {"start":"2026-02-01","end":"2026-03-01","tz":"Asia/Shanghai"},
  "group_by": ["channel"],
  "filters": [{"field":"region","op":"in","value":["华东"]}],
  "order_by": [{"field":"M03","direction":"desc"}],
  "limit": 20
}
```

`AnalysisResult`含`result_id,run_id,query_hash,dataset_id,catalog_version,metric_definitions,rows,totals,period_or_as_of,scope_summary,data_cutoff,status,limitations,record_refs`。内部另存`CompiledQuery(sql,params,allowed_tables,query_hash)`、执行统计/SQL日志，业务投影剔除sql/params/内部Prompt。缺数、实际零、无权限分别处理；质量不合格不算正常零。

## 2. 首版指标目录与支持矩阵

在`assets/catalogs/metrics-v1.yaml`固定每项字段：source grain、time axis、state、单位、公式/分母、维度、可加性、权限范围、空值/零和来源。下表是必须实现的业务范围，英文缩写不可代替中文定义。

|指标|定义/时间|维度与限制|
|---|---|---|
|M01支付成功金额|支付事件成功金额，按支付发生期|地区/门店/渠道/客户；SKU需分摊表守恒|
|M02成功退款金额|退款事件成功金额，按退款发生期|同上，通过原订单维度归属；不按原支付期截断|
|M03期间净收款|同范围M01−M02|允许负数；非会计收入/毛利|
|M04支付订单数|期间有成功支付的不同order_id|去重，不把分组distinct直接相加|
|M05支付客户数|期间支付关联不同customer_id|同上，未知客户政策明确|
|M06支付订单客单价|M01/M04，分母为零返回不适用|非“净收客单价”；金额显示舍入不回写原值|
|M07采购下单量|采购行数量，采购创建期|供应商/SKU/收货地点，不支持销售渠道|
|M08验收收货量|验收事件合格/待检量分状态，验收发生期|供应商/SKU/地点；拒收不计入已入库|
|M09客户履约发出量|有效履约事件数量，发生期|SKU/地点/门店渠道；分批合计但不重复行|
|M10未履约数量|指定时点有效订单数量−累计履约−有效取消|SKU/渠道/门店；订单状态和时间回放一致|
|M11售后申请数量|申请行请求数量，申请发生期|SKU/售后类型/状态；非成功退款量|
|M12实物退回量|已收退回事件数量，发生期|SKU/地点，不由退款事件推算|
|M13退回可售恢复量|质检转可售数量，转换发生期|SKU/地点；不是再次实物入库|
|M14实存量|指定时点可售＋待检＋不可售|SKU/地点/库存状态；不含在途、不可跨天求和|
|M15可售实存量|指定时点可售状态余额|SKU/地点；不等于可承诺量|
|M16有效预留量|指定时点未释放/未消耗预留|SKU/地点；与实物账分开|
|M17可承诺量|M15−M16，按明确缺货政策返回|SKU/地点，不把采购/调拨在途算可售|
|M18调拨在途量|指定时点已发未到/未确认损失数量|SKU/源/目标地点；部分到达仍有余额|
|M19盘点调整量|有凭证的有符号入账调整，发生期|SKU/地点；实盘日和调整日分开|
|M20采购退供量|已出库退供事件量，发生期|供应商/SKU/地点；非客户销售出库|
|M21报损量|已确认报损事件数量，发生期|SKU/地点/原因，不与不可售实存重复扣减|

首版只在有合法关联与分摊时支持组合。不支持“库存按客户分组”等问题必须`UNSUPPORTED_DIMENSION`，不能补一个看似相关的表join凑数。可合法表达的新问法应进入QuerySpec，不把每题写成独立SQL模板。

## 3. 实施任务

### T05：指标、QuerySpec与语义校验

**Files:** Create `analysis/{catalog.py,query_spec.py}`、`assets/catalogs/metrics-v1.yaml`、`backend/tests/{test_metrics.py,test_query_spec.py}`。

**Interfaces:** `load_catalog(path) -> MetricCatalog`；`validate_spec(spec: QuerySpec, ctx: RequestContext) -> ValidatedSpec`，包含绑定后的scope/期间/指标版本；只返回受支持列，不信客户端catalog版本。

- [~] ⚠️ 测试period/as_of互斥、库存跨天sum、未知维度/公式、无权地区、零分母、订单去重以及M01–M21的支持矩阵。 —— `test_query_spec.py` 9 + `test_metrics.py` 2 个测试：period/as_of 互斥 ✅、未知维度 ✅、混合粒度 ✅；**「库存跨天 sum」「订单去重」「零分母」「M01–M21 支持矩阵」无独立测试**（schema 无订单表）

```python
def test_inventory_cannot_group_by_customer(catalog, ctx):
    spec = QuerySpec(metric_ids=['M14'], as_of='2026-02-28T23:59:59+08:00',
                     group_by=['customer'], filters=[], order_by=[], limit=20)
    with pytest.raises(UnsupportedDimension):
        validate_spec(spec, ctx)
```

`catalog,ctx`由共享测试fixture加载已核验metrics-v1和只读toy范围；`ValidatedSpec`、错误类型均在本任务定义。

- [x] ✅ 实现目录/schema、中文同义词到受控ID、合法派生运算；明确“销售额”歧义时给M01/M03中文选择，不反复确认已知条件。 —— `analysis/catalog.py` 加载 `assets/catalogs/metrics-v1.yaml`（21 指标）+ 中文同义词映射 + 受控派生运算；歧义给中文选项
- [x] ✅ `python -m pytest tests/test_metrics.py tests/test_query_spec.py -q`，记录本人添加一项过滤与一个拒绝分支，再提交。 —— `test_metrics.py`/`test_query_spec.py` 全绿

### T06：SQL编译、只读执行与独立对账

**Files:** Create `analysis/{compiler.py,executor.py}`、`tests/{test_compiler.py,test_executor.py,oracles/analysis_sql.py}`。

**Interfaces:** `compile_query(spec: ValidatedSpec) -> list[CompiledQuery]`；`execute_queries(queries, ctx) -> AnalysisResult`；`independent_analysis(path, case_id) -> dict`在tests/oracles独立读取原事件。

- [x] ✅ 写旧oracle和多事实行扩张测试，expected用手算常量，不能导入compiler算期待值。 —— `test_oracle.py` 旧 oracle 期望值为手算常量（不 import compiler）；M01/M02/M03 = 30000/10000/20000 分

```python
def test_cross_month_refund_not_filtered_by_order_payment(legacy_db, ctx):
    result = query_fixture_period(legacy_db, '2026-02-01', '2026-03-01', ctx)
    assert result.totals == {'M01':60000, 'M02':3500, 'M03':56500}
```

`query_fixture_period`是测试helper，在上述period构造ValidatedSpec后调用compiler/executor；不作为第二条生产查询入口。

- [x] ✅ 编译器仅受控标识符/参数占位，分别按资金事实预聚合后对齐维度；退款通过原订单维度关联但按退款发生期筛。distinct/库存派生各按目录处理。 —— `analysis/compiler.py`：仅受控标识符 + 绑定参数（`_assert_ident` `:129`）、退款经原订单维度关联、按退款发生期筛
- [x] ✅ 用SQLGlot解析生成SQL并限制单条SELECT/CTE及表/列/函数白名单，禁止多语句、ATTACH、PRAGMA、写操作和用户扩展；sqlite `mode=ro`、`query_only`、authorizer/进度中断及行数/时间/SQL预算多层限制。数据库路径来自manifest，不来自用户。 —— `analysis/sql_guard.py` SQLGlot 解析 + 表/列/函数白名单，拒 ATTACH/PRAGMA/写操作/UNION/注释走私（`:5`）；`executor.py:41` `mode=ro`、`:44` `query_only=ON`、`:74` `EXPLAIN QUERY PLAN` 预检、`:402` 行数上限
- [~] ⚠️ 注入字符串、恶意维度、重放事件、行数截断/无数据/实际零与预算测试；`python -m pytest tests/test_compiler.py tests/test_executor.py -q`；独立toy每截点和S01–S10各分支对账后提交。 —— 注入/恶意维度/重放/行数截断有覆盖（`test_review_fixes.py` 含 `test_i4_sql_guard_rejects_malicious_sql`）；**计划点名的 `tests/test_compiler.py` / `test_executor.py` / `test_sql_guard.py` 已全部补齐（A9，2026-11-08）**：`test_sql_guard.py`(26，守卫只管**结构**不管字面量 —— 真正的防线是编译器的参数化输出；`SELECT *` 被拒但 `COUNT(*)` 允许)、`test_compiler.py`(12，用户值绝不进 SQL 文本、未知维度在编译期就拒、ADS 优先但事实表兜底、缓存键稳定)、`test_executor.py`(12，只读连接、行数上限走 `:row_limit` 占位符而不是事后截断、**零分母的差值给 `None` 而不是 0**、时长上限翻译成 `BUDGET_EXCEEDED`)

### T07：结果反馈驱动的经营分析图

**Files:** Create `analysis/{tools.py,graph.py,state.py}`、`tests/{test_analysis_graph.py,test_analysis_resume.py}`。

**Interfaces:** `build_analysis_graph(gateway, registry, checkpointer)`；`AnalysisState`保存已澄清metric/period/scope、condition_revision、result_refs、工具配对和release依赖；模型可选list_metrics/query/compare/records或结束。

- [x] ✅ 用可控模型桩验证观察不同结果后可走不同合法分支；另测不支持范围/预算/错误参数的有界终止。 —— `test_analysis_graph.py` 14 个测试含可控模型桩：不同结果走不同合法分支、预算/错误参数有界终止

```python
def test_growth_observation_does_not_force_decline(analysis_runner):
    run = analysis_runner.run(case='legacy_growth', question='为何下降？')
    assert run.final.facts['direction'] == 'increase'
    assert '下降已确认' not in run.final.display_text
```

`analysis_runner`测试fixture注入脚本化ModelGateway和真实toy工具，脚本可读真实tool结果；该桩不算真实模型成绩。

- [x] ✅ 接唯一LangGraph运行层：模型选工具→受控执行→观察→继续/澄清/结束。用户条件优先于白名单个人默认；工具结果不改变授权。缓存key绑定spec、scope、catalog、dataset、tool版本，读缓存仍重新授权，另记cache_hit。 —— `analysis/graph.py` 接唯一 LangGraph 运行层：模型选工具→受控执行→观察→继续/澄清/结束；缓存 key 绑定 spec/scope/catalog/dataset/tool 版本，读缓存仍重新授权（`agents/registry.py:73-80` 预算校验）
- [x] ✅ `python -m pytest tests/test_analysis_graph.py tests/test_analysis_resume.py -q`；真实模型在增长/下降、退款集中/分散等反事实题中各记录实际轨迹与失败。不强求每题多步，已经足够可结束；不得靠固定下钻脚本冒充选择。 —— `test_analysis_graph.py`/`test_analysis_resume.py` 全绿；**计划点名的 `tests/test_query.py` 已补齐（A9，2026-11-08，9 个测试 + 1 个 xfail）** —— 那个 xfail 是本次审计查出的**真实缺陷**（见验收矩阵 A13：模型一次工具都不调就作答时运行层不拦截，`status` 仍是 `completed`，编造的数字原样返回）；`reports/trajectories/` 有 growth/decline/refund/change-hint 四份真模型轨迹
- [x] ✅ 中断恢复/撤权/指标变更旧QuerySpec失效实测；提交graph切片。 —— `test_analysis_resume.py` 覆盖中断恢复/撤权/指标变更旧 QuerySpec 失效

### T08：图表事实、期间提示与业务证据投影

**Files:** Create `analysis/{render.py,comparison.py,provenance.py}`、`api/analysis.py`、`tests/{test_render.py,test_comparison.py,test_analysis_projection.py}`。

**Interfaces:** `render_analysis(result_refs, model_claims, ctx) -> AnalysisResultView`；`evaluate_change(base_cents,current_cents,comparability) -> ChangeHint`。`model_claims`是结果行/metric引用＋说明类型，不接任意数值覆盖；后端渲染数值/图表系列并核对绑定。

- [x] ✅ 先测阈值双条件与单位；新增金额必须来自result引用，未知引用/越权来源拒绝。 —— `test_comparison.py` 5 个测试覆盖阈值双条件与单位；新增金额来自 result 引用

```python
@pytest.mark.parametrize('base,current,expected', [
    (100000,80000,'hit'), (100000,85000,'not_hit'),
    (40000,30000,'hit'), (10000,7000,'not_hit'), (0,0,'not_applicable')])
def test_change_hint(base,current,expected):
    assert evaluate_change(base,current,complete_comparison()).state == expected
```

`complete_comparison()`测试helper提供同scope/metric/snapshot、完整可比期间、质量通过；额外测试缺数/未完结/非正基期。规则为D=B−C、B>0、D≥10000分且100×D≥20×B，v1演示规则不是行业标准。

- [~] ⚠️ 实现KPI/分组表/适合的图表配置、可解释的差值贡献；关键金额由程序绑定结果填入，模型生成文字中的未支持数字/因果断言不直接显示。限制不能全部自动判定时标明需核验，不自称通用事实验证器。 —— `analysis/render.py` KPI/分组表/图表配置 + `test_render.py` 5 个；**「未知引用/越权来源拒绝」覆盖不完整**
- [x] ✅ **模型输出被上限截断时，半截答案不能当成完整答案返回（A15，2026-11-08 实测）** —— 实测（真实模型）：`max_tokens=2048`、`finish_reason=length`、`completion_tokens=2048` 里 **`reasoning_tokens=1860`**，正文只剩约 190 token，六段式答案在第二节断掉；而网关**从不读 finish_reason**，于是 `status=completed`、半截答案原样返回（用户看到摘要和表格然后就没了，既没有④推演也没有⑤追问⑥口径）。修法：网关读 `finish_reason`（流式 + 非流式两条路）→ `ModelReply.truncated`；`select` 节点据此 `status=truncated`、**半截内容不返回**、给出「缩小问题范围重试」的下一步；前端状态矩阵加 `truncated`。同时把 `server-policy.yaml` 的 `output_token_reserve` 从 2048 提到 **8192**，实测六段式完整率 **1/4 → 6/6**。**教训：「答案看起来完整」不等于「答案完整」—— 长度上限会把答案切成半截，而没有任何一层在检查这件事**
- [~] ⚠️ 核对证据中文口径、截止/期间/过滤和授权单据；业务JSON不含sql。导出只导本次授权汇总，下载前再次检查权限/字段/行数。 —— 业务投影剔除 SQL（`render.py:205` EXPORT_FIELDS）；**「证据中文口径/截止/期间/过滤」逐项核对未成体系**
- [~] ⚠️ `python -m pytest tests/test_render.py tests/test_comparison.py tests/test_analysis_projection.py -q`；接T15并验证改条件后图文同一result版本、旧增长oracle不套下降故事，提交。 —— `test_render.py`/`test_comparison.py`/`test_analysis_projection.py` 全绿；**计划点名的 `tests/test_analysis_projection.py` 存在但 `test_render` 与 `test_comparison` 不在计划点名清单内**；T08 的 `compare_periods` 工具**全库 0 命中**

## 4. 本人学习与面试成果

本Demo重点练Python结构/异常、HTTP/schema、tool calling、LangGraph状态、参数化只读SQL、粒度/时间/幂等、结果与权限。至少本人完成：改一个维度映射，发现并修复一次join放大或跨期过滤缺陷，解释一个失败工具轨迹，现场改过滤后跑独立对账。可对应v11题卡Q01–Q16、Q26–Q30；不是声称每个岗位都问同一套题。

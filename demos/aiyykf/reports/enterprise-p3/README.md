# P3-B 企业主题受控查询服务 —— 报告

- 日期：2026-11-10；执行：m0-p01（task-52）
- 代码：`backend/src/aiyykf/analysis/enterprise_query.py`
  （SUBJECTS 白名单 + query() + load_csv_dir 按需建库）
- 测试：`backend/tests/test_enterprise_query.py` —— **11 passed**
- 边界遵守：未动 cash/inventory 表、DM 视图、编译器、sql_guard；未改 semantic_registry；未 commit。

## 1. 六主题指标清单（21 个指标）

| 主题 | grain | 指标（id / 名称 / 单位 / 时间字段 / 聚合 / 派生） | 维度 |
|---|---|---|---|
| sales_received 销售回款 | 回款记录 | received_amount 回款金额 cent/实收日期/sum；received_count 回款笔数 count/实收日期/count；overdue_amount 逾期回款金额 cent/实收日期/sum（派生：逾期天数>0） | customer、contract、status |
| expense 费用报销 | 报销单 | claim_amount 报销金额 cent/申请日期/sum；claim_count 报销单数 count/申请日期/count；paid_amount 已支付金额 cent/申请日期/sum（派生：付款日期非空） | department、category、status |
| hr_attendance 人力考勤 | 考勤记录 | attendance_count 出勤记录数 count/日期/count；overtime_hours 加班时长 hour/日期/sum；late_count 迟到次数 count/日期/count（派生：考勤状态=迟到） | employee、status |
| quality 研发质量 | 缺陷/测试执行 | defect_count 缺陷数 count/创建日期/count；defect_high_count 高严重度缺陷数 count/创建日期/count（派生）；test_executions 测试执行数 count/执行日期/count；test_pass 测试通过数 count/执行日期/count（派生：结果=通过）；avg_duration_minutes 平均执行耗时 minute/执行日期/avg | project、severity、status、result |
| security 信息安全 | 漏洞/事件/授权 | vuln_count 漏洞数 count/发现日期/count；vuln_high_count 高危漏洞数 count/发现日期/count（派生）；incident_count 安全事件数 count/发现日期/count；admin_grant_count 管理员授权数 count/授权日期/count（派生：角色含管理员） | severity、status、system |
| recruitment 招聘 | 招聘需求 | open_positions 招聘人数 count/发布日期/sum；recruit_cost 招聘成本 cent/发布日期/sum；req_count 需求数 count/发布日期/count | department、channel、status |

单位语义：金额一律**整数分**（P2 清洗管线 元×100 落库/落 CSV，manifest 已注明；
本服务**不再换算**——测试以干净 CSV 为独立 oracle 逐值核对，见 §3）。

## 2. 受控查询契约

```
query(subject, metrics, period, group_by=None, as_of=None, limit=None,
      db_path=None, csv_dir=None)
  -> {run_id, subject, status, rows, totals, unit, period, limitations, source}
```

- **参数化 SQL**：用户输入只进参数；表/列/聚合表达式全部来自 SUBJECTS 常量白名单
  （派生指标的安全 CASE 表达式也是代码常量）。
- **明确拒绝**（EnterpriseQueryError，含 code）：UNKNOWN_SUBJECT / UNKNOWN_METRIC /
  UNKNOWN_DIMENSION / UNSUPPORTED_COMBINATION（跨表指标、维度不在来源表、时间字段
  不一致、重复维度）/ INVALID_PERIOD / INVALID_LIMIT / INVALID_INPUT（注入式输入）。
- **期间**：Asia/Shanghai **左闭右开** [start, end)；时间字段为空的行不计入（如实说明）。
- **缺失不补 0**：无匹配行 → status="no_data"、totals 全 None；有事实行但某聚合无值 →
  sum/count 为真实 0、avg 为 None。
- **run_id/source**：每次查询生成 entq-* run_id；source 记录 db/表/grain/as_of。

## 3. Oracle 结论（关键验证）

- **独立 oracle 方法**：对干净 CSV（Python csv 逐行求和）与 SQL 聚合逐值对比；
  两侧同为**整数分**，不做任何换算 —— 结论：**逐值一致（含派生指标与分组拆分）**。
- 分组 = 总计：group_by 各组之和 == totals == oracle（sales_received/expense 实测）。
- 期间半开：2/1 记入、3/1 记入下一区间、1/31 排除；相邻三区间合计 == 全量实收行之和
  （无重不漏）。
- **单位陷阱已核**：干净 CSV 金额为分（manifest: "元(float)×100 → 整数分"），
  测试 test_clean_csv_units_are_cents_not_yuan + 真实数据 oracle 断言
  totals == csv 直接求和（>100 万量级为分而非元）——**未重复 ×100**。
- 注入式输入（subject/metrics/group_by/period 内嵌 SQL）全部拒绝且库完好。

## 4. 后续接入 semantic_registry 的计划（本次不改 registry）

1. **绑定映射**：把 SUBJECTS 的 metrics 逐个登记为 semantic_registry 的
   MetricBinding（source_view=ent_* 表、source_column=度量列、operator=白名单
   sum/count/derived_subtract、unit/time_axis 从本服务 spec 投影）；
   派生指标映射为 derived_subtract 或受限 CASE 语义（需先给 registry 增加
   count_case 类受限算子，不引入自由表达式）。
2. **维度登记**：dimensions（customer/department/channel/...）对齐 registry 的
   DimensionDef（列名一致）；渠道/地区别名接入 S02 词表（注意 P0 报告中渠道伙伴表
   区域取值未与区域维度表对齐，接入前需先做映射清洗）。
3. **发布门禁**：ent_* 表按数据产品卡注册为已发布 DM 来源后，走 lookup(metric_id,
   ctx, release) 的授权语义（当前 ent 数据仅本地演示，尚无 release 包）。
4. **口径版本**：ent_* 数据无版本链（as_of 仅记录）——接入 registry 前需补
   口径版本来源（或显式声明 single-version），否则 caliber_version 无法投影。
5. **统一助手**：enterprise_query.query 作为受控查询执行面接入 graph/tools
   （find_business_metrics → query），复用 V03 WorkPackage 投影。

## 5. 已知限制

1. 跨表指标组合明确拒绝（如 quality 的缺陷数+测试执行数）——需分次查询后在上层对齐；
   这是刻意的受控边界（不做自由 join）。
2. avg 指标在"有行但列全空"时返回 None（不补 0）；sum/count 同情形返回真实 0。
3. 数据集为 P2 一次性生成的演示资产；企业演示库按需生成
   （load_csv_dir 或 P2 CLI），不入库 git。
4. 期间过滤对 datetime 型时间字段按 ISO 字符串比较（YYYY-MM-DD 前缀序），
   对日期/日期时间混排安全；若未来出现非 ISO 时间格式需先规范化。

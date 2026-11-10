# P3-B 企业主题受控查询服务 —— 报告（P4-B 更新：6 → 16 主题）

- 日期：2026-11-10；执行：m0-p01（task-52 / task-54）
- 代码：`backend/src/aiyykf/analysis/enterprise_query.py`
  （SUBJECTS 白名单 + query() + load_csv_dir 按需建库）
- 测试：`backend/tests/test_enterprise_query.py` —— **24 passed**
  （11 条基线 + 13 条 P4-B：10 个新主题 oracle + 时间粒度/零填充/权威标注）
- 边界遵守：未动 cash/inventory 表、DM 视图、编译器、sql_guard；未改 semantic_registry；未 commit。

## 1. 十六主题指标清单（96 个指标）

单位语义：金额一律**整数分**（P2 元×100 落库/落 CSV；本服务不重复换算）。
时间粒度：date=ISO 日期严格左闭右开；month/year=标签粒度按触达整期计入；
none=快照指标不按期间过滤（limitations 如实标注）。

| # | 主题 | grain | 指标（单位/时间/聚合/派生） | 维度 |
|---|---|---|---|---|
| 1 | sales_received 销售回款 ⚠ | 回款记录 | received_amount cent/实收日期/sum；received_count count/实收日期/count；overdue_amount cent/实收日期/sum（派生 逾期天数>0） | customer、contract、status |
| 2 | expense 费用报销 ⚠ | 报销单/明细/类目 | claim_amount cent/申请日期/sum；claim_count count/申请日期/count；paid_amount cent/申请日期/sum（派生）；line_amount cent/日期/sum；line_qty count/日期/sum；category_daily_limit cent/快照/avg | department、category、status、item |
| 3 | hr_attendance 人力考勤 | 考勤记录 | attendance_count count/日期/count；overtime_hours hour/日期/sum；late_count count/日期/count（派生） | employee、status |
| 4 | quality 研发质量 | 缺陷/执行/用例/回归 | defect_count、defect_high_count（派生）count/创建日期/count；test_executions、test_pass（派生）count/执行日期/count；avg_duration_minutes minute/执行日期/avg；case_count count/快照/count；regression_pass_rate、regression_coverage ratio/日期/avg | project、severity、status、result、module、version |
| 5 | security 信息安全 ⚠ | 漏洞/事件/授权/资产/审计 | vuln_count、vuln_high_count（派生）count/发现日期/count；incident_count count/发现日期/count；admin_grant_count count/授权日期/count（派生）；asset_count count/快照/count；audit_ops count/时间戳/count；audit_failed count/时间戳/count（派生） | severity、status、system、asset_type、action |
| 6 | recruitment 招聘 | 招聘需求 | open_positions count/发布日期/sum；recruit_cost cent/发布日期/sum；req_count count/发布日期/count | department、channel、status |
| 7 | customer 客户与线索 ⚠ | 客户/线索/拜访/成功 | customer_count count/快照/count；total_contribution cent/快照/sum；lead_count count/创建日期/count；visit_count count/日期/count；avg_nps score/期间(month)/avg | region、industry、source、status、visit_type、partner_type |
| 8 | opportunity_quote 商机与报价 | 商机/报价单 | opportunity_amount cent/创建日期/sum；opportunity_count count/创建日期/count；weighted_amount cent/创建日期/sum（派生 金额×赢单概率）；quote_amount cent/日期/sum；avg_discount ratio/日期/avg | stage、customer、status |
| 9 | order_contract 订单与合同 ⚠ | 订单/合同/产品 | order_amount cent/下单日期/sum；order_count count/下单日期/count；order_qty count/下单日期/sum；contract_amount cent/签署日期/sum；contract_count count/签署日期/count；product_avg_price、product_avg_cost cent/快照/avg | customer、product、status |
| 10 | budget_payment 预算与付款 ⚠ | 预算/付款/备用金/资产 | budget_amount、budget_used、budget_remaining cent/年份(year)/sum；payment_amount cent/付款日期/sum；payment_count count/付款日期/count；petty_cash_amount cent/日期/sum；asset_cost、asset_net_value cent/购置日期/sum | department、supplier、status、category |
| 11 | invoice_recon 发票与对账 ⚠ | 发票/对账行（仅展示） | invoice_amount cent/开票日期/sum；invoice_count count/开票日期/count；avg_tax_rate ratio/开票日期/avg；recon_debit、recon_credit、recon_diff cent/期间(month)/sum | invoice_type、status、account |
| 12 | rd_project 研发项目 | 项目/迭代/需求/提交/债务 | project_budget cent/开始日期/sum；project_count count/开始日期/count；sprint_velocity score/开始日期/avg；requirement_count count/创建日期/count；commit_count count/提交时间/count；changed_lines、deleted_lines count/提交时间/sum；tech_debt_days day/快照/sum | project、status、priority、owner、severity |
| 13 | compliance_supplier 合规与供应商 | 供应商/评分/风险/检查/知产 | supplier_count count/快照/count；high_risk_suppliers count/快照/count（派生 风险=高）；supplier_avg_score score/期间(month)/avg；risk_count count/发现日期/count；compliance_checks count/日期/count；ip_count count/申请日期/count | risk_level、supplier、status、check_type、ip_type |
| 14 | admin_office 行政办公 | 会议室/用品/访客/用印/快递/会议 | room_bookings count/日期/count；supply_qty count/日期/sum；visitor_count count/日期/count；seal_uses count/日期/count；courier_count count/日期/count；meeting_count count/日期/count；decision_due_count count/截止日期/count | room、status、seal_type、courier_type、meeting_type |
| 15 | training 培训 | 培训记录/课程 | training_records count/日期/count；training_hours hour/日期/sum；avg_score score/日期/avg；course_count count/快照/count；course_hours hour/快照/sum | course、status、employee、category |
| 16 | org_hr 组织人事 ⚠ | 员工/薪酬/请假/绩效/入职/部门 | employee_count count/快照/count；payroll_net、payroll_gross cent/发放周期(month)/sum；leave_days day/开始日期/sum；leave_count count/开始日期/count；avg_perf_score score/快照/avg；dept_headcount count/快照/sum；dept_budget cent/快照/sum；onboarding_count count/入职日期/count | department、job_level、status、employ_status、leave_type、rating |

**⚠ = 含「不可作权威对账来源」的表（沿用 P0 判定，仅展示/质量）**：
财务对账表、薪酬发放表、发票台账表、费用报销表、部门预算表、员工信息表、
客户信息表、回款记录表、采购付款表、销售合同表、渠道伙伴表、权限记录表。
查询这些表时 `limitations` 自动标注「来源表按 P0 判定不可作权威对账来源（仅展示/质量）」
（`NON_AUTHORITATIVE_TABLES`，见 enterprise_query.py）。

## 2. 受控查询契约

```
query(subject, metrics, period, group_by=None, as_of=None, limit=None,
      db_path=None, csv_dir=None)
  -> {run_id, subject, status, rows, totals, unit, period, limitations, source}
```

- **参数化 SQL**：用户输入只进参数；表/列/聚合表达式全部来自 SUBJECTS 常量白名单
  （列存在性由 PRAGMA 运行时复核，标识符不来自用户）。
- **明确拒绝**（EnterpriseQueryError + code）：UNKNOWN_SUBJECT / UNKNOWN_METRIC /
  UNKNOWN_DIMENSION / UNSUPPORTED_COMBINATION（跨表指标、维度不在来源表、时间粒度
  不一致、重复维度）/ INVALID_PERIOD / INVALID_LIMIT / INVALID_INPUT（注入式输入）。
- **单主题内查询**：跨表/跨粒度组合明确拒绝，需分次查询后上层对齐。
- **期间**：Asia/Shanghai；date 粒度严格左闭右开 [start, end)；month/year 标签粒度按
  触达整月/整年计入（limitations 标注）；快照指标不按期间过滤。
- **缺失不补 0**：无匹配行 → status="no_data"、totals 全 None；有行无值 → sum/count
  真实 0、avg None。

## 3. Oracle 结论

- **方法**：对干净 CSV（Python csv 逐行求和，独立时间过滤实现）与 SQL 聚合逐值对比；
  两侧同为整数分，**不重复 ×100**（manifest「元×100 → 整数分」；实测 1246800=¥12,468.00）。
- **覆盖**：16 主题全覆盖 —— 6 个原主题（sales_received/expense 双链 + 其余）+
  **10 个新主题各 1 条 oracle**（customer/opportunity_quote/order_contract/
  budget_payment/invoice_recon/rd_project/compliance_supplier/admin_office/training/org_hr）。
- **结论：逐值一致**（totals == CSV 求和；分组之和 == 总计；派生指标一致）。
- 其它核对：期间半开无重不漏（三段合计=全量）；month/year/快照三种时间粒度各自与
  oracle 一致；空窗口 status=no_data、totals=None（不补 0）；注入式输入拒绝且库完好。

## 4. 后续接入 semantic_registry 的计划（本次不改 registry）

1. **绑定映射**：96 个指标逐个登记为 MetricBinding（source_view=ent_* 表、
   source_column=度量列、operator=白名单 sum/count/derived_subtract/受限 CASE、
   unit/time_axis 从本 spec 投影）；派生指标需先给 registry 增加受限算子
   （count_case/sum_case），不引入自由表达式。
2. **维度登记**：dimensions 对齐 DimensionDef（列名一致）；渠道/地区别名接入 S02 词表
   （注意 P0 报告：渠道伙伴表区域取值未与区域维度表对齐，接入前先做映射清洗）。
3. **发布门禁**：ent_* 表按数据产品卡注册为已发布来源后走 lookup(metric_id, ctx,
   release) 授权语义（当前仅本地演示，无 release 包）。
4. **口径版本**：ent_* 无版本链（as_of 仅记录）——接入前补口径版本来源或显式声明
   single-version，否则 caliber_version 无法投影。
5. **权威性**：⚠ 表的指标注册时须带「非权威对账」标注，发布审核按 P0 清单拦截。
6. **统一助手**：enterprise_query.query 接入 graph/tools（find_business_metrics →
   query），复用 V03 WorkPackage 投影。

## 5. 已知限制

1. 跨表/跨时间粒度指标组合明确拒绝（如 quality 的缺陷数+测试执行数）——刻意的
   受控边界，不做自由 join。
2. month/year 标签粒度按触达整期计入（窗口跨月时整月计入），已在 limitations 标注。
3. 快照指标（无事件时间字段）不按期间过滤，limitations 标注「快照指标」。
4. ⚠ 表的数值仅供展示/质量跟踪，不得作为权威对账依据（P0 判定沿用）。
5. 数据集为一次性生成的演示资产；企业演示库按需生成（load_csv_dir / P2 CLI），
   不入库 git。

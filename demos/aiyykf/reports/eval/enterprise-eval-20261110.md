# 企业评测真实数字（P5-D，2026-11-10）

- 执行：m0-p01（task-60）；命令：`python scripts/run_enterprise_eval.py --suite <kb|data|combined>`
- 题库：`eval/enterprise_kb_cases.json`（60）、`enterprise_data_cases.json`（24）、
  `enterprise_combined_cases.json`（12）；产物：`reports/eval/enterprise-<suite>-20261110.json`
- **未改任何题目以美化数字**；未触碰已冻结 dev/holdout/rag；全程确定性路径
  （BM25 检索 + 受控 SQL + 规则路由），未调用模型。

## 1. 总览（真实数字）

| 套件 | 用例数 | 通过 | 失败 | 得分 | 耗时 |
|---|---|---|---|---|---|
| kb 知识 | 60 | **44** | 16 | 0.733 | 9.87s |
| data 数据 | 24 | **24** | 0 | 1.0 | 0.04s |
| combined 组合 | 12 | **12** | 0 | 1.0 | 2.45s |
| 合计 | 96 | 80 | 16 | 0.833 | 12.4s |

## 2. kb 明细（60 = 12 类 × 4 + 6 跨文档 + 6 无答案）

| 类型 | 通过/总数 |
|---|---|
| 条款问答 | 12/12 |
| 材料与审批 | 12/12 |
| 冲突或版本 | 12/12 |
| 跨文档 | 6/6 |
| 权限或范围 | **1/12** |
| 无答案 | **1/6** |

**失败 16 条明细与原因（两类根因，均为真实产品缺口，未改题）：**

1. **权限或范围 11 条失败（拒答失败，被相近可见文档顶答）**：
   问句点名受限文档（hr/legal/security/tech/ops 范围），仅 employee 身份时
   目标文档被正确过滤、**未泄漏**（expected_doc_id 均未被引用 ✓），
   但检索回退到词相近的可见文档且过了 D-03 相关性门 → 用**错误文档作答**
   而不是拒绝/澄清。例：
   - kb-adm-037-perm《印章使用管理细则》→ 顶答 ADM-035/SEC-029/TRN-072/075
   - kb-sec-025-perm《数据分类分级标准》→ 顶答 SEC-023/027/029/TRN-072/076
   - 其余 9 条同型（adm-037/fin-015/hr-003/leg-055/mtg-063/prd-043/qa-094/rnd-089/sal-081/trn-073）
   唯一通过的权限用例是文档本身对 employee 可见的适用范围问答（按预期应答）。
   **期望行为**：点名制度不可见时应明确拒绝/澄清（"无法确认该制度"），不得顶答。
2. **无答案 5 条失败（弱命中顶答）**：语料外问题被弱词命中后过了相关性门：
   - kb-noanswer-001 年度旅游 → 引 FIN-014/HR-003/HR-007/HR-011（"年度"弱命中）
   - kb-noanswer-003 健身房开放时间、004 停车位分配、005 宠物带入、006 年会节目报名
   通过的 1 条（noanswer-002 食堂菜单价格）正确拒答。
   **期望行为**：明确不在制度库范围的问题应拒答（D-03 门对"弱词跨域命中"过宽）。

## 3. data 明细（24/24）

- 覆盖 12 主题（sales_received、expense、hr_attendance、quality、security、
  recruitment、customer、opportunity_quote、order_contract、budget_payment、
  invoice_recon、rd_project、training 中取 12 个）× 2 用例，含分组与合计两种形态。
- **expected 冻结方法**：enterprise_query 结果 + **干净 CSV 独立 Python 求和逐值核对**
  （生成期断言一致才冻结；整数分，无二次换算）；运行期 totals 与冻结值逐值比对，
  分组行之和 == totals。
- 24/24 全过；空窗口/缺失不补 0 语义在题库外另有测试覆盖（test_enterprise_query）。

## 4. combined 明细（12/12）

- 12 条组合用例（数据主题 + 制度引用 + 双日期期间），路由全部判为 combined ✓。
- 判定：数据块 facts.subject_name 对齐 SUBJECTS 主题 ✓ 且知识块引用命中
  expect_doc_id ✓ —— 12/12 双块命中（如 cmb-001《费用报销审批流程》+ expense 报销金额）。
- 修复记录：首轮 0/12 是 runner 判分取错字段（数据块主题在 facts.subject_name，
  非顶层 subject）——评测器自身 bug，已修正后复跑 12/12；非产品问题。

## 5. 环境与限制

1. 确定性评测：kb/data/combined 均不经过模型（BM25 + 受控 SQL + 规则路由），
   数字可逐位复跑；企业演示库按需生成（load_csv_dir，cents）。
2. kb 权限用例的判分语义：expect_reject=True 要求**真正拒答**且不泄漏目标文档；
   顶答可见文档计失败（本次 11 条失败即此）。如产品裁定"顶答也算可接受"，
   需改判分语义而非改题。
3. noanswer 用例覆盖语料外常识问题；D-03 相关性门当前会放行部分弱命中（真实缺口）。
4. 未跑真模型评测（无凭据预算要求）；如需真实模型档需另行确认。

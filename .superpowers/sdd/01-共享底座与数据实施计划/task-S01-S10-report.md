# Task S01-S10 Report — 全渠道零售场景 fixture

## Status
complete (fixture 层) — **不宣称** 全量 plan S01–S10 质量验收通过。

## Scope delivered
1. `data/generator.py` — 新增 11 个合法场景模板（S01–S07、S08a/S08b、S09a/S09b）+ 4 个隔离负例模板；`rows_for_template()` 按 `template_version` 分发；toy-lifecycle-v1 保持原 oracle 常量。
2. `data/fixtures.py` — `ScenarioSpec` 注册表（name/config/summary/isolated/tags）；`SCENARIOS` 16 项；`isolated_fixture_names()`；`FIXTURES` 保留为 name→GeneratorConfig 兼容视图。
3. `data/validators.py` — 新增超额退款检查（per source_ref 累计退款≤累计支付）、库存/资金重复业务事件检查；原有孤儿退款/负数量/调拨不配对保留。
4. `assets/scenario-configs/retail-v1.json` — 场景清单 16 项，含独立期待常量、isolated 标记、S10 覆盖说明。
5. `tests/test_scenarios.py` — 80 tests。

## Coverage matrix (honest)

| 场景 | fixture | 合法事件 | 独立 totals 断言 | 质量验收（plan 全量） | 备注 |
|---|---|---|---|---|---|
| S01 正常购销 | ✅ S01-normal | receipt→fulfillment+payment | 6/40000/0 | ❌ 未做 | 无预留/快照表 |
| S02 旺销缺货/采购迟到 | ✅ S02-stockout | 售罄+transfer_out+迟到 receipt | 10/20000/3 | ❌ 未做 | 无预留/地点可售拆分 |
| S03 跨期退款 | ✅ S03-cross-period-refund | 1月支付、3月退款 | 7/15000/0 | ❌ 未做 | 无分期 cohort 指标 |
| S04 仅退款 | ✅ S04-refund-only | 退款且无 return_receipt | 7/25000/0 | ❌ 未做 | — |
| S05 退回待检 | ✅ S05-return-pending | return_receipt + refund | 8/20000/0 | ❌ 未做 | **v1 schema 无待检/可售状态列**，只记实物腿 |
| S06 调拨未达 | ✅ S06-transfer-in-transit | transfer_out 无匹配 in | 8/20000/4 | ❌ 未做 | 在途=out−in |
| S07 盘差/报损 | ✅ S07-count-damage | count_loss+damage 各带 source_ref | 6/20000/0 | ❌ 未做 | 无独立凭证表 |
| S08a 退供 | ✅ S08a-supplier-return | supplier_return 不计销售 | 5/30000/0 | ❌ 未做 | — |
| S08b 换货 | ✅ S08b-exchange | 原品退回+新品出库 | 9/10000/0 | ❌ 未做 | 无 0 元支付；差价资金未建模 |
| S09a 取消(已支付) | ✅ S09a-cancel-paid | payment+refund 无 fulfillment | 10/0/0 | ❌ 未做 | 预留释放不在 schema |
| S09b 分批/部分退款 | ✅ S09b-split-partial | 两批履约+两次部分退款 | 5/35000/0 | ❌ 未做 | 累计退款≤支付已验 |
| S10 制度跨生效日 | ⚠️ 仅登记 | — | — | ❌ 未做 | **制度版本适用不在 v1 事件 schema**；条款解析属知识侧 |
| 负例·孤儿退款 | ✅ isolated | refund 无 payment | — | 验证器拒绝 | isolated=True |
| 负例·重复事件 | ✅ isolated | 同业务键两条 receipt | — | 验证器拒绝 | isolated=True |
| 负例·超额退款 | ✅ isolated | refund>payment | — | 验证器拒绝 | isolated=True |
| 负例·非法迁移 | ✅ isolated | transfer_in 无 out | — | 验证器拒绝 | isolated=True |

图例：✅ = 本次交付；⚠️ = 仅清单登记；❌ = plan 全量验收项本次**不做**。

## 未做（不得含糊带过）
- plan 层「S01–S10 均有固定合法 fixture **且** 质量验收」中的质量验收部分：组合场景相互约束（超退/超发）、状态机合法迁移、时点快照、隐藏 oracle 评测标签、可激活业务故事库。
- S10 无事件 fixture（条款版本字段不在 schema）。
- S05 待检/可售拆分无状态列，仅有实物退回事件。
- business-story 规模库、场景强度参数、生成任务流水线对接未做。
- 孤儿/重复/超额/非法迁移仅覆盖四类，未覆盖全部脏数据类（乱序重放、分摊舍入不守恒等）。

## Verification
- `cd demos/aiyykf/backend && python -m pytest tests/test_scenarios.py -q` → **80 passed**
- `cd demos/aiyykf/backend && python -m pytest tests/ -q` → **258 passed**（基线 178 + 新增 80；0 failed）
- 独立 totals 由测试侧 SQL 手算常量断言，不导入 generator/compiler 期望值。
- 负例经 `validate_dataset` 断言 `ok=False` 且有 issue；正例断言 `ok=True`。

## Files touched
- demos/aiyykf/backend/src/aiyykf/data/generator.py
- demos/aiyykf/backend/src/aiyykf/data/fixtures.py
- demos/aiyykf/backend/src/aiyykf/data/validators.py
- demos/aiyykf/backend/tests/test_scenarios.py (new)
- demos/aiyykf/assets/scenario-configs/retail-v1.json (new)

## Ledger line
`Task S01-S10: complete (S01–S07+S08a/S08b+S09a/S09b 合法 fixture + 4 isolated 负例 + retail-v1.json + validators 超额/重复检查; tests/test_scenarios.py 80 tests; suite 258/258 pass; S10 仅登记无 fixture, 质量验收/组合约束/快照未做)`

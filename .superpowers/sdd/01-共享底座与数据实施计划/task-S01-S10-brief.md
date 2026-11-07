# Brief S01-S10 — 全渠道零售场景 fixture

## Plan (01 T03 / v8)
S01正常、S02旺销缺货/采购迟到、S03跨期退款、S04仅退款、S05退回待检、S06调拨未达、S07盘差/报损、S08退供/换货、S09取消/分批、S10制度跨生效日。
S08/S09 拆分支。孤儿/重复/超额为隔离负例，不可激活。

## Deliverables
1. Extend `data/fixtures.py` / generator scenarios: at least S01–S07 + S08a/S08b + S09a/S09b stubs with legal events
2. `assets/scenario-configs/retail-v1.json` scenario list
3. `tests/test_scenarios.py` — each scenario builds; independent totals when applicable; negative fixtures marked `isolated=True`
4. Do NOT claim full plan S01–S10 quality acceptance — mark coverage matrix honestly

## Constraints
TDD; suite green (~178). No git. No subagents.
Report task-S01-S10-report.md. Ledger `Task S01-S10: complete (...)`

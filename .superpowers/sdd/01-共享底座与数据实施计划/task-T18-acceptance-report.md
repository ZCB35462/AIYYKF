# Task T18-acceptance Report — 交付验收与证据刷新

## Status

complete

## Deliverables

| # | 路径 | 说明 |
|---|------|------|
| 1 | `demos/aiyykf/reports/acceptance-matrix.md` | 验收矩阵：env / ChatBI / Agent / RAG / ChangeHint / release gate / feedback / scenarios / admin UI / eval / trajectories × 自动化·人工·真模型·证据路径·已知缺口 |
| 2 | `demos/aiyykf/reports/evidence-index.md` | 刷新：300 tests、S01-S10、T19 反馈、admin UI、轨迹 T23 已归档；新增 acceptance-matrix / acceptance-smoke 索引 |
| 3 | `demos/aiyykf/scripts/acceptance-smoke.ps1` | pytest 必跑 + 可选 `-WithEnvironmentProbe` / `-WithModelProbe` / `-WithFrontendBuild`；失败 exit 1 |
| 4 | 本报告 | `task-T18-acceptance-report.md` |

## Verification

| 检查 | 结果 |
|------|------|
| `pytest tests/ -q` | **300 passed, 2 warnings in 28.55s**（2026-10-23 本任务复跑） |
| 轨迹归档复核 | `reports/trajectories/run-summary.json` 3/3 ok（growth / decline / refund） |
| 前端构建 | 以 T15 记录为准（`tsc -b && vite build` ok）；本任务为文档+脚本，未改前端源码 |
| 诚实边界 | 矩阵与 evidence-index **未**写 40/36 得分、**未**写生产 embedding；S10/截图/人工 UI 保持缺口 |

## 诚实边界（明确不宣称）

1. 无 ChatBI 40 题 / RAG 36 题评测得分——题库未建。
2. 无生产 embedding / 生产 RAG 质量——hash-v1 `production_quality=False`。
3. 无全量 S01–S10 质量验收——fixture 层 only；S10 无事件 fixture。
4. UI 截图 7 张与 `manual-ui.md` 均为 PENDING / 未验。
5. `EvaluationStore.validate` always-pass 演示桩已写入缺口列。

## Files touched

- `demos/aiyykf/reports/acceptance-matrix.md` (new)
- `demos/aiyykf/reports/evidence-index.md` (refresh)
- `demos/aiyykf/scripts/acceptance-smoke.ps1` (new)
- `.superpowers/sdd/01-共享底座与数据实施计划/task-T18-acceptance-report.md` (new)
- `.superpowers/sdd/01-共享底座与数据实施计划/progress.md` (ledger append)

## Notes

- 未改产品代码；纯验收文档 + 冒烟脚本。
- 证据索引此前停留在 169 tests / 轨迹 PENDING，已按 T-S01-S10（258）→ T19/T15（300）与 T23 轨迹实况刷新。
- 冒烟脚本在 `verify-core.ps1` 基础上增加可选探针开关；真实模型轨迹与人工 UI 明确列为 NOT COVERED。

## Ledger line

`Task T18-acceptance: complete (acceptance-matrix.md 11 能力域诚实矩阵 + evidence-index 刷新至 300 tests/S01-S10/T19/admin UI/轨迹已归档 + acceptance-smoke.ps1 pytest 必跑可选探针非零退出；不宣称 40/36 与生产 embedding；截图/人工 UI 仍 PENDING)`

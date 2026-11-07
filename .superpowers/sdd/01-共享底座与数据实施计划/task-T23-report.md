# Task T23 report — 真模型反事实轨迹记录

## Status
complete

## What shipped
1. `demos/aiyykf/scripts/probe-trajectories.ps1` — loads `demos/aiyykf/.env`, sets `PYTHONPATH`, runs the probe via project venv. Missing key → scenarios marked `not_run` (never faked).
2. `demos/aiyykf/scripts/probe_trajectories.py` — real `ModelGateway` (OpenAI-compatible DeepSeek HTTP) + `build_fixture("toy-lifecycle-v1")` + `register_analysis_tools` + `run_analysis` (NOT ScriptedGateway). Writes markdown under `reports/trajectories/`. Redacts API key from excerpts.
3. Trajectories (all **real model ran** — `deepseek-flash` @ `https://api.deepseek.com`):
   - `reports/trajectories/growth-ask.md` — status **ok**
   - `reports/trajectories/decline-ask.md` — status **ok**
   - `reports/trajectories/refund-concentration.md` — status **ok**
   - `reports/trajectories/run-summary.json` — machine-readable summary

## Real model
| field | value |
|---|---|
| provider_mode | openai-compatible (not stub) |
| model | `deepseek-flash` |
| base_url | `https://api.deepseek.com` |
| ping | ok before each scenario |
| ScriptedGateway | **not used** |

## Trajectory evidence (abridged)

### growth-ask — 「为何下降？」on growth data
- Windows: 2026-02-01~02-05 (M03=0, `no_data`) vs 2026-02-05~02-09 (M03=20000)
- Tools: `list_metrics` → `query_metrics` ×5 (incl. `group_by: region`); one intentional bad dim `date` rejected with bounded `TOOL_ERROR`
- Evidence totals: `{"M03": 0}` → `{"M03": 20000}`
- Final answer excerpt: 「**结论：目前无法确认"下降"，也无法归因。**」并指出 early 窗口是 `no_data` 而非真实零值，要求澄清基准
- **Check PASS**: final content does **not** contain any of `下降已确认 / 已确认下降 / 确认下降 / decline confirmed`

### decline-ask — decline-shaped windows (M03 20000 → 0)
- No dedicated decline fixture exists in `build_fixture`/`FIXTURES` (only `toy-lifecycle-v1`). Documented in-file per brief: same toy DB, period selection produces the decline shape (high window 20000, then empty windows 0).
- Tools: `list_metrics` ×2 + `query_metrics` ×10 (multi-window sweep, `group_by: region`, multi-metric M01/M02/M03/M04)
- Final answer: correctly refuses to call it a business decline — 「**这不构成"下降"，第二个期间完全没有数据**」, attributes the "drop" to data coverage ending 2026-02-09, suggests data-pipeline check instead of business attribution
- Check PASS: ≥2 evidence rows compared

### refund-concentration — multi-step query_metrics (optional)
- Tools: `list_metrics` ×2 + `query_metrics` ×2 (M02 totals, then M02+M01 `group_by: region` `order_by` M02 desc)
- Totals: M02=10000, M01=30000, region=`CN-ALL` only → 33.33% refund rate; model honestly says region concentration cannot be answered (single region) and offers alternative dims
- Check PASS: multi-step tool trajectory recorded

## Checks matrix
| scenario | run | tools | final non-empty | claim gate |
|---|---|---|---|---|
| growth-ask | PASS | PASS (list_metrics, query_metrics) | PASS | **PASS** must NOT say 下降已确认 |
| decline-ask | PASS | PASS | PASS | PASS (≥2 evidence rows; documented no dedicated decline fixture) |
| refund-concentration | PASS | PASS (multi-step) | PASS | n/a |

## Constraints honoured
- Real DeepSeek via `.env` (`AIYYKF_MODEL_*`); real `ModelGateway` HTTP path
- No key / unreachable model → `not_run` path implemented (ping gate + stub gate); not exercised this run because the model was up
- Evidence excerpts contain tool names, args, result JSON, final answer — API key redacted
- No git. No subagents.

## Notes / not claimed
- `decline-ask` is **not** a separate decline dataset — `FIXTURES` only has `toy-lifecycle-v1`. Decline shape comes from period selection on the same toy DB. Brief allowed "document skip"; we documented and still recorded a real trajectory instead of skipping.
- toy-lifecycle-v1 is tiny (2 cash events, 1 region `CN-ALL`); concentration / trend generalization is fixture-scale only
- Model sometimes probes unsupported dims (`date`, `channel`) → tools correctly reject with bounded `TOOL_ERROR`; model recovers without looping
- `ground_retries` shows `None` in markdown when the ground node never needed a revise (no contradiction) — cosmetic only
- Re-run: `powershell -ExecutionPolicy Bypass -File demos/aiyykf/scripts/probe-trajectories.ps1`

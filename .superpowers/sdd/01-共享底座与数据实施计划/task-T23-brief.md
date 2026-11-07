# Brief T23-trajectories — 真模型反事实轨迹记录

## Goal
Record REAL DeepSeek tool trajectories for growth vs decline questions (not ScriptedGateway).

## Deliverables
1. `reports/trajectories/` markdown or json files:
   - `growth-ask.md` — question「为何下降？」on growth data; must NOT say 下降已确认
   - `decline-ask.md` — question on decline dataset if available, or document skip
   - `refund-concentration.md` — optional multi-step query_metrics
2. `scripts/probe-trajectories.ps1` — runs analysis path with real ModelGateway (.env)
3. Evidence: tool names, tool result excerpts (no secrets), final answer excerpt

## Constraints
- Use demos/aiyykf/.env DeepSeek if present
- If no key: mark `not_run` not fake pass
- No git. No subagents.

## Report
task-T23-report.md
Ledger: `Task T23: complete (...)`

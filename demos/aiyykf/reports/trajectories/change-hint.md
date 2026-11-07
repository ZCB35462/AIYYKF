# change-hint — programmatic hint facts + real model reading (M03 20000 → 0)

- scenario: `change-hint`
- recorded_at: 2026-10-23T18:19:52Z
- status: **ok**
- gateway: `ModelGateway` (OpenAI-compatible, real HTTP — NOT ScriptedGateway)
- model: `deepseek-flash`
- base_url: `https://api.deepseek.com`
- dataset: `toy-lifecycle-v1`
- windows: base=2026-02-05 ~ 2026-02-09 (M03=20000); current=2026-02-09 ~ 2026-03-01 (M03=0)
- question: 「对比两期期间净收款（M03）并解读变化：基期 2026-02-05 ~ 2026-02-09，本期 2026-02-09 ~ 2026-03-01」

## Notes

Programmatic evaluate_change produced the hint facts; the REAL model (same ModelGateway as analysis ask) interpreted them. The model does not re-derive the rule — it consumes the stamped facts.
## Model reply excerpt

```
基期 M03 期间净收款为 20,000，本期为 0，较基期减少 20,000，降幅 100%。程序化规则判定为 hit（delta=20,000，满足 B>0 且 D>=10,000 等条件），提示该指标发生显著变化；具体原因需另行核查。
```

## Trajectory

本场景无 Agent 工具循环轨迹：程序化规则出事实 + 单轮真实模型解读（见 Checks 与 Model reply excerpt）。

## Checks

- [PASS] base M03 from tool = 20000 — got 20000
- [PASS] current M03 from tool = 0 — got 0
- [PASS] hint.state == hit — got hit
- [PASS] hint.delta_cents == 20000 — got 20000
- [PASS] model reply ok — ok

# temperature=0 后三套评测重跑对比（task-45）

- 执行人：m0-p01（task-45），2026-11-10 12:37–12:38（Asia/Shanghai）
- 工作目录：`demos/aiyykf`（master，含提交 **3fd2691**「模型采样固定 temperature=0」）
- 命令（三套同法）：
  `PYTHONPATH=src python ../scripts/run_holdout_eval.py --suite <dev|holdout|rag> --env-file ../.env --output <name>-real-20261110t0.json`
- 约束遵守：未改题库/hash/断言语义、未 commit、未打印 .env。

---

## 1. 结论（TL;DR）

**temperature=0 重跑三套全部满分，与温度未固定前的基线逐条一致，零回归：**

| 套件 | 温度未固定前（基线） | temperature=0 重跑 | 逐条差异 | 回归 |
|---|---|---|---|---|
| dev | **40/40**（dev-real-20261110.json，09:30） | **40/40**（dev-real-20261110t0.json） | 0 | 0 |
| holdout | **20/20**（holdout-real-20261110f.json，11:30） | **20/20**（holdout-real-20261110t0.json） | 0 | 0 |
| rag | **36/36**（rag-real-20261110c.json，10:51） | **36/36**（rag-real-20261110t0.json） | 0 | 0 |

- 三套重跑 **失败清单为空**（n_fail=n_refused=n_skip=n_error=0）；
- profile=**real**、model=**deepseek-flash**、execution_kind=**real**、path=direct；
  embedding=openai-compatible/bge-m3；
- 与 lead 口径的旧数字（40/40、20/20、36/36）**完全一致**。

## 2. 逐条对比（case-level）

对每套把基线与重跑的 `results[]` 按 case_id 对齐比较 status：

| 套件 | case 数 | status 变化 | pass→非 pass |
|---|---|---|---|
| dev | 40 | 无 | 无 |
| holdout | 20 | 无 | 无 |
| rag | 36 | 无 | 无 |

**执行来源分布（provenance_counts）前后逐项一致** —— 说明两轮走的是同样的
执行路径，数值可比：

| 套件 | direct | model | retrieval | harness |
|---|---|---|---|---|
| dev（两轮相同） | 30 | – | 1 | 9 |
| holdout（两轮相同） | 8 | **1** | 5 | 6 |
| rag（两轮相同） | – | – | 27 | 9 |

## 3. 失败清单与历史失败案例

- **本轮失败清单：空**（三套 0 fail）。
- 历史失败案例在两侧的最终状态（说明这些修复都发生在温度改动**之前**，
  不是本次重跑掩盖的）：
  - `holdout-002`：09:30 轮为 fail（hash mismatch）→ 11:27 起三轮 pass
    （修复来自 **cf3aee7**「A13 证据白名单纳入 find_metric_periods，修 holdout-002 误拒」，
    早于 3fd2691）；基线与 t0 轮均 pass。
  - `rag-dev-009`（POL-WH-006 not cited）、`rag-dev-017`（POL-ATTEND-003 not cited）：
    09:30 轮 fail → 09:56 起 pass（rag c 36/36）；基线与 t0 轮均 pass。
- 无退化 → **未触发「失败再跑一轮」条件**；稳定性旁证：holdout 在温度改动前
  连续三轮（d/e/f）20/20、rag c 36/36，本轮与之逐条一致。

## 4. 前后对比表（汇总字段）

| 字段 | dev 基线 → t0 | holdout 基线 → t0 | rag 基线 → t0 |
|---|---|---|---|
| score | 1.0 → 1.0 | 1.0 → 1.0 | 1.0 → 1.0 |
| n_pass/n_total | 40/40 → 40/40 | 20/20 → 20/20 | 36/36 → 36/36 |
| all_rejected | False → False | False → False | False → False |
| score_claimed | True → True | True → True | True → True |
| policy_gate | value-exact（内联期望）不变 | value-exact（哈希门）不变 | citation-level 不变 |
| model | deepseek-flash → 同 | 同 | 同 |
| execution_kind | real → real | real → real | real → real |

## 5. 结论与分析

1. **temperature=0 未改变三套评测结果**：96/96 全过，逐条一致、零回归。
2. **影响面本就有限**：三套里真正走「模型合成」路径的只有 holdout 的 1 例
   （provenance=model），其余走确定性路径（direct 直查 38 例 / retrieval 检索 28 例 /
   harness 拒答类 24 例）——这些路径不经过模型采样。temperature=0 固定的是
   工具选择/合成段的采样波动，本轮验证了它没有带来行为变化。
3. **评测与线上同默认**：报告确认 eval 路径 `profile=real`、`execution_kind=real`，
   与 3fd2691 的「线上=评测同默认」一致。

## 6. 已知限制

1. **未做双轮复跑**：lead 条件是「若有失败可再跑一轮」——本轮零失败未触发；
   如需显式确定性证据（同输入双跑逐位一致），建议另行安排双轮。
2. **model 路径样本少**：三套合计仅 1 例 provenance=model；temperature=0 对
   工具选择波动的抑制效果在这批题上没有统计力度，不外推为「已证明完全确定」。
3. **时长**：三套总耗时约 52 秒（dev 8.7s / holdout 16s / rag 28s）——大部分用例
   走直查/检索确定性路径，不经模型往返；这不是真模型 30–90s 场景的耗时样本。
4. 未改题库/hash/断言语义；未 commit；报告数字全部来自本轮 JSON 产物
   （`reports/eval/*-real-20261110t0.json`），未手写。

## 7. 产物

- `reports/eval/dev-real-20261110t0.json`（40/40，profile=real）
- `reports/eval/holdout-real-20261110t0.json`（20/20，profile=real）
- `reports/eval/rag-real-20261110t0.json`（36/36，profile=real）
- 对比基线：`dev-real-20261110.json` / `holdout-real-20261110f.json` / `rag-real-20261110c.json`

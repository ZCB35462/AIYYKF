# 口径变更治理演示脚本（T34）

> 全部数字来自 `retail-demo-v1` 实测（seed=42），不是手写示例。
> 复现命令见文末。

---

## 演示一：618 GMV 口径漂移 —— 三个选项，不给答案

**场景**：业务问「今年 6 月 GMV 比去年同期涨了多少」。

**问题**：这个同比跨过了口径变更点（2026-02-01）。
两期数字是**按不同定义算出来的**，差值没有意义。

**实测输出**（`compare_periods`，M02 成功退款金额，2026-01 vs 2026-02）：

```
comparable: false
blocked_reason: 存在口径版本差异

comparisons[0]:
  metric_id:        M02
  base_value:       1500000      # 2026-01（口径 1.0.0）
  current_value:    2000000      # 2026-02（口径 2.0.0）
  base_version:     1.0.0
  current_version:  2.0.0
  comparable:       false
  delta:            null         # ← 不是 0，是「算不出来」
  ratio:            null
```

**三选一（系统给选项，不替用户做决定）**：

| 选项 key | 含义 | 推荐 |
|---|---|---|
| `recompute_new` | 按新口径重算历史（推荐） | ✅ |
| `recompute_old` | 按旧口径重算当期 | |
| `annotate` | 分别标注口径后并列展示 | |

**为什么 delta 是 `null` 而不是 `0`**：
「算不出来」和「就是零」是两件不同的事。
返回 0 会被下游当成「两期一样」，然后画出一条平的同比曲线 ——
那是**静默说谎**。返回 `null` 才诚实地表达「这里有个问题要人来定」。

**注意**：这个场景是 M02（成功退款金额），不是 GMV。
demo 数据集里没有 GMV 这个指标，
硬造一个 GMV 就得编数据 —— **编出来的数字进了简历和面试就是负债**。
所以这里用真实存在的跨版本指标 M02 演示同一套机制。

---

## 演示二：变更原因展示 —— 数字变了，得说清为什么

同一个漂移警告里带着完整的变更上下文：

```
change_reason:   退款归属口径由原支付期调整为退款发生期
change_date:     2026-02-01
approved_by:     业务负责人 - 营销总监
migration_note:  切换后需按新口径重算历史期；直接对比两期数字会失真
```

**为什么这一段不能省**：
漂移警告只说「口径变了」是没用的 —— 用户会问「为什么变」「谁拍的板」。
`migration_note` 尤其关键：它说了**历史期怎么办**。
没有它，用户看到「直接对比两期数字会失真」也不知道该怎么做。

---

## 演示三：越界拒绝 —— 缺审批字段就载不进去

**提一个缺字段的口径变更**（`reason` 为空）：

```
CaliberGovernanceError
  code: MISSING_APPROVAL_FIELDS
  message: 口径变更缺必填字段: reason —— 缺审批字段就不该载得进去
```

**必填字段清单**（缺一即拒）：

| 字段 | 必填 | 说明 |
|---|---|---|
| `type` | ✅ | 变更类型 |
| `reason` | ✅ | 为什么改 |
| `author` | ✅ | 谁提的 |
| `approved_by` | ✅ | 谁拍板的 |
| `date` | ✅ | 什么时候生效 |
| `migration_note` | major 必填 | 历史数据怎么办 |

**关键细节**：`migration_note` 只对**破坏性变更**强制。
初始定义（版本链第一版）没有历史要迁移，不该被要求写迁移说明 ——
**规则太严会让人绕过规则，而不是让人守规则**。

**真重叠区间也当场拒**：

```
CaliberGovernanceError
  code: CALIBER_OVERLAP
  message: 新区间与既有版本 1.0.0 重叠: [1970-01-01, 2026-01-31] vs [2026-01-01, 2026-06-01]
```

口径链最贵的错是**两版同时生效** ——
到时候没人说得清某个数是按哪版算的。

---

## 演示四：反馈 → 候选口径变更 → 激活 → 回滚

### 4.1 反馈不能直接改目录，但能产出候选

**改动前（T19）**：`feedback.py` 第 4 行写着
「Feedback never mutates the shared metric catalog」，
实现方式是**构造时算一次 hash 就冻住**：

```python
def __init__(self, catalog_path=None):
    self._catalog_hash = _hash_catalog_file(path)   # ← 快照，永不更新

def active_catalog_hash(self) -> str:
    return self._catalog_hash                        # ← 返回那个快照
```

**这条规则被实现成了「反馈什么都产不出来」**：
口径变更只能靠人手改 YAML，
**绕过了评审、评测、发布链和回滚**。

**改动后（T34）**：

- 反馈 → **候选**（`CaliberCandidate`），目录一个字都不动
- 候选 → 评测 → 激活 → 回滚，全部走治理服务
- `active_catalog_hash()` 改成**读磁盘当前值**，不再是构造时的快照

**实测**：

```
提候选后：catalog hash 不变（目录没动）
激活后：  catalog hash 变了（口径进了版本链）
回滚后：  版本条目被移除，其它指标的变更不受影响
```

### 4.2 激活要过门禁

```
propose   →  state=pending        （目录不动）
evaluate  →  state=evaluated      （评测结论记录在案）
activate  →  state=activated      （目录写入 + release 记录）
rollback  →  state=rolled_back    （版本条目移除）
```

**两个硬门禁**：

| 门禁 | 拒绝时的 code |
|---|---|
| 没通过评测就激活 | `EVALUATION_NOT_PASSED` |
| 提案之后目录被别人改了 | `CATALOG_DRIFTED` |

`CATALOG_DRIFTED` 这条是**评审有效性**问题：
候选是在「当时那份目录」上评审的，目录变了，评审结论就不适用了。

---

## 复现命令

```bash
cd demos/aiyykf/backend

# 演示一 + 演示二：漂移拦截与变更原因
PYTHONPATH=src python -m pytest tests/test_caliber_drift_golden.py -v

# 演示三 + 演示四：治理流程
PYTHONPATH=src python -m pytest tests/test_caliber_release.py -v
PYTHONPATH=src python -m pytest tests/test_feedback_caliber_candidate.py -v
```

---

## 诚实的边界

- **没有前端界面**：口径变更的提案、审批、激活、回滚目前只有后端 API 和 CLI 级别的入口，
  没有做一个「口径治理」的 Web 页面。
- **口径质量门禁已内建，但只覆盖结构**：
  `eval_suites.run_caliber_gate()` 跑四项结构检查（change_log 合规 / 版本链无重叠 /
  as-of 可唯一解析 / 变更原因与审批人齐备），
  `CaliberReleaseService.evaluate()` **自己跑**，调用方传 `passed=True` 也绕不过，
  **门禁跑不起来 = 不过**。
  **但它不跑端到端 golden set** —— 也就是说它检查的是「目录本身合不合规」，
  **不是**「改了口径之后数字还对不对」。后者需要真的重算数据，尚未接。
- **`excludes` 已有一部分可执行**（2026-11-08 补）：目录里 `caliber.excludes_rules`
  （`exclude_source_prefixes` / `exclude_event_types`）会落成 **DWS 与 ADS 的 WHERE 条件** ——
  重算后数就变了，不是查出来才少。
  专门的 `retail-excludes-v1` fixture 带 500,000 分测试订单，实测：
  **原始支付 22,000,000 分 → ADS M01 21,500,000 分；摘掉规则重算 → 回到 22,000,000 分。**
  **但「未支付订单」「支付失败订单」这类排除项在数据集里没有对应事件，仍是声明性文本。**
  准确说法是「**测试订单这一条排除能落到 SQL 上**」，
  而不是「口径卡上每一条排除都能落 SQL」。
- **回滚是目录级的**，不是分布式事务：目录写盘成功但 release 记录失败时会回滚目录，
  反过来（release 成功但后续步骤失败）没有补偿机制。
- **只有 M02/M03 有版本链**，其余 19 个指标还是单版本。
  治理流程对它们同样可用，但演示素材只有这两个。

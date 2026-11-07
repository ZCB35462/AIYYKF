# ⚠️ 本目录是**只读镜像**，不要手工编辑

计划文档的**唯一编辑源**是仓库：

```
D:\Program Files\AI\AIYYKF\demos\aiyykf\docs\plans\
```

本目录由脚本单向写出：

```bash
cd demos/aiyykf
python scripts/sync_plans.py            # 同步 + 校验
python scripts/sync_plans.py --check    # 只校验，不写入
python scripts/sync_plans.py --force    # 镜像被外部改过时，人工确认后强制覆盖
```

## 为什么有这条规则

本目录与仓库过去是同一批文件的两份**手工副本**，两边都被编辑过。
结果发生过一次事故：一次「仓库 → master」的同步，用仓库里的旧版
覆盖掉了 master 上已更新的版本，导致一整节
（`09` 计划的 **T42b 数据模型对外供给**）被静默丢失。

脚本现在带**哈希清单守卫**：镜像文件被外部改动过时，同步会**拒绝覆盖**
并报错退出（退出码 1），而不是默默把改动冲掉。

## 本目录里哪些是镜像、哪些是独有文件

**镜像**（来自 `demos/aiyykf/docs/plans/`，会被同步覆盖）：

- `00-实施总计划.md` ～ `10-企业知识库RAG模块深化计划-*.md`
- `plan-validation.json`

**本目录独有**（不在仓库、同步不会碰）：

- `AI应用开发完整学习计划-深度版.md`、`AI应用开发-发散性补充.md`
- `Demo实施计划-真实场景补充.md`、`P0-时间技能AI边界.md`
- `个人学习路线图.md`、`大模型选型与API调用实战.md`
- `verify_plan.py`、`source-baseline.json`（历史计划校验工具，校验 00–06）

## 为什么本目录不能删

有外部代码按路径引用它：

| 引用方 | 引用的文件 |
|---|---|
| `artifacts/aiyykf-learning-resources-council-20261017-v12/council.py` | glob 整个目录 + 附件 00/02/03/05 |
| `artifacts/ui-concepts-v2/verify_ui_assets.py` | `04-界面与交互实施计划.md` |
| `.superpowers/sdd/*/progress.md` | 01、04 的 SDD ledger |
| `docs/learning/README.md`、`docs/learning/01-*.md` | 00、02、03 |
| `artifacts/.../01-一步步学习路径与内容.md`、`03-前五次学习与AI协作模板.md` | 02、05 |

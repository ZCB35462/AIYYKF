# 首次远端CI失败与修复

2026-11-30，目标仓库ZCB35462/AIYYKF。首次推送提交0e40bfa的远端结果：

- [前端CI](https://github.com/ZCB35462/AIYYKF/actions/runs/46431645291)通过，包含审计、单测和生产构建。
- [后端CI](https://github.com/ZCB35462/AIYYKF/actions/runs/46431645325)中Windows启停17项全部通过，无跳过；Linux后端2417项中2415通过、1失败、1跳过。跳过是Windows真实锁测试，在独立Windows任务实际执行。
- 唯一失败为test_inventory_enterprise_matches_manifest：清单10761行，实测10713行；没有把这一轮记为通过或修改断言。

## 根因和修复

从58份受版本管理的干净CSV独立计数，合计10761行。旧load_csv_dir仅按SUBJECTS中的指标来源载入55张表，漏载ent_region_dim的10行、ent_job_level的8行和ent_channel_partner的30行，恰好少48行。本机已有SQLite保留全表，因此既有本机回归未暴露全新环境缺表。

建库改为遍历SLUGS固定白名单的所有表，保留缺失CSV时允许子集加载的既有行为；金额仍原样按整数分导入。查询入口的主题、指标和来源白名单不变。

新增test_fresh_csv_database_contains_every_manifest_table，从新的临时SQLite开始，核验清单表集合、逐CSV行数、逐SQLite表行数、58表与10761总行数。旧代码先失败并列出三张缺表，修复后通过，未依赖原有SQLite。

## 推送前验证

- 企业查询、后台台账、导入和维度标签关联58项通过，35.77秒。
- 断网、源码只读挂载的Linux容器中，新空库回归通过；临时库仅写容器/tmp，没有挂载正式数据卷。
- 独立只读复审确认修复与根因吻合，未发现指定范围新增阻断。
- 本机随包示例SQLite在测试前备份，测试后恢复原字节，SHA256保持b35d3ab082b9551ca66a28fc9a086a17d5a57a02fc99bc8acd9f1322b9b678ce。没有改写清单、CSV、历史成绩或正式运行库。

原远端JUnit归档和修复相关日志位于本机忽略目录var/ci-followup-20261130，已核对下载包SHA256与GitHub提供摘要一致。推送前新一轮远端CI尚待运行，以对应修复提交的Actions结果为准；不把本机关联58项替代远端全量。

补充只读式新环境操作核验：在独立本机状态目录执行README的演示种子初始化与工厂启动，登录后后台数据页及CSV模板下载均200。没有访问正式运行库或发起模型请求。

本批仅修复并推送代码，没有更新正式Docker镜像、启用开机自启或新增付费模型调用。

# Refactor B：会话证据与运营状态持久化验收

日期：2026-11-23（北京时间）。本批在现有隔离工作区实施，范围为计划 29；经营分析、制度问答和管理后台 UI 未重构。

结论：第二批代码与后端闭环验收完成。最终后端 2225 passed / 1 条同基线失败，新 B 测试 29 项通过；不宣称整个项目全绿，不进入合并/部署。

## 实现范围

| 事项 | 实际行为 | 主要文件 |
|---|---|---|
| 会话与结果 | 新 messages/query_results，问题与回答和真实结构化结果同事务保存；服务端接收 thread_id 续问 | `core/conversations.py` |
| 历史授权 | 归属、工作区、grant_revision、数据集内容、目录定义、文档版本/hash 校验；任一失败不给旧内容 | `core/conversation_access.py`、`api/threads.py` |
| 旧历史 | 每条旧历史迁成一对 legacy 消息，保留原 access_json，result_id 为空；无可核验依赖继续拒绝 | `core/state_db.py` |
| 迁移备份 | 对非空旧历史先用 SQLite backup 留 .pre-b.sqlite，一致性检查后才允许升级；已有损坏备份阻断 | `core/state_db.py` |
| 反馈 | FeedbackService 可持久化，读取当前 DB；更新使用 revision CAS，旧实例不覆盖新修订 | `improvement/feedback.py` |
| 偏好 | accounts 新增 preferences_json/preferences_revision/explicit_conditions_json；事务中检查修订；默认范围不能扩权 | `improvement/preferences.py` |
| 审计 | audit_events 追加写入，递归清洗嵌套字典/列表中的敏感字段；保留 entries() 兼容接口 | `core/audit.py` |
| 工厂接线 | 统一使用实际 AccountStore 的应用库路径；重启时连接已有知识发布台账/快照；离线单测构造仍支持无参模式 | `main.py` |

## 接口与兼容

- `POST /api/analysis/ask` 与 `POST /api/knowledge/ask` 新增可选 thread_id；响应新增 thread_id/history_saved。
- 携带 thread_id 时只使用服务端授权后的最近六条消息；客户端 history 不能替换已存上下文。不携带时保留分析侧原 history 输入兼容。
- 知识续问根据近期授权问题扩展本次检索问题，再运行检索和版本判断，不复制旧片段作新证据。
- 新增 `GET /api/threads/{thread_id}/messages` 与 `GET /api/results/{result_id}`；他人 ID 返回 404。
- 知识回答返回独立 result_id；分析沿用真实 answer_result_id。无查询证据的分析回答不伪造结果 ID，但仍可形成文本会话。
- 保存失败保留本次答案，明确 history_saved=false、thread_id=null；不会声称可以恢复。
- 保留旧 GET /threads、详情、restore 响应结构与失败归因字段；完整多轮消息经新接口读取。
- 本轮没有连接前端续问按钮；C/D 批接入这些接口后才能宣称用户界面已经完成跨设备/重启会话体验。

## 验证

| 检查 | 结果 |
|---|---|
| 新增 B 测试 | 29 passed，28.41 秒，退出码 0 |
| 反馈/偏好现有单测及初始新增组合 | 44 passed，11.56 秒 |
| 会话/历史/错误归因兼容组合 | 57 passed，47.27 秒 |
| 前端 | 31 文件、270 passed，退出码 0 |
| 前端构建 | 成功，6.34 秒；原大 chunk 提醒仍存在 |
| 最终后端全量 | 2225 passed / 1 failed，672.03 秒，退出码 1；唯一失败与 A 批基线一致，无 B 批新增失败 |

命令（backend）：

```text
python -m pytest -q tests/test_refactor_b_conversations.py tests/test_refactor_b_operational_state.py tests/test_refactor_b_ask_resume.py tests/test_refactor_b_conversation_api.py --tb=short
python -m pytest -q --tb=short
```

命令（frontend）：`npm test`、`npm run build`。

本轮首批存储测试实际观察 10 项失败后实现；线程输入、缓存文件变化、嵌套审计、无 scope 知识历史、损坏备份等分别观察 RED 再修复。新用例使用临时 SQLite 和确定性模型替身，真实结构化金额来自现有受控执行器；未调用付费模型。

日志在 `var/refactor-b/`；最终全量日志为 `final-backend.log`，新测试日志为 `new-tests-verified.log`。中间整套发现“错误归因未写回”的本批回归，修复后原对应单测及兼容组合通过；中间日志不代表最终成绩。

## 证据边界与已知基线

A 批已记录的 `test_l1_admin_real_data.py::test_inventory_enterprise_matches_manifest` 为企业示例库实际 10713 与 manifest 10761 不一致。本批不重写该文件或放宽断言；最终结果须单列该基线失败，不能说整个项目全绿。

原目录 `D:/Program Files/AI/AIYYKF` 与原活动数据未改。原零售 business.sqlite 的 SHA256 再次核对仍为 `625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb`。本批迁移仅在隔离工作区的测试临时应用库执行，未打开或迁移原 app_state.sqlite。

## 自审与取舍

- 沿用当前会话直接执行；没有子代理或独立代码审查。已单独阅读迁移、事务、当前授权、反馈 CAS、偏好竞争与错误归因链。
- 不重命名 threads 或重建旧历史表，避免破坏原列表/运行记录调用方；新消息是规范多轮记录，旧表保留兼容摘要。
- 四个偏好键先保留兼容，删减 UI 控件属于后续 C/E；本批落实持久化、修订与权限校验。
- 反馈保留当前技术生命周期，后台四状态简化属于 E；不能把持久化同时变成新的审批系统。
- 时间/指标/权限变化需要重新提问，不把当前数据重新查询后伪装成旧答案重放。
- 历史与结果 API 读到的是业务快照，技术 SQL/工具摘要等不作为普通持久结果返回。
- 日志分页、审计保留周期自动清理与大规模性能测试未实现；这些不属于当前闭环验收，后续后台任务应明确配置。

## 后续

C：经营分析界面接入服务端会话和单一结果区。D：制度问答统一入口、引用全文与指引。E：后台任务简化与持久任务。F：桌面/手机真实交互验收和旧链路清理。

本批未启动 UI、未截图、未部署、未提交继承的大量改动。

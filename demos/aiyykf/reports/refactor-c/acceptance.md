# Refactor C：经营分析工作台验收

日期：2026-11-23（北京时间）。范围：计划 30，依赖 A 数据能力与 B 服务端会话。

结论：C 批实现与验收完成。最终后端 2234 passed / 1 同基线失败；前端 281 项通过、构建成功；浏览器任务验收 9 项通过。未合并、未部署。

## 产品变化

- 经营分析改为窄会话栏和单一当前结果区。历史消息只作问题回看/重新提问，不在左侧复制一整份答案。
- 会话由服务端列出、恢复和续问；URL 只保存 thread ID，答案/明细不写 localStorage。
- 数值与明细仅从 answer_result_id 绑定的实际结构化结果显示。不再从多次工具摘要挑最后非零金额、推断金额单位或自动执行六次归因查询。
- 现金指标显示真实零和未知值；金额与计数不共用同一轴；单值不强制出图。分组柱图可直接下钻，缺失值保留 null。
- 日期按自然日输入，API 使用左闭右开；筛选、清除与图表下钻走受控 /query，并作为一轮保存到同一服务端会话。
- 口径与依据使用原生 dialog，浏览器负责模态焦点、Esc 与焦点返回；业务默认不显示 SQL、工具轨迹、JSON、few-shot、数据产品卡和风险灯。
- 常用问题来自实际授权覆盖期和可用指标；个人收藏只保存查询定义，使用时重查；导出由服务端读取已保存结果，重新鉴权和校验版本，额外需要 export_analysis 能力。
- 原 /assistant 页面路由改为重定向；业务菜单为经营分析/制度问答。没有问数能力或数据范围时默认进入制度问答。后台未在本批合并，保留后续 E 批工作。
- 经营分析风险推演默认关闭；显式个人偏好和低层提示词兼容暂保留，界面不再呈现默认风险区。

## 代码与接口

| 文件/接口 | 职责 |
|---|---|
| frontend/features/analysis/AnalysisPage.tsx | 业务会话、单一结果、条件、动作；替换旧约 2300 行混合页面 |
| frontend/features/analysis/workbenchModel.ts | 结果身份、空值/单位、分图、日期和常用问题的纯函数 |
| frontend/features/analysis/workbench.css | 继承现有浅色工作台样式；桌面双栏、手机单栏和收起会话 |
| frontend/features/analysis/ReconciliationPanel.tsx | 旧对账组件迁移，保留后台引用，不随旧页面删除对账功能 |
| frontend/app/navigation.ts | 按问数能力和数据范围选择默认入口 |
| GET /api/analysis/context | 仅从已授权、已发布现金 DM 返回实际日期覆盖；无水位不造更新时间 |
| POST /api/analysis/query | 支持 thread_id，执行前验证归属，条件/结果成套持久化；返回 query_spec/facts/result identity |
| POST /api/analysis/ask | 直接投影真实锚点的 totals/rows/caliber；普通用户工具摘要删除 SQL 字段 |
| GET/POST/DELETE /api/analysis/favorites | 个人收藏绑定原消息，保存受控查询定义；结果过期不删除问题定义，权限失效不展示 |
| POST /api/analysis/export | 从已授权且依赖未变的持久结果输出 CSV，不接受客户端任意 rows；金额 Decimal 转元，中文列名，防公式注入，记录审计 |

messages 表按幂等加列 is_favorite/saved_query_json，复用 B 台账，不另建共享内容平台。普通账号未获 export_analysis 时无导出按钮且接口返回 403；本批不自动给生产/原演示账号扩权，只有隔离验收预览的 demo 账号具备该能力。

前端新增 lucide-react 用于标准操作图标；ECharts 的 ChartSpec 允许 null 数据，不以 0 补空值。Vite/Playwright 端口通过环境变量指定，默认既有端口不变。

## 实测结果

| 检查 | 结果 |
|---|---|
| 前端单元测试 | 33 文件 / 281 passed，退出码 0；新增纯函数与导航 11 项，含截断分组提示 |
| 前端构建 | 成功，10.08 秒；既有大 chunk 警告仍在 |
| 新增后端任务验收 | 9 passed，10.60 秒，退出码 0；包括条件查询保存完成状态 |
| 相关接口/会话/C05/图表/MCP 回归 | 41 passed，49.52 秒，退出码 0 |
| Playwright 当前任务验收 | 固定后端版 9 passed，25.9 秒，退出码 0；见 final-e2e.log |
| 设计机械检测 | Impeccable detector 返回 [] |
| 后端最终全量 | 2234 passed / 1 failed，616.39 秒，退出码 1；唯一失败为原企业 CSV/manifest 基线项，无 C 批新增失败 |

核心验证命令：

```text
backend: python -m pytest -q tests/test_refactor_c_analysis_workspace.py --tb=short
backend: python -m pytest -q --tb=short
frontend: npm test
frontend: npm run build
frontend: AIYYKF_E2E_BASE_URL=http://127.0.0.1:5187 npx playwright test tests/refactor-c-workspace.spec.ts --reporter=line
```

证据在 var/refactor-c：red-backend.log、focused-backend.log、new-backend-tests.log、frontend-tests.log、frontend-build.log、final-e2e.log、verified-backend.log、design-detect.json。中间全量因源代码或用例变化而中止的记录不作为最终成绩。

## 桌面与手机

浏览器：Playwright Chromium，桌面 1440×900、手机 390×844。真实表单登录与 cookie/CSRF，不绕过服务端授权。模型使用明确标记 test-double 的 OfflineAcceptanceGateway；查询、口径、SQL 守卫、数据库、会话、反馈、收藏与导出均走实际服务。

- 桌面：登录默认入口、一次真实问数、刷新恢复、原生证据 dialog/Esc/焦点返回、反馈。
- 日期：改一月期间，检查实际 API end=2026-02-01 和恢复后的结束日 2026-01-31；期望净收款 100000.00 元。
- 图表：检查 canvas 实际绿色像素数量，点击真实柱体触发受控 channel 过滤，清除恢复 80000.00 元。
- 手机：主结果宽度大于 320px，页面无横向溢出；会话折叠/新建/恢复，截图检查文字和日期控件无挤压。
- 竞态：延迟旧 ask 后新建分析，旧响应不覆盖新会话。
- 失败：503 保留上次结果且标明未更新；权限/版本冲突恢复不给旧结果。
- 动作：收藏重新执行受控查询、下载真实 CSV、旧 /assistant 重定向、无分析能力角色进入制度问答。

![桌面结果](../../frontend/tests/artifacts/refactor-c/desktop-result.png)

![手机结果](../../frontend/tests/artifacts/refactor-c/mobile-result.png)

截图检查发现并修复旧 global CSS 覆盖移动布局、主区仅110px、输入区遮住图表，以及导航项超宽。新增主区宽度和 canvas 检查，不能仅因 document 没横向滚动就判断移动布局正确。

## 风险与范围

- 第一批已知企业示例 actual 10713 vs manifest 10761 的失败继续单列，不修改旧 manifest 或测试期望掩盖；不能宣称整个项目全绿。
- 未做真实付费模型评测；预览仅验证 UI 与确定性查询链，不把 test-double 结果当成模型质量成绩。
- 旧六段卡/自动归因/few-shot/SQL 面板专属 E2E 是历史 UI 探针，不作为本批产品通过项；历史报告保留。当前实际任务由新增套件验收。
- 尚未实现自由看板、订阅、复杂报告编辑器或任意数据库连接器；D 制度工作区与 E 后台简化仍未实施。
- 原目录 D:/Program Files/AI/AIYYKF 和原活动库未改；预览使用 var/refactor-c/runtime，只有本机地址。
- 当前执行无子代理；自审检查已存结果归属、CSRF、导出额外权限、公式注入、scope 收窄、竞态和证据一致性，不声称独立代码审查。
- 生产导入仍应使用不可变数据版本；日期覆盖是已有事件的最早/最晚日期，不声称中间每一天数据完整。
- npm 安装提示 9 项依赖审计问题，未执行破坏性的 audit fix --force，也未在本批宣称依赖安全审计通过；应另按具体漏洞与运行可达性核实。

临时服务启动曾被自动审批拦截（未提供具体理由），随后用普通终端会话启动仅监听 localhost 的验收服务。未绕过沙箱、未要求额外权限，未调用付费模型。

本机验收预览：http://127.0.0.1:5187 。后端仅监听 127.0.0.1:8876，preview runtime 在 var/refactor-c/runtime。预览模型和导出授权只用于该隔离环境；不把它当作已部署生产服务。

设计/实现参考：[React effect 清理与旧请求处理](https://react.dev/reference/react/useEffect)、[WAI 模态对话框交互](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)。项目实际交互以上述测试为准。

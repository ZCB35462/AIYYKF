# Refactor D：制度问答工作台验收

日期：2026-11-23（北京时间）。范围：计划 31，依赖 B 会话和 C 工作台样式。

结论：D 批实现与验收完成。最终后端2244 passed /1同基线失败；前端287项和构建通过；C+D浏览器任务15项通过。未合并、未部署。

## 产品变化

- 合并咨询和办理指引为一个提问入口，不再切换模式或二次点击生成方案。有充分依据时展示步骤、材料、引用与复制清单；提取失败仍保留本轮回答。
- 默认只显示一份当前回答。摘录式回退优先显示首个相关原文片段，完整答复与限制可展开；不把检索候选片段伪装成精确业务结论。
- 最近咨询、新建、恢复与续问使用服务端会话。刷新通过 thread ID 恢复；切换或新建后忽略迟到响应；保存失败明确提示。
- 侧栏提供当前授权制度目录，可按名称、分类及正文实际标明的责任部门筛选。不再由用户操作索引、切片、模型或发布参数。
- 默认日期统一按北京时间今日，历史事项可选择日期。回答、目录和全文使用同一制度适用期；全文抽屉展示真实版本、生效区间及过渡说明。
- 引用打开实际发布快照的完整正文，并定位、聚焦相应段落。版本/hash 不符时拒绝显示替代正文；Esc 关闭并回到原引用按钮。
- 反馈只需填写问题，自动绑定本轮持久化 result_id；继续复用 B 的持久反馈链。
- 联测修复 C 图表问题：无关状态变化传入新回调时不再销毁图表，点击仍调用最新下钻处理器。

## 代码与边界

| 文件/接口 | 职责 |
|---|---|
| knowledge/library.py | 当前授权、北京时间、有效版本、规范正文和标题分段 |
| GET /api/knowledge/library | 当前身份可读且适用的版本清单、分类和实际责任部门；无范围拒绝 |
| GET /api/knowledge/library/{version_id} | 在授权集合内精确匹配版本身份，不解析为路径；未知与无权均404，hash漂移409 |
| POST /api/knowledge/ask | 日期贯穿检索、回答和保存；复用本轮结果做可选材料/步骤提取 |
| knowledge/procedure.py | 保留旧接口兼容；新工作台要求条目原文可核验，且绑定实际展示的相同版本/块引用 |
| frontend/knowledge/KnowledgePage.tsx | 单回答、服务端咨询、授权目录、全文 dialog、清单与反馈 |
| knowledgeWorkbenchModel.ts | 版本/块匹配、正文定位、清单复制、业务状态和摘录投影 |
| personal/HistoryPage.tsx | 知识历史直接恢复到制度工作台，而不是旧通用历史预览 |
| app/ChartCard.tsx | 将点击回调更新与图表生命周期分开，保留实际 canvas 和最新下钻行为 |

不新增业务数据表。咨询、结果与反馈复用 B 台账；制度正文来自当前发布快照，目录是按身份和事项日期生成的读取投影，不另存一份可能失效的文档目录表。

安全与一致性：可选清单不能依赖仅检索但未展示引用的文档，避免历史依赖漏检；历史仍使用 B 的当前权限和版本检查。目录不返回磁盘路径、read_scopes、检索分数。材料条目采用保守原文子串校验，不把模型复述当成已验证条款；无法核验时不显示条目。

## 实测结果

| 检查 | 结果 |
|---|---|
| D 新增后端测试 | 10 项；相关 procedure/版本/会话共36 passed，41.15秒 |
| 前端单元测试 | 34文件 / 287 passed，退出码0，含 D 新增6项 |
| 前端构建 | 成功，15.18秒；既有大 chunk 警告仍在 |
| D 浏览器任务 | 6项，桌面/手机、实际检索与原文、复制、反馈、恢复、失败和竞态 |
| C+D 最终联测 | 15 passed，29.0秒，退出码0；含 canvas 像素、保持节点与真实下钻 |
| 设计机械检测 | Impeccable 返回 [] |
| 后端最终全量 | 2244 passed /1 failed，739.78秒，退出码1；唯一失败为原企业CSV/manifest基线项，无D新增失败 |

验证命令：

```text
backend: python -m pytest -q tests/test_refactor_d_knowledge_workspace.py tests/test_knowledge_procedure.py tests/test_m0_knowledge_versions.py tests/test_refactor_b_ask_resume.py --tb=short
backend: python -m pytest -q --tb=short
frontend: npm test
frontend: npm run build
frontend: AIYYKF_E2E_BASE_URL=http://127.0.0.1:5187 npx playwright test tests/refactor-c-workspace.spec.ts tests/refactor-d-workspace.spec.ts --reporter=line
```

证据在 var/refactor-d：red.log、review-red.log、focused-final.log、chart-red.log、final-frontend.log、final-build.log、final-e2e.log、design-detect.json、verified-backend.log。review-red 的两条失败分别证明未引用文档清单和默认日期问题，修正后通过；chart-red 稳定复现反馈触发图表重建，修正后联测通过。中途全量因新增修正而停止，final-backend.log 不是最终成绩。本批17个文件的独立增量见var/refactor-d/incremental.patch与change-manifest.json；从原工作目录依次重建并校验A/B/C哈希后生成，排除继承的未提交代码改动。总包与索引的进度更新不在该代码增量内。

## 交互证据

Playwright Chromium：桌面1440×900、手机390×844。真实登录、cookie/CSRF、检索、授权原文、会话和反馈；模型为明确标记 test-double 的 OfflineKnowledgeGateway，不调用付费模型。测试证明任务链路与边界，不代表真实模型问答质量或企业制度准确率。

![桌面回答](../../frontend/tests/artifacts/refactor-d/desktop-answer.png)

![手机回答](../../frontend/tests/artifacts/refactor-d/mobile-answer.png)

![原文定位](../../frontend/tests/artifacts/refactor-d/desktop-source.png)

检查覆盖：单入口回答与清单、复制内容、刷新恢复、目录筛选与历史日期、实际全文包含引用以外章节、段落高亮与焦点、Esc返回、手机宽度与抽屉、503保留上次结果、409不显示旧原文、新建忽略迟到答复、实际提交反馈。首轮截图的长摘录默认展开问题已收起处理，完整回答仍可核验。

## 范围与限制

- 已知企业示例 actual10713 / manifest10761 基线失败单列；不改历史 manifest 或期望掩盖。
- 检索仍可能带回其他主题候选引用，本批未调整排序或声称解决语义相关性。完整原文摘录及所有引用可查看，清单只保留有实际引用且原文支持的内容。
- 保守提取可能舍弃同义改写；清单完整性与真实模型质量还需要独立语料评测。
- 当前发布语料均为示例制度，界面明确标记。接入企业资料时应由 E 的发布流程维护来源和演示属性；本批不伪造真实部门元数据。
- 未接 OA、代填申请、审批或自动提交。E 管理后台任务化与 F 清理尚未实施；旧低层 procedure/评测接口继续保留调用兼容。
- 当前为作者分开检查后的自审，不声称独立审查或子代理审查。
- 原目录和活动业务库保持原状，原 retail business.sqlite SHA256 复核仍为625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb。
- 预览仅在 http://127.0.0.1:5187 ，后端127.0.0.1:8876，隔离runtime为var/refactor-c/runtime；账号demo/demo。未部署生产。

实现参考：[React effect 生命周期与清理](https://react.dev/reference/react/useEffect)、[WAI 模态对话框交互](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)。实际结果以上述任务测试为准。

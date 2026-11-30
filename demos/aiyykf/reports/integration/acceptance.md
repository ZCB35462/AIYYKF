# A–F 本地源码整合验收

日期：2026-11-24（北京时间）。原项目D:/Program Files/AI/AIYYKF，隔离实现E:/AI/worktrees/refactor-a-capabilities/AIYYKF。
结论：127个文件已整合并验证；原目录后端2294项、前端295项、浏览器25项和构建全部通过。未git提交、推送、合并分支或部署。

## 整合范围

- 依次应用A–F保存的独立补丁，逐个匹配原目录基线；这127个文件没有出现新的冲突。未覆盖整棵仓库，也未从HEAD恢复文件。
- 66个新增、58个更新、3个删除。补齐总包与计划索引的最终进度；原设计稿内容核对一致。无活动数据库、账号库、密钥、node_modules、构建目录或运行配置复制。
- 原文件以原始字节备份在隔离worktree的var/integration/backup；原Git index也保存副本和指纹。新增文件原先不存在、删除文件原内容均在manifest中明确。
- 127份整合后内容逐一与目标文本哈希比对；最终69份无关文件字节指纹未变，另有一个opencode-proxy/watcher.lock被其他进程占用无法读取，未触碰。还有一份原先未跟踪的临时评测输出被历史CLI测试重新生成，见下方例外。Git index字节保持不变，既有暂存状态未改。
- 原目录其他未跟踪资料、opencode-proxy、docs/superpowers和历史报告未清理。

## 原目录实测

| 检查 | 结果 |
|---|---|
| npm ci | 按已验收package-lock安装108个包；未修改锁文件；报告既有9项审计问题，未执行audit fix --force |
| 前端单元测试 | 35文件/295 passed，退出码0 |
| 构建 | 成功8.08秒；既有大chunk警告仍在 |
| C/D/E/F浏览器任务 | 25 passed，49.5秒，退出码0；代码从原目录启动，正式入口策略开启 |
| 原目录完整后端 | 2294 passed，814.26秒，退出码0；保留1条Pydantic弃用警告 |
| 整合与保护校验 | 127文件匹配目标，69份无关文件与Git index保持；1份临时输出例外、1份占用锁未读；原业务库sha256未变 |

证据在隔离worktree的var/integration：manifest.json、source-status-before.bin、index-before.bin、preserved.json、backup、npm-ci.log、frontend.log、build.log、e2e.log、backend.log。prepare.py只准备备份和待应用补丁；verify.py核对内容/无关文件/index。产品代码实际通过apply_patch整合。

## 测试生成物例外

历史test_retrieval_eval_cli.py把运行结果写回reports/eval，重写了两份历史报告和一份未跟踪临时报告。两份历史报告已依据A批inherited.patch找回原始时间戳，再以测试前SHA256验证完整字节恢复，未用HEAD覆盖用户报告。

未跟踪的reports/eval/_t17_holdout_default_only.json没有保存测试前字节副本，无法完整恢复；保留本次重新生成的默认保留集结果。前后指纹记录在test-artifact-exceptions.json；这是本次验证的额外改动，不应误称全部无关文件不变。原指纹9ec5e8ded142dac8c016cc6cb68b1304d04cce1c63009046606598eb5e362b4a，现指纹7da6c96ff85498f8513dcffd85d360f2979b1cf891a80b7078d48e553cb4b4a4。

隔离worktree此前的10713/10761企业示例对账失败，在原目录完整回归中通过。原因是两目录已有企业示例SQLite文件不同，原目录保留既有库；本次未修改该测试、manifest或用重造数据掩盖失败。A–F报告中的旧失败记录仍保留原验证范围。

## 预览与边界

预览http://127.0.0.1:5187，账号demo/demo。Vite代码来自原目录，后端127.0.0.1:8877同样加载原目录源码；runtime放在隔离worktree的var/integration/runtime，不激活原有数据库或修改原有账号。

浏览器验收产生的C/D/E截图留在原目录对应tests/artifacts/refactor-*，支持整合后的报告图片；仅复制两份固定CSV ZIP测试包到原目录忽略的var/refactor-e。没有复制密钥、生产数据或旧应用状态。

原retail business.sqlite SHA256：625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb。

这是源码整合与隔离预览验证，不等于已升级正在使用的服务、完成生产数据库迁移或部署。旧库/账号迁移需在真实服务启动时执行既有可备份的迁移路径；本轮没有触发原活动状态迁移。付费真实模型准确率、多服务器并发与依赖漏洞处置未在本次完成。

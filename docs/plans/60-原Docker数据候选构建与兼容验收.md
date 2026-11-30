# 原Docker数据候选构建与兼容验收

2026-11-30。原目录D:/Program Files/AI/AIYYKF。构建当前候选镜像，克隆原Docker状态到独立卷，完成实际容器/API/浏览器及重开检查。结论：候选可预览，但存在企业资料分类维护阻断，不进行正式端口切换。

## 保护与构建

59准备材料逐文件比对hash保持，原前后端仍停止且镜像ID未变。再次从停止原容器复制/app/var，对照22735778字节恢复点的全部文件hash一致。没有挂原卷给候选写入，没有使用本机1037条历史覆盖Docker1027条。

旧infra-backend/infra-frontend已导出old-application-images.tar，152870912字节，SHA256 2c2322218f341ea478ff15563dce8c8c40f5b2bc91081c689c2b5bf33c8afa68，归档manifest确认含两旧tag。这是镜像可恢复材料，未声称已完成整套原Qdrant备份恢复。

只从59的无运行秘密构建上下文构建两个新tag：aiyykf-backend:upgrade-20261130、aiyykf-frontend:upgrade-20261130；命令退出0，candidate-build.log保存完整过程。旧infra镜像tag未覆盖。

新卷aiyykf-upgrade-20261130-state初始为空，装入原卷副本并核对每文件hash、属主10001。随后只在候选DB清空对话及purpose层API密钥，模型地址设不可达本地端口，embedding仍为host.docker.internal上的Ollama占位key。没有把原付费凭据带入候选，不加载主机.env。原卷和私有备份中原配置保持。

## 候选服务

| 服务 | 独立身份 | 本机地址 |
|---|---|---|
| 前端 | aiyykf-upgrade-20261130-frontend | http://127.0.0.1:15173 |
| 后端 | aiyykf-upgrade-20261130-backend | http://127.0.0.1:18765 |
| Qdrant | aiyykf-upgrade-20261130-qdrant | http://127.0.0.1:16333 |

使用独立Compose项目/网络、state与qdrant卷，端口仅绑定loopback；restart=no。原5173/8765未接管。state卷在Compose声明external，避免管理命令把人工装入的克隆卷误当临时空卷。独立向量集合不写原6333。

候选/health/live通过；/health/ready=503，仅missing=model_config，这是主动禁用付费模型的预期，不代表生产就绪。不能把容器liveness healthy当成所有业务ready。

## 迁移与实际业务验证

原6账号的密码hash、数据/文档授权及grant_revision与副本逐行比较保持；原1027条threads完整保持，迁移生成2054条legacy消息，没有给旧消息伪造result_id。两份.pre-b/.pre-e迁移备份存在。测试产生的新查询/会话只写候选。

原active_dataset=human-journey-demo保留，1月净收款独立raw cash_events SQL=10000000分，实际/api/analysis/query相同，保存结果恢复成功。不是套用新造数的固定期望。库存等缺数据指标仍不可用。

原demo账号无export_analysis，导出返回403。验收不自动授予新能力来制造成功；原权限边界保留。本批未证明该账号成功导出，需要后续按产品授权决定保留何种导出权限。

企业包完整100份，后台资料列表100份。业务目录原demo实际可见90份，独立按原doc_scopes和事项日期计算的期望也是90，属于原授权/时效过滤，不是丢失10份。初始operator误把所有源文件数当该账号可见数，改为从原授权和版本规则核对，未修改账号或放宽授权。

版本ID+content_hash打开完整企业原文成功。后台实际构建BGE候选成功，982个1024维块来自100份企业包；模型仍本机bge-m3，不下载或调用远程embedding。候选重开后连接修订、向量集合和982点保持。use_real_model=False的密码安全问题实际检索并返回来源，execution_kind=stub，没有付费对话。

## 浏览器检查

candidate-browser.cjs使用真实nginx前端、候选API、原账号副本，不注入业务响应替身。检查新经营分析首屏、授权企业目录/完整原文、四项后台、旧assistant重定向、手机无页面横向溢出；原ops_east仍被拒绝账号管理，返回403。pageerror为空。

结果candidate-browser-verification.json为PASS_RENDER_AND_PERMISSION_CHECKS_WITH_API_FINDINGS；仅这些交互检查通过，不是新一轮25项全浏览器回归。截图只存本批忽略目录，没有覆盖历史图。

## 尚未通过的关键项

### 企业分类不能维护

原企业包使用中文分类，新后台GET /documents却只返回九种零售英文分类，POST草稿也只接受该词表。当前demo可见资料包含的11种中文分类均不在表单选项中；用其中“产品技术”原分类新增候选实测409 MAINTENANCE_CONFLICT。后台能读旧100份资料，但无法按原分类正常新增/维护，是正式切换阻断。

根因静态定位为api/admin_workspace.py仍使用REQUIRED_CATEGORIES作为表单和draft的唯一允许集合。不能把中文企业分类映射成九类零售来掩盖；应复用活动语料分类法并覆盖发布/验证链，再建新候选镜像复测。当前候选保持故障证据，不为本轮验收临时改原语料。

### 同时重启前后端的顺序风险

初次up按depends_on健康顺序启动成功；本轮同时restart backend/frontend时，前端nginx遇到host not found in upstream "backend:8765"退出1。后端健康后单独start前端恢复，随后保存结果、原文和BGE重开检查通过。

这是旧nginx在启动时解析服务名的行为，Compose restart不应当作按健康依赖重新up。当前切换步骤必须按后端健康后启动前端，不能宣称任意同时重启都可靠。产品nginx本轮未改；自动恢复策略仍需后续独立验证。

## 原件与费用核验

结束重新复制停止原Docker卷，与59恢复点逐文件hash一致；本机状态库hash也一致。原容器仍停止，原Qdrant/Ollama保持运行；新克隆卷完成迁移后没有反写原库。

候选原始API检查报告candidate-api-verification.json标PASS_CANDIDATE_WITH_FINDINGS，restart-protection.json标PASS_RESTART_AND_ORIGINAL_PROTECTION。模型密钥空值检查、旧历史无虚构证据、实际源hash、982点持久保持均通过。旧镜像/状态副本/构建文件hash和脚本位于var/runtime-inventory-20261130。

本轮没有付费对话请求，共享账本仍82次settled、计量上界0.633672元（未对账）。本地真实embedding请求不计外部API费用。

## 后续动作

优先修复活动企业资料分类兼容，补齐分类候选/发布/退役/索引回归，并在同一原数据克隆下建新镜像验证。其次验证顺序启动/容器恢复，再给出正式切换清单。原数据、不必要能力补授、付费凭据与端口切换不夹带在修复里。

当前候选保留运行供审阅，地址http://127.0.0.1:15173，使用原演示账号demo/demo，付费对话禁用；它是隔离副本，所有后台写入不会回流原服务。不要将本轮预览标为正式上线或原服务已升级。

# Qdrant真实链路与重启验收

2026-11-28，在原目录 D:/Program Files/AI/AIYYKF 执行。完成真实Qdrant的隔离入库、检索、资料发布切换、故障保留和容器重启验证；没有切换原应用的资料或运行配置。

## 环境核实

- 默认6333最初无监听，Docker Desktop Linux Engine未运行；Docker CLI和qdrant/qdrant:v1.12.4镜像已安装。
- 启动Docker Desktop后，aiyykf-backend、aiyykf-frontend、aiyykf-qdrant因已有restart策略自动启动。已停止自动恢复的前后端，避免它们继续运行旧镜像；这段自动启动不等于本批升级或验证了原部署。
- Docker应用使用infra_backend_state卷，原Qdrant使用infra_qdrant_data卷。只读检查原Qdrant为1.12.4、1个集合，结束时52点；未对原Qdrant发入库、清理或发布请求。
- 新建容器aiyykf-qdrant-rehearsal-20261128、同名独立卷，绑定127.0.0.1:6335，运行与仓库compose一致的1.12.4镜像。未升级或清空原卷。
- 默认Qdrant已恢复运行，可在[本机Dashboard](http://127.0.0.1:6333/dashboard)查看。验收容器结束后停止，卷和报告保留。

启动与存储方式参考[Qdrant本地部署文档](https://qdrant.tech/documentation/quickstart/)。当前compose沿用旧版本，本次证明该固定版本兼容项目接口，不宣称它是最新版本或已完成其镜像安全审计。

## 修复

核对真实REST协议时发现knowledge/vector.py的_stale_keys将翻页offset放在URL query；Qdrant要求它在scroll请求JSON中。超过1000点时可能反复扫描第一页，无法完成旧点清理。另一个问题是扫描异常被吞掉，replace_all可能在未确认旧点完整性的情况下继续写入。

修复只涉及该共享方法：offset移入JSON、以None判定结束、扫描错误向上传递，中止后续删除与写入。没有修改已发布集合选择和权限规则。[官方Scroll接口](https://api.qdrant.tech/api-reference/points/scroll-points)列出offset为请求体字段；本轮同时在实际1.12.4服务上验证。

新增test_vector_scroll_pagination.py两项先失败再通过，分别约束翻页参数和扫描失败中止替换。旧stub协议、索引状态、发布、embedding候选相关回归共54 passed，36.33秒，退出0，日志var/qdrant-regression-20261128.log。新测试位于既有tests目录，现有pytest CI会自动收集；未运行远端CI。

## 真实验证

新增 [rehearse_qdrant.py](../../demos/aiyykf/scripts/rehearse_qdrant.py)，只访问测试6335端口，数据库/语料输出为忽略目录下全新root。使用实际应用工厂、lifespan、后台资料API和QdrantVectorStore；HTTP spy记录实际调用后仍请求真实Qdrant，不用内存向量替身代替成功路径。

最终报告var/qdrant-rehearsal-20261128-0rk2tgpu/report.json，状态PASSED。

| 场景 | 结果 |
|---|---|
| 真实翻页 | 写入1005点，正好2次scroll读取全部业务键，第二页JSON含offset |
| 清理与稳定ID | replace_all后点数1，重复相同写入仍为1，没有跨运行ID重复 |
| 资料发布 | 通过新后台API发布2份演练制度，每次新集合；第二次没有改写前一集合 |
| 稠密检索 | 最终54点，对其中2个授权候选chunk通过实际HTTP search，返回仅限候选集合；空allowed_ids无结果 |
| 查询只读 | 实际查询仅GET集合信息/POST search，无索引写入 |
| 应用重新打开 | 相同活动集合、54点、语料marker一致，真实HTTP检索通过 |
| 候选故障 | 模拟候选不可用，任务failed，原活动目录及marker逐字节保持 |
| 真实服务故障 | 实际停止验收Qdrant，启动自愈记录失败；新资料发布拒绝切换，旧目录和集合选择不变 |
| 容器持久化 | 再次启动同一容器，保留同一数据卷，54点和活动集合恢复，重新打开应用后再次检索通过 |

报告检索快照：aiyykf_pub_5ed05d23c6b1_f0ee244924a5，应用重开前后和容器停止/启动后同一集合。失败注入的publication failed日志是预期故障验证，不是成功发布。

## 复跑方式

先确认测试容器名/卷/6335端口确实属于独立验收实例，不将正式向量服务映射为该端口。根目录执行脚本会创建新本地root和集合，不删除原集合：

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'demos/aiyykf/backend/src')
python demos/aiyykf/scripts/rehearse_qdrant.py
docker stop aiyykf-qdrant-rehearsal-20261128
python demos/aiyykf/scripts/rehearse_qdrant.py --outage-root <本次输出root>
docker start aiyykf-qdrant-rehearsal-20261128
python demos/aiyykf/scripts/rehearse_qdrant.py --verify-root <本次输出root>
```

setup阶段结果为AWAITING_QDRANT_RESTART；完成最后一步才写PASSED。正式生产的备份恢复、跨机迁移和其他版本兼容不在此脚本范围。

## 边界与后续

- embedding为本地hash-v1、128维确定性词法占位，不是生产语义模型。本次没有外部embedding请求或对话模型请求；真实embedding质量和端到端答案准确率均NOT_RUN。
- 已证明实际向量入库/授权候选ID过滤/只读检索；不能把手工提供候选池的底层检索验证等同所有角色、文档权限及日期版本的真实模型问答全链验收。相关服务端权限回归仍保留。
- 资料发布使用新建演练账号状态和复制的基线语料，没有向原业务账号库或资料台账写入。原retail库SHA256仍625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb。
- 原Docker应用卷可能在自动恢复的短暂启动中执行旧镜像的启动逻辑，本次未声称该卷字节不变；原容器未升级，需单独部署验收。
- 新提示v2.0.0真实模型复验、生产embedding选型与脱敏企业制度试用、正式应用升级仍待处理。

本批新增付费0，无全量付费复跑。

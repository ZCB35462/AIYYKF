# 取消同义问法条件打包修复与复验

2026-11-29，结论PASS_CANDIDATE_SAMPLE_THIS_RECHECK。对49批保存的问题作范围内修复，然后在相同12条样本上复验；不是新盲测、真实对话模型答案评分或自动生产发布。

## 改动与失败复现

[50修复登记](../../../../docs/plans/50-取消与撤销同义问法条件打包修复.md)明确只收敛取消/撤销操作词。answer.py修改两行：问题出现任一词，原文前置条件匹配使用“撤销、取消”同一词组。其他召回、权限/日期过滤、每文档2块、上下文总量、去重/token预算及引用规则均不变。

新增保存排序回放测试使用49批实际顺序#6、#5、#3、#2、#1，证据文本取当前原语料。修复前“取消”断言失败、其他4项通过；修复后通过。随后将原“模型材料同时含主管确认/额度退回”测试也参数化为两种问法，最终该文件6项。新增空权限禁止检索检查，未利用同义词绕过授权。

没有向答案硬编码业务规则；只允许从已召回的主文档原块中重排，不凭空补充材料、跨文档抓条件或扩大窗口。

## 离线回归

```text
python -m pytest -q tests/test_policy_cancel_condition.py tests/test_context_policy_packing.py tests/test_knowledge_answer_completeness.py tests/test_m0_knowledge_scope.py tests/test_m0_knowledge_versions.py tests/test_retrieval_scope.py tests/test_refactor_d_knowledge_workspace.py tests/test_guidance_grounding_diagnostics.py --tb=short
```

79 passed，33.60秒，退出0；var/cancel-packing-regression-20261129.log。覆盖新增同义条件、原上下文限制/策略、制度材料完整性、权限/版本、服务端历史和guidance证据检查。本批未重复全后端2364项或浏览器；48批是之前完整回归成绩，不合并成当前全量成绩。

## 相同12样本真实BGE复验

原evaluate_local_bge.py逐字未改，49登记门槛不变。旧报告var/bge-candidate-20261128-yxt57yui/report.json仍REVIEW_REQUIRED_QUALITY_BAR、最终打包11/12。本次新报告为var/bge-candidate-20261128-cwx2_0lk/report.json，状态PASS_CANDIDATE_SAMPLE。输出目录前缀保留原脚本20261128，本次执行日期实际2026-11-29，以日志及本记录为准。

新旧12题的id/原问与同义问法/期望版本逐条相同，公开题集、脚本、语料及分块不改；模型digest相同。后端源码hash包含本次answer.py修复；新报告的全部输入指纹在结束时再次核对一致。

| 检查 | 49批 | 本次 |
|---|---|---|
| BGE混合top5目标制度 | 12/12 | 12/12 |
| BGE混合top5全部关键锚点 | 12/12 | 12/12 |
| 最终打包全部关键锚点 | 11/12 | 12/12 |
| 原问法最终打包 | 6/6 | 6/6 |
| 同义问法最终打包 | 5/6 | 6/6 |

本次对照仍为BM25/hash混合top5全部锚点11/12、BGE稠密12/12。不能把最终打包改善当作embedding排序提升：向量召回此前已经覆盖，修复发生在打包阶段。

失败同义题现在保留年假#6额度退回和#3主管确认，替代原#5额度表；同文档仍2块，总窗口仍5块。context_manifest里两条条件都来自POL-LEAVE-002@2.0原文，不是模型概括。剩余销售/公司/数据块仍存在，本批未声称消除所有无关上下文。

## 实际链路与保护

本地Ollama已有bge-m3:latest，digest7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab；1024维，52块入独立Qdrant6335新集合bge-check-bge-candidate-20261128-cwx2_0lk，点数52。入库6.906秒；有本次向量缓存和冷热因素，不能与旧2.232秒推导性能退化或提升。

实际本地embedding26请求、Qdrant84请求、元数据1请求；远程HTTP0、对话模型0、计费0。权限/事项日期池检查通过，原账号状态和业务库hash均保持，新报告输入指纹保持；测试容器结束后停止，卷和集合保留。原runtime、默认Qdrant6333集合不切换，不下载/替换embedding模型。

共享付费账本只读核对仍80次settled、计量上界0.624558元，未对账。旧49失败报告不改；45及47的真实模型成绩也不改。

## 后续边界

取消/撤销是本次受限同义词组，不是通用意图理解器；未覆盖退订、作废等其他业务动词。没有增加没有证据的业务规则。

本样本已用于定位和修复，12/12仅说明该候选开发检查达到门槛。原应用未启用候选或部署；真实企业问题、更多制度条件、上下文噪声及对话模型最终回答仍需独立验证，不把检索材料完整当作最终答案必然完整。

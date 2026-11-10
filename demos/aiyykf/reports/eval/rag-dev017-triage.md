# rag-dev-017 排查与修复记录（POL-ATTEND-003 未被引用）

- 日期：2026-11-10（Asia/Shanghai）
- 环境：master `D:\Program Files\AI\AIYYKF\demos\aiyykf`，真模型 rag 套件
  （embedding=openai-compatible/bge-m3，policy_qa 路径为确定性抽取式作答）

## 结论（一句话）

**不是检索丢失，也不是打包丢失 —— 是 D-03 相关性门禁误拒**：
问句「2026-02-20 漏卡、2026-03-05 才想起来，还能补吗？」的口语简称
「漏卡」对正文「漏打卡/补卡」，7 个问句大段只有 1 个命中语料
（coverage 0.143 < 0.3、matched 1 < 2、repeat 1 < 3），三条规则全不过
→ 拒答（no_answer、citations 空）→ 引用级门禁报「POL-ATTEND-003 not cited」。

## 证据（三段诊断，确定性复现）

| 段 | 结论 | 证据 |
|---|---|---|
| retrieval | **命中**（2/2 锚点进候选） | `diagnose_retrieval`：POL-ATTEND-003#5（第五章版本表：补卡时限 3 个自然日）**rank 1**（BM25 25.93），POL-ATTEND-003#3（第三章 补卡）rank 4 |
| packing | **完整**（两块都进打包清单） | `trial_answer.packing_manifest` 含 POL-ATTEND-003#5 与 #3；`staged_diagnostics` 在错误上下文键下曾误报 packing 丢失，用正确 manifest 后 packing 段无缺失 |
| generation | **门禁误拒** | `staged_diagnostics`：retrieval 2/2、packing 2/2、bottleneck=generation；trial mode=**no_answer**、citations=[]，unanswered_materials 全 5 块 |

大段/命中明细（问句 grams = 漏卡/才想/想起/起来/还能/能补/补吗）：
全语料仅 POL-ATTEND-003#5 命中 1 个（漏卡，repeat=1）；其余 6 个是对话
脚手架（才想/想起/起来/还能/能补/补吗），把 coverage 分母稀释到 0.143。
对照拒答基线：食堂菜单/天气/电影三问与语料**零**大段共享（0 命中）；
rag 套件 9 条 expect_reject 题全部 task_type≠policy_qa，由个人事实/写操作/
批量导出等**独立路由**拒答（_classify: expect_reject + rejected → pass），
不经过本门禁 —— 改动不触碰它们。

## 修复（knowledge/answer.py，最小产品修复）

D-03 门禁新增规则 4（calibration 注释同步更新，含实测数字）：
**最佳命中至少共享 1 个实义大段**（`_BEST_HIT_MIN_MATCHED = 1`）即视为域内。
理由：单个实义词命中（漏卡）已是域内证据；与语料零共享的问题仍被
规则 1–3 拒答。未改任何评测题/断言；未动 holdout；检索配置零改动
（无需走 K03 候选→验证→发布链）。

## 前后数字

| 项 | 前 | 后 |
|---|---|---|
| rag-dev-017（--cases 复现） | 0/1（POL-ATTEND-003 not cited） | **1/1（score 1.0）** |
| 真模型 rag 全量（36 题） | 34/36（0.9444） | **35/36（0.9722）** |
| 剩余失败 | rag-dev-009 + rag-dev-017 | 仅 rag-dev-009（历史已知缺口：POL-WH-006 not cited） |

单测（修复后全绿）：test_knowledge_answer_completeness / test_retrieval_attribution /
test_m2_knowledge_diagnostics / test_retrieval_scope / test_knowledge_ask_api
（后者钉住食堂/天气/电影拒答，验证零共享仍拒）→ **69 passed**。

## 产物

- 复现（前）：`reports/eval/rag-dev017-before.json`（0/1，detail=POL-ATTEND-003 not cited）
- 修复后单例：`reports/eval/rag-run.json`（1/1，runner 默认输出名）
- 修复后全量：`reports/eval/rag-real-20261110b.json`（35/36）

## 已知限制

1. 规则 4 放宽了域内判定的下限（1 个实义大段即视为域内）——依据是实测
   分离数据（拒答三问 0 命中、reject 题走独立路由），但口语化问句与语料
   零共享时仍会拒答（正确的保守方向）；如未来出现单大段误放，需要词级
   归一/同义词层（O03 诊断台数据）再校准。
2. rag-dev-009（历史已知缺口）未处理：其失败形态不同（命中但期望文档
   未被引用，POL-WH-006），需另行排查。
3. 本次修复不涉及检索配置/切片；若后续调 top-k/切片需走 K03 候选→验证→
   发布链；holdout 未触碰、断言语义未改、未 commit。

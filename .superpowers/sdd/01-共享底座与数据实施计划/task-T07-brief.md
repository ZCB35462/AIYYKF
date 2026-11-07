# T07 Brief — 结果反馈驱动的经营分析图（真问真查）

## 位置
AIYYKF ChatBI：在 query_metrics（T06+I3/I4 硬化）之上接入 Agent 工具循环，实现真问真查。

## 目标
用户自然语言问题 → 模型选工具 → 受控执行 → 观察结果 → 决定续查/澄清/结束。禁止固定脚本冒充 Agent。

## 必须交付
1. `analysis/tools.py` — 把 query_metrics / list_metrics 注册为工具（闭包绑定 ctx，因 ToolRegistry.invoke 只传 fn(**args)）
2. `analysis/graph.py` + `analysis/state.py` — build_analysis_graph(gateway, registry, checkpointer)；或复用 agents/runtime.AgentRuntime 并扩展为分析态
3. `tests/test_analysis_graph.py` — 可控脚本化 ModelGateway 验证：
   - 观察增长时不得输出「下降已确认」
   - 不支持范围/预算耗尽/错参数有界终止
   - 真实 toy DB 查数成功（M01/M02/M03）
4. 可选 `tests/test_analysis_resume.py` — 中断恢复/撤权后旧结果不复用

## 接口约定
- AnalysisState：已澄清 metric/period/scope、condition_revision、result_refs
- 缓存 key 绑定 spec/scope/catalog/dataset/tool 版本；读缓存仍重新授权
- 工具结果不改变授权；用户条件优先于个人默认

## 环境
- 测试：`cd demos/aiyykf/backend` && `& \"D:\\Program Files\\AI\\AIYYKF\\demos\\.venv\\Scripts\\python.exe\" -m pytest tests/ -q`
- 真模型：demos/aiyykf/.env（DeepSeek 已通）；测试用 ScriptedGateway，不打真 API
- toy DB：aiyykf.data.fixtures.build_fixture('toy-lifecycle-v1', path)
- Oracle：M01=30000, M02=10000, M03=20000（整数分）

## 约束
- TDD；全量测试不得回退（当前 79）
- 不 commit；不派子代理
- 报告：.superpowers/sdd/01-共享底座与数据实施计划/task-T07-report.md

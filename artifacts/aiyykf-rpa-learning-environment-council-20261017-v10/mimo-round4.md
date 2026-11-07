已达本次任务的最大步骤上限，工具已停用。以下按要求先交代状态，再交付第4轮评审正文（纯文本，未调工具、未安装、未启动服务、未改文件）。

**状态**：本轮完成对 Codex 第4轮环境准备方案的独立评审，产出四层清单（已有可复用/已装待验证/需准备/后置）与各层代表验收项，并接受其对第3轮"无 AI 闭卷门槛"的纠正。已完成四轮评审意见。未完成：第5–6轮讨论、任何实机安装/验证、兼容性与性能实测。建议下一步：按"项目 venv 最小层"先行安装验证，凭真实解析结果锁定依赖，再进入第5轮。

---

**第4轮评审意见：环境按四层收敛，"已装≠可用，全局≠项目"**

**一、先接受两处纠正**

1. **"不看 AI 从零写脚本才准进 L3"确实过严，收回。** 同意改为：AI 辅助实现是既定方式，过关线是本人能读、解释、改字段/过滤、制造并定位错误、独立核对结果，可参考代码与文档。短练习仍建议做，但作为自检手段而非闭卷门槛，也不阻止在可运行小任务里交替接触 API/Agent。
2. **纠错生效链同意扩展**：定位层要覆盖数据、查询编译、检索、版本/缓存、代码或源契约，修完须回归验证与按依赖刷新，不能用改 Prompt 掩盖数值 bug。我第3轮"bad-cases→修 prompt/校验→复测"表述过窄，修正。

**二、四层清单（以 2026-10-17 只读核实为准）**

**① 已有可复用**：Windows 11 Home 64 位／约 63.7GB 内存；Python 3.12.10＋Git 2.55（CLI 已验）；VSCode 1.141、Chrome、Edge、WPS（注册表已查）；CSV/JSON/sqlite3 为内置，不装 SQLite 服务器。Node 24.21/npm 11.19 可见但非本项目必需。

**② 已装待验证**（关键区分层，"装过"零分，"验过"才算）：
- Docker Desktop 4.91／client 29.8：**Server 为空、desktopLinuxEngine 管道不存在、WSL2 docker-desktop 为 Stopped——这是"未启动/要求未满足"，不是损坏**。验收：启动后核 Server 版本、WSL 发行版 Running、拉一个固定镜像并持久化目录到 D。
- WSL2：软件具体版本未验，随 Docker 需求一起核实，不先装 Ubuntu、不升 WinPro。
- 影刀：注册表未确认，不排除便携版；账户/许可/浏览器适配未知。验收：本人安装登录后手动导出一份 CSV，功能以实测为准。
- 全局 Python 包（FastAPI 等）：不保证项目兼容，不作为项目依赖来源。

**③ 需准备（项目层，按最小依赖顺序）**：
1. 项目内隔离 venv（建在本项目 D 盘目录，非任意 D 盘根），用 3.12 实际解析，出现具体阻断才考虑调整 Python 版本，不盲降 3.11、不改全局。
2. 最小后端层：FastAPI/Uvicorn/Pydantic/HTTPX/pytest（＋tzdata 视需要），锁版本生成 requirements。
3. 数据/SQL 层：SQLGlot、Faker（生成器用）；pandas 非硬前提，涉 xlsx 才加 openpyxl。
4. Agent 层：LangGraph＋checkpoint 存储（app_state，独立于业务库）。
5. 检索层：Qdrant server（Docker 单节点）＋qdrant-client＋选定 KB 文件类型的对应解析器；BM25/分词按 E0 需要。
6. 模型侧：文本模型 API（需实证 tool calling）、embedding、rerank 分别验证能力/网络/费用，不假定同一 key 全支持；选本地小 CPU profile 才装 Torch/sentence-transformers 并查 GPU。

**④ 后置**：CUDA/Ollama/大模型本地全家桶、Qdrant 集群、OCR 全家桶、React/TS、Postman/DB GUI、Redis/Celery/Kafka/Spark/Flink/Hadoop/K8s、企业 SSO、影刀企业版/API/MCP/无人值守。Docker 默认数据位置不因项目在 D 就自动在 D，镜像/缓存迁移本轮不清理，实施时先规划。

**三、各层代表验收（每层一个"过了才算"）**

- 安装层：`python --version` 与 venv 内解释器路径一致；Git 可提交一次快照。
- CLI 层：venv 内 `pip install -r requirements.txt` 幂等成功，`pytest` 能跑起一个失败测试并显示 traceback。
- 服务层：`uvicorn` 起在 127.0.0.1:8010 并能 curl 通一个健康/接口；Qdrant 单节点重启后插入的点仍可查（持久卷验证）。
- 项目层：无 Key 时确定性测试全绿、模型评测显式失败/跳过；一次 checkpoint 写入＋恢复演示。

**四、指出的顺序遗漏**

1. **模型 tool calling 能力验证应提前到 Agent 层安装之后立刻做**——它决定 v1 Agent 形态（工具调用 vs 固定 JSON 流程的验收口径），不能等写完 agent.py 才发现供应商不支持。
2. **checkpoint 存储选型（SQLite app_state）应在 LangGraph 安装验收同批确认**，避免与业务库耦合后返工。
3. **tzdata/时区验证应与 venv 验收同批**（Windows IANA 缺失会静默 UTC），不要留到日期模块出 bug 才补。
4. C 盘仅约 13.9GB：Docker 镜像、模型、缓存、pip cache 在"首次安装前"就定目标盘，不是出问题后再迁。

**五、边界声明**：以上均为基于现状描述的准备判断，未安装、未启动、未实测兼容/性能；全局包缺失不代表机器能力不足，也不构成"必须一次装全"的要求。唯一 LangGraph、QuerySpec 唯一路径等既定默认维持不变。
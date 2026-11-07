已达本次任务的最大步骤上限，工具已停用。以下按要求先交代状态，再交付第6轮最终收口意见（纯文本，未调工具、未改文件、未安装）。

**状态**：本轮完成六轮独立评审的最终收敛，回答三问（影刀是否加/何时加、学习顺序与面试证明、软件清单），并区分真实分歧与未验证风险。六轮评审意见全部交付完毕，无文件改动、无实机验证、无安装。未完成：任何代码实现、影刀实操、模型/向量 profile 实测、验收表落地测试。建议下一步：按本轮"环境准备顺序＋三类证据验收表"进入实施阶段，实施结果以实测为准，不得引用本轮讨论冒充已验证。

---

**第6轮最终收口：三问答案**

**一、要不要加影刀、何时加**

**加，作为独立来源适配里程碑 R**。定位与边界（六轮已收敛，无分歧）：本人开发、手动本地触发、自建合成模拟 ERP 交易域回采；主开发/回归基线仍是生成器直入，不因影刀账户阻塞、不强制全数据走 RPA、不新增 Agent、不加第二 SQL 通道、不恢复业务 SQL 人工确认、不动唯一 LangGraph 与 QuerySpec 默认。

**时机**：文件校验/候选发布/API 查询链稳定后进行端到端 R。RPA 短练习（元素/等待/导出）可在"本人能读 CSV、改字段映射、指出差异、定位缺列"之后与 L2 并行插入，不算核心学习证据。若核心（Agent 工具循环、checkpoint/恢复、RAG E0–E3、对账）未收口，R 后置。

**最小包**：订单引用/付款事件/退款事件三 CSV＋来源清单；采集覆盖范围与分析月份分开记录；期内退款所引用的历史订单与支付必须齐备（否则历史退款丢失，M03 对账即错）。幂等与授权按第5轮定案：源身份（source/snapshot/逻辑表/schema/规范化 scope）不可变，同身份内容改变报冲突；hash 仅辅助文件完整性，不作业务去重；采集 run 与导入回执分开；manifest 自报身份不构成授权；映射版本变更须重验；失败可留隔离暂存证据但无发布资格，成功另行鉴权激活；未采库存/HR 由 supported_domains 明确限定，不补无关合成事实。许可只记事实（社区版面向个人等非商业使用，账号功能未核实），不作法律定性，不预购企业 API/MCP/无人值守。对外措辞限于"外部采集文件接入与快照校验适配"，模拟回采不称生产适配经验，岗位价值不夸大。

**二、学习顺序与面试证明**

采用 AI 辅助最低线：可参考代码/文档，本人须能读数据流、改一处映射/筛选、故意触发并定位异常、解释独立对账与引用失败；不设无 AI 闭卷门槛，不按学历推断能力。顺序（依赖非死等）：

1. Python 够用基础＋SQL 对账复用（文件/异常/日期时区/整数分/pytest/venv）；
2. HTTP/JSON/FastAPI/Pydantic＋界面请求追踪（过滤改动一路追到 QuerySpec/SQL/结果）；
3. 模型/Agent：tool calling、结构化输出、参数校验、预算、LangGraph 状态/条件边/checkpoint 恢复；
4. RAG 核心：解析/元数据/版本、两切块、真实 embedding＋Qdrant server、E0–E3 对照、引用与语义支持/缺证据/冲突；
5. RPA 里程碑 R（元素/等待/下载/异常＋来源契约）；
6. Git/PowerShell/Docker/部署贯穿。不先学 PySpark/Flink 全套，投对应 JD 另补。

**面试证明**：每层"讲业务原因→现场改一处→展示真实失败与修复"。必备证据：两条真实工具轨迹、独立对账记录、bad-cases 与根因修复记录（定位到数据/查询编译/检索/版本缓存/源契约，不以改 Prompt 掩盖数值 bug）、一次 checkpoint 恢复、一次语义失败样例、影刀实操录屏＋日志。最能暴露"只会配置"的实练：hash 为何不够去重、历史退款为何不漏、改字段映射跑绿测试、Docker"已装≠可用"、RAG 有引用为何仍错。未实现只讲设计；既往生产仍是平台可视化/SQL 取数，不造脚本规模/实时经验/准确率。

**三、软件清单**

- **复用**：Python 3.12.10（项目内隔离 venv，出现具体阻断再调整，不盲降 3.11、不改全局）、Git 2.55、VSCode、Chrome/Edge、WPS；CSV/JSON/sqlite3 内置；Node 非硬需。
- **待准备/待验证**：.venv＋锁定 requirements（未生成，pip 后须 pip check＋代表 import＋实际接口行为）；tzdata 在新 venv 声明验证（zoneinfo 缺数据抛 ZoneInfoNotFoundError，非静默 UTC，全局 tzdata 2026.3 不可依赖）；最小后端层→SQLGlot/pytest/Faker→LangGraph＋独立 checkpoint 存储→Qdrant 单节点 server/客户端/BM25/解析器（按选定文件类型）→模型 profile。Docker Desktop 4.91 已装但引擎未连接、WSL 发行版 Stopped，实施时启动复核，不重装、不升 Pro、不装 Ubuntu。影刀客户端/账户/许可本人核实。
- **按需**：openpyxl（xlsx）、pandas；选本地 embedding 才装 Torch/sentence-transformers 并查 GPU，缓存/镜像/模型目录先规划到 D（C 余约 14GB）。
- **非必装**：CUDA/Ollama/大模型全家桶、Qdrant 集群/Local 冒充 server、React/TS、Postman/DB GUI、OCR、Redis/Celery/Kafka/Spark/Flink/Hadoop/K8s、企业 SSO、影刀企业版。

**embedding profile 选择顺序**：先核实已授权 API 是否同时满足 embedding/rerank 及费用/外发边界；满足则试一个 API profile，否则小本地 CPU profile（缓存规划 D）；两者都要真实 E0–E3 与耗时证据，文本 key 不自动支持另两种能力。此项与 RPA 小练习插入点是本轮仅存的偏好差异（我对称候选、Codex 偏 API 优先），按上述顺序实施即收敛，标"未核实"而非"已选定"。

**四、收回的旧假设（六轮累计）**：15 工作日硬边界、embedding/向量库"二期可砍"、Qdrant"仅二期"、Python 强制 3.11、旧 preview 业务人工确认作面试叙述、"manifest hash 覆盖幂等"、"JD 不提 RPA 即零权重"、"无 AI 闭卷过关线"、"zoneinfo 静默 UTC"、"pip install 即兼容"、负金额全局非负约束、许可"灰区"法律定性表述。

**五、未验证风险（真实保留）**：影刀客户端/账户/许可与浏览器适配；Docker/WSL 实际启动与 Qdrant 持久化；3.12 下全部依赖兼容；模型 tool calling/embedding/rerank 能力与费用；LangGraph 版本与恢复语义；RPA 对真实 ERP 的适配难度。三类证据（确定性离线／影刀人工实操／真实模型评测）分开留痕，讨论与环境检查均不等于产品测试。六轮结束，不追加，无工期/薪资/录用承诺。
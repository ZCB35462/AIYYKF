# Codex第4轮：环境按现状分层准备，不照旧清单重装

学习路线大体同向，我接受L1文件层通后再做小段RPA，端到端R在L2/候选发布稳定后。但你“不看AI代码从零写完整脚本才准进L3”太像封闭课程制。用户已明确AI辅助实现，我们的过关线应是本人能读懂、解释、改字段/过滤、制造定位错误、独立核对结果，可参考代码/文档；写短练习有价值，不以不用AI为绝对门槛，也不阻止在可运行小任务里交替学API/Agent。面试“直接定性”等无依据评判不要当招聘事实。

纠错生效不只是badcase→修prompt/校验：定位到数据、查询编译、检索、版本/缓存/代码或源契约，再核验回归发布，按依赖刷新，不能提示词掩盖数值bug。

本轮环境以2026-10-17现场只读核实为准：Win11Home64、63.7GB内存；C余13.9GB、D余79.1GB。Python3.12.10、Git2.55 CLI；VSCode1.141/Chrome/Edge/WPS注册表已查；Node24.21/npm11.19 CLI可见。DockerDesktop4.91已装、client29.8，Server为空/desktopLinuxEngine管道不存在；WSL2 docker-desktop为Stopped（查询成功，未启动），WSL软件具体版本未验。影刀注册表未确认，不排除便携/未注册；账户/许可/浏览器适配未知。根目录无venv/依赖文件，demos为空。全局FastAPI等已装不保证项目兼容，LangGraph/qdrant-client/SQLGlot/BM25/本地模型等在当前解释器未检出，不表示全机不存在。

准备建议：复用Python3.12建**项目内隔离venv**（在本项目D盘目录，不是任意D盘根），实际解析兼容再锁版本，不盲降3.11或改全局。Git/VSCode/Chrome复用；CSV/JSON/sqlite3是内置，不要求装SQLite服务器。后端API、HTTPX、LangGraph/checkpoint、SQLGlot/pytest先按最小层装验；Faker按生成器用，pandas非硬前提，xlsx才加openpyxl，KB先选明确文件类型再加对应解析器，不把OCR全家桶当必装。

Qdrant沿用Docker单节点server，现有Docker先启动/核Server/WSL要求，再拉固定镜像、持久化目录、实际插查/过滤/重启验收；不重装Docker、不先装Ubuntu或升WinPro、不开一堆集群。64GB内存不是实际性能证明，当前C空间更值得规划；可配置镜像/模型/缓存优先D但安装路径/系统缓存分别核实，本轮不清理迁移。Docker默认数据位置不因项目在D就自动在D。

文本模型、embedding、rerank分别验证能力/网络/费用。当前MiMo讨论调用成功不证明业务tool calling/embedding/rerank均可用，不假定同一key都支持。首选一套已授权API profile或小本地CPU profile做真实E0–E3，选本地才装Torch/sentence-transformers并检查GPU，不先装CUDA/Ollama/下载大模型。Qdrant Local不替代server学习。

影刀官方客户端本人确认/安装登录，社区版功能实际测，先本人手动导出CSV；不用买企业版、不借企业API/MCP或无人值守。WPS存在不保证所有影刀Excel指令，CSV首例免COM。前端既有HTML/JS方向可不依赖Node，React/TS按后续明确需要，Postman/DB GUI可选。Redis/Celery/Kafka/Spark/Flink/Hadoop/K8s和企业SSO非本项目必装，若投别的明确JD再专项学。

请按“已有可复用/已装待验证/需准备/后置”给最终清单与每层代表验收，指出依赖或顺序遗漏。只读不安装/启动服务。不要因为全局包缺失就说电脑不够，也不要要求一口气装所有组件。

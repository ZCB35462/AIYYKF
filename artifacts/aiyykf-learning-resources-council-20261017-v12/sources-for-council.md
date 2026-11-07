# 本轮资源核对摘要（给交叉质疑）

以下仅为Codex本轮公开网页核对，不代表视频已经播放/课程完成，也不作为当前岗位JD证据。

用户已额外明确允许外发新的实施计划，第2轮附件四份相关计划。

- R01 [Python官方中文教程总入口](https://docs.python.org/zh-cn/3.12/tutorial/)：content_read；选读第3/4/5/7/8/12章，作为查阅而非零基础逐字通读

- R02 [Python：控制流与函数](https://docs.python.org/zh-cn/3.12/tutorial/controlflow.html)：content_read；if/for/range、定义函数；高级参数和match按需

- R03 [Python：数据结构](https://docs.python.org/zh-cn/3.12/tutorial/datastructures.html)：content_read；列表、字典、遍历、简单推导式；不用先刷全部结构算法

- R04 [Python：输入输出](https://docs.python.org/zh-cn/3.12/tutorial/inputoutput.html)：content_read；文件、with、JSON；对应CSV/JSON与对账输入

- R05 [Python：错误与异常](https://docs.python.org/zh-cn/3.12/tutorial/errors.html)：content_read；看懂异常类别、try/except/finally，不要求本人独立修全部故障

- R06 [Python：虚拟环境和包](https://docs.python.org/zh-cn/3.12/tutorial/venv.html)：content_read；理解解释器/venv/pip/锁定依赖，由AI执行并检查路径

- R07 [黑马程序员Python基础入门（2019原作者视频）](https://www.bilibili.com/video/BV1o4411M71o/)：search_metadata_only；仅选数据类型/判断/循环/函数/文件操作；网页直接抓取412，原作者页面搜索摘要可见，未验证播放。旧环境安装步骤不照搬

- R08 [MDN：HTTP概述](https://developer.mozilla.org/zh-CN/docs/Web/HTTP/Guides/Overview)：content_read；请求/响应、方法/状态码、客户端与服务端

- R09 [FastAPI：请求体](https://fastapi.tiangolo.com/zh/tutorial/body/)：content_read；Pydantic模型、请求校验、OpenAPI；先读业务接口样例

- R10 [FastAPI：处理错误](https://fastapi.tiangolo.com/zh/tutorial/handling-errors/)：content_read；HTTPException、状态码；验证错误不等于所有错误

- R11 [FastAPI：依赖项](https://fastapi.tiangolo.com/zh/tutorial/dependencies/)：content_read；理解公用身份/范围如何注入；不把依赖注入当授权已完成

- R12 [Datawhale Hello-Agents](https://github.com/datawhalechina/hello-agents)：content_read；1/3/4、6.5 LangGraph、8/9/12选读；7自研框架/11训练及多Agent案例不照搬

- R13 [Hello-Agents作者维护的视频导航](https://github.com/datawhalechina/hello-agents/blob/main/Extra-Chapter/Extra13-Hello-Agents%E8%A7%86%E9%A2%91%E8%AF%BE%E5%BD%95%E5%88%B6%E5%85%B1%E5%88%9B.md)：content_read；已列ReAct、6.5 LangGraph、记忆、上下文视频，多为小红书；导航正文已核对，外站播放/登录未验证

- R14 [LangChain Academy：Introduction to LangGraph - Python](https://academy.langchain.com/courses/intro-to-langgraph)：catalog_only；页面标Free/55 lessons/6h；只选M1 Simple Graph/Router/Agent/Agent with Memory、M2 State/Trim；需注册/播放条件本人确认

- R15 [LangChain官方：Tools](https://docs.langchain.com/oss/python/langchain/tools)：content_read；工具schema、模型请求/程序执行、状态/context；不照搬任意eval或云服务要求

- R16 [Datawhale All-in-RAG](https://github.com/datawhalechina/all-in-rag)：content_read；1/2/3基础、4检索、5格式化、6评估选读；Milvus/多模态/GraphRAG不自动加入本项目

- R17 [All-in-RAG：文本分块](https://github.com/datawhalechina/all-in-rag/blob/main/docs/chapter2/05_text_chunking.md)：content_read；按长度/结构切块、overlap、上下文完整性；对照本项目两策略

- R18 [All-in-RAG：向量嵌入](https://github.com/datawhalechina/all-in-rag/blob/main/docs/chapter3/06_vector_embedding.md)：content_read；向量/语义/模型选择；本项目固定profile并检查兼容

- R19 [All-in-RAG：混合检索](https://github.com/datawhalechina/all-in-rag/blob/main/docs/chapter4/11_hybrid_search.md)：content_read；混合召回/RRF概念；示例用Milvus及稀疏向量，不能声称直接等于本项目BM25+Qdrant实现

- R20 [All-in-RAG：系统评估](https://github.com/datawhalechina/all-in-rag/blob/main/docs/chapter6/18_system_evaluation.md)：content_read；检索/生成/端到端分层；本项目自定相关锚点、任务成功与分母

- R21 [Qdrant：本地Server快速入门](https://qdrant.tech/documentation/quickstart/)：content_read；Docker服务、collection/upsert/query/过滤；教程的手工向量不证明真实embedding完成；本项目锁版本且只监听本机

- R22 [LangGraph：持久化](https://docs.langchain.com/oss/python/langgraph/persistence)：content_read；checkpointer与store、SQLite持久化、重启；thread_id不是身份凭据

- R23 [pytest：Get Started](https://docs.pytest.org/en/stable/getting-started.html)：content_read；assert、失败、fixture、参数化；AI写/跑，本人判断独立expected

- R24 [Docker：What is a container](https://docs.docker.com/get-started/docker-concepts/the-basics/what-is-a-container/)：content_read；镜像/容器/卷/端口；学习读状态与健康，不扩运维平台

- R25 [OWASP：Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)：content_read；文档/用户输入不应覆盖服务器权限与工具约束，设计恶意资料反例

- R26 [Chrome DevTools：检查网络活动](https://developer.chrome.com/docs/devtools/network?hl=zh-cn)：content_read；Network请求/响应/状态；只使用合成演示载荷，不外发cookie/key

- R27 [React中文：React哲学](https://zh-hans.react.dev/learn/thinking-in-react)：content_read；组件/props/state和数据流概念；AI实现前端，不要求独立前端工程能力

- R28 [Git：git-diff](https://git-scm.com/docs/git-diff)：content_read；看改了哪些文件/条件；用AI解释diff，不按需扩大到整本Git

- R29 [MCP官方架构](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)：content_read；host/client/server及协议职责；概念扩展，不称项目已接MCP

- R30 [影刀RPA官方帮助中心](https://www.yingdao.com/yddoc/rpa/zh-CN)：index_only；快速入门、元素捕获、等待、下载、异常；当前索引摘要可见，动态页正文有限，具体账号功能实施时核实

- R31 [Sentence Transformers：Retrieve & Re-Rank](https://sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html)：content_read；召回与cross-encoder重排职责；不要求用教程模型替换已选profile
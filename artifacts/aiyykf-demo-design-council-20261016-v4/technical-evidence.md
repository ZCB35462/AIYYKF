# 技术核对（本地参考，网页原文未外发）

核对日期2026-10-16。以下用于约束设计和面试表述，不代表项目已实现。仅采用官方文档，未安装依赖或执行产品验证。

- LangChain官方检索文档区分固定检索后生成与模型决定检索的Agentic RAG。首版可以采用固定流程；是否使用Agent是控制方式选择。检索与生成的组合不要求先搭复杂Agent框架。此处只是概念参考，不要求引入该库。
  https://docs.langchain.com/oss/python/deepagents/retrieval
- Sentence Transformers官方语义检索说明文档与问题通过embedding进入向量空间，并提供小语料直接相似度检索的方式。项目可以先用本地数组记录向量与chunk ID，不把部署独立向量数据库当作RAG完成条件。模型、维度、相似度及阈值须在实现时明确；不由向量相似度保证事实正确。
  https://www.sbert.net/examples/sentence_transformer/applications/semantic-search/README.html
- Python3.11 sqlite3官方文档列出URI只读连接、authorizer、progress handler与interrupt；connect timeout涉及数据库锁等待，不能当作查询执行时限。设计采用只读连接与程序校验，执行预算需另外实现并测试。
  https://docs.python.org/3.11/library/sqlite3.html
- SQLite说明query_only阻止数据修改，但不把数据库变成真正只读。项目不只依赖这个pragma，更不把Prompt中的“只读”当实际权限。
  https://www.sqlite.org/pragma.html#pragma_query_only
- SQLGlot提供SQL解析、语法错误与AST表列检查能力；它不是业务结果正确性证明，也不自动构成完整安全沙箱。单语句、支持节点、表/函数白名单、执行授权与限制仍需应用实现。
  https://sqlglot.com/sqlglot.html

模型产品选型未做：讨论模型是MiMo-V2.6-Pro，但不据此断言产品embedding或原生工具调用接口已经可用。实施时需分别核对文本模型、embedding接口与工具调用能力，记录真实模型ID与配置，密钥不入日志。

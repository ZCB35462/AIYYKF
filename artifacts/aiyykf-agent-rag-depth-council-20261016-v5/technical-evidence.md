# 本地技术核对与环境事实

2026-10-16。仅参考官方文档/源码，没有安装依赖、启动服务或执行产品测试；网页原文未附给MiMo。实际产品版本须在实施时固定并复核。

1. **Qdrant服务与本机条件**：官方Quickstart以Docker服务演示collection、point/payload与查询，并提示Windows可使用命名卷。本机有docker.exe，但此次docker version无法连接Docker Desktop LinuxEngine管道；未启动引擎。未来若选服务，绑定本机接口、固定版本并验证卷持久化。
   https://qdrant.tech/documentation/quickstart/

2. **Qdrant Local不等于服务ANN实践**：本次查看的客户端源码明确Local查询做精确暴力搜索，相关search_params不生效；payload index在Local无效，完整snapshot接口不支持。不能以Local调用成功宣称HNSW/服务索引调优。
   https://raw.githubusercontent.com/qdrant/qdrant-client/master/qdrant_client/local/qdrant_local.py

3. **FAISS是索引/相似度搜索库**：官方仓库明确其库定位，含精确/近似索引与多种取舍；它并非自带完整文档数据库服务。某些索引有删除等能力，不能反向绝对化为FAISS什么管理能力都没有。
   https://github.com/facebookresearch/faiss

4. **融合与重排**：Qdrant官方说明RRF基于排名融合，dense/sparse裸分数不可直接当相同尺度相加；其默认参数和rank起点依实现/版本记录，不能一律声称默认常量为60。项目采用何实现须记录。融合不是文本拼接。
   https://qdrant.tech/documentation/search/hybrid-queries/

5. **Cross-encoder**：Sentence Transformers官方说明先检索候选，再给query/document对评分排序；重排只作用候选，不能凭空补回未召回证据。具体分数尺度按模型/接口核对，不当答案正确概率。
   https://sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html

6. **字符与token切块**：官方递归字符切分示例使用len时按字符计量，中文标点分隔需明确；若项目称token窗口，必须采用对应tokenizer或标明估算，不能将字符数当token数。
   https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter

7. **LangGraph暂停/恢复**：官方说明interrupt需要checkpoint状态支持；恢复时从该节点开头重新运行，前置操作可能重复。调用恢复不是身份授权层；外部应用仍应验证会话与批准的具体方案，副作用/重复操作需独立幂等设计。
   https://docs.langchain.com/oss/python/langgraph/interrupts

这些核对仅支持具体机制，不证明任何方案性能更好、学习更快或招聘通过率更高。讨论模型MiMo-V2.6-Pro连接成功，不等于产品embedding、reranker或原生tool calling均已验证。

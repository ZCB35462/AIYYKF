# 大模型选型与API调用实战指南

## 🎯 目标

帮您理解：
1. 不同场景该用什么模型
2. 如何调用各家API
3. 成本如何计算和优化
4. 实际项目中的最佳实践

---

## 📊 第一部分：大模型选型矩阵

### 1.1 主流大模型对比（2026年）

```
┌────────────────────────────────────────────────────────────────────┐
│                     主流大模型对比表                                 │
├──────────┬──────────┬──────────┬──────────┬──────────┬────────────┤
│ 模型     │ 智能程度  │ 速度     │ 成本     │ 上下文   │ 适合场景   │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ GPT-4o   │ ⭐⭐⭐⭐⭐ │ ⭐⭐⭐⭐   │ ⭐⭐⭐    │ 128K     │ 复杂推理   │
│          │ 最强     │ 较快     │ 中等     │          │ 代码生成   │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ Claude   │ ⭐⭐⭐⭐⭐ │ ⭐⭐⭐⭐⭐ │ ⭐⭐⭐    │ 200K     │ 长文本分析 │
│ Sonnet   │ 顶级     │ 最快     │ 中等     │          │ 结构化输出 │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ Gemini   │ ⭐⭐⭐⭐   │ ⭐⭐⭐⭐   │ ⭐⭐⭐⭐⭐ │ 1M       │ 超长上下文 │
│ Pro      │ 强       │ 快       │ 便宜     │          │ 文档分析   │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ DeepSeek │ ⭐⭐⭐⭐   │ ⭐⭐⭐    │ ⭐⭐⭐⭐⭐ │ 64K      │ 成本敏感   │
│ V3       │ 强       │ 中       │ 极便宜   │          │ 批量处理   │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ 文心4.0  │ ⭐⭐⭐    │ ⭐⭐⭐    │ ⭐⭐⭐⭐   │ 32K      │ 中文优化   │
│          │ 中上     │ 中       │ 便宜     │          │ 国内部署   │
├──────────┼──────────┼──────────┼──────────┼──────────┼────────────┤
│ 通义千问 │ ⭐⭐⭐    │ ⭐⭐⭐⭐   │ ⭐⭐⭐⭐   │ 32K      │ 电商场景   │
│ Max      │ 中上     │ 快       │ 便宜     │          │ 国内合规   │
└──────────┴──────────┴──────────┴──────────┴──────────┴────────────┘
```

---

### 1.2 业务场景选型指南

#### 场景1：ChatBI智能取数

```
需求分析：
1. 需要理解业务问题（"2月销售额"）
2. 需要生成结构化输出（QuerySpec JSON）
3. 需要工具调用能力
4. 调用频率：中等（每天100-500次）
5. 响应速度要求：<2秒

推荐模型（按优先级）：

第一选择：Claude 3.5 Sonnet ⭐⭐⭐⭐⭐
原因：
✅ 结构化输出质量最好（JSON格式准确）
✅ 工具调用稳定（Function Calling成熟）
✅ 速度快（1-2秒响应）
✅ 中文理解好

成本估算：
- 输入：平均300 tokens（用户问题+系统提示）
- 输出：平均500 tokens（QuerySpec + 解释）
- 单次成本：300*$3/1M + 500*$15/1M ≈ $0.0084（约6分钱）
- 每天500次 ≈ $4.2（约30元/天）

示例代码：
```python
from anthropic import Anthropic

client = Anthropic(api_key="your-key")

message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    temperature=0,  # 结构化输出用0（确定性）
    system="你是查询助手，将用户问题转成QuerySpec...",
    messages=[
        {"role": "user", "content": "2月线上渠道的支付金额"}
    ]
)

# 解析响应
query_spec = json.loads(message.content[0].text)
```

---

第二选择：GPT-4o
原因：
✅ 工具调用能力强
✅ JSON输出稳定
✅ 速度也不错

成本稍高，但质量与Claude接近

---

第三选择（成本优化）：DeepSeek V3 + Claude混合
策略：
- DeepSeek做初步理解（便宜）
- 复杂查询交给Claude（保证质量）

成本降低60%，准确率下降<5%
```

---

#### 场景2：RAG知识问答

```
需求分析：
1. 需要理解长文档（制度文档）
2. 需要引用准确（溯源）
3. 调用频率：中低（每天50-200次）
4. 可以接受稍慢（2-3秒）

推荐模型：

第一选择：Claude 3.5 Sonnet ⭐⭐⭐⭐⭐
原因：
✅ 长上下文能力强（200K）
✅ 引用准确性高
✅ 中文文档处理好

成本估算：
- 输入：平均5000 tokens（问题+检索到的5个chunk）
- 输出：平均800 tokens（回答+引用）
- 单次成本：5000*$3/1M + 800*$15/1M ≈ $0.027（约2毛钱）
- 每天200次 ≈ $5.4（约40元/天）

示例代码：
```python
# 构建上下文
context_chunks = retrieve_chunks(query, top_k=5)
context_text = "\n\n".join([
    f"【文档{i+1}】{chunk['title']}\n{chunk['content']}"
    for i, chunk in enumerate(context_chunks)
])

message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=2048,
    temperature=0,
    system="""你是制度查询助手。
    
规则：
1. 只根据提供的文档回答
2. 必须标注引用来源
3. 如果文档中没有，明确说"未找到相关信息"
""",
    messages=[
        {"role": "user", "content": f"""
根据以下文档回答问题：

{context_text}

问题：{query}

请回答并标注引用来源。
"""}
    ]
)
```

---

第二选择：Gemini 1.5 Pro
原因：
✅ 上下文窗口超大（1M tokens）
✅ 价格便宜（输入$1.25/1M）
✅ 适合处理大量文档

成本比Claude低50%
但中文准确率稍差

---

第三选择（极致成本优化）：本地小模型
使用：Qwen-14B 或 ChatGLM3
优点：
- 完全免费
- 数据不出本地
- 速度可控

缺点：
- 需要GPU（至少16GB显存）
- 准确率较低（70-80%）
- 需要自己部署
```

---

#### 场景3：Embedding（向量化）

```
需求分析：
1. 需要大量调用（索引10000个chunk）
2. 成本敏感
3. 中文支持

推荐模型：

第一选择：text-embedding-3-small（OpenAI）⭐⭐⭐⭐⭐
原因：
✅ 性价比最高（$0.02/1M tokens）
✅ 质量好（1536维）
✅ 速度快

成本估算：
- 10000个chunk，平均每个200字 = 400 tokens
- 总tokens：10000 × 400 = 4M tokens
- 一次性成本：4M × $0.02/1M = $0.08（约6毛钱）

示例代码：
```python
from openai import OpenAI

client = OpenAI(api_key="your-key")

def batch_embed(texts: list[str], batch_size=100):
    """批量embedding"""
    embeddings = []
    
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i+batch_size]
        
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input=batch,
            encoding_format="float"  # 或 "base64"
        )
        
        batch_embeddings = [data.embedding for data in response.data]
        embeddings.extend(batch_embeddings)
    
    return embeddings

# 使用
chunks = ["文本1", "文本2", ...]
vectors = batch_embed(chunks)
```

---

第二选择：bge-large-zh-v1.5（本地）
原因：
✅ 完全免费
✅ 中文优化
✅ 离线可用

缺点：
- 需要GPU（4GB显存）
- 速度较慢（CPU约1秒/条）

适合：
- 一次性索引后不常更新
- 数据不能出本地
```

---

#### 场景4：Rerank（重排序）

```
需求分析：
1. 对100个候选文档精排，取top-5
2. 调用频率：每次RAG查询都要用
3. 速度要求：<500ms

推荐模型：

第一选择：Cohere Rerank（API）⭐⭐⭐⭐⭐
原因：
✅ 专门的Rerank模型
✅ 准确率高
✅ 速度快

成本：
- $2/1000次查询
- 每次查询100个候选，单次 $0.002（约1.5分钱）

示例代码：
```python
import cohere

co = cohere.Client(api_key="your-key")

def rerank(query: str, documents: list[str], top_k: int = 5):
    """重排序"""
    response = co.rerank(
        model="rerank-multilingual-v3.0",
        query=query,
        documents=documents,
        top_n=top_k
    )
    
    results = [
        {
            "index": result.index,
            "score": result.relevance_score,
            "document": documents[result.index]
        }
        for result in response.results
    ]
    
    return results

# 使用
query = "请假流程"
candidates = retrieve_candidates(query, top_k=100)  # BM25+向量召回100个
reranked = rerank(query, candidates, top_k=5)  # 精排取5个
```

---

第二选择：bge-reranker-large（本地）
原因：
✅ 免费
✅ 中文优化

缺点：
- 速度慢（GPU约100ms，CPU约2秒）
- 需要部署
```

---

### 1.3 成本优化策略

#### 策略1：缓存机制

```python
import hashlib
import json
from functools import lru_cache

class LLMCache:
    """LLM响应缓存"""
    
    def __init__(self):
        self.cache = {}
    
    def get_cache_key(self, prompt: str, model: str) -> str:
        """生成缓存key"""
        content = f"{model}:{prompt}"
        return hashlib.md5(content.encode()).hexdigest()
    
    def get(self, prompt: str, model: str):
        """获取缓存"""
        key = self.get_cache_key(prompt, model)
        return self.cache.get(key)
    
    def set(self, prompt: str, model: str, response):
        """设置缓存"""
        key = self.get_cache_key(prompt, model)
        self.cache[key] = response

# 使用
cache = LLMCache()

def call_llm_with_cache(prompt: str, model: str):
    # 先查缓存
    cached = cache.get(prompt, model)
    if cached:
        print("命中缓存，省钱了！")
        return cached
    
    # 缓存未命中，调用API
    response = client.messages.create(model=model, messages=[...])
    
    # 存入缓存
    cache.set(prompt, model, response)
    
    return response

# 效果：
# 相同问题第二次查询 → 成本为0
# 适合：FAQ场景、测试环境
```

---

#### 策略2：Prompt压缩

```python
# ❌ 冗长的Prompt（浪费tokens）
prompt = """
你是一个数据查询助手。你需要帮助用户查询数据。
用户可能会问各种各样的问题，比如销售额、订单数等等。
你需要理解用户的问题，然后生成对应的QuerySpec。
QuerySpec是一个JSON格式的结构化数据，包含了...
（共2000 tokens）
"""

# ✅ 压缩的Prompt（节省tokens）
prompt = """
角色：查询助手
任务：用户问题 → QuerySpec JSON
规则：
1. 识别指标（M01-M21）
2. 提取时间、维度
3. 返回JSON

示例：
Q: "2月销售额"
A: {"metrics": ["M01"], "time": "2026-02"}
"""
# （共200 tokens，节省90%）

# 成本对比：
# 原版：2000 tokens × $3/1M = $0.006/次
# 压缩：200 tokens × $3/1M = $0.0006/次
# 节省：90%
```

---

#### 策略3：模型分层

```python
def smart_query(question: str):
    """智能分层：简单问题用便宜模型，复杂问题用贵模型"""
    
    # 第一层：判断复杂度（用便宜模型）
    complexity = judge_complexity(question, model="gpt-3.5-turbo")
    
    if complexity == "simple":
        # 简单问题：用DeepSeek（便宜10倍）
        return deepseek_query(question)
    else:
        # 复杂问题：用Claude（质量保证）
        return claude_query(question)

def judge_complexity(question: str, model: str) -> str:
    """判断问题复杂度"""
    response = client.chat.completions.create(
        model=model,
        messages=[{
            "role": "user",
            "content": f"问题复杂度（simple/complex）：{question}"
        }],
        max_tokens=10  # 只需要一个词
    )
    return response.choices[0].message.content.strip().lower()

# 效果：
# 70%问题是简单的 → 用DeepSeek省90%成本
# 30%问题是复杂的 → 用Claude保证质量
# 总体成本降低60%
```

---

#### 策略4：批处理

```python
import asyncio

async def batch_embed_async(texts: list[str], batch_size=100):
    """异步批量embedding（更快、更便宜）"""
    
    async def embed_batch(batch):
        # 异步调用
        return await client.embeddings.create(
            model="text-embedding-3-small",
            input=batch
        )
    
    # 分批
    batches = [
        texts[i:i+batch_size]
        for i in range(0, len(texts), batch_size)
    ]
    
    # 并发执行
    tasks = [embed_batch(batch) for batch in batches]
    results = await asyncio.gather(*tasks)
    
    # 合并结果
    embeddings = []
    for result in results:
        embeddings.extend([data.embedding for data in result.data])
    
    return embeddings

# 效果：
# 1000个文本，串行需要10秒
# 批处理+异步，只需2秒
# 速度提升5倍
```

---

## 📞 第二部分：API调用实战

### 2.1 Claude API详解

#### 基础调用

```python
from anthropic import Anthropic

client = Anthropic(
    api_key="sk-ant-...",  # 从环境变量读取更安全
    timeout=30.0,          # 超时时间（秒）
    max_retries=2          # 重试次数
)

# 最简单的调用
message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    messages=[
        {"role": "user", "content": "什么是向量数据库？"}
    ]
)

print(message.content[0].text)
```

---

#### 流式输出

```python
# 适合：需要实时显示响应（聊天界面）

with client.messages.stream(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    messages=[{"role": "user", "content": "讲个故事"}]
) as stream:
    for text in stream.text_stream:
        print(text, end="", flush=True)
```

---

#### 工具调用（Function Calling）

```python
# 定义工具
tools = [
    {
        "name": "get_weather",
        "description": "查询城市天气",
        "input_schema": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "城市名称，如'广州'"
                },
                "unit": {
                    "type": "string",
                    "enum": ["celsius", "fahrenheit"],
                    "description": "温度单位"
                }
            },
            "required": ["city"]
        }
    }
]

# 第一次调用
message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    tools=tools,
    messages=[{"role": "user", "content": "广州天气怎么样？"}]
)

# 检查是否调用工具
if message.stop_reason == "tool_use":
    tool_use = next(
        block for block in message.content
        if block.type == "tool_use"
    )
    
    print(f"工具名称：{tool_use.name}")
    print(f"参数：{tool_use.input}")
    
    # 执行工具
    if tool_use.name == "get_weather":
        result = get_weather(**tool_use.input)
        
        # 第二次调用（返回工具结果）
        message2 = client.messages.create(
            model="claude-3-5-sonnet-20241022",
            max_tokens=1024,
            tools=tools,
            messages=[
                {"role": "user", "content": "广州天气怎么样？"},
                {"role": "assistant", "content": message.content},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_use.id,
                            "content": str(result)
                        }
                    ]
                }
            ]
        )
        
        print(message2.content[0].text)
```

---

#### Vision（图片理解）

```python
import base64

# 读取图片
with open("chart.png", "rb") as f:
    image_data = base64.b64encode(f.read()).decode()

message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    messages=[
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": image_data
                    }
                },
                {
                    "type": "text",
                    "text": "这个图表显示了什么趋势？"
                }
            ]
        }
    ]
)
```

---

### 2.2 OpenAI API详解

#### 基础调用

```python
from openai import OpenAI

client = OpenAI(
    api_key="sk-...",
    timeout=30.0,
    max_retries=2
)

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[
        {"role": "system", "content": "你是数据助手"},
        {"role": "user", "content": "什么是RAG？"}
    ],
    temperature=0.7,
    max_tokens=1000
)

print(response.choices[0].message.content)
```

---

#### 结构化输出（JSON Mode）

```python
response = client.chat.completions.create(
    model="gpt-4o",
    messages=[
        {"role": "user", "content": "提取信息：张三，电话13800138000"}
    ],
    response_format={"type": "json_object"},  # JSON模式
    temperature=0
)

# 返回的一定是有效JSON
data = json.loads(response.choices[0].message.content)
print(data)  # {"name": "张三", "phone": "13800138000"}
```

---

#### Function Calling

```python
functions = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询天气",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string"}
                },
                "required": ["city"]
            }
        }
    }
]

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "广州天气"}],
    tools=functions,
    tool_choice="auto"
)

# 检查工具调用
if response.choices[0].message.tool_calls:
    tool_call = response.choices[0].message.tool_calls[0]
    print(f"函数：{tool_call.function.name}")
    print(f"参数：{tool_call.function.arguments}")
```

---

### 2.3 错误处理与重试

```python
import time
from anthropic import APIError, RateLimitError, APITimeoutError

def call_llm_with_retry(prompt: str, max_retries=3):
    """带重试的LLM调用"""
    
    for attempt in range(max_retries):
        try:
            response = client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}]
            )
            return response
            
        except RateLimitError as e:
            # 速率限制：等待后重试
            wait_time = 2 ** attempt  # 指数退避：2s, 4s, 8s
            print(f"速率限制，等待{wait_time}秒...")
            time.sleep(wait_time)
            
        except APITimeoutError as e:
            # 超时：重试
            print(f"超时，第{attempt+1}次重试...")
            time.sleep(1)
            
        except APIError as e:
            # API错误：记录并返回
            print(f"API错误：{e}")
            return None
    
    print("达到最大重试次数")
    return None
```

---

## 📝 第三部分：成本计算实战

### 3.1 项目总成本估算

```python
# 假设：您的项目每天运行情况

class CostCalculator:
    """成本计算器"""
    
    # 价格表（美元/1M tokens）
    PRICES = {
        "claude-3-5-sonnet": {"input": 3.0, "output": 15.0},
        "gpt-4o": {"input": 2.5, "output": 10.0},
        "text-embedding-3-small": {"input": 0.02, "output": 0},
        "cohere-rerank": {"per_1k_queries": 2.0}
    }
    
    def calculate_daily_cost(self):
        """计算每日成本"""
        
        # ChatBI查询
        chatbi_queries = 200  # 每天200次查询
        chatbi_input_tokens = 300  # 平均每次输入
        chatbi_output_tokens = 500  # 平均每次输出
        
        chatbi_cost = (
            chatbi_queries * chatbi_input_tokens * self.PRICES["claude-3-5-sonnet"]["input"] / 1_000_000 +
            chatbi_queries * chatbi_output_tokens * self.PRICES["claude-3-5-sonnet"]["output"] / 1_000_000
        )
        
        # RAG查询
        rag_queries = 100  # 每天100次
        rag_input_tokens = 5000  # 包含检索的chunk
        rag_output_tokens = 800
        
        rag_cost = (
            rag_queries * rag_input_tokens * self.PRICES["claude-3-5-sonnet"]["input"] / 1_000_000 +
            rag_queries * rag_output_tokens * self.PRICES["claude-3-5-sonnet"]["output"] / 1_000_000
        )
        
        # Rerank
        rerank_cost = rag_queries * self.PRICES["cohere-rerank"]["per_1k_queries"] / 1000
        
        # Embedding（一次性，摊到30天）
        embedding_once = 10000 * 400 * self.PRICES["text-embedding-3-small"]["input"] / 1_000_000
        embedding_daily = embedding_once / 30
        
        total_daily = chatbi_cost + rag_cost + rerank_cost + embedding_daily
        total_monthly = total_daily * 30
        
        return {
            "每日成本": {
                "ChatBI": f"${chatbi_cost:.2f}",
                "RAG": f"${rag_cost:.2f}",
                "Rerank": f"${rerank_cost:.2f}",
                "Embedding": f"${embedding_daily:.2f}",
                "总计": f"${total_daily:.2f}"
            },
            "每月成本": f"${total_monthly:.2f}",
            "每月人民币": f"¥{total_monthly * 7:.0f}"
        }

# 计算
calc = CostCalculator()
cost = calc.calculate_daily_cost()

print(json.dumps(cost, indent=2, ensure_ascii=False))

# 输出示例：
# {
#   "每日成本": {
#     "ChatBI": "$1.68",
#     "RAG": "$2.70",
#     "Rerank": "$0.20",
#     "Embedding": "$0.03",
#     "总计": "$4.61"
#   },
#   "每月成本": "$138.30",
#   "每月人民币": "¥968"
# }
```

---

### 3.2 成本监控与告警

```python
class CostMonitor:
    """成本监控"""
    
    def __init__(self, daily_budget_usd: float = 10.0):
        self.daily_budget = daily_budget_usd
        self.today_cost = 0.0
        self.requests_count = 0
    
    def log_request(self, input_tokens: int, output_tokens: int, model: str):
        """记录请求"""
        prices = CostCalculator.PRICES.get(model, {})
        cost = (
            input_tokens * prices.get("input", 0) / 1_000_000 +
            output_tokens * prices.get("output", 0) / 1_000_000
        )
        
        self.today_cost += cost
        self.requests_count += 1
        
        # 检查预算
        if self.today_cost > self.daily_budget:
            raise Exception(f"超出每日预算！已用${self.today_cost:.2f}")
        
        # 接近预算告警
        if self.today_cost > self.daily_budget * 0.8:
            print(f"⚠️  预算警告：已用{self.today_cost/self.daily_budget*100:.0f}%")
    
    def get_stats(self):
        """获取统计"""
        return {
            "今日请求数": self.requests_count,
            "今日成本": f"${self.today_cost:.2f}",
            "预算使用率": f"{self.today_cost/self.daily_budget*100:.1f}%",
            "剩余预算": f"${self.daily_budget - self.today_cost:.2f}"
        }

# 使用
monitor = CostMonitor(daily_budget_usd=10.0)

def call_llm_monitored(prompt: str):
    """带监控的调用"""
    response = client.messages.create(...)
    
    # 记录成本
    monitor.log_request(
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        model="claude-3-5-sonnet"
    )
    
    return response
```

---

## 🎯 实战练习

### 练习1：多模型对比

```python
"""
任务：同一个问题，分别用3个模型回答，对比效果

要求：
1. 用Claude、GPT-4o、Gemini回答同一问题
2. 记录每个模型的响应时间
3. 记录每个模型的token使用和成本
4. 主观评价答案质量（准确性、流畅度）

问题：
"请解释RAG的工作原理，用200字"
"""

import time

def compare_models(question: str):
    models = [
        ("claude-3-5-sonnet-20241022", claude_client),
        ("gpt-4o", openai_client),
        ("gemini-1.5-pro", gemini_client)
    ]
    
    results = []
    
    for model_name, client in models:
        start_time = time.time()
        
        # 调用模型
        response = call_model(client, model_name, question)
        
        end_time = time.time()
        
        results.append({
            "model": model_name,
            "answer": response.text,
            "time": end_time - start_time,
            "tokens": response.usage,
            "cost": calculate_cost(response.usage, model_name)
        })
    
    return results

# 运行并记录到Excel
results = compare_models("请解释RAG的工作原理，用200字")
save_to_excel(results, "model_comparison.xlsx")
```

---

### 练习2：成本优化挑战

```python
"""
任务：在保证质量的前提下，降低成本50%

场景：
- 每天500次ChatBI查询
- 当前全用Claude（成本$5/天）
- 目标：降到$2.5/天，准确率不低于90%

可用策略：
1. 缓存
2. 简单问题用便宜模型
3. Prompt压缩
4. 批处理

要求：
实现优化方案，并验证：
- 成本确实降低50%
- 准确率≥90%（用开发集验证）
"""

# 你的实现
def optimized_query(question: str):
    # TODO: 实现优化逻辑
    pass
```

---

## 📚 补充资源

### API文档
- Claude API: https://docs.anthropic.com/
- OpenAI API: https://platform.openai.com/docs/
- Gemini API: https://ai.google.dev/docs

### 价格查询
- Claude定价: https://www.anthropic.com/pricing
- OpenAI定价: https://openai.com/pricing
- Cohere定价: https://cohere.com/pricing

### 最佳实践
- Anthropic Cookbook: https://github.com/anthropics/anthropic-cookbook
- OpenAI Cookbook: https://cookbook.openai.com/

---

## ✅ 学习检查清单

- [ ] 能说出3个模型的适用场景
- [ ] 能独立调用Claude和OpenAI API
- [ ] 理解工具调用（Function Calling）的流程
- [ ] 能计算项目的月度成本
- [ ] 实现过至少2种成本优化策略
- [ ] 完成了多模型对比练习
- [ ] 建立了成本监控机制

---

**现在您有了完整的模型选型和API调用指南！**

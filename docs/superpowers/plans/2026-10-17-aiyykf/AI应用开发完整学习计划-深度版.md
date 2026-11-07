# AI应用开发完整学习计划 - 深度版

## 📖 学习地图总览

```
┌─────────────────────────────────────────────────────────────────┐
│                    AI应用开发知识体系                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  第一层：Python基础                                              │
│  ├─ 数据结构（list/dict）                                       │
│  ├─ 函数与类                                                    │
│  └─ 异常处理                                                    │
│                                                                 │
│  第二层：大模型基础                                              │
│  ├─ LLM工作原理（Token、Prompt）                                │
│  ├─ API调用（OpenAI/Claude）                                    │
│  ├─ Prompt Engineering                                          │
│  └─ Function Calling（工具调用）                                │
│                                                                 │
│  第三层：RAG核心技术                                             │
│  ├─ 文档切块（Chunking）                                        │
│  ├─ 向量化（Embedding）                                         │
│  ├─ 向量数据库（Qdrant/Chroma）                                │
│  ├─ 检索策略（BM25/语义/混合）                                  │
│  └─ 引用溯源（Citation）                                        │
│                                                                 │
│  第四层：Agent开发                                               │
│  ├─ Agent架构（观察-思考-行动）                                 │
│  ├─ 工具设计                                                    │
│  ├─ LangGraph状态机                                            │
│  └─ 错误处理与恢复                                              │
│                                                                 │
│  第五层：工程化                                                  │
│  ├─ FastAPI后端                                                │
│  ├─ 测试与验证                                                  │
│  ├─ 部署与监控                                                  │
│  └─ 成本优化                                                    │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 🎓 第一阶段：Python与大模型基础（Week 1-2）

### 1.1 Python核心概念

#### 📚 学习资源

**中文视频课程：**
1. **黑马程序员 - Python入门到精通**
   - B站：https://www.bilibili.com/video/BV1qW4y1a7fU
   - 时长：24小时（选看前8小时）
   - 重点章节：
     - P1-P10: 基础语法
     - P20-P25: 函数
     - P30-P35: 数据结构
     - P45-P50: 面向对象

2. **Python官方中文教程**
   - https://docs.python.org/zh-cn/3/tutorial/
   - 阅读第3-9章

**图解教程：**
- 《Python图解》B站专栏：https://space.bilibili.com/7708915

#### 🎯 必须掌握的概念（带图解）

**1. 列表（List）操作**

```python
# 列表：存储多个数据
orders = [
    {"id": "O01", "amount": 100, "status": "paid"},
    {"id": "O02", "amount": 200, "status": "unpaid"},
    {"id": "O03", "amount": 150, "status": "paid"}
]

# 可视化结构：
"""
orders (list)
├─ [0] {"id": "O01", "amount": 100, "status": "paid"}
├─ [1] {"id": "O02", "amount": 200, "status": "unpaid"}
└─ [2] {"id": "O03", "amount": 150, "status": "paid"}
"""

# 常用操作
len(orders)           # 长度：3
orders[0]             # 第一个：{"id": "O01", ...}
orders.append(...)    # 添加
orders[1:3]          # 切片：第2到第3个

# 列表推导（重要！）
paid_orders = [o for o in orders if o["status"] == "paid"]
# 结果：[{"id": "O01", ...}, {"id": "O03", ...}]

# 计算总金额
total = sum(o["amount"] for o in paid_orders)
# 结果：250
```

**图解视频：**
- Python列表操作详解：https://www.bilibili.com/video/BV1Fs411A7HZ

---

**2. 字典（Dict）操作**

```python
# 字典：键值对存储
order = {
    "id": "O01",
    "amount": 100,
    "status": "paid",
    "items": ["商品A", "商品B"]
}

# 可视化结构：
"""
order (dict)
├─ "id" → "O01"
├─ "amount" → 100
├─ "status" → "paid"
└─ "items" → ["商品A", "商品B"]
"""

# 访问
order["id"]              # "O01"
order.get("amount", 0)   # 100（安全，有默认值）
order.get("tax", 0)      # 0（键不存在时返回默认值）

# 修改
order["status"] = "refunded"
order["tax"] = 10        # 添加新键

# 遍历
for key, value in order.items():
    print(f"{key}: {value}")
```

**图解教程：**
- Python字典完全指南：https://www.runoob.com/python3/python3-dictionary.html
- 配图视频：https://www.bilibili.com/video/BV1ft4y117WB

---

**3. 函数与类型提示**

```python
# 函数定义（带类型提示）
def calculate_total(orders: list[dict]) -> int:
    """
    计算订单总金额
    
    Args:
        orders: 订单列表，每个订单是字典
        
    Returns:
        总金额（整数）
    """
    total = 0
    for order in orders:
        if order.get("status") == "paid":
            total += order.get("amount", 0)
    return total

# 调用
result = calculate_total(orders)
print(f"总金额：{result}元")

# 类型提示的作用：
# 1. IDE自动提示（写代码更快）
# 2. 静态检查（提前发现错误）
# 3. 代码可读性（一眼看出参数类型）
```

**图解流程：**
```
函数调用流程：
┌──────────────────┐
│ 调用函数          │
│ calculate_total() │
└────────┬─────────┘
         │
         ↓
┌──────────────────┐
│ 传入参数          │
│ orders (list)    │
└────────┬─────────┘
         │
         ↓
┌──────────────────┐
│ 执行函数体        │
│ for循环遍历      │
│ 累加金额          │
└────────┬─────────┘
         │
         ↓
┌──────────────────┐
│ 返回结果          │
│ total (int)      │
└──────────────────┘
```

**学习视频：**
- Python函数详解：https://www.bilibili.com/video/BV1c4411e77t

---

#### 💻 实战练习（必做）

**练习1：数据筛选**
```python
# 给定数据
orders = [
    {"id": "O01", "date": "2026-02-01", "amount": 100, "channel": "online"},
    {"id": "O02", "date": "2026-02-05", "amount": 200, "channel": "offline"},
    {"id": "O03", "date": "2026-03-01", "amount": 150, "channel": "online"},
]

# 任务：筛选2月份线上渠道的订单
# 提示：日期以"2026-02"开头，channel为"online"

def filter_orders(orders, month_prefix, channel):
    # 你的代码
    pass

# 测试
result = filter_orders(orders, "2026-02", "online")
print(result)  # 应该输出：[{"id": "O01", ...}]
```

**练习2：数据聚合**
```python
# 任务：按渠道统计金额
# 期望输出：{"online": 250, "offline": 200}

def group_by_channel(orders):
    # 你的代码
    pass
```

**答案和解析：**
- 文档：创建 `练习答案.md` 在项目目录
- 视频讲解：Python数据处理实战（自己录屏或找B站相关视频）

---

### 1.2 大模型基础知识

#### 📚 核心概念图解

**1. LLM工作原理**

```
┌─────────────────────────────────────────────────┐
│           大语言模型（LLM）工作流程               │
├─────────────────────────────────────────────────┤
│                                                 │
│  输入（Prompt）                                  │
│  "2月的销售额是多少？"                           │
│         │                                       │
│         ↓                                       │
│  ┌─────────────┐                               │
│  │ Tokenization │  分词                         │
│  │ 2月/的/销售额/是/多少                         │
│  └──────┬──────┘                               │
│         │                                       │
│         ↓                                       │
│  ┌─────────────┐                               │
│  │   Embedding  │  转向量                       │
│  │ [0.2, -0.5, 0.8, ...]                       │
│  └──────┬──────┘                               │
│         │                                       │
│         ↓                                       │
│  ┌─────────────┐                               │
│  │ Transformer  │  理解与生成                   │
│  │ 多层神经网络                                 │
│  └──────┬──────┘                               │
│         │                                       │
│         ↓                                       │
│  ┌─────────────┐                               │
│  │   Sampling   │  采样生成文本                 │
│  │ temperature控制随机性                        │
│  └──────┬──────┘                               │
│         │                                       │
│         ↓                                       │
│  输出（Response）                                │
│  "根据数据，2月的销售额是600元"                  │
│                                                 │
└─────────────────────────────────────────────────┘
```

**学习视频（中文）：**
1. **李沐 - 大模型原理讲解**
   - https://www.bilibili.com/video/BV1TZ421j7Ke
   - 时长：2小时
   - 讲解：Transformer、注意力机制

2. **跟李沐学AI - GPT原理**
   - https://www.bilibili.com/video/BV1AF411b7xQ
   - 通俗易懂，适合入门

3. **3Blue1Brown - 神经网络可视化**
   - https://www.bilibili.com/video/BV1bx411M7Zx
   - 英文配中文字幕
   - 超棒的动画讲解

---

**2. Token的概念**

```
Token是什么？
- 模型处理文本的最小单位
- 中文：1个汉字 ≈ 1.5-2个token
- 英文：1个单词 ≈ 1个token

示例：
文本："2月的销售额是多少？"
Token分解：["2", "月", "的", "销售", "额", "是", "多少", "？"]
Token数量：8个

为什么重要？
1. API计费按token数
2. 上下文窗口有token限制（如128K tokens）
3. 响应速度受token数影响

┌────────────────────────────────────┐
│ Token成本计算（Claude Sonnet）      │
├────────────────────────────────────┤
│ 输入：1M tokens = $3               │
│ 输出：1M tokens = $15              │
│                                    │
│ 示例对话：                          │
│ 输入：500 tokens (你的问题)        │
│ 输出：1000 tokens (模型回答)       │
│ 成本：0.5*$3/1M + 1*$15/1M        │
│     = $0.0015 + $0.015            │
│     = $0.0165 ≈ 1.6分             │
└────────────────────────────────────┘
```

**工具：** Tokenizer可视化
- OpenAI: https://platform.openai.com/tokenizer
- 在线体验token分词过程

---

**3. Prompt Engineering（提示词工程）**

```
什么是好的Prompt？

❌ 糟糕的Prompt：
"帮我查数据"

✅ 好的Prompt：
"""
你是一个数据分析助手。用户会用自然语言提问。

你的任务：
1. 理解用户问的是什么指标
2. 提取时间范围和维度
3. 调用工具查询数据
4. 用业务语言回答

示例：
用户："2月的销售额是多少"
理解：指标=M01支付金额，时间=2026年2月
行动：调用get_metric工具
回答："2月的销售额是600元"

现在，用户问：{user_question}
"""

关键要素：
1. 角色定位（你是谁）
2. 任务说明（要做什么）
3. 约束规则（不能做什么）
4. 示例引导（Few-shot）
5. 输出格式（JSON/文本）
```

**Prompt结构图：**
```
┌─────────────────────────────┐
│     完整Prompt结构           │
├─────────────────────────────┤
│                             │
│ 1. System Message (系统)    │
│    定义角色和能力            │
│    ↓                        │
│ 2. Context (上下文)         │
│    提供背景知识              │
│    ↓                        │
│ 3. Examples (示例)          │
│    Few-shot学习              │
│    ↓                        │
│ 4. Task (任务)              │
│    明确要做什么              │
│    ↓                        │
│ 5. Constraints (约束)       │
│    规则和限制                │
│    ↓                        │
│ 6. Output Format (格式)     │
│    返回格式要求              │
│                             │
└─────────────────────────────┘
```

**学习资源：**
1. **Prompt Engineering Guide（中文）**
   - https://www.promptingguide.ai/zh
   - 系统的Prompt教程

2. **B站 - Prompt工程实战**
   - https://www.bilibili.com/video/BV1X24y1z7u9
   - 案例驱动讲解

3. **OpenAI Cookbook（中文翻译）**
   - https://cookbook.openai.com/
   - 官方最佳实践

---

**4. Function Calling（工具调用）**

```
什么是Function Calling？
让模型能"调用工具"来获取信息或执行操作

工作流程：
┌─────────────────────────────────────────────┐
│                                             │
│  1. 用户提问                                 │
│  "2月M01是多少？"                            │
│         │                                   │
│         ↓                                   │
│  2. 模型理解                                 │
│  需要调用get_metric工具                      │
│  参数：metric_id="M01", month="2026-02"     │
│         │                                   │
│         ↓                                   │
│  3. 系统执行工具                             │
│  def get_metric(metric_id, month):          │
│      # 查询数据库                            │
│      return {"value": 600, "unit": "元"}   │
│         │                                   │
│         ↓                                   │
│  4. 工具返回结果                             │
│  {"value": 600, "unit": "元"}              │
│         │                                   │
│         ↓                                   │
│  5. 模型生成回答                             │
│  "2月M01支付金额是600元"                     │
│                                             │
└─────────────────────────────────────────────┘
```

**工具定义示例：**
```python
# 工具的JSON Schema
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_metric",
            "description": "查询指标M01-M21的值",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_id": {
                        "type": "string",
                        "description": "指标ID，如M01、M02",
                        "enum": ["M01", "M02", "M03", ...]
                    },
                    "time_range": {
                        "type": "object",
                        "properties": {
                            "start": {"type": "string"},
                            "end": {"type": "string"}
                        }
                    }
                },
                "required": ["metric_id", "time_range"]
            }
        }
    }
]

# 模型调用
response = client.chat.completions.create(
    model="gpt-4",
    messages=[{"role": "user", "content": "2月M01是多少"}],
    tools=tools,
    tool_choice="auto"  # 让模型自己决定是否调用工具
)

# 模型返回
tool_call = response.choices[0].message.tool_calls[0]
print(tool_call.function.name)       # "get_metric"
print(tool_call.function.arguments)  # '{"metric_id": "M01", ...}'
```

**学习视频：**
- Function Calling实战：https://www.bilibili.com/video/BV1Qh4y1C7vD
- OpenAI官方文档：https://platform.openai.com/docs/guides/function-calling

---

#### 💻 实战练习：调用大模型API

**练习1：第一个API调用**

```python
# 需要：pip install anthropic

from anthropic import Anthropic

client = Anthropic(api_key="your-api-key")

message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    messages=[
        {"role": "user", "content": "什么是向量数据库？用100字解释"}
    ]
)

print(message.content[0].text)
```

**练习2：带参数控制**

```python
# 尝试不同的temperature
for temp in [0.0, 0.5, 1.0]:
    message = client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=100,
        temperature=temp,  # 0=确定性，1=创造性
        messages=[{"role": "user", "content": "用一句话介绍Python"}]
    )
    print(f"Temperature={temp}: {message.content[0].text}\n")
```

**练习3：工具调用**

```python
def get_weather(city: str) -> str:
    """查询天气（模拟）"""
    return f"{city}今天晴天，25度"

tools = [{
    "name": "get_weather",
    "description": "查询城市天气",
    "input_schema": {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "城市名"}
        },
        "required": ["city"]
    }
}]

message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    tools=tools,
    messages=[{"role": "user", "content": "广州天气怎么样？"}]
)

# 检查是否调用了工具
if message.stop_reason == "tool_use":
    tool_use = message.content[-1]
    print(f"调用工具：{tool_use.name}")
    print(f"参数：{tool_use.input}")
```

---

## 🔍 第二阶段：RAG核心技术（Week 3-4）

### 2.1 RAG架构全景

```
┌────────────────────────────────────────────────────────────┐
│                    RAG 完整流程                             │
├────────────────────────────────────────────────────────────┤
│                                                            │
│  离线处理（一次性）                                          │
│  ┌──────────────────────────────────────────────────────┐ │
│  │                                                      │ │
│  │  1. 文档准备                                          │ │
│  │     原始文档（PDF/Markdown/Word）                     │ │
│  │           ↓                                          │ │
│  │  2. 文档解析                                          │ │
│  │     提取文本内容                                      │ │
│  │           ↓                                          │ │
│  │  3. 文档切块（Chunking）                             │ │
│  │     ┌────────┐  ┌────────┐  ┌────────┐            │ │
│  │     │ Chunk1 │  │ Chunk2 │  │ Chunk3 │  ...       │ │
│  │     └────────┘  └────────┘  └────────┘            │ │
│  │           ↓                                          │ │
│  │  4. 向量化（Embedding）                              │ │
│  │     [0.2, -0.5, 0.8, ...]  每个chunk → 向量        │ │
│  │           ↓                                          │ │
│  │  5. 存入向量库                                        │ │
│  │     ┌─────────────────┐                            │ │
│  │     │  Qdrant/Chroma  │                            │ │
│  │     │  向量数据库      │                            │ │
│  │     └─────────────────┘                            │ │
│  │                                                      │ │
│  └──────────────────────────────────────────────────────┘ │
│                                                            │
│  在线查询（每次）                                           │
│  ┌──────────────────────────────────────────────────────┐ │
│  │                                                      │ │
│  │  用户提问："请假流程是什么？"                          │ │
│  │           ↓                                          │ │
│  │  问题向量化                                           │ │
│  │  [0.3, -0.4, 0.7, ...]                              │ │
│  │           ↓                                          │ │
│  │  检索相似chunk（Retrieval）                          │ │
│  │  ┌─────────────────┐                               │ │
│  │  │ 方法1: BM25     │  关键词匹配                    │ │
│  │  │ 方法2: 向量相似  │  语义匹配                      │ │
│  │  │ 方法3: 混合检索  │  RRF融合                      │ │
│  │  │ 方法4: 重排序    │  Rerank精排                   │ │
│  │  └─────────────────┘                               │ │
│  │           ↓                                          │ │
│  │  获得Top-K相关chunk                                  │ │
│  │  [Chunk5, Chunk12, Chunk3]                          │ │
│  │           ↓                                          │ │
│  │  构建Prompt                                          │ │
│  │  """                                                 │ │
│  │  根据以下资料回答：                                   │ │
│  │  [Chunk5内容]                                        │ │
│  │  [Chunk12内容]                                       │ │
│  │  [Chunk3内容]                                        │ │
│  │                                                      │ │
│  │  问题：请假流程是什么？                               │ │
│  │  """                                                 │ │
│  │           ↓                                          │ │
│  │  调用LLM生成回答（Generation）                        │ │
│  │           ↓                                          │ │
│  │  返回答案 + 引用来源                                  │ │
│  │                                                      │ │
│  └──────────────────────────────────────────────────────┘ │
│                                                            │
└────────────────────────────────────────────────────────────┘
```

---

### 2.2 文档切块（Chunking）

#### 📚 为什么需要切块？

```
问题：长文档模型看不完
┌─────────────────────────────────────┐
│  原始文档：10000字                   │
│  模型上下文窗口：128K tokens          │
│                                     │
│  如果不切块：                        │
│  • 超过上下文窗口 → 无法处理         │
│  • 相关信息淹没在大量无关内容中       │
│  • 成本高（处理整个文档）             │
│  • 响应慢                           │
└─────────────────────────────────────┘

解决方案：切块
┌─────────────────────────────────────┐
│  原始文档（10000字）                  │
│         ↓                           │
│  切成小块（每块500字）                │
│  ┌─────┐ ┌─────┐ ┌─────┐           │
│  │Chunk│ │Chunk│ │Chunk│ ...       │
│  │  1  │ │  2  │ │  3  │ (20块)   │
│  └─────┘ └─────┘ └─────┘           │
│         ↓                           │
│  只检索相关的3-5块                    │
│  ┌─────┐ ┌─────┐ ┌─────┐           │
│  │  5  │ │ 12  │ │  3  │           │
│  └─────┘ └─────┘ └─────┘           │
│         ↓                           │
│  发送给模型（只有1500字）             │
└─────────────────────────────────────┘
```

#### 🔪 切块策略

**1. 固定长度切块**

```python
def chunk_by_length(text: str, chunk_size: int = 500, overlap: int = 50):
    """
    按固定字数切块
    
    Args:
        text: 原始文本
        chunk_size: 每块字数
        overlap: 重叠字数（避免切断语义）
    """
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk)
        start = end - overlap  # 重叠
    
    return chunks

# 示例
text = "这是一段很长的文本..." * 100
chunks = chunk_by_length(text, chunk_size=500, overlap=50)
print(f"切成{len(chunks)}块")
```

**图解：**
```
原文：ABCDEFGHIJKLMNOP

固定长度切块（size=5, overlap=2）：
┌───────┐
│ABCDE  │  Chunk 1
└───────┘
    ┌───────┐
    │DEFGH │  Chunk 2（DE重叠）
    └───────┘
        ┌───────┐
        │GHIJK│  Chunk 3（GH重叠）
        └───────┘
```

**优点：** 简单、可控
**缺点：** 可能切断句子、段落

---

**2. 语义切块（推荐）**

```python
def chunk_by_semantic(text: str):
    """
    按语义切块：段落、章节
    """
    # 按段落分割
    paragraphs = text.split('\n\n')
    
    chunks = []
    current_chunk = ""
    
    for para in paragraphs:
        # 如果加上这段不超过限制，就合并
        if len(current_chunk) + len(para) < 800:
            current_chunk += para + "\n\n"
        else:
            # 否则保存当前chunk，开始新的
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = para + "\n\n"
    
    # 最后一块
    if current_chunk:
        chunks.append(current_chunk.strip())
    
    return chunks
```

**图解：**
```
原文：
第一段：活动管理制度的目的是...（200字）
第二段：活动审批流程分为三步...（300字）
第三段：预算管理要求...（400字）

语义切块：
┌──────────────┐
│ Chunk 1      │
│ 第一段+第二段  │  (500字，不超限)
└──────────────┘
┌──────────────┐
│ Chunk 2      │
│ 第三段        │  (400字)
└──────────────┘
```

**优点：** 保持语义完整
**缺点：** chunk大小不均匀

---

**3. Markdown结构化切块（最佳）**

```python
def chunk_markdown(text: str):
    """
    按Markdown结构切块：章、节、条
    """
    import re
    
    # 按标题分割
    # ## 第一章
    # ### 第一节
    # 内容...
    
    pattern = r'(#{1,6}\s+.+\n)'
    sections = re.split(pattern, text)
    
    chunks = []
    current_title = ""
    current_content = ""
    
    for i, section in enumerate(sections):
        if section.startswith('#'):
            # 是标题
            if current_content:
                chunks.append({
                    "title": current_title,
                    "content": current_content,
                    "level": current_title.count('#')
                })
            current_title = section.strip()
            current_content = ""
        else:
            # 是内容
            current_content += section
    
    return chunks
```

**图解：**
```
Markdown文档：
# 活动管理制度
## 1. 审批流程
### 1.1 提交申请
内容A...
### 1.2 主管审批
内容B...
## 2. 预算管理
内容C...

结构化切块：
Chunk 1: {"title": "# 活动管理制度 > ## 1. 审批流程 > ### 1.1 提交申请", "content": "内容A"}
Chunk 2: {"title": "# 活动管理制度 > ## 1. 审批流程 > ### 1.2 主管审批", "content": "内容B"}
Chunk 3: {"title": "# 活动管理制度 > ## 2. 预算管理", "content": "内容C"}
```

**优点：** 
- 保持结构
- 易于引用溯源
- 支持层级导航

---

#### 🎥 学习视频

**中文教程：**
1. **LangChain文档切块详解**
   - https://www.bilibili.com/video/BV1fN411s7tV
   - 讲解各种切块策略

2. **RAG切块最佳实践**
   - https://www.bilibili.com/video/BV1kh4y1Y7fF
   - 实战案例

**文档：**
- LangChain文档加载器（中文）：https://python.langchain.com/docs/modules/data_connection/document_loaders/

---

### 2.3 向量化（Embedding）

#### 📚 什么是Embedding？

```
Embedding = 把文本转成数字向量

例子：
文本："请假流程"
向量：[0.234, -0.521, 0.832, 0.123, -0.234, ...]
      (1536维，每维是一个浮点数)

为什么要转成向量？
1. 计算机能处理数字，不能直接处理文字
2. 向量可以计算相似度
3. 语义相近的文本，向量也相近
```

**可视化（降维到2D）：**
```
                   ^
                   │
        "请假"     │    "离职"
          ●        │     ●
                   │
                   │
────────────────────┼────────────────────>
                   │
      "吃饭"●      │         ●"午餐"
                   │
                   │
                   │

图解：
- "请假"和"离职"距离较近（都是HR相关）
- "吃饭"和"午餐"距离较近（都是饮食相关）
- "请假"和"吃饭"距离较远（不同主题）
```

#### 🧮 相似度计算

**余弦相似度（最常用）：**
```python
import numpy as np

def cosine_similarity(vec1, vec2):
    """
    计算两个向量的余弦相似度
    范围：-1 到 1
    - 1：完全相同
    - 0：无关
    - -1：完全相反
    """
    dot_product = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)
    return dot_product / (norm1 * norm2)

# 示例
vec_请假 = [0.8, 0.2, -0.1]
vec_离职 = [0.7, 0.3, -0.2]
vec_吃饭 = [-0.1, 0.1, 0.9]

print(cosine_similarity(vec_请假, vec_离职))  # 0.98（很相似）
print(cosine_similarity(vec_请假, vec_吃饭))  # 0.12（不相似）
```

**几何图解：**
```
余弦相似度 = 向量夹角的余弦值

        vec1
         ↗
        /
       / θ (夹角小)
      /___> vec2
     
cos(θ) ≈ 1  → 很相似

        vec1
         ↗
        /
       /
      /  θ (夹角大)
     /
    ↓
   vec3

cos(θ) ≈ 0  → 不相似
```

---

#### 💻 实战：调用Embedding API

```python
from openai import OpenAI

client = OpenAI(api_key="your-key")

def get_embedding(text: str) -> list[float]:
    """获取文本的embedding向量"""
    response = client.embeddings.create(
        model="text-embedding-3-small",
        input=text
    )
    return response.data[0].embedding

# 示例
text1 = "请假流程是什么？"
text2 = "如何申请休假？"
text3 = "中午吃什么？"

vec1 = get_embedding(text1)
vec2 = get_embedding(text2)
vec3 = get_embedding(text3)

print(f"向量维度：{len(vec1)}")  # 1536
print(f"text1 vs text2 相似度：{cosine_similarity(vec1, vec2)}")  # 0.95
print(f"text1 vs text3 相似度：{cosine_similarity(vec1, vec3)}")  # 0.12
```

---

#### 🎥 学习视频

1. **Embedding原理讲解**
   - https://www.bilibili.com/video/BV1Bh4y197yq
   - 用动画解释向量化

2. **向量检索实战**
   - https://www.bilibili.com/video/BV1fM4y1G7oL
   - 手把手实现

**文档：**
- OpenAI Embeddings：https://platform.openai.com/docs/guides/embeddings

---

### 2.4 向量数据库（Qdrant）

#### 📚 为什么需要向量数据库？

```
问题：如何快速找到相似向量？

naive方法：遍历所有向量计算相似度
文档数量：10000个
查询时间：10000次计算 ≈ 1秒（太慢）

向量数据库：优化的检索算法
查询时间：<10ms（快100倍）
```

**架构图：**
```
┌─────────────────────────────────────┐
│        Qdrant 向量数据库             │
├─────────────────────────────────────┤
│                                     │
│  Collection (集合)                   │
│  ├─ Point 1                         │
│  │  ├─ id: "chunk_001"             │
│  │  ├─ vector: [0.2, -0.5, ...]   │
│  │  └─ payload: {"text": "...",    │
│  │              "doc_id": "..."}   │
│  │                                 │
│  ├─ Point 2                         │
│  │  ├─ id: "chunk_002"             │
│  │  ├─ vector: [0.3, -0.4, ...]   │
│  │  └─ payload: {...}              │
│  │                                 │
│  └─ ...                             │
│                                     │
│  索引：HNSW (快速检索算法)            │
│  ├─ 构建图结构                       │
│  └─ 近似最近邻搜索                   │
│                                     │
└─────────────────────────────────────┘
```

---

#### 💻 实战：使用Qdrant

**1. 安装和启动**

```bash
# 方式1：Docker（推荐）
docker run -p 6333:6333 qdrant/qdrant

# 方式2：本地安装
pip install qdrant-client
```

**2. 创建集合和插入数据**

```python
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct

# 连接
client = QdrantClient(url="http://localhost:6333")

# 创建集合
client.create_collection(
    collection_name="knowledge_base",
    vectors_config=VectorParams(
        size=1536,  # embedding维度
        distance=Distance.COSINE  # 余弦相似度
    )
)

# 插入数据
chunks = [
    {"id": "chunk_001", "text": "请假流程：提交申请→主管审批→HR备案"},
    {"id": "chunk_002", "text": "预算管理：5万以下主管批，5万以上总经理批"},
    {"id": "chunk_003", "text": "报销流程：填写单据→上传发票→财务审核"}
]

points = []
for chunk in chunks:
    vec = get_embedding(chunk["text"])  # 获取embedding
    points.append(PointStruct(
        id=chunk["id"],
        vector=vec,
        payload={"text": chunk["text"]}
    ))

client.upsert(collection_name="knowledge_base", points=points)
```

**3. 检索**

```python
# 用户问题
query = "如何申请休假？"
query_vec = get_embedding(query)

# 检索Top-3
results = client.search(
    collection_name="knowledge_base",
    query_vector=query_vec,
    limit=3
)

# 输出结果
for result in results:
    print(f"相似度：{result.score:.3f}")
    print(f"内容：{result.payload['text']}\n")

# 输出示例：
# 相似度：0.956
# 内容：请假流程：提交申请→主管审批→HR备案
#
# 相似度：0.723
# 内容：报销流程：填写单据→上传发票→财务审核
```

---

#### 🎥 学习资源

**视频：**
1. **Qdrant快速入门（中文）**
   - https://www.bilibili.com/video/BV1yh4y1S7BX
   
2. **向量数据库对比（Qdrant vs Chroma vs Pinecone）**
   - https://www.bilibili.com/video/BV1Vh4y187iq

**文档：**
- Qdrant官方文档（中文）：https://qdrant.tech/documentation/
- Qdrant快速入门：https://qdrant.tech/documentation/quick-start/

---

### 2.5 检索策略

#### 📚 四种检索方法对比

```
┌────────────────────────────────────────────────────────────┐
│              检索策略对比                                    │
├──────────┬─────────────┬─────────────┬──────────────────┤
│ 方法     │ 原理        │ 优点        │ 缺点             │
├──────────┼─────────────┼─────────────┼──────────────────┤
│ BM25     │ 关键词匹配  │ 精确匹配    │ 无法理解语义     │
│ (E0)     │ (词频统计)  │ 速度快      │ 同义词召回差     │
│          │             │ 无需API     │                  │
├──────────┼─────────────┼─────────────┼──────────────────┤
│ 向量检索 │ 语义相似度  │ 理解语义    │ 需要API          │
│ (E1)     │ (embedding) │ 同义词友好  │ 精确词匹配差     │
│          │             │             │                  │
├──────────┼─────────────┼─────────────┼──────────────────┤
│ 混合检索 │ BM25+向量   │ 互补优势    │ 需要调权重       │
│ (E2)     │ (RRF融合)   │ 召回率高    │                  │
│          │             │             │                  │
├──────────┼─────────────┼─────────────┼──────────────────┤
│ 重排序   │ 二次精排    │ 准确率最高  │ 成本高           │
│ (E3)     │ (Rerank)    │             │ 速度稍慢         │
│          │             │             │                  │
└──────────┴─────────────┴─────────────┴──────────────────┘
```

---

**1. BM25（词汇匹配）**

```
原理：统计词频和逆文档频率

公式：
BM25(Q, D) = Σ IDF(qi) × (f(qi, D) × (k1 + 1)) / (f(qi, D) + k1 × (1 - b + b × |D|/avgdl))

通俗理解：
- 查询词在文档中出现越多，得分越高
- 查询词越罕见（IDF高），权重越大
- 考虑文档长度归一化

示例：
查询："请假流程"
文档A："请假流程是提交申请..."  (包含"请假流程" → 高分)
文档B："休假管理制度..."       (不包含"请假流程" → 低分)
```

**代码实现：**
```python
from rank_bm25 import BM25Okapi

# 文档列表
docs = [
    "请假流程是提交申请到主管审批",
    "休假管理制度规定年假天数",
    "报销流程需要填写单据"
]

# 分词
tokenized_docs = [doc.split() for doc in docs]

# 构建BM25索引
bm25 = BM25Okapi(tokenized_docs)

# 查询
query = "请假流程"
tokenized_query = query.split()

# 计算得分
scores = bm25.get_scores(tokenized_query)
print(scores)  # [2.1, 0.5, 0.0]（文档A得分最高）

# 获取Top-K
top_n = bm25.get_top_n(tokenized_query, docs, n=2)
print(top_n)
```

---

**2. 向量检索（语义匹配）**

```
原理：embedding + 余弦相似度

示例：
查询："请假流程"
文档A："休假管理制度"  (语义相似 → 高分)
文档B："报销流程"      (语义不相关 → 低分)

注意：即使文档A不包含"请假"二字，因为语义相近，也能召回
```

**代码实现：**
```python
# (前面已经讲过，用Qdrant)

query_vec = get_embedding("请假流程")
results = client.search(
    collection_name="knowledge_base",
    query_vector=query_vec,
    limit=3
)
```

---

**3. 混合检索（RRF融合）**

```
RRF = Reciprocal Rank Fusion（倒数排名融合）

原理：融合两个排序列表

BM25排序：     [Doc A, Doc C, Doc B]
向量排序：     [Doc B, Doc A, Doc D]
               ↓
RRF融合：      [Doc A, Doc B, Doc C, Doc D]

公式：
RRF_score(d) = Σ 1/(k + rank_i(d))
其中 k=60（常量），rank_i(d)是文档d在第i个列表中的排名

计算示例：
Doc A:
  BM25排名=1 → 1/(60+1) = 0.0164
  向量排名=2 → 1/(60+2) = 0.0161
  总分 = 0.0325

Doc B:
  BM25排名=3 → 1/(60+3) = 0.0159
  向量排名=1 → 1/(60+1) = 0.0164
  总分 = 0.0323

Doc A得分更高（排第一）
```

**代码实现：**
```python
def rrf_fusion(bm25_results, vector_results, k=60):
    """
    RRF融合两个排序结果
    
    Args:
        bm25_results: [(doc_id, score), ...]
        vector_results: [(doc_id, score), ...]
        k: RRF常量
    """
    scores = {}
    
    # BM25贡献
    for rank, (doc_id, _) in enumerate(bm25_results, start=1):
        scores[doc_id] = scores.get(doc_id, 0) + 1/(k + rank)
    
    # 向量贡献
    for rank, (doc_id, _) in enumerate(vector_results, start=1):
        scores[doc_id] = scores.get(doc_id, 0) + 1/(k + rank)
    
    # 按得分排序
    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return ranked

# 示例
bm25_results = [("doc_a", 2.1), ("doc_c", 1.5), ("doc_b", 0.8)]
vector_results = [("doc_b", 0.95), ("doc_a", 0.92), ("doc_d", 0.85)]

fused = rrf_fusion(bm25_results, vector_results)
print(fused)  # [('doc_a', 0.0325), ('doc_b', 0.0323), ...]
```

---

**4. 重排序（Rerank）**

```
原理：用专门的模型对候选文档重新打分

流程：
1. 粗排（BM25/向量）：从10000个文档中召回top-100
2. 精排（Rerank）：对这100个文档精确打分，选top-5

为什么需要两阶段？
- 粗排：快速过滤大量文档（速度优先）
- 精排：精确评估相关性（准确率优先）

Rerank模型：
输入：(query, document)
输出：相关性得分 [0, 1]

示例：
query: "请假流程"
doc: "请假流程包括提交申请、主管审批、HR备案三步"
score: 0.95（高度相关）
```

**代码实现：**
```python
from sentence_transformers import CrossEncoder

# 加载Rerank模型
model = CrossEncoder('BAAI/bge-reranker-large')

# 候选文档
query = "请假流程"
candidates = [
    "请假流程包括提交申请、主管审批、HR备案",
    "报销流程需要填写单据",
    "休假管理制度规定年假天数"
]

# 打分
pairs = [[query, doc] for doc in candidates]
scores = model.predict(pairs)

# 排序
ranked = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)

for doc, score in ranked:
    print(f"{score:.3f}: {doc}")

# 输出：
# 0.950: 请假流程包括提交申请、主管审批、HR备案
# 0.720: 休假管理制度规定年假天数
# 0.320: 报销流程需要填写单据
```

---

#### 🎥 学习资源

**视频：**
1. **BM25原理讲解**
   - https://www.bilibili.com/video/BV1bP411s7RN

2. **RAG检索策略对比**
   - https://www.bilibili.com/video/BV1Jh4y1q7pZ

3. **Rerank实战**
   - https://www.bilibili.com/video/BV1kh4y1Y7fF

**文档：**
- LangChain检索器：https://python.langchain.com/docs/modules/data_connection/retrievers/

---

## 🤖 第三阶段：Agent开发（Week 5-6）

### 3.1 Agent核心概念

#### 📚 什么是Agent？

```
传统程序 vs Agent 的区别

传统程序（固定流程）：
┌─────────────────────────────────┐
│  输入 → 处理逻辑 → 输出          │
│                                 │
│  if 条件1:                      │
│      做A                        │
│  elif 条件2:                    │
│      做B                        │
│  else:                          │
│      做C                        │
│                                 │
│  流程固定，无法应对未知情况       │
└─────────────────────────────────┘

Agent（自主决策）：
┌─────────────────────────────────┐
│  1. 观察（Observe）              │
│     用户问："2月M01是多少？"     │
│           ↓                     │
│  2. 思考（Think）                │
│     需要什么信息？               │
│     - M01的定义是什么            │
│     - 2月的数据在哪              │
│           ↓                     │
│  3. 行动（Act）                  │
│     调用工具：get_metric("M01")  │
│           ↓                     │
│  4. 观察结果                     │
│     得到：{"value": 600}        │
│           ↓                     │
│  5. 决策                         │
│     信息足够了 → 生成回答        │
│     信息不够 → 继续调用工具       │
│                                 │
│  能根据情况动态调整策略           │
└─────────────────────────────────┘
```

**关键区别：**
- ❌ 传统程序：所有分支都要预先写好
- ✅ Agent：模型根据观察自己决定下一步

---

#### 🔄 Agent循环（ReAct模式）

```
ReAct = Reasoning (推理) + Acting (行动)

完整循环：
┌──────────────────────────────────────────┐
│                                          │
│  开始                                    │
│    ↓                                     │
│  ┌────────────┐                         │
│  │ 1. 观察    │ 当前状态、用户输入       │
│  └─────┬──────┘                         │
│        ↓                                 │
│  ┌────────────┐                         │
│  │ 2. 推理    │ 需要做什么？             │
│  │ (Thought)  │ 有哪些选择？             │
│  └─────┬──────┘                         │
│        ↓                                 │
│  ┌────────────┐                         │
│  │ 3. 决策    │ 选择一个行动             │
│  │ (Action)   │ - 调用工具A              │
│  │            │ - 调用工具B              │
│  │            │ - 结束并回答              │
│  └─────┬──────┘                         │
│        ↓                                 │
│  ┌────────────┐                         │
│  │ 4. 执行    │ 实际调用工具             │
│  └─────┬──────┘                         │
│        ↓                                 │
│  ┌────────────┐                         │
│  │ 5. 观察    │ 得到工具返回结果         │
│  │ (Observe)  │                          │
│  └─────┬──────┘                         │
│        ↓                                 │
│  ┌────────────┐                         │
│  │ 6. 判断    │ 任务完成了吗？           │
│  └─────┬──────┘                         │
│        │                                 │
│    是  │  否                             │
│    ↓   └─────────┐                      │
│  结束             ↓                      │
│             回到步骤1（继续循环）         │
│                                          │
└──────────────────────────────────────────┘
```

**实际案例：**
```
用户："2月线上渠道的支付金额是多少？"

Iteration 1:
  Thought: 需要知道M01的定义
  Action: get_metric_definition("M01")
  Observation: "M01是支付金额..."
  
Iteration 2:
  Thought: 需要查询数据，按渠道过滤
  Action: query_data(metric="M01", month="2026-02", channel="online")
  Observation: {"value": 400}
  
Iteration 3:
  Thought: 信息已经足够，可以回答了
  Action: finish("2月线上渠道的支付金额是400元")
```

---

#### 🎥 学习资源

**视频教程：**
1. **Agent原理讲解（中文）**
   - https://www.bilibili.com/video/BV1fh4y1S7XV
   - 讲解ReAct、MRKL等模式

2. **LangChain Agent教程**
   - https://www.bilibili.com/video/BV1kh4y1Y7Gz
   - 实战案例

3. **吴恩达 - Building Systems with ChatGPT API（中文字幕）**
   - https://www.bilibili.com/video/BV1Wh4y1X7K8
   - Agent设计最佳实践

**文档：**
- LangChain Agent文档：https://python.langchain.com/docs/modules/agents/

---

### 3.2 LangGraph状态机

#### 📚 为什么用LangGraph？

```
问题：自己写Agent循环很复杂

需要处理：
1. 状态管理（记住之前做了什么）
2. 工具调用（参数解析、错误处理）
3. 条件分支（什么时候该调用什么）
4. 循环控制（防止无限循环）
5. 中断恢复（用户关闭后能继续）

LangGraph：专门为Agent设计的框架
- 状态图（State Graph）
- 内置checkpoint（持久化）
- 工具调用管理
- 条件路由
```

---

#### 🎨 LangGraph核心概念图解

**1. State（状态）**

```python
from typing import TypedDict, Annotated
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    """Agent的状态（记忆）"""
    messages: Annotated[list, add_messages]  # 对话历史
    question: str                            # 用户问题
    query_spec: dict | None                  # 生成的QuerySpec
    result: dict | None                      # 查询结果
    iteration: int                           # 迭代次数
```

**可视化：**
```
AgentState (状态空间)
┌─────────────────────────────────────┐
│ messages: [                         │
│   {"role": "user", "content": "..."│
│   {"role": "assistant", "content":.│
│ ]                                   │
│ question: "2月M01是多少"             │
│ query_spec: None  ────→ 待生成      │
│ result: None      ────→ 待查询      │
│ iteration: 0                        │
└─────────────────────────────────────┘
        │
        ↓ (执行节点后状态更新)
┌─────────────────────────────────────┐
│ messages: [...]                     │
│ question: "2月M01是多少"             │
│ query_spec: {"metric": "M01", ...} │
│ result: {"value": 600}             │
│ iteration: 2                        │
└─────────────────────────────────────┘
```

---

**2. Nodes（节点）**

```python
def generate_query_spec_node(state: AgentState) -> AgentState:
    """
    节点：生成QuerySpec
    输入：state
    输出：更新后的state
    """
    question = state["question"]
    
    # 调用LLM生成QuerySpec
    response = llm.invoke([
        {"role": "system", "content": "你是查询助手..."},
        {"role": "user", "content": f"解析查询：{question}"}
    ])
    
    # 解析结果
    query_spec = parse_query_spec(response)
    
    # 更新状态
    return {
        **state,
        "query_spec": query_spec,
        "iteration": state["iteration"] + 1
    }
```

**节点图：**
```
节点就是一个函数：
┌────────────────────────┐
│  generate_query_spec   │  节点名称
├────────────────────────┤
│ 输入：state            │
│ 处理：调用LLM          │
│ 输出：更新后的state    │
└────────────────────────┘
```

---

**3. Edges（边）**

```python
from langgraph.graph import StateGraph

# 创建图
graph = StateGraph(AgentState)

# 添加节点
graph.add_node("generate_spec", generate_query_spec_node)
graph.add_node("execute_query", execute_query_node)
graph.add_node("format_answer", format_answer_node)

# 添加边（固定路径）
graph.add_edge("generate_spec", "execute_query")  # spec生成后执行查询
graph.add_edge("execute_query", "format_answer")  # 查询后格式化答案

# 添加条件边（根据状态决定）
def should_continue(state: AgentState) -> str:
    """决策函数：下一步去哪"""
    if state["result"] is not None:
        return "format_answer"  # 有结果了，去格式化
    return "generate_spec"      # 还没结果，重新生成
    
graph.add_conditional_edges(
    "generate_spec",
    should_continue,
    {
        "format_answer": "format_answer",
        "generate_spec": "generate_spec"
    }
)

# 设置入口和出口
graph.set_entry_point("generate_spec")
graph.set_finish_point("format_answer")
```

**图可视化：**
```
┌─────────────┐
│   START     │
└──────┬──────┘
       ↓
┌─────────────────┐
│ generate_spec   │  生成QuerySpec
└────────┬────────┘
         │
         ↓
    ┌────────┐
    │ 判断   │  有结果吗？
    └───┬─┬──┘
        │ │
    是  │ │ 否
        │ └────────┐
        ↓          ↓
┌─────────────┐  ┌─────────────┐
│execute_query│  │ 重新生成    │
└──────┬──────┘  └─────────────┘
       ↓
┌─────────────────┐
│ format_answer   │  格式化回答
└────────┬────────┘
         ↓
    ┌────────┐
    │  END   │
    └────────┘
```

---

#### 💻 实战：构建第一个Agent

```python
from langgraph.graph import StateGraph, END
from typing import TypedDict
import anthropic

# 1. 定义状态
class QueryAgentState(TypedDict):
    messages: list
    question: str
    tools_used: list
    final_answer: str | None

# 2. 定义工具
def get_metric_definition(metric_id: str) -> dict:
    """工具：查询指标定义"""
    definitions = {
        "M01": {"name": "支付金额", "formula": "SUM(paid_amount)..."}
    }
    return definitions.get(metric_id, {"error": "未知指标"})

def query_data(metric_id: str, month: str) -> dict:
    """工具：查询数据"""
    # 模拟查询
    return {"metric_id": metric_id, "month": month, "value": 600}

# 3. 定义节点
def agent_node(state: QueryAgentState) -> QueryAgentState:
    """Agent决策节点"""
    client = anthropic.Anthropic()
    
    # 定义工具schema
    tools = [
        {
            "name": "get_metric_definition",
            "description": "查询指标M01-M21的定义",
            "input_schema": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"}
                },
                "required": ["metric_id"]
            }
        },
        {
            "name": "query_data",
            "description": "查询指标数据",
            "input_schema": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"},
                    "month": {"type": "string"}
                },
                "required": ["metric_id", "month"]
            }
        }
    ]
    
    # 调用模型
    response = client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=1024,
        tools=tools,
        messages=state["messages"]
    )
    
    # 更新状态
    new_messages = state["messages"] + [{"role": "assistant", "content": response.content}]
    
    return {
        **state,
        "messages": new_messages
    }

def tool_executor_node(state: QueryAgentState) -> QueryAgentState:
    """工具执行节点"""
    last_message = state["messages"][-1]
    
    # 检查是否有工具调用
    tool_calls = [block for block in last_message["content"] if block.type == "tool_use"]
    
    if not tool_calls:
        return state
    
    # 执行工具
    tool_results = []
    for tool_call in tool_calls:
        if tool_call.name == "get_metric_definition":
            result = get_metric_definition(**tool_call.input)
        elif tool_call.name == "query_data":
            result = query_data(**tool_call.input)
        
        tool_results.append({
            "type": "tool_result",
            "tool_use_id": tool_call.id,
            "content": str(result)
        })
    
    # 更新状态
    new_messages = state["messages"] + [{"role": "user", "content": tool_results}]
    
    return {
        **state,
        "messages": new_messages,
        "tools_used": state["tools_used"] + [tc.name for tc in tool_calls]
    }

# 4. 构建图
def should_continue(state: QueryAgentState) -> str:
    """决策：继续还是结束"""
    last_message = state["messages"][-1]
    
    # 如果最后一条消息有工具调用，继续执行工具
    if any(block.type == "tool_use" for block in last_message.get("content", [])):
        return "tool_executor"
    
    # 否则结束
    return END

graph = StateGraph(QueryAgentState)
graph.add_node("agent", agent_node)
graph.add_node("tool_executor", tool_executor_node)

graph.set_entry_point("agent")
graph.add_conditional_edges("agent", should_continue)
graph.add_edge("tool_executor", "agent")

# 5. 编译运行
app = graph.compile()

# 6. 测试
initial_state = {
    "messages": [{"role": "user", "content": "2月M01是多少？"}],
    "question": "2月M01是多少？",
    "tools_used": [],
    "final_answer": None
}

# 运行
for output in app.stream(initial_state):
    print(f"\n--- Step ---")
    print(output)
```

---

#### 🎥 学习资源

**视频教程：**
1. **LangGraph完整教程（中文）**
   - https://www.bilibili.com/video/BV1Wh4y1C7vD
   - 从零开始构建Agent

2. **LangGraph状态管理详解**
   - https://www.bilibili.com/video/BV1kh4y1Y7pZ
   - 深入讲解State和Checkpoint

3. **LangGraph官方示例讲解**
   - https://www.bilibili.com/video/BV1Fh4y187iq
   - 多个实战案例

**文档：**
- LangGraph官方文档：https://langchain-ai.github.io/langgraph/
- LangGraph Tutorials：https://langchain-ai.github.io/langgraph/tutorials/

---

### 3.3 工具设计最佳实践

#### 📚 好工具的标准

```
✅ 好工具：
1. 单一职责（只做一件事）
2. 描述清晰（模型能理解什么时候用）
3. 参数明确（类型、必填、枚举）
4. 错误友好（返回明确的错误信息）
5. 幂等性（多次调用结果一致）

❌ 坏工具：
1. 功能混杂（一个工具做很多事）
2. 描述模糊（"查询数据"）
3. 参数随意（"options: string"）
4. 错误不明（返回None）
5. 有副作用（每次调用结果不同）
```

---

#### 🛠️ 工具设计模式

**模式1：查询型工具**

```python
def get_metric_definition(metric_id: str) -> dict:
    """
    查询指标定义
    
    Args:
        metric_id: 指标ID，可选值：M01-M21
        
    Returns:
        {
            "metric_id": "M01",
            "name": "支付金额",
            "definition": "...",
            "formula": "...",
            "examples": [...]
        }
        
    Errors:
        {"error": "UNKNOWN_METRIC", "message": "指标M99不存在"}
    """
    # 实现...
    pass

# 工具Schema
{
    "name": "get_metric_definition",
    "description": "查询指标M01-M21的定义、计算公式和示例",
    "input_schema": {
        "type": "object",
        "properties": {
            "metric_id": {
                "type": "string",
                "description": "指标ID",
                "enum": ["M01", "M02", ..., "M21"]  # 明确枚举
            }
        },
        "required": ["metric_id"]
    }
}
```

**要点：**
- ✅ 描述明确："查询指标M01-M21的..." (不是"查询指标")
- ✅ 参数枚举：列出所有可选值
- ✅ 返回结构化：dict (不是string)
- ✅ 错误明确：{"error": "UNKNOWN_METRIC"}

---

**模式2：准备型工具**

```python
def prepare_query_spec(
    metric_ids: list[str],
    time_range: dict,
    dimensions: dict | None = None
) -> dict:
    """
    准备QuerySpec（不执行查询）
    
    Args:
        metric_ids: 指标ID列表
        time_range: {"start": "2026-02-01", "end": "2026-03-01"}
        dimensions: 可选维度过滤
        
    Returns:
        {
            "spec_id": "spec_123",
            "preview_sql": "SELECT ...",  # SQL预览
            "estimated_rows": 100,
            "is_valid": True
        }
    """
    pass

# 为什么需要prepare？
# 1. 安全：先预览SQL，再执行
# 2. 交互：用户可以修改参数
# 3. 调试：看到SQL方便排查问题
```

---

**模式3：执行型工具**

```python
def execute_query(spec_id: str) -> dict:
    """
    执行查询（根据之前准备的spec）
    
    Args:
        spec_id: prepare_query_spec返回的spec_id
        
    Returns:
        {
            "result_id": "result_456",
            "data": [...],
            "metadata": {
                "execution_time_ms": 50,
                "row_count": 3
            }
        }
    """
    pass

# 为什么分离prepare和execute？
# 1. 安全：两步确认
# 2. 权限：prepare和execute可以有不同权限
# 3. 审计：记录准备和执行的日志
```

---

#### 🎥 学习资源

**视频：**
1. **LangChain工具开发最佳实践**
   - https://www.bilibili.com/video/BV1Jh4y1q7Gz

2. **Function Calling进阶技巧**
   - https://www.bilibili.com/video/BV1kh4y1Y7fF

---

## 🏗️ 第四阶段：工程化（Week 7-8）

### 4.1 FastAPI后端开发

#### 📚 FastAPI核心概念

```
FastAPI = 现代Python Web框架

特点：
1. 快速开发（自动生成API文档）
2. 类型安全（基于Pydantic）
3. 异步支持（高并发）
4. 自动验证（参数校验）
```

**架构图：**
```
┌─────────────────────────────────────────────────┐
│            FastAPI应用结构                       │
├─────────────────────────────────────────────────┤
│                                                 │
│  app/                                           │
│  ├─ main.py                应用入口             │
│  ├─ routers/               路由模块             │
│  │  ├─ query.py           /api/query/*         │
│  │  └─ knowledge.py       /api/knowledge/*     │
│  ├─ models/                数据模型             │
│  │  ├─ request.py         请求模型             │
│  │  └─ response.py        响应模型             │
│  ├─ services/              业务逻辑             │
│  │  ├─ query_agent.py     查询Agent            │
│  │  └─ knowledge_agent.py 知识Agent            │
│  ├─ database/              数据库               │
│  │  └─ connection.py                           │
│  └─ config.py              配置                 │
│                                                 │
└─────────────────────────────────────────────────┘
```

---

#### 💻 FastAPI实战

**1. 基础路由**

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(
    title="零售数据智能助手",
    description="ChatBI + RAG双Agent系统",
    version="1.0.0"
)

# 请求模型
class QueryRequest(BaseModel):
    question: str
    user_id: str
    session_id: str | None = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "question": "2月的支付金额是多少？",
                "user_id": "user_001"
            }
        }

# 响应模型
class QueryResponse(BaseModel):
    status: str  # completed | needs_clarification | error
    answer: str
    data: dict | None = None
    trace: list = []

# 路由
@app.post("/api/query", response_model=QueryResponse)
async def query(req: QueryRequest):
    """智能取数接口"""
    try:
        # 调用Agent
        result = await run_query_agent(req.question, req.user_id)
        return QueryResponse(
            status="completed",
            answer=result["answer"],
            data=result["data"]
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# 健康检查
@app.get("/health")
async def health():
    return {"status": "ok"}
```

---

**2. 依赖注入**

```python
from fastapi import Depends
from sqlalchemy.orm import Session

# 数据库依赖
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# 用户认证依赖
async def get_current_user(
    token: str = Header(...),
    db: Session = Depends(get_db)
):
    user = verify_token(token, db)
    if not user:
        raise HTTPException(status_code=401, detail="未授权")
    return user

# 使用依赖
@app.post("/api/query")
async def query(
    req: QueryRequest,
    user = Depends(get_current_user),  # 自动注入当前用户
    db: Session = Depends(get_db)      # 自动注入数据库连接
):
    # 这里user和db已经可用
    result = query_service.run(req, user, db)
    return result
```

---

**3. 异步处理**

```python
import asyncio

@app.post("/api/query")
async def query(req: QueryRequest):
    """异步处理长时间任务"""
    
    # 并发调用多个服务
    tasks = [
        asyncio.create_task(get_metric_definition(req.metric_id)),
        asyncio.create_task(check_user_permission(req.user_id)),
        asyncio.create_task(load_golden_cases())
    ]
    
    # 等待所有任务完成
    metric_def, has_permission, golden = await asyncio.gather(*tasks)
    
    if not has_permission:
        raise HTTPException(status_code=403, detail="无权限")
    
    # 处理业务逻辑
    result = process_query(metric_def, golden)
    return result
```

---

#### 🎥 学习资源

**视频：**
1. **FastAPI完整教程（中文）**
   - https://www.bilibili.com/video/BV1YN411t7Rt
   - 10小时完整课程

2. **FastAPI实战项目**
   - https://www.bilibili.com/video/BV1fN411s7tV
   - 构建完整应用

**文档：**
- FastAPI官方文档（中文）：https://fastapi.tiangolo.com/zh/

---

### 4.2 测试与验证

#### 📚 测试金字塔

```
         ┌─────────┐
         │ E2E测试 │  少量（慢、脆弱）
         ├─────────┤
        ┌───────────┐
        │ 集成测试  │  中量（中速）
        ├───────────┤
       ┌─────────────┐
       │   单元测试  │  大量（快速、稳定）
       └─────────────┘

单元测试：测试单个函数
集成测试：测试模块组合
E2E测试：测试完整流程
```

---

#### 💻 Pytest实战

**1. 单元测试**

```python
# tests/test_query_spec.py
import pytest
from aiyykf.query.query_spec import validate_query_spec

def test_validate_query_spec_valid():
    """测试：有效的QuerySpec"""
    spec = {
        "metrics": ["M01"],
        "time_range": {"start": "2026-02-01", "end": "2026-03-01"}
    }
    
    result = validate_query_spec(spec)
    assert result["is_valid"] is True
    assert "errors" not in result

def test_validate_query_spec_invalid_metric():
    """测试：无效的指标ID"""
    spec = {
        "metrics": ["M99"],  # 不存在的指标
        "time_range": {"start": "2026-02-01", "end": "2026-03-01"}
    }
    
    result = validate_query_spec(spec)
    assert result["is_valid"] is False
    assert "M99" in result["errors"][0]

def test_validate_query_spec_invalid_time():
    """测试：无效的时间范围"""
    spec = {
        "metrics": ["M01"],
        "time_range": {"start": "2026-03-01", "end": "2026-02-01"}  # start > end
    }
    
    result = validate_query_spec(spec)
    assert result["is_valid"] is False
```

---

**2. Fixture（测试数据）**

```python
# tests/conftest.py
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

@pytest.fixture
def db_session():
    """创建测试数据库会话"""
    engine = create_engine("sqlite:///:memory:")
    Session = sessionmaker(bind=engine)
    session = Session()
    
    # 创建表结构
    Base.metadata.create_all(engine)
    
    # 插入测试数据
    session.add(Order(id="O01", amount=100, status="paid"))
    session.commit()
    
    yield session
    
    session.close()

@pytest.fixture
def golden_cases():
    """黄金测试用例"""
    return {
        "2026-02": {
            "M01": 60000,
            "M02": 3500,
            "M03": 56500
        }
    }

# 使用fixture
def test_calculate_m01(db_session, golden_cases):
    """测试：M01计算"""
    result = calculate_m01(db_session, "2026-02")
    expected = golden_cases["2026-02"]["M01"]
    assert result == expected
```

---

**3. 参数化测试**

```python
@pytest.mark.parametrize("metric_id,expected_name", [
    ("M01", "支付金额"),
    ("M02", "退款金额"),
    ("M03", "期间净收款")
])
def test_get_metric_name(metric_id, expected_name):
    """测试：获取指标名称（参数化）"""
    result = get_metric_name(metric_id)
    assert result == expected_name

# 运行时会生成3个测试：
# test_get_metric_name[M01-支付金额]
# test_get_metric_name[M02-退款金额]
# test_get_metric_name[M03-期间净收款]
```

---

#### 🎥 学习资源

**视频：**
1. **Pytest完整教程（中文）**
   - https://www.bilibili.com/video/BV1fN411s7tV

2. **Python测试最佳实践**
   - https://www.bilibili.com/video/BV1kh4y1Y7fF

**文档：**
- Pytest官方文档（中文）：https://docs.pytest.org/zh-cn/stable/

---

## 🎤 第五阶段：面试准备（Week 9-10）

### 5.1 技术问答准备

#### 📚 32道面试题（来自v11文档）

**分类1：基础概念（Q1-Q10）**

```
Q01: 为什么用LangGraph不是自己写循环？

标准答案（3句话）：
"LangGraph提供了状态管理、checkpoint持久化和工具调用管理。
自己写循环要处理很多边界情况，比如中断恢复、循环控制。
用LangGraph可以专注业务逻辑，不用重复造轮子。"

深入解释（如果追问）：
"具体来说，LangGraph的checkpoint机制可以让Agent在中断后恢复，
状态图（StateGraph）让条件分支更清晰，
工具调用的错误处理也更完善。
我在项目中就遇到过用户关闭页面后需要恢复会话的场景。"

实际案例：
"在我的项目中，用户可能查询到一半关闭浏览器，
下次打开时能继续。这就是靠LangGraph的SQLite checkpoint实现的。
【可以演示代码】"
```

---

**Q05: QuerySpec和直接生成SQL有什么区别？**

```
标准答案：
"QuerySpec是结构化的查询描述，不是SQL字符串。
它定义了要查什么指标、什么时间、什么维度，
然后由程序根据QuerySpec生成参数化的SQL。"

为什么这么设计：
"1. 安全：QuerySpec有schema验证，不能注入任意SQL
 2. 可测试：QuerySpec是结构化数据，容易写测试
 3. 可审计：记录QuerySpec比记录SQL更清晰
 4. 可优化：可以根据QuerySpec选择不同的查询策略"

举例对比：
```python
# ❌ 直接生成SQL（不安全）
sql = f"SELECT * FROM orders WHERE user_id = '{user_input}'"
# 用户输入：' OR 1=1 --
# 产生SQL注入

# ✅ QuerySpec（安全）
spec = QuerySpec(
    metrics=["M01"],
    time_range=TimeRange(start="2026-02-01", end="2026-03-01"),
    filters={"user_id": user_input}  # 参数化
)
sql, params = generate_sql(spec)  # 使用参数化查询
```

实际演示：
"我可以现场展示QuerySpec的validation，
比如试图查询不存在的指标M99，会在QuerySpec阶段就被拒绝。"
```

---

**完整32题清单（需准备）：**

| 类别 | 题号 | 问题 | 准备重点 |
|------|------|------|---------|
| 基础 | Q01 | 为什么用LangGraph | checkpoint、状态管理 |
| 基础 | Q05 | QuerySpec vs SQL | 安全性、可测试 |
| 基础 | Q08 | SQL安全校验 | 白名单、参数化 |
| RAG | Q17 | 四种检索策略区别 | BM25/向量/混合/Rerank |
| RAG | Q21 | 向量相似不一定正确 | 举反例 |
| Agent | Q12 | 数据对账怎么做 | 独立oracle、手算 |
| Agent | Q26 | 如何验证答案质量 | 开发集、保留集、通过率 |
| 工程 | Q28 | 权限控制 | 表级、字段级、数据范围 |
| 工程 | Q30 | 错误恢复 | checkpoint、重试、降级 |

**完整准备文档：**
创建 `面试32题答案.md`，每题准备：
1. 3句话标准答案
2. 深入解释（如果追问）
3. 实际案例（项目中的例子）
4. 可演示的代码

---

### 5.2 现场编码准备

#### 📚 常见编码题型

**类型1：修改查询条件**

```
面试官："能不能加一个地区过滤？"

步骤：
1. 找到QuerySpec定义（catalog.py）
2. 添加region维度
3. 运行测试验证
4. 演示查询

时间限制：5-10分钟
```

**练习脚本：**
```python
# 练习1：添加维度过滤
# 当前：query_spec.py只支持channel过滤
# 任务：添加region_code过滤
# 要改的文件：
# - backend/src/aiyykf/query/query_spec.py
# - backend/src/aiyykf/query/catalog.py
# - backend/tests/test_query_spec.py

# 自己计时练习，直到能在10分钟内完成
```

---

**类型2：修复Bug**

```
面试官："这个查询结果不对，能找出问题吗？"

示例Bug：
# 查询"2月M01"应该返回600，实际返回650

调试步骤：
1. 看日志，找到生成的SQL
2. 手动运行SQL，验证结果
3. 对比oracle，找出差异
4. 定位代码问题（可能是时间范围、过滤条件）
5. 修改代码
6. 运行测试验证

时间限制：10-15分钟
```

**练习脚本：**
```python
# 练习2：调试失败的测试
# tests/test_query.py::test_m01_february FAILED
# 
# 任务：
# 1. 运行pytest -v找到失败的测试
# 2. 看报错信息
# 3. 定位问题
# 4. 修复
# 5. 验证通过

# 故意制造3个bug练习：
# Bug1: 时间范围错误（左闭右开写反了）
# Bug2: 过滤条件遗漏（忘了status='paid'）
# Bug3: 金额单位错误（分和元搞混）
```

---

### 5.3 项目演示脚本

#### 🎬 5分钟演示脚本（完整版）

```
═══════════════════════════════════════════════
       5分钟项目演示脚本（背熟！）
═══════════════════════════════════════════════

【准备工作】
- 打开浏览器到localhost:8010
- 打开VSCode到项目根目录
- 准备好3个演示案例的输入

───────────────────────────────────────────────
0:00-0:30 | 开场介绍
───────────────────────────────────────────────

"大家好，我是XXX。今天展示我的AI数据助手项目。

这个项目解决什么问题？
→ 业务人员不懂SQL，取数要依赖IT部门，周期长

我的解决方案？
→ 用自然语言查数据，1秒钟出结果

技术栈：
→ Python + FastAPI + LangGraph + Qdrant
→ 两个Agent：ChatBI经营分析 + 制度查询"

───────────────────────────────────────────────
0:30-2:30 | ChatBI演示
───────────────────────────────────────────────

【切换到浏览器 - 智能取数页面】

"先看第一个Agent：智能取数

【输入】：2月的支付金额是多少？
【点击发送】

大家看，1秒钟出结果：
→ 600元
→ 有订单明细
→ 有数据来源

【点击'查看技术细节'】

这里可以看到：
→ 自动生成的SQL（但业务人员不需要看）
→ 数据对账：与人工答案一致

【输入】：线上和线下各是多少？
【发送】

看，它能理解追问：
→ 线上：400元
→ 线下：200元

这不是固定脚本，是Agent根据上下文动态决策。"

───────────────────────────────────────────────
2:30-4:00 | RAG演示
───────────────────────────────────────────────

【切换到知识问答页面】

"第二个Agent：制度查询

【输入】：请假流程是什么？
【发送】

系统做了什么？
→ 检索9类制度文档（向量数据库Qdrant）
→ 用了4种检索策略：BM25、向量、融合、重排
→ 返回带引用的答案

【点击引用链接】

能跳转到原文段落：
→ 文档名：人事管理制度 v1
→ 章节：第3.2条请假流程
→ 生效日期：2026-01-01

如果规则有变更，系统会提示：
【输入】：听说规则改了？

→ 会对比v1和v2的差异"

───────────────────────────────────────────────
4:00-4:45 | 技术亮点
───────────────────────────────────────────────

"核心技术亮点：

1. Agent不是固定脚本
   → 根据观察动态选择工具
   → LangGraph状态机实现

2. QuerySpec保证SQL安全
   → 不接受任意SQL
   → 参数化查询
   → 有权限控制

3. 独立oracle验证
   → 不用生成器算expected
   → 手算黄金答案
   → 40+36题，85%通过率

4. RAG四种检索策略
   → BM25词汇匹配
   → 向量语义相似
   → RRF融合
   → Rerank精排"

───────────────────────────────────────────────
4:45-5:00 | 本人贡献
───────────────────────────────────────────────

"我的核心工作：

1. 业务设计
   → 21个指标口径（M01-M21）
   → QuerySpec结构设计

2. 技术实现
   → 能读懂所有代码
   → 能现场修改和调试
   → 手算过RRF、诊断过漏召回

3. 测试验证
   → 设计了30+测试用例
   → 手算了6个月的黄金答案
   → 能现场跑测试

代码有AI辅助，但逻辑都是我设计的。
面试官如果想看我的代码能力，
我可以现场改一个功能。"

═══════════════════════════════════════════════
```

---

#### 🎥 录制演示视频

**拍摄清单：**
1. 5分钟完整演示（主视频）
2. 技术细节补充（5-10个短片）
   - LangGraph状态图演示
   - SQL安全校验演示
   - 数据对账过程
   - RAG检索对比（4种策略）
   - 现场修改代码
3. 失败案例讲解
   - bad-cases.md中的3个案例

**工具：**
- OBS Studio（免费录屏）
- 剪映（剪辑）
- B站上传（私人链接）

---

## 📝 最终学习进度检查清单

### Week 2 完成标准
- [ ] 能独立写Python数据处理脚本
- [ ] 理解Token、Prompt、Function Calling
- [ ] 成功调用过Claude/OpenAI API
- [ ] 能解释大模型工作原理（给非技术人员）

### Week 4 完成标准
- [ ] 理解RAG完整流程（画出流程图）
- [ ] 能实现文档切块（3种策略）
- [ ] 理解Embedding和相似度计算
- [ ] 成功使用Qdrant存储和检索向量
- [ ] 理解4种检索策略的区别（能举例说明）

### Week 6 完成标准
- [ ] 理解Agent的ReAct循环
- [ ] 能用LangGraph构建简单Agent
- [ ] 理解状态图、节点、边的概念
- [ ] 设计过3个以上的工具函数
- [ ] 能解释为什么用LangGraph（面试题Q01）

### Week 8 完成标准
- [ ] 能用FastAPI写API接口
- [ ] 能写单元测试和集成测试
- [ ] pytest能跑通所有测试
- [ ] 理解依赖注入和异步处理
- [ ] 能调试失败的测试用例

### Week 10 完成标准（求职Ready）
- [ ] 能流畅演示5分钟Demo（不看稿）
- [ ] 能回答32题中的20+题
- [ ] 能在10分钟内现场修改代码
- [ ] 录制了演示视频（上传B站/YouTube）
- [ ] 准备好GitHub仓库（README完善）
- [ ] 简历已更新（突出AI应用开发经验）

---

## 🎯 总结

**学习路径图：**
```
Week 1-2: Python + 大模型基础
    ↓
Week 3-4: RAG核心技术
    ↓
Week 5-6: Agent开发
    ↓
Week 7-8: 工程化
    ↓
Week 9-10: 面试准备
    ↓
  求职Ready！
```

**关键成功因素：**
1. ✅ 每周复盘，确认掌握程度
2. ✅ 边做边学，不要只看不做
3. ✅ 重视调试能力（比写代码更重要）
4. ✅ 面试准备早开始（Week 8就要准备）
5. ✅ 录视频、写文档（证明你的学习过程）

**您现在有了：**
- 完整的学习路线图
- 每个概念的图解和视频资源
- 实战练习代码
- 面试准备策略

准备开始执行了吗？

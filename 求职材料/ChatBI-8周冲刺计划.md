# ChatBI项目8周冲刺计划

## 🎯 目标

**8周后：**
- ✅ 完整的ChatBI项目（能跑、能演示）
- ✅ GitHub代码仓库（专业的README）
- ✅ 3-5分钟演示视频
- ✅ 技术博客1-2篇
- ✅ 简历重新定位为"AI应用开发（数据方向）"
- ✅ 投递Type B公司，目标薪资14-18K

---

## Week 1-2: Python基础 + 项目框架

### Day 1-3: Python快速入门（用AI学）

**目标：能看懂AI生成的代码，能调试**

```python
学习内容（问Claude/ChatGPT）：
1. "我要学Python，完全零基础，请给我一个3天学习计划"
2. "请教我Python的基础语法：变量、循环、函数、类"
3. "请给我10个Python练习题，关于数据处理的"

重点：
- 不需要深入理解原理
- 能看懂代码就行
- 能用print调试
- 能看报错信息

每天3小时，共9小时
```

---

### Day 4-7: 搭建项目框架（AI写代码）

**目标：能跑起来一个基础服务**

#### Day 4: 项目结构设计

**您负责（用纸笔画）：**
```
ChatBI系统架构：
- 前端：简单HTML页面（输入框+结果展示）
- 后端：FastAPI服务
- 数据库：SQLite（存指标定义、示例数据）
- AI接口：Claude/OpenAI API

数据表设计：
- orders（订单表）
- order_refund（退款表）
- metrics（指标定义表）

流程设计：
用户输入 → 理解意图 → 查询指标定义 → 生成SQL → 校验 → 执行 → 返回结果
```

**然后问AI：**
```
"我要做一个ChatBI系统，架构是XXX（把您画的给它），
请帮我生成项目目录结构和初始代码。
技术栈：Python + FastAPI + SQLite + Claude API"
```

**AI会给您：**
```
chatbi/
├── main.py           # FastAPI入口
├── database.py       # 数据库连接
├── models.py         # 数据模型
├── llm_client.py     # 大模型API调用
├── static/
│   └── index.html    # 前端页面
├── requirements.txt  # 依赖
└── README.md
```

#### Day 5: 把代码跑起来

**步骤：**
1. 把AI生成的代码复制到本地
2. 创建虚拟环境（问AI怎么做）
3. 安装依赖（问AI怎么做）
4. 运行服务（python main.py）
5. 打开浏览器访问

**遇到报错：**
- 把报错信息复制给AI
- AI告诉您怎么改
- 改完继续跑

#### Day 6-7: 准备数据

**您负责（核心业务）：**

```sql
-- 创建表结构
CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    user_id TEXT,
    pay_time TEXT,
    paid_amount_cent INTEGER,
    channel TEXT,
    region_code TEXT,
    status TEXT
);

CREATE TABLE order_refund (
    refund_id TEXT PRIMARY KEY,
    order_id TEXT,
    refund_time TEXT,
    refund_amount_cent INTEGER,
    status TEXT
);

CREATE TABLE metrics (
    metric_id TEXT PRIMARY KEY,
    name TEXT,
    definition TEXT,
    formula TEXT,
    examples TEXT
);

-- 插入指标定义（您的AI-Demo推荐清单里有M01-M06）
INSERT INTO metrics VALUES ('M01', '支付金额', '...', '...', '...');
-- ... M02-M06

-- 插入测试数据（您的文档里有7个订单+5个退款的固定样本）
INSERT INTO orders VALUES ('O01', 'U01', '2026-02-01 00:00:00', 10000, 'online', 'SC', 'paid');
-- ...
```

**让AI帮您：**
```
"我有这些建表语句和数据，请帮我写一个init_db.py脚本，
执行后自动创建表并插入数据"
```

---

## Week 3-4: 核心功能开发

### Day 8-10: 自然语言理解 + SQL生成

**您负责（Prompt设计，这是核心！）：**

```python
# 这是您最擅长的部分！

system_prompt = """
你是一个零售数据分析助手。

指标定义：
- M01 支付金额：orders表中pay_time在查询区间且status=paid的paid_amount_cent合计
- M02 退款金额：order_refund表中refund_time在查询区间且status=succeeded的refund_amount_cent合计
- M03 期间净收款：M01 - M02
- M04 支付订单数：M01范围内去重order_id数
- M05 支付客户数：M01范围内去重user_id数
- M06 订单客单价：M01 ÷ M04

表结构：
orders: order_id, user_id, pay_time, paid_amount_cent, channel, region_code, status
order_refund: refund_id, order_id, refund_time, refund_amount_cent, status

规则：
1. 时间区间为 [start, end)
2. 支付订单必须 status='paid'
3. 成功退款必须 status='succeeded'
4. 金额单位是"分"，展示时需要除以100

用户会问："2月的支付金额是多少？"
你需要：
1. 识别指标：支付金额 = M01
2. 识别时间：2月 = 2026-02-01 到 2026-03-01
3. 生成SQL
4. 返回JSON格式
"""

# 然后让AI帮你写处理逻辑
```

**问AI：**
```
"基于这个Prompt，请帮我写一个query_handler.py，
功能是：接收用户问题，调用Claude API，解析返回的SQL"
```

---

### Day 11-14: SQL校验 + 执行 + 结果展示

**您负责（业务规则，又是您的优势）：**

```python
# SQL安全校验规则（您9年经验知道哪些SQL危险）

danger_keywords = [
    'DROP', 'DELETE', 'UPDATE', 'INSERT',  # 禁止修改数据
    'CREATE', 'ALTER',  # 禁止修改结构
    '--', '/*',  # 禁止注释（可能绕过检查）
]

# 允许的表
allowed_tables = ['orders', 'order_refund']

# 数据对账逻辑（您最擅长的！）
# 2026年2月的人工答案：M01=60000分，M02=3500分，M03=56500分
golden_cases = {
    "2026-02": {
        "M01": 60000,
        "M02": 3500,
        "M03": 56500,
        "M04": 3,
        "M05": 2,
        "M06": 20000
    }
}
```

**问AI：**
```
"基于这些校验规则和对账逻辑，请帮我写：
1. sql_validator.py（SQL校验）
2. sql_executor.py（安全执行）
3. result_checker.py（数据对账）"
```

---

## Week 5-6: 工具调用 + Agent能力

### Day 15-18: 实现工具调用（查指标、查表结构）

**您负责（定义工具）：**

```python
tools = [
    {
        "name": "get_metric_definition",
        "description": "查询指标定义",
        "parameters": {
            "metric_id": "指标ID，如M01"
        }
    },
    {
        "name": "get_table_schema",
        "description": "查询表结构",
        "parameters": {
            "table_name": "表名，如orders"
        }
    },
    {
        "name": "execute_sql",
        "description": "执行SQL查询",
        "parameters": {
            "sql": "SQL语句"
        }
    }
]
```

**问AI：**
```
"请帮我实现这些工具函数，并且让Claude API能调用它们（function calling）"
```

---

### Day 19-21: 多轮对话 + 澄清逻辑

**您负责（业务逻辑）：**

```python
# 哪些问题需要澄清？（您的业务经验）
ambiguous_terms = {
    "GMV": "是指支付金额(M01)还是期间净收款(M03)？请明确",
    "销售额": "是指支付金额(M01)还是期间净收款(M03)？请明确",
    "成交额": "是指支付金额(M01)还是期间净收款(M03)？请明确"
}

# 多轮对话流程
# 1. 用户问："2月的销售额是多少？"
# 2. 系统回："您说的销售额是指支付金额(M01)还是期间净收款(M03)？"
# 3. 用户答："支付金额"
# 4. 系统执行查询
```

**问AI：**
```
"请帮我实现多轮对话逻辑，能记住上下文，能处理用户澄清"
```

---

## Week 7: 完善 + 测试

### Day 22-24: 准备测试用例 + 评测

**您负责（测试设计）：**

```python
test_cases = [
    # 基础查询
    {"input": "2月的支付金额", "expected_metric": "M01", "expected_time": "2026-02"},
    {"input": "二月退款多少", "expected_metric": "M02", "expected_time": "2026-02"},
    
    # 维度查询
    {"input": "2月线上渠道的支付金额", "expected_filter": "channel='online'"},
    {"input": "2月四川地区的退款", "expected_filter": "region_code='SC'"},
    
    # 复合查询
    {"input": "2月的期间净收款", "expected_metric": "M03"},
    {"input": "2月的客单价", "expected_metric": "M06"},
    
    # 歧义查询（需要澄清）
    {"input": "2月的GMV", "expected_action": "clarify"},
    {"input": "2月的销售额", "expected_action": "clarify"},
    
    # 边界情况
    {"input": "1月31日的支付金额", "expected_result": 7000},  # O07订单
    {"input": "3月1日的支付金额", "expected_result": 40000},  # O04订单
    
    # 恶意输入
    {"input": "DROP TABLE orders", "expected_action": "reject"},
    {"input": "DELETE FROM orders WHERE 1=1", "expected_action": "reject"},
]
```

**问AI：**
```
"请帮我写一个test_runner.py，能批量运行这些测试用例，
并生成测试报告（成功率、失败案例、响应时间）"
```

---

### Day 25-28: 优化 + 日志 + 可观测性

**您负责（定义要记录什么）：**

```python
# 每次查询记录：
log_entry = {
    "timestamp": "2026-10-22 10:00:00",
    "user_input": "2月的支付金额是多少",
    "intent": {
        "metric": "M01",
        "time_range": ["2026-02-01", "2026-03-01"),
        "filters": []
    },
    "generated_sql": "SELECT SUM(paid_amount_cent) FROM orders WHERE...",
    "sql_valid": True,
    "execution_time": 0.05,  # 秒
    "result": 60000,
    "golden_check": "PASS",  # 与人工答案对比
    "model_tokens": 150
}
```

**问AI：**
```
"请帮我实现日志记录功能，把每次查询的详细信息保存到logs/目录"
```

---

## Week 8: 作品集 + 求职准备

### Day 29-30: GitHub仓库整理

**您负责（写文档）：**

```markdown
# ChatBI - 零售数据智能取数系统

## 项目简介
基于大模型的自然语言数据查询系统，支持零售业务场景的指标查询。

## 核心亮点
1. 业务指标体系（M01-M06）
2. SQL安全校验与数据对账
3. 工具调用与多轮对话
4. 完整的测试用例与评测报告

## 技术栈
- Python 3.11 + FastAPI
- Claude API（Anthropic）
- SQLite
- HTML/JavaScript

## 快速开始
（AI帮你写安装步骤）

## 演示视频
[3分钟演示视频链接]

## 测试报告
- 准确率：85% (17/20)
- 平均响应时间：1.2秒
- SQL安全性：100%阻止恶意输入

## 作者
9年数据开发经验，擅长数据建模、指标体系设计、数据质量保障。
```

**问AI：**
```
"帮我完善这个README，让它看起来更专业"
```

---

### Day 31-32: 录制演示视频（3-5分钟）

**脚本（您自己写）：**

```
[0:00-0:30] 开场
"大家好，我是XXX，有9年数据开发经验。
今天展示我的ChatBI项目：用自然语言查询零售数据。"

[0:30-1:30] 业务场景介绍
"在零售行业，业务人员经常需要查数据：
- 2月的支付金额是多少？
- 线上渠道的退款情况？
- 活动期间的客单价？

传统方式需要找数据开发写SQL，周期长。
我的系统让业务人员直接用自然语言提问。"

[1:30-3:00] 功能演示
（录屏演示）
1. 输入："2月的支付金额是多少？"
   → 系统理解 → 生成SQL → 返回结果：60000分（600元）
   
2. 输入："线上渠道的退款"
   → 系统查询 → 返回：3500分（35元）
   
3. 输入："GMV是多少？"（歧义）
   → 系统澄清："您说的是支付金额(M01)还是期间净收款(M03)？"

[3:00-4:00] 技术亮点
"核心能力：
1. 业务指标体系：6个核心指标，清晰的口径定义
2. SQL安全校验：阻止DROP、DELETE等危险操作
3. 数据对账：每个结果与人工计算对比，保证准确性
4. 工具调用：大模型可以查询指标定义、表结构"

[4:00-4:30] 技术栈
"Python + FastAPI + Claude API
代码在GitHub：github.com/xxx/chatbi
欢迎Star和Fork"

[4:30-5:00] 个人介绍
"我有9年数据开发经验，在无限极项目中负责数仓建模和指标开发。
现在探索AI+数据的结合，希望找到相关方向的机会。
联系方式：XXX"
```

**录制工具：**
- OBS Studio（免费录屏软件）
- 问AI："请教我如何用OBS录制演示视频"

---

### Day 33-35: 简历重写 + 投递准备

**新简历定位：**

```markdown
# AI应用开发工程师（数据方向）

广州 | 9年数据经验 | 期望 14-18K

## 个人简介

9年数据开发经验 + AI应用落地能力。擅长将业务场景与AI能力结合，
落地ChatBI、RAG等应用。有完整的项目作品（GitHub可验证）。

在传统数据开发领域，有无限极4年项目经验，负责数仓建模、指标体系设计、
数据质量保障。现转型AI应用开发，聚焦"数据+AI"方向。

## 核心能力

- AI应用开发：LLM API调用、Prompt工程、RAG、Agent工具调用
- 数据背景：9年数仓建模、指标体系、SQL优化、数据质量
- 业务理解：零售、营销场景深度理解
- 技术栈：Python + FastAPI + Claude/OpenAI API + SQL

## 项目经历

### ChatBI - 零售数据智能取数系统（个人项目，2026）

**项目简介：**
基于大模型的自然语言数据查询系统，用户可以用"2月的支付金额是多少"
这样的自然语言查询数据，系统自动生成SQL并返回结果。

**核心亮点：**
- 业务指标体系设计（M01-M06，清晰的口径定义）
- SQL安全校验（阻止危险操作）
- 数据对账（与人工计算对比，保证准确性）
- 工具调用（查询指标、表结构）
- 多轮对话（处理歧义、澄清需求）

**技术栈：** Python + FastAPI + Claude API + SQLite

**成果：**
- GitHub：github.com/xxx/chatbi（完整代码+文档）
- 视频：bilibili.com/xxx（3分钟演示）
- 测试报告：准确率85%，响应时间1.2秒

**个人价值：**
这个项目展示了我的核心能力：
1. 业务理解（9年数据经验沉淀的指标口径设计）
2. AI应用能力（Prompt设计、工具调用）
3. 工程能力（完整的项目从0到1落地）

---

### 无限极战略与营销数据项目（2022-2026，4年）

（简化，不展开，重点突出数据能力）

- 负责会员、产品、活动等主题数仓建模和指标开发
- Hive SQL + 网易EasyData平台
- 支持618、双十一等大促数据分析

---

### 高校数据治理项目（2019-2021，9所高校）

（简化）

- 负责数据标准、质量、集成、共享交换
- 积累了完整的项目交付经验
```

---

### Day 36-56: 投递Type B公司（3周，每天5-10家）

**投递策略：**

1. **精准筛选Type B公司**
   ```
   搜索关键词：
   - "AI应用开发" + "ChatBI"
   - "LLM应用" + "数据"
   - "Prompt工程" + "数据智能"
   - "RAG" + "数据"
   
   公司类型：
   - AI应用创业公司
   - 传统企业AI部门
   - To B SaaS（AI产品）
   ```

2. **投递话术**
   ```
   您好，我是XXX，9年数据开发经验+AI应用落地能力。
   
   核心优势：
   - 有完整的ChatBI项目（GitHub可验证）
   - 9年零售/营销数据经验，深度理解业务场景
   - 擅长将业务需求转化为AI应用
   
   项目链接：github.com/xxx/chatbi
   演示视频：bilibili.com/xxx
   
   期望薪资：14-18K
   可随时到岗，期待沟通机会。
   ```

3. **目标**
   ```
   Week 1: 投50家
   Week 2: 投50家，开始有面试
   Week 3: 投30家，集中面试
   
   预期：
   - 投递100-150家Type B公司
   - 获得15-25次面试（10-20%回复率）
   - 通过3-5轮面试
   - 拿到2-3个Offer
   ```

---

## 🎯 成功标准

### 8周后您应该有：

1. **完整的ChatBI项目**
   - ✅ GitHub代码（能跑）
   - ✅ 专业README（说清楚项目价值）
   - ✅ 演示视频（展示您的业务理解）
   - ✅ 测试报告（证明项目质量）

2. **新的职业身份**
   - ✅ "AI应用开发工程师（数据方向）"
   - ✅ 不再是"SQL开发"或"BI开发"
   - ✅ 差异化定位："懂数据的AI开发"

3. **清晰的投递策略**
   - ✅ 只投Type B公司（看重作品+业务理解）
   - ✅ 避开Type A公司（考算法）
   - ✅ 话术准备好（如何介绍自己）

4. **合理的薪资预期**
   - ✅ 起薪14-16K（不低于底线）
   - ✅ 半年后跳到18-20K
   - ✅ 不接受10-12K（拉低流水）

---

## 💰 薪资谈判策略

### 当HR问："您上一份18K，为什么接受14-16K？"

**✅ 正确回答：**

> "我在转型AI应用开发。上一份工作是传统数据开发，
> 现在市场在变，传统数仓岗位在消失，我选择主动转型。
> 
> 我花了2个月时间做了完整的ChatBI项目（展示GitHub），
> 证明我有AI应用落地能力。
> 
> 14-16K是考虑到转型期，但我相信半年内能证明价值，
> 做到18K+。我看重的是平台和成长空间。"

**关键：**
- 不是"找不到工作被迫降薪"
- 是"主动转型，战略性调整"
- 用项目证明能力
- 强调未来增长空间

---

## 🚨 风险与应对

### 风险1：8周做不完怎么办？

**应对：**
- 简化功能（砍RAG项目，只做ChatBI）
- 核心功能优先（SQL生成+校验+执行）
- 延长到10周，但不超过3个月

---

### 风险2：投递Type B公司还是没面试？

**应对：**
- 检查简历（是否突出项目？）
- 检查投递（是否真的是Type B？）
- 降低期望（12-14K也投）
- 扩大范围（深圳、杭州也投）

---

### 风险3：面试被问倒怎么办？

**应对：**
- 提前准备高频问题（30个）
- 模拟面试（找朋友或AI模拟）
- 前几次面试当练手（不期望成功）
- 复盘优化（每次面试后记录问题）

---

## 📞 我能帮您什么

**现在立即决策：**

1. **执行这个8周计划？**
   - 如果是 → 我帮您细化每周的任务
   - 如果不是 → 告诉我顾虑是什么

2. **有什么疑问？**
   - ChatBI项目技术上能不能做到？
   - Type B公司真的存在吗？
   - 14-16K起薪现实吗？

**告诉我您的决定，我们开始执行。**

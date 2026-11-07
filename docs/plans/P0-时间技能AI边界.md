# P0补充文档 - 时间估算、前置技能、AI辅助边界

## 📅 1. 时间估算与规划

### 整体时间线（8-10周）

```
起始日期：2026年10月22日
MVP完成：2026年12月17日（8周）
完整版：2026年12月31日（10周）
```

**关键假设：**
- 全职投入（每周6天 × 6小时 = 36小时/周）
- 用AI辅助开发加速（代码生成节省50%时间）
- MVP优先（前端可降级，保留集可分批）

---

### 详细里程碑时间表（压缩版）

| 里程碑 | 任务编号 | 任务内容 | 预计工作量 | 累计周数 | 关键产出 |
|--------|---------|---------|-----------|---------|---------|
| **M0 最小可运行** | T01 | 环境检查与技术栈锁定 | 1天 | Week 1 | requirements.txt冻结 |
| | T02 | 共享契约与授权 | 2天 | Week 1 | contracts.py, auth.py |
| **M1 数据与业务准备** | T03 | 作业调度与数据库 | 2天 | Week 1 | SQLite schema, job系统 |
| | T04 | 真实Agent循环 | 2天 | Week 2 | LangGraph基础框架 |
| **M2 取数功能** | T05 | M01-M21指标与QuerySpec | 3天 | Week 2-3 | catalog.py, 21个指标 |
| | T06 | 取数工具与SQL生成 | 2天 | Week 3 | query_agent工具 |
| | T07 | 取数业务验收 | 2天 | Week 3 | 开发集20题通过 |
| | T08 | 分析与渲染 | 2天 | Week 4 | 图表、对比逻辑 |
| **M3 知识功能** | T09 | 九类制度资料 | 1天 | Week 4 | 9类PDF文档 |
| | T10 | 检索pipeline | 3天 | Week 4-5 | Qdrant, BM25, E0-E3 |
| | T11 | 引用与知识图谱 | 2天 | Week 5 | citations.py, kg.py |
| | T12 | 知识业务验收 | 2天 | Week 5 | 开发集20题通过 |
| **M4 完整界面** | T13 | 前端基础与登录 | 2天 | Week 6 | React框架, 登录 |
| | T14 | 业务工作台 | 3天 | Week 6 | 两个工作台页面 |
| | T15 | 管理后台 | 3天 | Week 7 | 六个后台页面 |
| | T16 | UI人工验收 | 1天 | Week 7 | 截图对比报告 |
| **M5 质量保证** | T17 | 保留集评测 | 2天 | Week 8 | 40+36题评测 |
| | T18 | 生产就绪 | 1天 | Week 8 | 部署文档 |
| | T19 | 权限与恢复测试 | 1天 | Week 9 | 权限回归测试 |
| | T20 | 最终报告 | 3天 | Week 9-10 | 四份报告 |

**总计：8-10周**

---

### 每周工作量假设

**全职投入：** 每周6天 × 6小时/天 = 36小时/周  
**兼职投入：** 每周5天 × 3小时/天 = 15小时/周

**计划基于：** 全职投入（36小时/周）

如果是兼职投入，时间需要 × 2.4，约**36-40周**

---

### 关键时间节点

```
Week 2 结束：
✓ 能跑通第一个Agent循环（Hello World级别）

Week 5 结束：
✓ ChatBI能回答简单问题（"2月销售额"）
✓ 开发集20题通过率 >70%

Week 8 结束：
✓ 知识Agent能查制度（"请假流程"）
✓ 能展示引用来源

Week 11 结束：
✓ 前端两个工作台可用
✓ 能给别人演示

Week 14 结束：
✓ 保留集通过85%/80%
✓ 所有报告完成
✓ 可以开始投递简历
```

---

### 风险时间缓冲

**常见延期原因：**
1. T05（指标设计）：可能花5-7天而不是5天
2. T10（检索pipeline）：Qdrant配置问题可能+2-3天
3. T14-T15（前端）：如果不熟悉React可能+1周
4. T17（保留集）：通过率不达标需要迭代，可能+1周

**应对策略：**
- 每周五复盘进度
- 如果落后2天，周末补1天
- 如果落后超过1周，考虑砍功能（如前端降级）

---

## 🎓 2. 前置技能清单

### 必须掌握（开始前）

**Python基础（3-5天学习时间）**
- [ ] 变量、数据类型（str, int, list, dict）
- [ ] 函数定义与调用
- [ ] 类与对象（基础面向对象）
- [ ] 异常处理（try/except/finally）
- [ ] 文件读写
- [ ] 模块导入（import）

**学习资源：**
- 廖雪峰Python教程：https://www.liaoxuefeng.com/wiki/1016959663602400
- 前5章即可，每天2小时，3-5天完成

**自测题：**
```python
# 能独立完成这个函数吗？
def calculate_total(orders):
    """计算订单总金额"""
    total = 0
    for order in orders:
        if order.get('status') == 'paid':
            total += order['amount']
    return total

# 能看懂这个类吗？
class Order:
    def __init__(self, order_id, amount):
        self.order_id = order_id
        self.amount = amount
    
    def to_dict(self):
        return {'order_id': self.order_id, 'amount': self.amount}
```

如果能看懂并独立写出类似代码，Python基础就够了。

---

**SQL基础（2天学习时间）**
- [ ] SELECT 查询
- [ ] WHERE 筛选
- [ ] JOIN 关联
- [ ] GROUP BY 聚合
- [ ] 能读懂 SUM、COUNT、AVG

**学习资源：**
- SQL教程网：https://www.sqltutorial.org/
- 或 W3Schools SQL：https://www.w3schools.com/sql/

**自测题：**
```sql
-- 能看懂这个查询吗？
SELECT 
    DATE(pay_time) as date,
    SUM(paid_amount_cent) / 100 as amount
FROM orders
WHERE status = 'paid'
    AND pay_time >= '2026-02-01'
    AND pay_time < '2026-03-01'
GROUP BY DATE(pay_time)
ORDER BY date;
```

不要求能手写复杂SQL，但要能看懂上面这种查询。

---

**Git基础（1天学习时间）**
- [ ] git init（初始化仓库）
- [ ] git add（添加文件）
- [ ] git commit（提交）
- [ ] git push（推送到GitHub）
- [ ] git status（查看状态）

**学习资源：**
- Git简明指南：https://www.runoob.com/git/git-tutorial.html
- 前10个命令即可

---

**命令行基础（1天学习时间）**
- [ ] cd（切换目录）
- [ ] ls / dir（列出文件）
- [ ] mkdir（创建目录）
- [ ] python xxx.py（运行Python脚本）
- [ ] pip install（安装依赖）

**Windows用户：** 用Git Bash，不要用cmd
**Mac/Linux用户：** 用Terminal

---

### 可以零基础（边做边学）

**FastAPI（T02开始学，2-3天）**
- 不需要提前学
- T02任务会引导你搭建第一个API
- 跟着官方教程前3章边做边学

**LangGraph（T04开始学，3-4天）**
- 不需要提前学
- 这是相对新的框架，大部分人都是零基础
- T04任务会从Hello World开始

**Pydantic（T02开始学，1-2天）**
- 不需要提前学
- 用来定义数据模型，边用边学

**Qdrant（T10开始学，2天）**
- 不需要提前学
- 向量数据库，按官方文档快速入门即可

**React（T13开始学，3-5天）**
- 如果完全不会前端，建议提前看1-2天官方教程
- 或者直接用AI生成前端代码（降级方案）

---

### 学习时间总预算

**提前学习（开始项目前）：**
- Python基础：3-5天
- SQL基础：2天
- Git基础：1天
- 命令行：1天
**总计：7-9天**

**边做边学（项目中）：**
- FastAPI：2-3天
- LangGraph：3-4天
- Pydantic：1-2天
- Qdrant：2天
- React：3-5天
**总计：11-16天（分散在15周中）**

---

### 学习检查清单

**第1周开始前：**
- [ ] 能用Python写一个读CSV的脚本
- [ ] 能看懂基本的SQL查询
- [ ] 能用Git提交代码到GitHub
- [ ] 能在命令行运行 python xxx.py

**如果上面有不会的，先花1周学习，再开始项目**

---

## 🤖 3. AI辅助开发边界

### 核心原则

**AI是助手，不是替身**
- ✅ AI帮你写代码，你要能读懂、能改、能调试
- ❌ AI写完直接复制，自己看不懂也不管

**能力证明标准**
- ✅ 能在面试时现场修改代码
- ✅ 能解释为什么这么设计
- ✅ 能回答"如果要改XX功能，应该改哪个文件"
- ❌ 只能说"这是AI生成的，我不太清楚"

---

### 必须本人设计（不能全交给AI）

#### 1. 业务逻辑设计

**示例：M01-M21指标定义**

❌ **错误做法：**
```
提示词："帮我设计零售业的指标体系"
→ AI生成一堆指标
→ 直接复制
```

✅ **正确做法：**
```
本人：
1. 根据业务场景，列出核心指标清单
   - 支付金额、退款金额、期间净收款...（写在纸上）
   
2. 定义每个指标的口径
   - M01：orders表中pay_time在区间且status=paid的paid_amount_cent合计
   - 时间语义：[start, end)
   - 单位：分（整数）
   
3. 设计指标之间的关系
   - M03 = M01 - M02（期间净收款 = 支付 - 退款）
   
AI：
- 帮我生成 catalog.py 的代码框架
- 把我的指标定义转成Pydantic模型

本人验证：
- 检查生成的代码是否正确表达了我的业务逻辑
- 运行测试，验证计算结果
```

**面试时能回答：**
"M01的口径是我根据业务场景定义的，代码是AI帮我生成的，但逻辑是我设计的。比如为什么时间是左闭右开？因为避免重复统计..."

---

#### 2. 架构决策

**示例：为什么用LangGraph不是自己写循环？**

❌ **错误做法：**
```
"听说LangGraph好，就用了"
```

✅ **正确做法：**
```
本人思考：
1. Agent需要什么能力？
   - 根据结果决定下一步（条件分支）
   - 工具调用失败能重试
   - 超过预算能中断
   - 能恢复中断的会话

2. 自己写循环 vs 用框架？
   - 自己写：灵活但要处理很多边界情况
   - LangGraph：内置checkpoint、工具管理、状态机
   
3. 决策：用LangGraph
   - 理由：checkpoint对恢复很重要
   - 工具调用管理成熟
   - 社区活跃，遇到问题好解决

AI：
- 帮我生成LangGraph的基础框架
- 把我设计的状态机转成代码
```

**面试时能回答：**
"我选择LangGraph是因为需要checkpoint来恢复会话，如果自己写循环，这部分要花很多时间。LangGraph的状态机机制也很适合Agent的条件分支逻辑..."

---

#### 3. 测试用例设计

**示例：QuerySpec测试用例**

❌ **错误做法：**
```
"AI帮我生成100个测试用例"
→ 复制粘贴
```

✅ **正确做法：**
```
本人设计：
1. 正常情况（Happy Path）
   - 单指标查询："2月M01"
   - 多指标查询："2月M01和M02"
   - 带维度查询："2月M01按渠道"

2. 边界情况
   - 跨月查询："1月31日到3月1日"
   - 空结果："不存在的地区"
   - 时点指标不能sum："库存总额"（错误）

3. 异常情况
   - 不存在的指标："M99"
   - 不兼容的维度："M01按库存地"（语义不通）
   - 超过行数限制

AI：
- 帮我生成pytest的测试框架
- 把我的测试场景转成代码

本人验证：
- 运行测试，检查是否覆盖了我想要的场景
- 补充AI遗漏的边界情况
```

**面试时能回答：**
"我设计了30个测试用例，覆盖正常、边界、异常三类场景。比如这个'时点指标不能sum'的测试，是我加的，因为AI生成的测试没考虑到语义约束..."

---

### 可以AI生成（但要能读懂和修改）

#### 1. 框架代码

**示例：FastAPI路由、Pydantic模型**

✅ **可以AI生成：**
```python
# 提示词："生成一个FastAPI路由，接收QueryRequest，返回QueryResponse"

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()

class QueryRequest(BaseModel):
    question: str
    user_id: str

class QueryResponse(BaseModel):
    status: str
    answer: str

@router.post("/query")
async def query(req: QueryRequest):
    # TODO: 实现查询逻辑
    return QueryResponse(status="ok", answer="test")
```

**但要做到：**
- ✅ 能读懂每一行代码
- ✅ 知道 BaseModel 是干什么的
- ✅ 能自己加一个字段（如 session_id）
- ✅ 能改返回结构

---

#### 2. 工具函数

**示例：日期解析、格式化**

✅ **可以AI生成：**
```python
# 提示词："写一个函数，把'昨天'转成日期范围"

def parse_relative_date(text: str, reference_time: datetime):
    if text == "昨天":
        date = reference_time.date() - timedelta(days=1)
        return date, date + timedelta(days=1)
    # ...
```

**但要做到：**
- ✅ 测试一下，验证正确性
- ✅ 如果有bug，能自己改
- ✅ 能解释为什么返回两个日期（左闭右开）

---

#### 3. 前端组件

**示例：React对话界面**

✅ **可以AI生成：**
```jsx
// 提示词："生成一个聊天界面组件，左侧消息列表，底部输入框"

function ChatInterface() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  
  const sendMessage = () => {
    // ...
  };
  
  return (
    <div className="chat-container">
      <div className="messages">
        {messages.map(msg => <MessageBubble {...msg} />)}
      </div>
      <input value={input} onChange={e => setInput(e.target.value)} />
    </div>
  );
}
```

**但要做到：**
- ✅ 知道怎么调整样式（改className）
- ✅ 知道怎么加一个按钮
- ✅ 前端报错时能看懂浏览器console

---

### AI辅助的记录方式

**每个任务完成后记录：**

```markdown
## T05任务实施记录

### 本人设计
- M01-M21指标口径定义（手写在 design-notes/metrics.md）
- QuerySpec字段结构设计（支持矩阵）
- 时点语义约束规则（库存不能sum）

### AI生成
- backend/src/aiyykf/query/catalog.py（框架）
- backend/src/aiyykf/query/query_spec.py（模型类）
- backend/tests/test_catalog.py（测试框架）

### 本人修改
1. catalog.py L128-145：添加时点语义校验
   - 原因：AI生成的代码没有考虑库存不能跨天求和
   - 修改：增加 if metric.grain == "时点" and operation == "sum": raise
   
2. query_spec.py L67-72：修改时间范围验证
   - 原因：AI生成的代码没有处理"昨天"这种相对时间
   - 修改：增加 relative_time 字段和解析逻辑
   
3. test_catalog.py：补充了5个边界测试
   - AI遗漏的场景：跨月查询、不兼容维度
   
### 实施证据
- Git commit: abc123f "实现M01-M21指标与QuerySpec"
- 测试通过截图：reports/t05-tests.png
- 手算oracle：tests/fixtures/golden_m01_m06.json
```

---

### 面试时的回答模板

**Q: "这个项目是你自己写的还是AI帮你写的？"**

A: "我用AI辅助开发，但核心的业务逻辑、架构设计、测试用例都是我设计的。

比如21个指标的口径定义，这是我根据零售业务场景设计的，AI只是帮我把定义转成代码。

再比如为什么用LangGraph，这是我做的架构决策，因为需要checkpoint来恢复会话。

代码层面，框架代码我会让AI生成，但我能读懂每一行，也能自己修改。比如这里（展示代码），AI生成时没考虑时点语义，我加了这个校验（指出具体代码行）。

面试官如果想看我的代码能力，我可以现场改一个功能。"

---

**Q: "你能现场改代码吗？"**

A: "可以。您想让我改什么功能？

（假设面试官说：加一个地区过滤）

好的，我打开 query_spec.py（操作电脑）

这里是维度定义（指出代码），我加一个 region 字段...

然后在 catalog.py 里注册这个维度...

运行测试（pytest test_query_spec.py）...

通过了。重启服务验证一下...（演示查询）

可以了，现在能按地区过滤了。"

**关键：** 证明你能独立操作，不是依赖AI

---

## ✅ P0补充检查清单

完成以下检查，确认P0补充到位：

### 1. 时间估算
- [ ] 每个任务有预计工作量
- [ ] 每个里程碑有累计周数
- [ ] 总时间在15-17周之间
- [ ] 有每周关键节点说明
- [ ] 有风险缓冲计划

### 2. 前置技能
- [ ] 列出了必须掌握的技能（Python/SQL/Git）
- [ ] 列出了可以边做边学的技能
- [ ] 给出了学习资源链接
- [ ] 有自测题验证
- [ ] 有学习时间预算（7-9天）

### 3. AI辅助边界
- [ ] 明确了必须本人设计的部分
- [ ] 明确了可以AI生成的部分
- [ ] 有每个任务的实施记录模板
- [ ] 有面试回答话术模板
- [ ] 强调"能现场修改代码"的重要性

---

## 📝 使用建议

1. **把这个文档放到项目根目录**
   - 文件名：`P0-时间技能AI边界.md`
   - 与00-实施总计划.md并列

2. **每周复盘时检查**
   - 实际进度 vs 预计进度
   - 落后的原因是什么
   - 需要调整计划吗

3. **面试前重点复习**
   - "AI辅助边界"部分
   - 准备好"现场改代码"的演示

4. **每个任务完成后**
   - 填写"实施记录"
   - 记录本人设计 + AI生成 + 本人修改
   - 保留Git commit和测试截图

---

完成P0补充后，这套实施计划的可执行性将大幅提升！

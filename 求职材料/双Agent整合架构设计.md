# 零售数据智能助手 - 双Agent整合架构设计

## 🎯 整合目标

**产品定位：** 一个统一的零售数据智能助手，包含两个独立的AI Agent
- **Agent 1：智能取数（ChatBI）** - 自然语言查询数据
- **Agent 2：知识问答（RAG）** - 指标制度文档问答

**整合原则：**
- ✅ 一个FastAPI服务，一个端口（8010）
- ✅ 一个前端页面，两个功能入口
- ✅ 共享技术栈（LLM客户端、Agent循环、日志）
- ✅ 独立的Agent实现（不互相调用）
- ✅ 独立的会话管理（各自维护对话历史）

---

## 🏗️ 整合架构

### 系统层次结构

```
┌─────────────────────────────────────────────────────┐
│                    用户界面层                         │
│  /static/index.html - 统一入口，两个Tab切换           │
│  ┌─────────────────┐    ┌──────────────────┐       │
│  │  Tab 1: 智能取数  │    │  Tab 2: 知识问答  │       │
│  │  (ChatBI界面)    │    │  (RAG界面)       │       │
│  └─────────────────┘    └──────────────────┘       │
└─────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────┐
│                  API路由层 (FastAPI)                 │
│  /api/query/*  (取数Agent)                          │
│  /api/knowledge/*  (知识Agent)                       │
└─────────────────────────────────────────────────────┘
                          ↓
┌──────────────────┬──────────────────┬───────────────┐
│   Agent 1        │    Agent 2       │  共享层       │
│   (智能取数)      │   (知识问答)      │  (Shared)     │
├──────────────────┼──────────────────┼───────────────┤
│ query_agent/     │ knowledge_agent/ │ shared/       │
│ - agent.py       │ - agent.py       │ - llm_client  │
│ - tools.py       │ - tools.py       │ - agent_loop  │
│ - prompts.py     │ - prompts.py     │ - trace       │
│ - sql_guard.py   │ - retrieve.py    │ - contracts   │
│ - runner.py      │ - citations.py   │ - metrics     │
└──────────────────┴──────────────────┴───────────────┘
                          ↓
┌─────────────────────────────────────────────────────┐
│                    数据层                            │
│  SQLite数据库 (订单、退款)                            │
│  指标定义 (shared/metrics.json)                      │
│  知识文档 (knowledge_agent/knowledge/*.md)            │
│  日志与轨迹 (artifacts/)                             │
└─────────────────────────────────────────────────────┘
```

---

## 📁 完整的目录结构

```
AIYYKF/demos/
├── .venv/                          # 唯一虚拟环境
├── .env.example                    # 环境变量模板
├── .env                           # 实际配置（不提交Git）
├── .gitignore
├── requirements.txt                # 统一依赖
├── pytest.ini
├── README.md                      # 项目总览
│
├── app/                           # 应用入口层
│   ├── __init__.py
│   ├── main.py                    # FastAPI唯一入口
│   └── static/
│       ├── index.html             # 统一前端页面
│       ├── app.js                 # 前端逻辑
│       └── style.css              # 样式
│
├── shared/                        # 共享层
│   ├── __init__.py
│   ├── contracts.py               # 指标定义与渲染
│   ├── metrics.json               # 指标数据（M01-M06）
│   ├── metrics.md                 # 自动生成的指标文档
│   ├── schema.sql                 # 数据库表结构
│   ├── fixture.sql                # 固定测试数据
│   ├── golden_cases.json          # 黄金测试用例
│   ├── llm_client.py              # LLM API统一封装
│   ├── agent_loop.py              # Agent工具调用循环
│   ├── trace.py                   # 日志与轨迹记录
│   └── tests/
│       ├── __init__.py
│       ├── test_contracts.py
│       ├── test_llm_client.py
│       └── test_agent_loop.py
│
├── agents/                        # Agent层
│   ├── __init__.py
│   │
│   ├── query_agent/               # Agent 1: 智能取数
│   │   ├── __init__.py
│   │   ├── api.py                 # 路由：/api/query/*
│   │   ├── agent.py               # 取数Agent主逻辑
│   │   ├── prompts.py             # Prompt模板
│   │   ├── tools.py               # 工具注册（查指标、查表结构、准备SQL）
│   │   ├── templates.py           # SQL模板生成
│   │   ├── dates.py               # 时间解析
│   │   ├── sql_guard.py           # SQL安全校验
│   │   ├── runner.py              # SQL执行
│   │   ├── data/
│   │   │   ├── schema.md          # 表结构说明
│   │   │   └── reference.sql     # 参考SQL示例
│   │   ├── eval/
│   │   │   ├── dev.jsonl          # 开发集（20题）
│   │   │   └── holdout.jsonl      # 保留集（10题）
│   │   ├── scripts/
│   │   │   ├── __init__.py
│   │   │   ├── init_db.py         # 初始化数据库
│   │   │   ├── check_golden.py    # 验证黄金答案
│   │   │   └── evaluate.py        # 评测脚本
│   │   ├── tests/
│   │   │   ├── __init__.py
│   │   │   ├── conftest.py
│   │   │   ├── test_data.py
│   │   │   ├── test_templates.py
│   │   │   ├── test_sql_guard.py
│   │   │   ├── test_runner.py
│   │   │   ├── test_agent.py
│   │   │   └── test_api.py
│   │   ├── README.md
│   │   ├── demo-script.md         # 演示脚本
│   │   └── bad-cases.md           # 问题记录
│   │
│   └── knowledge_agent/           # Agent 2: 知识问答
│       ├── __init__.py
│       ├── api.py                 # 路由：/api/knowledge/*
│       ├── agent.py               # 知识Agent主逻辑
│       ├── prompts.py             # Prompt模板
│       ├── tools.py               # 工具注册（检索、读原文）
│       ├── ingest.py              # 文档索引构建
│       ├── retrieve.py            # 检索逻辑
│       ├── generate.py            # 回答生成
│       ├── citations.py           # 引用验证
│       ├── knowledge/
│       │   ├── manifest.json      # 文档清单
│       │   ├── policy_marketing_v1.md
│       │   ├── policy_marketing_v2.md
│       │   ├── policy_data_access.md
│       │   ├── policy_conflict_a.md
│       │   └── policy_conflict_b.md
│       ├── eval/
│       │   ├── dev.jsonl          # 开发集（20题）
│       │   ├── holdout.jsonl      # 保留集（10题）
│       │   └── semantic-review.csv
│       ├── scripts/
│       │   ├── __init__.py
│       │   ├── build_index.py     # 构建索引
│       │   └── evaluate.py        # 评测脚本
│       ├── tests/
│       │   ├── __init__.py
│       │   ├── conftest.py
│       │   ├── test_ingest.py
│       │   ├── test_retrieve.py
│       │   ├── test_citations.py
│       │   ├── test_agent.py
│       │   └── test_api.py
│       ├── README.md
│       ├── demo-script.md
│       └── bad-cases.md
│
├── artifacts/                     # 运行时数据（不提交Git）
│   ├── databases/
│   │   ├── golden.db             # 黄金测试数据库
│   │   └── demo.db               # 演示数据库
│   ├── indexes/
│   │   └── knowledge/            # 知识索引
│   ├── logs/
│   │   ├── query_agent/          # 取数日志
│   │   └── knowledge_agent/      # 知识日志
│   └── sessions/                 # 会话数据
│
└── docs/                         # 文档
    ├── architecture.md           # 架构文档
    ├── api.md                   # API文档
    ├── deployment.md            # 部署指南
    └── demo-video-script.md     # 演示视频脚本
```

---

## 🔌 API设计

### 统一入口：app/main.py

```python
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from agents.query_agent.api import router as query_router
from agents.knowledge_agent.api import router as knowledge_router

app = FastAPI(
    title="零售数据智能助手",
    description="ChatBI智能取数 + 知识问答",
    version="1.0.0"
)

# 挂载静态文件
app.mount("/static", StaticFiles(directory="app/static"), name="static")

# 挂载Agent路由
app.include_router(query_router, prefix="/api/query", tags=["智能取数"])
app.include_router(knowledge_router, prefix="/api/knowledge", tags=["知识问答"])

@app.get("/")
async def root():
    return {"message": "零售数据智能助手", "agents": ["query", "knowledge"]}

@app.get("/health")
async def health():
    return {"status": "ok"}
```

---

### Agent 1 API（智能取数）

**agents/query_agent/api.py**

```python
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from .agent import run_query_agent

router = APIRouter()

class QueryRequest(BaseModel):
    question: str
    session_id: str = None
    reference_time: str = "2026-03-15 12:00:00"

class QueryResponse(BaseModel):
    status: str  # completed | needs_clarification | awaiting_confirmation | budget_exceeded | failed
    answer_status: str  # ready | needs_clarification | unsupported | error
    preview_id: str = None
    message: str
    sql: str = None  # 生成的SQL（待确认）
    result: dict = None  # 执行结果
    trace: list = []  # 执行轨迹

@router.post("/ask", response_model=QueryResponse)
async def ask_query(request: QueryRequest):
    """智能取数：自然语言问题 → SQL查询"""
    result = await run_query_agent(
        question=request.question,
        session_id=request.session_id,
        reference_time=request.reference_time
    )
    return result

@router.post("/confirm")
async def confirm_query(preview_id: str, action: str):
    """确认执行SQL或修改"""
    # action: execute | edit | cancel
    pass

@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """获取会话历史"""
    pass
```

---

### Agent 2 API（知识问答）

**agents/knowledge_agent/api.py**

```python
from fastapi import APIRouter
from pydantic import BaseModel
from .agent import run_knowledge_agent

router = APIRouter()

class KnowledgeRequest(BaseModel):
    question: str
    session_id: str = None
    as_of: str = "2026-03-15"
    scope: str = "retail"

class KnowledgeResponse(BaseModel):
    status: str  # answered | needs_clarification | insufficient_evidence | conflict
    answer: str = None
    statements: list = []  # [{text: str, evidence: []}]
    message: str
    trace: list = []

@router.post("/ask", response_model=KnowledgeResponse)
async def ask_knowledge(request: KnowledgeRequest):
    """知识问答：查询指标制度文档"""
    result = await run_knowledge_agent(
        question=request.question,
        session_id=request.session_id,
        as_of=request.as_of,
        scope=request.scope
    )
    return result

@router.get("/documents")
async def list_documents():
    """列出可用文档"""
    pass

@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """获取会话历史"""
    pass
```

---

## 🎨 前端设计

### 统一页面：app/static/index.html

```html
<!DOCTYPE html>
<html>
<head>
    <title>零售数据智能助手</title>
    <meta charset="UTF-8">
    <link rel="stylesheet" href="/static/style.css">
</head>
<body>
    <div class="container">
        <header>
            <h1>🤖 零售数据智能助手</h1>
            <p>基于大模型的数据查询与知识问答</p>
        </header>

        <!-- Tab切换 -->
        <div class="tabs">
            <button class="tab-button active" data-tab="query">
                📊 智能取数
            </button>
            <button class="tab-button" data-tab="knowledge">
                📚 知识问答
            </button>
        </div>

        <!-- Tab 1: 智能取数 -->
        <div id="query-tab" class="tab-content active">
            <div class="chat-container">
                <div id="query-messages" class="messages"></div>
                <div class="input-area">
                    <input type="text" id="query-input" 
                           placeholder="例如：2月的支付金额是多少？">
                    <button onclick="sendQuery()">发送</button>
                </div>
            </div>
            
            <!-- SQL预览与确认区域 -->
            <div id="sql-preview" class="preview-box" style="display:none;">
                <h3>SQL预览</h3>
                <pre id="sql-code"></pre>
                <div class="actions">
                    <button onclick="executeSQL()">执行</button>
                    <button onclick="editSQL()">修改</button>
                    <button onclick="cancelSQL()">取消</button>
                </div>
            </div>
            
            <!-- 结果展示区域 -->
            <div id="query-result" class="result-box" style="display:none;">
                <h3>查询结果</h3>
                <table id="result-table"></table>
            </div>
        </div>

        <!-- Tab 2: 知识问答 -->
        <div id="knowledge-tab" class="tab-content">
            <div class="chat-container">
                <div id="knowledge-messages" class="messages"></div>
                <div class="input-area">
                    <input type="text" id="knowledge-input" 
                           placeholder="例如：M01支付金额的定义是什么？">
                    <button onclick="sendKnowledge()">发送</button>
                </div>
            </div>
            
            <!-- 引用展示 -->
            <div id="citations" class="citations-box">
                <!-- 引用来源 -->
            </div>
        </div>

        <!-- 执行轨迹（两个Tab共享） -->
        <div class="trace-panel">
            <button onclick="toggleTrace()">📝 查看执行轨迹</button>
            <div id="trace-content" style="display:none;">
                <pre id="trace-log"></pre>
            </div>
        </div>
    </div>

    <script src="/static/app.js"></script>
</body>
</html>
```

---

### 前端逻辑：app/static/app.js

```javascript
// Tab切换
function switchTab(tabName) {
    // 隐藏所有tab
    document.querySelectorAll('.tab-content').forEach(tab => {
        tab.classList.remove('active');
    });
    document.querySelectorAll('.tab-button').forEach(btn => {
        btn.classList.remove('active');
    });
    
    // 显示目标tab
    document.getElementById(`${tabName}-tab`).classList.add('active');
    document.querySelector(`[data-tab="${tabName}"]`).classList.add('active');
}

// 智能取数
async function sendQuery() {
    const input = document.getElementById('query-input');
    const question = input.value.trim();
    if (!question) return;
    
    // 显示用户消息
    appendMessage('query-messages', 'user', question);
    input.value = '';
    
    try {
        const response = await fetch('/api/query/ask', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                question: question,
                session_id: getSessionId('query')
            })
        });
        
        const data = await response.json();
        handleQueryResponse(data);
    } catch (error) {
        appendMessage('query-messages', 'error', '请求失败：' + error.message);
    }
}

function handleQueryResponse(data) {
    // 显示执行轨迹
    updateTrace(data.trace);
    
    if (data.status === 'awaiting_confirmation') {
        // 显示SQL预览，等待确认
        showSQLPreview(data.sql, data.preview_id);
        appendMessage('query-messages', 'assistant', data.message);
    } else if (data.status === 'completed') {
        // 显示结果
        showResult(data.result);
        appendMessage('query-messages', 'assistant', '查询完成');
    } else if (data.status === 'needs_clarification') {
        // 需要澄清
        appendMessage('query-messages', 'assistant', data.message);
    }
}

// 知识问答
async function sendKnowledge() {
    const input = document.getElementById('knowledge-input');
    const question = input.value.trim();
    if (!question) return;
    
    appendMessage('knowledge-messages', 'user', question);
    input.value = '';
    
    try {
        const response = await fetch('/api/knowledge/ask', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                question: question,
                session_id: getSessionId('knowledge')
            })
        });
        
        const data = await response.json();
        handleKnowledgeResponse(data);
    } catch (error) {
        appendMessage('knowledge-messages', 'error', '请求失败：' + error.message);
    }
}

function handleKnowledgeResponse(data) {
    updateTrace(data.trace);
    
    if (data.status === 'answered') {
        // 显示答案和引用
        appendMessage('knowledge-messages', 'assistant', data.answer);
        showCitations(data.statements);
    } else if (data.status === 'needs_clarification') {
        appendMessage('knowledge-messages', 'assistant', data.message);
    } else if (data.status === 'insufficient_evidence') {
        appendMessage('knowledge-messages', 'assistant', '抱歉，我的知识库中没有找到相关信息。');
    }
}

// 工具函数
function appendMessage(containerId, role, content) {
    const container = document.getElementById(containerId);
    const messageDiv = document.createElement('div');
    messageDiv.className = `message ${role}`;
    messageDiv.textContent = content;
    container.appendChild(messageDiv);
    container.scrollTop = container.scrollHeight;
}

function getSessionId(agentType) {
    const key = `session_${agentType}`;
    let sessionId = localStorage.getItem(key);
    if (!sessionId) {
        sessionId = `${agentType}_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
        localStorage.setItem(key, sessionId);
    }
    return sessionId;
}

// 初始化
document.addEventListener('DOMContentLoaded', () => {
    // Tab切换事件
    document.querySelectorAll('.tab-button').forEach(btn => {
        btn.addEventListener('click', () => {
            switchTab(btn.dataset.tab);
        });
    });
    
    // 回车发送
    document.getElementById('query-input').addEventListener('keypress', (e) => {
        if (e.key === 'Enter') sendQuery();
    });
    document.getElementById('knowledge-input').addEventListener('keypress', (e) => {
        if (e.key === 'Enter') sendKnowledge();
    });
});
```

---

## 🔄 共享层设计

### shared/llm_client.py（LLM统一封装）

```python
"""统一的LLM API客户端"""
import os
import httpx
from typing import Dict, List, Optional

class LLMClient:
    def __init__(self, provider: str = "anthropic"):
        self.provider = provider
        self.api_key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("OPENAI_API_KEY")
        self.base_url = self._get_base_url()
        
    def _get_base_url(self) -> str:
        if self.provider == "anthropic":
            return "https://api.anthropic.com/v1"
        elif self.provider == "openai":
            return "https://api.openai.com/v1"
        
    async def chat(
        self,
        messages: List[Dict],
        system: str = None,
        tools: List[Dict] = None,
        max_tokens: int = 2000,
        temperature: float = 0.0
    ) -> Dict:
        """统一的聊天接口"""
        if not self.api_key:
            return {"error": "model_unavailable", "message": "No API key"}
        
        # 根据provider调用不同的API
        if self.provider == "anthropic":
            return await self._call_anthropic(messages, system, tools, max_tokens, temperature)
        elif self.provider == "openai":
            return await self._call_openai(messages, system, tools, max_tokens, temperature)
    
    async def _call_anthropic(self, messages, system, tools, max_tokens, temperature):
        """调用Anthropic API"""
        # 实现细节...
        pass
    
    async def _call_openai(self, messages, system, tools, max_tokens, temperature):
        """调用OpenAI API"""
        # 实现细节...
        pass
```

---

### shared/agent_loop.py（Agent工具调用循环）

```python
"""通用的Agent工具调用循环"""
from typing import Dict, List, Callable
from .llm_client import LLMClient
from .trace import Tracer

async def run_agent_loop(
    question: str,
    system_prompt: str,
    tools: Dict[str, Callable],  # 工具名称 -> 工具函数
    tool_schemas: List[Dict],     # 工具的JSON Schema
    llm_client: LLMClient,
    max_iterations: int = 6,
    max_tool_calls: int = 6,
    timeout_seconds: int = 60,
    tracer: Tracer = None
) -> Dict:
    """
    通用的Agent循环
    
    Returns:
        {
            "status": "completed" | "needs_clarification" | "budget_exceeded" | "failed",
            "messages": [...],  # 对话历史
            "tool_calls": [...],  # 工具调用记录
            "final_result": {...}  # 最终结果（如果有）
        }
    """
    messages = [{"role": "user", "content": question}]
    tool_call_count = 0
    iteration_count = 0
    
    while iteration_count < max_iterations:
        iteration_count += 1
        
        # 调用LLM
        response = await llm_client.chat(
            messages=messages,
            system=system_prompt,
            tools=tool_schemas
        )
        
        if response.get("error"):
            return {"status": "failed", "error": response["error"]}
        
        # 检查是否有工具调用
        if not response.get("tool_calls"):
            # 没有工具调用，返回最终回答
            return {
                "status": "completed",
                "messages": messages,
                "final_result": response
            }
        
        # 执行工具调用
        for tool_call in response["tool_calls"]:
            tool_call_count += 1
            if tool_call_count > max_tool_calls:
                return {"status": "budget_exceeded"}
            
            tool_name = tool_call["name"]
            tool_args = tool_call["arguments"]
            
            # 执行工具
            if tool_name in tools:
                tool_result = await tools[tool_name](**tool_args)
                
                # 记录轨迹
                if tracer:
                    tracer.log_tool_call(tool_name, tool_args, tool_result)
                
                # 将结果添加到消息
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": str(tool_result)
                })
            else:
                # 未知工具
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": f"Error: Unknown tool {tool_name}"
                })
    
    return {"status": "budget_exceeded"}
```

---

### shared/trace.py（日志与轨迹）

```python
"""统一的日志和轨迹记录"""
import json
from datetime import datetime
from pathlib import Path

class Tracer:
    def __init__(self, agent_id: str, session_id: str, log_dir: Path):
        self.agent_id = agent_id
        self.session_id = session_id
        self.log_dir = log_dir
        self.events = []
        
    def log_tool_call(self, tool_name: str, args: dict, result: dict):
        """记录工具调用"""
        self.events.append({
            "timestamp": datetime.now().isoformat(),
            "type": "tool_call",
            "tool": tool_name,
            "args": self._sanitize(args),
            "result": self._sanitize(result)
        })
    
    def log_model_request(self, messages: list, response: dict):
        """记录模型请求"""
        self.events.append({
            "timestamp": datetime.now().isoformat(),
            "type": "model_request",
            "messages": len(messages),
            "response": self._sanitize(response)
        })
    
    def _sanitize(self, data: dict) -> dict:
        """脱敏处理"""
        # 移除敏感信息
        return data
    
    def save(self):
        """保存日志"""
        log_file = self.log_dir / f"{self.agent_id}_{self.session_id}.jsonl"
        with open(log_file, 'a') as f:
            for event in self.events:
                f.write(json.dumps(event, ensure_ascii=False) + '\n')
```

---

## 🔀 会话管理

### 独立的会话管理

**两个Agent各自维护会话：**

```python
# 会话存储结构
sessions = {
    "query_agent": {
        "session_123": {
            "messages": [...],  # 对话历史
            "context": {...},   # 上下文信息
            "created_at": "...",
            "updated_at": "..."
        }
    },
    "knowledge_agent": {
        "session_456": {
            "messages": [...],
            "context": {...},
            "created_at": "...",
            "updated_at": "..."
        }
    }
}
```

**规则：**
- ✅ 每个Agent独立管理自己的会话
- ✅ 会话ID在前端生成并持久化（localStorage）
- ✅ 后端只负责存储和检索
- ❌ 两个Agent不共享会话
- ❌ 不实现跨Agent的对话传递

---

## 🧪 测试策略

### 分层测试

```
┌─────────────────────────────────────┐
│  集成测试 (E2E)                      │
│  - 完整用户流程                      │
│  - API端到端测试                     │
└─────────────────────────────────────┘
                ↓
┌─────────────────────────────────────┐
│  Agent测试                           │
│  - query_agent/tests/test_agent.py  │
│  - knowledge_agent/tests/test_agent.py│
└─────────────────────────────────────┘
                ↓
┌─────────────────────────────────────┐
│  工具测试                            │
│  - SQL生成、校验、执行               │
│  - 文档检索、引用验证                │
└─────────────────────────────────────┘
                ↓
┌─────────────────────────────────────┐
│  共享层测试                          │
│  - test_llm_client.py               │
│  - test_agent_loop.py               │
│  - test_contracts.py                │
└─────────────────────────────────────┘
```

---

## 📦 部署与启动

### 启动命令（唯一）

```bash
# 从demos根目录启动
cd AIYYKF/demos
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

### 访问地址

- 主页：http://127.0.0.1:8010/
- 智能取数API：http://127.0.0.1:8010/api/query/*
- 知识问答API：http://127.0.0.1:8010/api/knowledge/*
- API文档：http://127.0.0.1:8010/docs

---

## 🎬 演示流程

### Demo视频结构（5-7分钟）

**Part 1: 产品介绍（0:00-0:30）**
- 什么是零售数据智能助手
- 两个核心功能

**Part 2: 智能取数演示（0:30-3:00）**
- 简单查询："2月的支付金额"
- 维度查询："线上渠道的退款"
- 复合查询："2月的期间净收款"
- 歧义处理："GMV是多少"
- SQL预览与确认
- 数据对账展示

**Part 3: 知识问答演示（3:00-5:00）**
- 指标定义查询："M01的定义"
- 制度查询："活动复盘流程"
- 版本查询："v2的变更内容"
- 引用溯源展示
- 冲突检测

**Part 4: 技术亮点（5:00-6:30）**
- 业务指标体系
- SQL安全校验
- 数据对账机制
- 引用验证
- 工具调用与Agent能力

**Part 5: 个人介绍（6:30-7:00）**
- 9年数据经验
- AI+数据结合探索
- GitHub链接
- 联系方式

---

## ✅ 整合验收标准

### 功能验收

- [ ] 一个服务、一个端口、能正常启动
- [ ] 前端页面两个Tab能正常切换
- [ ] 智能取数功能完整（SQL生成→预览→执行→结果）
- [ ] 知识问答功能完整（检索→生成→引用）
- [ ] 两个Agent独立工作，互不干扰
- [ ] 会话管理正常（各自维护对话历史）
- [ ] 日志和轨迹正常记录

### 技术验收

- [ ] 共享层（llm_client、agent_loop）被两个Agent正常使用
- [ ] 测试全部通过（shared/tests、两个agent/tests）
- [ ] 代码结构清晰，模块边界明确
- [ ] 文档完整（README、API文档、演示脚本）

### 演示验收

- [ ] 能在5-7分钟内演示完整功能
- [ ] GitHub代码规范、README清晰
- [ ] 演示视频质量合格
- [ ] 能回答技术细节问题

---

## 📝 下一步行动

### 立即执行（本周）

1. **创建项目结构**
   - 按照上述目录结构创建所有文件夹
   - 创建所有 `__init__.py`
   - 创建 `.gitignore`、`requirements.txt`、`pytest.ini`

2. **搭建共享层框架**
   - `shared/contracts.py`（指标定义）
   - `shared/llm_client.py`（空实现，先mock）
   - `shared/agent_loop.py`（空实现，先mock）

3. **搭建应用层框架**
   - `app/main.py`（基础路由）
   - `app/static/index.html`（基础页面）
   - 能启动，能访问主页

4. **验证整合架构**
   - 能启动服务
   - 能访问两个API路由（返回mock数据）
   - 前端能切换Tab

**目标：Week 1结束，整合框架搭建完成**

---

需要我帮您细化某个部分吗？

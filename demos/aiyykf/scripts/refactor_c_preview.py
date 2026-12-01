"""Isolated UI acceptance preview. Offline test-double model, real controlled SQLite queries."""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
from pathlib import Path

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.core.dependencies import get_model_gateway
from aiyykf.core.settings import Settings
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.main import create_app
from fastapi import Request


class OfflineAcceptanceGateway(ModelGateway):
    def __init__(self):
        super().__init__(api_key=None)
        self._test_double = True
        self.called = False

    def respond(self, messages, tool_schemas=None, **kwargs):
        if not self.called:
            self.called = True
            question = next((str(m.get("content")) for m in reversed(messages) if m.get("role") == "user"), "")
            mid = "M03" if "净收" in question else "M02" if "退款" in question else "M01"
            month = "01" if re.search(r"(?<!\d)1月", question) else "02"
            spec = {"metric_ids": [mid], "period": {"start": f"2026-{month}-01", "end": "2026-02-01" if month == "01" else "2026-03-01"},
                    "group_by": ["channel"] if "渠道" in question else []}
            return ModelReply(content=None, model="offline-acceptance", tool_calls=[{"id": "query", "type": "function",
                "function": {"name": "query_metrics", "arguments": json.dumps(spec)}}])
        return ModelReply(content="已按当前统计口径查询，结果如下。", model="offline-acceptance")


class OfflineKnowledgeGateway(ModelGateway):
    """Only select verbatim strings already present in the numbered extraction context."""
    def __init__(self):
        super().__init__(api_key=None)
        self._test_double = True

    @property
    def is_stub(self):
        return False

    def respond(self, messages, tool_schemas=None, **kwargs):
        prompt = str(messages[-1].get("content", ""))
        if '"steps"' not in prompt or "制度片段" not in prompt:
            return ModelReply(content=None, error="offline extractive preview", model="offline-knowledge")
        materials, steps = [], []
        for index, text in re.findall(r"^\[(\d+)\] (.*)$", prompt, re.MULTILINE):
            if "医疗机构出具的证明或挂号/缴费凭证" in text:
                materials.append({"text": "医疗机构出具的证明或挂号/缴费凭证", "citation": int(index)})
            if "请假应在开始前提交申请单" in text:
                steps.append({"text": "请假应在开始前提交申请单", "citation": int(index)})
        return ModelReply(content=json.dumps({"steps": steps[:1], "materials": materials[:1]}, ensure_ascii=False), model="offline-knowledge")


def preview_gateway(request: Request):
    return OfflineKnowledgeGateway() if request.url.path.startswith("/api/knowledge") else OfflineAcceptanceGateway()


def factory():
    root = Path(os.environ["AIYYKF_PREVIEW_ROOT"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    dataset = root / "retail-demo-v1" / "business.sqlite"
    empty = os.environ.get('AIYYKF_PREVIEW_EMPTY') == '1'
    if not empty and not dataset.exists():
        generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), dataset.parent)
    app = create_app(replace(Settings.for_test(root, dependencies_ready=True),legacy_engineering_http=False))
    app.state.knowledge_local_only = True
    if not empty and not getattr(app.state, 'business_db_path', None):
        app.state.business_db_path = dataset
        app.state.dataset_id = "retail-demo-v1"
    conn = app.state.account_store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='demo' AND capabilities NOT LIKE '%export_analysis%'")
    conn.commit()
    app.dependency_overrides[get_model_gateway] = preview_gateway
    return app

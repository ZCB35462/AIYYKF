"""Structured procedure extraction: 办理步骤 + 材料清单, grounded in retrieval.

Same contract as the rest of AIYYKF: the model proposes, the program validates.
The model only ever sees numbered retrieved snippets and must answer in strict
JSON with citation indices; anything unparseable or out-of-range is dropped,
and the plain extractive answer is always returned alongside as the grounding
fallback. A stub gateway never pretends to extract.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..agents.model_gateway import ModelGateway
from ..core.contracts import RequestContext
from ..knowledge.answer import answer_policy_question
from ..knowledge.embeddings import EmbeddingProvider

_STUB_NOTE = (
    "未配置真实模型密钥：仅返回制度检索引用与摘录式回答，不做结构化抽取。"
    "可在管理后台「连接与密钥」配置模型服务后重试。"
)


def _parse_json_object(text: str) -> dict[str, Any] | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _validated_items(
    raw: Any, retrieved: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "").strip()
        citation = entry.get("citation")
        if isinstance(citation, str) and citation.strip().isdigit():
            citation = int(citation.strip())
        if not text or not isinstance(citation, int):
            continue
        if citation < 1 or citation > len(retrieved):
            continue
        chunk = retrieved[citation - 1]
        items.append(
            {
                "text": text,
                "citation": citation,
                "doc_id": chunk.get("doc_id"),
                "chunk_id": chunk.get("chunk_id"),
            }
        )
    return items


def _build_prompt(question: str, retrieved: list[dict[str, Any]]) -> str:
    lines = [
        "你是制度办理助手。根据下列编号制度片段，抽取「办理步骤」与「所需材料」。",
        "只输出一个 JSON 对象，格式：",
        '{"steps": [{"text": "步骤描述", "citation": <片段编号>}], '
        '"materials": [{"text": "材料名称", "citation": <片段编号>}]}',
        "规则：只能使用片段内信息；无相关内容给空数组；不得输出 JSON 以外的文字。",
        "",
        "制度片段：",
    ]
    for i, chunk in enumerate(retrieved, start=1):
        snippet = str(chunk.get("snippet") or "").replace("\n", " ")[:200]
        lines.append(f"[{i}] {chunk.get('doc_id')} {chunk.get('chunk_id')}: {snippet}")
    lines.append("")
    lines.append(f"用户问题：{question}")
    return "\n".join(lines)


def extract_procedure(
    question: str,
    corpus_dir: Path | str,
    ctx: RequestContext | None = None,
    *,
    gateway: ModelGateway | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    vector_store: Any | None = None,
    k: int = 5,
) -> dict[str, Any]:
    """Retrieve once, then let a real model structure steps/materials.

    Returns a dict with mode in {structured, stub, fallback_text, no_procedure},
    steps/materials (citation-validated), the retrieval citations, and the
    plain extractive answer as grounding.
    """
    base = answer_policy_question(
        question,
        corpus_dir,
        ctx,
        k=k,
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )
    citations = base["citations"]
    retrieved = base["retrieved"]

    payload: dict[str, Any] = {
        "mode": "structured",
        "steps": [],
        "materials": [],
        "citations": citations,
        "retrieved": retrieved,
        "answer": base["answer"],
        "used_stub_model": False,
    }

    if gateway is None or gateway.is_stub:
        payload["mode"] = "stub"
        payload["used_stub_model"] = True
        payload["note"] = _STUB_NOTE
        return payload

    if base.get("mode") == "no_answer":
        # D-03 gate already refused in the retrieval layer — do not let the
        # model dress weakly-related hits up as steps/materials.
        payload["mode"] = "no_answer"
        return payload

    if not retrieved:
        payload["mode"] = "no_retrieval"
        return payload

    reply = gateway.respond(
        [{"role": "user", "content": _build_prompt(question, retrieved)}]
    )
    if reply.error or not reply.content:
        payload["mode"] = "fallback_text"
        return payload

    parsed = _parse_json_object(reply.content)
    if parsed is None:
        payload["mode"] = "fallback_text"
        return payload

    steps = _validated_items(parsed.get("steps"), retrieved)
    materials = _validated_items(parsed.get("materials"), retrieved)
    if not steps and not materials:
        payload["mode"] = "no_procedure"
        return payload

    payload["steps"] = steps
    payload["materials"] = materials
    return payload

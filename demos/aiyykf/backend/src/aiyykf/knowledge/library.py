"""Authorized, effective document versions and canonical full-text sections."""

from __future__ import annotations

import re
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from .corpus import allowed_documents, load_corpus
from .pipeline import _app_corpus_dir
from .splitters import parse_headings
from .versions import resolve_applicable, version_identity

_UNPUBLISHED = {"retired", "withdrawn", "draft", "candidate", "废止", "已废止", "草稿"}


def consultation_date(as_of: date | None = None) -> date:
    return as_of or datetime.now(ZoneInfo("Asia/Shanghai")).date()


def effective_documents(app, identity, as_of: date | None = None):
    when = consultation_date(as_of)
    docs = allowed_documents(SimpleNamespace(identity=identity), load_corpus(_app_corpus_dir(app)))
    return when, [v.doc for v in resolve_applicable(docs, when) if v.doc.status not in _UNPUBLISHED]


def document_card(doc):
    owner = re.search(r"责任部门[：:]\s*([^\s（(，。；\n]+)", doc.body)
    return {"doc_id": doc.doc_id, "version_id": version_identity(doc), "title": doc.title,
            "version": doc.version, "effective_range": doc.effective_range, "category": doc.category,
            "status": doc.status, "content_hash": doc.content_hash,
            "owner_dept": owner.group(1) if owner else None}


def full_document(doc):
    headings = parse_headings(doc.body)
    sections = []
    if not headings or headings[0].start > 0:
        end = headings[0].start if headings else len(doc.body)
        sections.append({"id": "section-0", "title": doc.title, "start": 0, "text": doc.body[:end]})
    for index, heading in enumerate(headings):
        end = headings[index+1].start if index+1 < len(headings) else len(doc.body)
        sections.append({"id": f"section-{index+1}", "title": heading.title, "start": heading.start,
                         "text": doc.body[heading.start:end]})
    return {**document_card(doc), "body": doc.body, "sections": sections,
            "transition_rule": doc.transition_rule}

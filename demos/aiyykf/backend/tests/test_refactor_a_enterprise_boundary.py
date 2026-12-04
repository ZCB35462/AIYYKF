from types import SimpleNamespace

import pytest

from aiyykf.analysis.enterprise_assistant import answer
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


def context(scopes):
    return RequestContext(identity=Identity(user_id="east", capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset(scopes), doc_scopes=frozenset({"employee"})),
        release_id=None, trace_id="boundary", budget=Budget())


@pytest.mark.parametrize("scopes", [{"CN-EAST"}, {"CN-ALL"}, {"*"}])
@pytest.mark.parametrize("series", [None, "month"])
def test_enterprise_topic_cannot_execute_online(monkeypatch, scopes, series):
    def forbidden(*args, **kwargs):
        pytest.fail("enterprise SQL executed")
    monkeypatch.setattr("aiyykf.analysis.enterprise_assistant.query", forbidden)
    result = answer("", context(scopes), data_request={"subject": "sales_received",
        "metrics": ["received_amount"], "period": {"start": "2026-02-01", "end": "2026-03-01"},
        "series": series})
    assert result.data["error_code"] == "SUBJECT_NOT_ENABLED"
    assert result.data["facts"] is None


def test_empty_scope_still_denied():
    result = answer("", context(set()), data_request={"subject": "sales_received"})
    assert result.data["error_code"] == "UNAUTHORIZED"


def test_combined_keeps_knowledge_when_topic_disabled(monkeypatch):
    from aiyykf.analysis.enterprise_assistant import Route
    monkeypatch.setattr("aiyykf.analysis.enterprise_assistant.classify", lambda *a, **k:
        Route("combined", {"subject": "sales_received", "metrics": ["received_amount"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"}}, {"question": "制度"}, (), 1.0))
    monkeypatch.setattr("aiyykf.analysis.enterprise_assistant._run_knowledge", lambda *a:
        {"status": "answered", "answer": "制度依据", "citations": [{"doc_id": "policy"}]})
    result = answer("制度与回款", context({"CN-EAST"}))
    assert result.status == "partial"
    assert result.knowledge["citations"] == [{"doc_id": "policy"}]


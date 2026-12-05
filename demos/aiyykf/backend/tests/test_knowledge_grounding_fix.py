from aiyykf.analysis.nl_period import human_period, inclusive_end
from aiyykf.core.prompt_assets import prompt_fingerprint
from aiyykf.knowledge.answer import _DISCLAIMER, _version_label, build_grounding_system_prompt


def test_version_label_keeps_one_prefix_for_both_corpus_shapes():
    assert _version_label("v1.4") == "v1.4"
    assert _version_label("vv1.4") == "v1.4"
    assert _version_label("1.4") == "v1.4"
    assert _version_label(None) == ""


def test_disclaimer_is_domain_neutral():
    assert "人事口径" not in _DISCLAIMER
    assert "责任部门" in _DISCLAIMER


def test_grounding_prompt_is_concise_and_bumps_version():
    prompt = build_grounding_system_prompt()
    assert "只保留直接支持结论的摘录" in prompt
    assert "不要逐一解释无关摘录" in prompt
    assert prompt_fingerprint("knowledge.grounding")["version"] == "1.1.0"


def test_human_period_turns_exclusive_end_into_the_visible_inclusive_day():
    period = {"start": "2026-02-01", "end": "2026-03-01"}
    assert inclusive_end(period) == "2026-02-28"
    assert human_period(period) == "2026-02-01 至 2026-02-28（含）"

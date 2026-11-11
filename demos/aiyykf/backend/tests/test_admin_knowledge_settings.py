"""P7-A 切片与上下文配置 API 测试（候选→验证→发布，K03 语义）。

回执约束：GET 结构；PUT 候选不生效；publish 生效；发布失败保上版；
rollback；非法参数 400；非管理员 403；fingerprint 变化。不改检索默认与线上行为。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _client(tmp_path: Path) -> tuple[TestClient, str]:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    csrf = _login(client, "permission_admin", "demo-admin")
    return client, csrf


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _h(csrf: str) -> dict:
    return {"X-CSRF-Token": csrf}


GET = "/api/admin/settings/knowledge"
CH = "/api/admin/settings/knowledge/chunking"
CX = "/api/admin/settings/knowledge/context"


def test_get_knowledge_settings_structure(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.get(GET, headers=_h(csrf))
    assert r.status_code == 200, r.text
    body = r.json()
    ch, cx, ret = body["chunking"], body["context"], body["retrieval"]
    for key in ("active", "candidate", "strategies_available", "metrics"):
        assert key in ch, key
    for key in ("active", "candidate", "layers", "token_budget", "dedupe", "per_doc_cap"):
        assert key in cx, key
    for key in ("active_profile", "fingerprint", "capabilities"):
        assert key in ret, key
    assert ret["capabilities"]["switch"] is True and ret["capabilities"]["publish"] is True
    assert isinstance(ch["metrics"]["chunks"], int)
    assert ch["strategies_available"]
    assert ch["active"]["source"] == "baseline"  # 未发布 = 资产默认（线上行为不变）


def test_candidate_save_does_not_take_effect(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    before = client.get(GET, headers=_h(csrf)).json()
    # 切片候选
    r = client.put(CH, headers=_h(csrf), json={"strategy": before["chunking"]["active"]["config"]["strategy"], "params": {"max_chars": 256}})
    assert r.status_code == 200, r.text
    assert r.json()["effective"] is False
    # 上下文候选
    r2 = client.put(CX, headers=_h(csrf), json={"token_budget": 2000})
    assert r2.status_code == 200 and r2.json()["effective"] is False
    after = client.get(GET, headers=_h(csrf)).json()
    # 候选在，但活动配置一动不动
    assert after["chunking"]["candidate"] is not None
    assert after["context"]["candidate"] is not None
    assert after["chunking"]["active"]["fingerprint"] == before["chunking"]["active"]["fingerprint"]
    assert after["context"]["active"]["fingerprint"] == before["context"]["active"]["fingerprint"]
    assert after["context"]["token_budget"] == before["context"]["token_budget"]


def test_publish_takes_effect(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    before = client.get(GET, headers=_h(csrf)).json()
    strategy = before["chunking"]["active"]["config"]["strategy"]
    r = client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 256}})
    candidate_fp = r.json()["fingerprint"]
    p = client.post(f"{CH}/publish", headers=_h(csrf))
    assert p.status_code == 200, p.text
    after = client.get(GET, headers=_h(csrf)).json()
    assert after["chunking"]["active"]["source"] == "release"
    assert after["chunking"]["active"]["fingerprint"] == candidate_fp
    assert after["chunking"]["active"]["config"]["params"]["max_chars"] == 256
    assert after["chunking"]["metrics"]["max_chars"] == 256  # 生效配置参与指标计算

    r2 = client.put(CX, headers=_h(csrf), json={"token_budget": 2000, "per_doc_cap": 2})
    cx_fp = r2.json()["fingerprint"]
    p2 = client.post(f"{CX}/publish", headers=_h(csrf))
    assert p2.status_code == 200
    after2 = client.get(GET, headers=_h(csrf)).json()
    assert after2["context"]["active"]["fingerprint"] == cx_fp
    assert after2["context"]["token_budget"] == 2000


def test_publish_failure_keeps_previous_release(tmp_path: Path, monkeypatch) -> None:
    client, csrf = _client(tmp_path)
    strategy = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]["config"]["strategy"]
    client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 300}})
    assert client.post(f"{CH}/publish", headers=_h(csrf)).status_code == 200
    good = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]
    # 发布验证失败（候选被污染/门禁失败）→ 活动版本保持上一版
    def _boom(_raw):
        raise ValueError("发布验证失败（测试注入）")

    monkeypatch.setattr(
        "aiyykf.knowledge.chunking_config.validate_chunking_overrides", _boom
    )
    client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 321}})
    bad = client.post(f"{CH}/publish", headers=_h(csrf))
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_CONFIG"
    monkeypatch.undo()
    after = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]
    assert after["fingerprint"] == good["fingerprint"]
    assert after["config"] == good["config"]


def test_rollback_restores_previous(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    strategy = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]["config"]["strategy"]
    client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 300}})
    assert client.post(f"{CH}/publish", headers=_h(csrf)).status_code == 200
    first = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]
    client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 500}})
    assert client.post(f"{CH}/publish", headers=_h(csrf)).status_code == 200
    rb = client.post(f"{CH}/rollback", headers=_h(csrf))
    assert rb.status_code == 200, rb.text
    after = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]
    assert after["fingerprint"] == first["fingerprint"]

    # 上下文同语义
    client.put(CX, headers=_h(csrf), json={"token_budget": 2100})
    client.post(f"{CX}/publish", headers=_h(csrf))
    cx_first = client.get(GET, headers=_h(csrf)).json()["context"]["active"]
    client.put(CX, headers=_h(csrf), json={"token_budget": 2600})
    client.post(f"{CX}/publish", headers=_h(csrf))
    assert client.post(f"{CX}/rollback", headers=_h(csrf)).status_code == 200
    cx_after = client.get(GET, headers=_h(csrf)).json()["context"]
    assert cx_after["active"]["fingerprint"] == cx_first["fingerprint"]
    assert cx_after["token_budget"] == 2100


def test_invalid_params_rejected_400(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r1 = client.put(CH, headers=_h(csrf), json={"strategy": "no-such-strategy"})
    assert r1.status_code == 400 and r1.json()["error"]["code"] == "INVALID_CONFIG"
    r2 = client.put(CH, headers=_h(csrf), json={"strategy": "a", "params": {"max_chars": -1}})
    assert r2.status_code == 400
    r3 = client.put(CH, headers=_h(csrf), json={"strategy": "a", "bogus": 1})
    assert r3.status_code == 400
    r4 = client.put(CX, headers=_h(csrf), json={"token_budget": 5})
    assert r4.status_code == 400
    r5 = client.put(CX, headers=_h(csrf), json={"layers": ["bogus"]})
    assert r5.status_code == 400
    r6 = client.put(CX, headers=_h(csrf), json={"per_doc_cap": 999})
    assert r6.status_code == 400


def test_non_admin_forbidden_403(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.get(GET, headers=_h(csrf))
    assert r.status_code == 403
    r2 = client.put(CH, headers=_h(csrf), json={"strategy": "a"})
    assert r2.status_code == 403


def test_active_params_are_effective_defaults(tmp_path: Path) -> None:
    """L5：baseline 的 params 是生效值（与 splitters/chunking_config 默认一致），
    且 length/heading_path 是展示别名；缺失字段省略而非填 0。"""
    from aiyykf.knowledge.chunking_config import load_chunking_config

    client, csrf = _client(tmp_path)
    body = client.get(GET, headers=_h(csrf)).json()
    params = body["chunking"]["active"]["config"]["params"]
    default = load_chunking_config().default
    assert params["max_chars"] == default.max_chars == params["length"]
    assert params["overlap"] == default.overlap
    assert params["keep_heading_path"] is default.keep_heading_path
    assert params["heading_path"] is default.keep_heading_path
    assert params["enabled"] is default.enabled
    for key, value in params.items():
        assert value != 0 or key == "overlap"  # 不拿 0 冒充缺失（默认 overlap 恰为 0 除外）


def test_published_candidate_params_are_effective(tmp_path: Path) -> None:
    """发布自定义候选后，active.params 反映候选生效值（未给的字段回落默认）。"""
    client, csrf = _client(tmp_path)
    strategy = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]["config"]["strategy"]
    client.put(
        CH,
        headers=_h(csrf),
        json={"strategy": strategy, "params": {"max_chars": 256, "overlap": 10, "keep_heading_path": False}},
    )
    assert client.post(f"{CH}/publish", headers=_h(csrf)).status_code == 200
    params = client.get(GET, headers=_h(csrf)).json()["chunking"]["active"]["config"]["params"]
    assert params["max_chars"] == params["length"] == 256
    assert params["overlap"] == 10
    assert params["keep_heading_path"] is False and params["heading_path"] is False
    assert params["enabled"] is True  # 未覆盖字段：回落默认（不是 0/缺失）


def test_fingerprint_changes_with_config(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    before = client.get(GET, headers=_h(csrf)).json()
    strategy = before["chunking"]["active"]["config"]["strategy"]
    a = client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 256}}).json()["fingerprint"]
    b = client.put(CH, headers=_h(csrf), json={"strategy": strategy, "params": {"max_chars": 257}}).json()["fingerprint"]
    assert a != b  # 指纹随配置变化
    assert a != before["chunking"]["active"]["fingerprint"]
    ca = client.put(CX, headers=_h(csrf), json={"token_budget": 2000}).json()["fingerprint"]
    cb = client.put(CX, headers=_h(csrf), json={"token_budget": 2001}).json()["fingerprint"]
    assert ca != cb
    assert ca != before["context"]["active"]["fingerprint"]

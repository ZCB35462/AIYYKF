"""六段式范式真实探针（交付包 V1.1 落地验证）：

login(ops_east) → POST /api/analysis/ask（归因问题）→ 校验回答含六段标记、
免责句、风险分级、追问 chips 候选；再切 deduction_enabled=off 验证推演块消失。
"""

from __future__ import annotations

import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8765"
MARKERS = ["【结论摘要】", "【数据明细】", "【可视化】", "【推荐追问】"]
DISCLAIMER = "以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认"


class Client:
    def __init__(self) -> None:
        import http.cookiejar

        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(BASE + path, data=data, method=method)
        r.add_header("Content-Type", "application/json")
        if self.csrf:
            r.add_header("X-CSRF-Token", self.csrf)
        try:
            resp = self.opener.open(r, timeout=180)
            return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def login(self) -> None:
        st, d = self.req("POST", "/api/auth/login", {"username": "ops_east", "password": "demo-ops-east"})
        assert st == 200, f"login failed: {st} {d}"
        self.csrf = d.get("csrf_token") or d.get("user", {}).get("csrf_token") or ""
        assert self.csrf, f"no csrf in login response keys={list(d)}"


def check(answer: str, expect_deduction: bool) -> list[str]:
    problems = []
    for m in MARKERS:
        if m not in answer:
            problems.append(f"缺标记 {m}")
    has_deduce = "【业务推演" in answer
    if expect_deduction:
        if not has_deduce:
            problems.append("缺推演块")
        elif DISCLAIMER not in answer:
            problems.append("推演块缺固定免责句")
        if "🔴" not in answer and "🟡" not in answer and "🟢" not in answer:
            problems.append("无风险分级标记")
    else:
        if has_deduce:
            problems.append("开关关闭仍输出推演块")
    if "一定会" in answer or "肯定会" in answer or "必将" in answer:
        problems.append("出现绝对化表述")
    return problems


def main() -> int:
    c = Client()
    c.login()
    q = "2月期间净收款为什么下降？主要差在哪个渠道？"
    print(f"Q: {q}", flush=True)
    st, d = c.req("POST", "/api/analysis/ask", {"question": q, "history": []})
    assert st == 200, f"ask failed: {st} {d}"
    ans = d.get("answer") or ""
    stub = d.get("used_stub_model")
    print(f"state={d.get('state')} stub={stub} tools={len(d.get('tool_summaries') or [])}")
    print("-" * 60)
    print(ans[:1200])
    print("-" * 60)
    problems = check(ans, expect_deduction=True)
    print("ON_CHECK:", "PASS" if not problems else problems)

    # 关闭业务推演 → 再问一题，验证推演块整块消失
    st, pref = c.req("GET", "/api/preferences")
    rev = pref.get("revision", 0)
    st, _ = c.req("POST", "/api/preferences", {"key": "deduction_enabled", "value": "off", "expected_revision": rev})
    assert st == 200, f"set pref failed: {st}"
    q2 = "2月支付成功金额是多少？和1月比怎么样？"
    print(f"\nQ(off): {q2}", flush=True)
    st, d2 = c.req("POST", "/api/analysis/ask", {"question": q2, "history": []})
    assert st == 200, f"ask2 failed: {st} {d2}"
    ans2 = d2.get("answer") or ""
    print(ans2[:800])
    print("-" * 60)
    problems2 = check(ans2, expect_deduction=False)
    print("OFF_CHECK:", "PASS" if not problems2 else problems2)

    # 恢复开启
    st, pref = c.req("GET", "/api/preferences")
    c.req("POST", "/api/preferences", {"key": "deduction_enabled", "value": "on", "expected_revision": pref.get("revision", 0)})
    print("preference restored to on")

    ok = not problems and not problems2
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

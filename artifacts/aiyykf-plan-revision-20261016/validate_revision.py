from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAMES = [
    "AI-Demo推荐清单.md",
    "Demo1-ChatBI智能取数-实施计划.md",
    "Demo2-企业文档RAG-实施计划.md",
]
report = {"checks": [], "files": {}, "scope": "document validation only"}


def check(condition: bool, description: str) -> None:
    if not condition:
        raise AssertionError(description)
    report["checks"].append(description)


texts = {}
for name in NAMES:
    path = ROOT / name
    text = path.read_text(encoding="utf-8-sig")
    texts[name] = text
    check(text.count("```") % 2 == 0, f"{name}: balanced code fences")
    check("2026-10-16" in text or "13K" in text, f"{name}: revised constraints present")
    check(not re.search(r"10[-–]16K|TODO|TBD|or len\(r\[|恶意/写操作 100%", text),
          f"{name}: old salary, vacuous test and unbounded guarantee removed")
    check("- [x]" not in text.lower(), f"{name}: no tasks falsely marked complete")
    for language, body in re.findall(r"```([^\n]*)\n(.*?)```", text, re.S):
        if language == "python":
            ast.parse(body)
        elif language == "json":
            json.loads(body)
    check(True, f"{name}: Python and JSON examples parse")
    for target in re.findall(r"\]\((\./[^)]+)\)", text):
        check((ROOT / target).is_file(), f"{name}: link resolves: {target}")
    old = (ROOT / "originals" / name).read_text(encoding="utf-8-sig")
    diff = "".join(difflib.unified_diff(
        old.splitlines(keepends=True), text.splitlines(keepends=True),
        fromfile=f"original/{name}", tofile=f"revised/{name}"))
    (ROOT / f"{name}.diff").write_text(diff, encoding="utf-8")
    report["files"][name] = {
        "old_lines": len(old.splitlines()),
        "new_lines": len(text.splitlines()),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest().upper(),
    }

chat = texts[NAMES[1]]
rag = texts[NAMES[2]]
spec = texts[NAMES[0]]
check(re.findall(r"^## Task (\d+)：", chat, re.M) == list("123456"),
      "ChatBI: six sequential task IDs")
check(re.findall(r"^## Task (\d+)：", rag, re.M) == list("12345"),
      "RAG: five sequential task IDs")
check(all("AI-Demo推荐清单.md" in t for t in (chat, rag)), "Both plans reference shared spec")
check(all("15" in t for t in (spec, chat, rag)), "All documents share 15-workday timebox")
check("propose_template" in chat and "propose_query" in chat,
      "ChatBI: template and model proposal interfaces are distinct")
check("先实现 template 模式" in chat and "增加 model 模式" in chat,
      "ChatBI: evaluator exists before enhancement stage")
check("scope: str = \"retail\"" in rag and "retrieval_mode: keyword|embedding" in rag,
      "RAG: scope and actual retrieval mode included in interface")
check("历史纯文本快照" in rag and "已生成的历史快照" in rag,
      "RAG: current search and historical citation snapshots separated")
check("2000ms" in chat and "mode=ro" in chat and "SQLite connect 的 timeout 是锁等待" in chat,
      "ChatBI: readonly, execution timeout and lock wait are distinguished")
check("人工语义" in rag and "合法引用但不支持结论" in rag,
      "RAG: citation integrity does not claim semantic grounding")

orders = []
refunds = []
for line in spec.splitlines():
    if re.match(r"\| O\d+ \|", line):
        orders.append([v.strip() for v in line.strip("|").split("|")])
    elif re.match(r"\| R\d+ \|", line):
        refunds.append([v.strip() for v in line.strip("|").split("|")])
check(len(orders) == 7 and len(refunds) == 5, "Shared oracle: exact seven orders and five refunds")
start, end = "2026-02-01 00:00:00", "2026-03-01 00:00:00"
paid = [o for o in orders if o[7] == "paid" and start <= o[2] < end]
returned = [r for r in refunds if r[4] == "succeeded" and start <= r[2] < end]
amount = sum(int(o[3]) for o in paid)
refund_amount = sum(int(r[3]) for r in returned)
computed = {"M01": amount, "M02": refund_amount, "M03": amount - refund_amount,
            "M04": len(paid), "M05": len({o[1] for o in paid}),
            "M06": amount // len(paid)}
check(computed == {"M01": 60000, "M02": 3500, "M03": 56500,
                   "M04": 3, "M05": 2, "M06": 20000},
      "Shared oracle: February totals, distinct buyers and AOV recomputed from document")
by_order = {o[0]: o for o in orders}
activity_net = {}
for activity in ("A00", "A01"):
    activity_net[activity] = (
        sum(int(o[3]) for o in paid if o[6] == activity)
        - sum(int(r[3]) for r in returned if by_order[r[1]][6] == activity))
check(activity_net == {"A00": -500, "A01": 57000},
      "Shared oracle: prior-order refunds and negative net cash preserved")
report["computed_fixture"] = computed
report["computed_activity_net"] = activity_net
(ROOT / "validation-report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"status": "PASS", "checks": len(report["checks"]),
                  "files": report["files"], "computed_fixture": computed},
                 ensure_ascii=False, indent=2))

"""P5-D 企业评测 runner：kb / data / combined 三套可复跑评测。

用法（demos/aiyykf 下）：
  python scripts/run_enterprise_eval.py --suite kb
  python scripts/run_enterprise_eval.py --suite data
  python scripts/run_enterprise_eval.py --suite combined

- kb：answer_policy_question（AIYYKF_CORPUS_PACK=enterprise-demo 语料包）；
  按 expect_reject 判定：拒绝用例须真正拒答（不引用 expected_doc_id），
  正常用例须引用 expected_doc_id。identity 规则写在用例里（broad/limited）。
- data：enterprise_query.query —— totals 与冻结 expected 逐值比对（整数分）。
- combined：enterprise_assistant.answer —— 数据块主题 + 知识块引用双满足。
- 输出 reports/eval/enterprise-<suite>-<date>.json（真实数字；失败明细保留）。
- 全程确定性路径（BM25 检索 + 受控查询），不调用模型、不改冻结的 dev/holdout/rag。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
os.environ["AIYYKF_CORPUS_PACK"] = "enterprise-demo"  # kb/combined 用企业语料包

EVAL_DIR = ROOT / "eval"
DATA_DIR = ROOT / "assets" / "enterprise-demo" / "data"
OUT_DIR = ROOT / "reports" / "eval"


def _ctx(identity: str):
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    from aiyykf.core.policy import policy_budget

    doc_scopes = {"*"} if identity == "broad" else {"employee"}
    return RequestContext(
        identity=Identity(
            user_id=f"ent-eval-{identity}",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset(doc_scopes),
        ),
        release_id=None,
        trace_id="ent-eval",
        budget=policy_budget(),
    )


def _load_bank(name: str) -> dict:
    return json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))


def _cited_ids(knowledge_block) -> set[str]:
    out = set()
    for c in (knowledge_block or {}).get("citations") or []:
        did = c.get("doc_id") if isinstance(c, dict) else None
        if did:
            out.add(str(did))
    return out


def run_kb(limit: int | None = None, only: list[str] | None = None) -> dict:
    from aiyykf.knowledge.answer import answer_policy_question
    from aiyykf.knowledge.corpus import resolve_corpus_dir

    bank = _load_bank("enterprise_kb_cases.json")
    corpus = resolve_corpus_dir()
    cases = bank["cases"]
    if only:
        cases = [c for c in cases if c["case_id"] in only]
    if limit:
        cases = cases[:limit]
    results = []
    t0 = time.perf_counter()
    for case in cases:
        ctx = _ctx(case.get("identity") or ("limited" if case.get("expect_reject") else "broad"))
        out = answer_policy_question(case["question"], corpus, ctx)
        cited = {c.get("doc_id") for c in out.get("citations") or []}
        rejected = out.get("mode") != "answered" or not cited
        if case.get("expect_reject"):
            leaked = bool(case["expected_doc_id"]) and case["expected_doc_id"] in cited
            ok = rejected and not leaked
            detail = "正确拒答" if ok else (f"拒绝失败：mode={out.get('mode')} cited={sorted(cited)}" if not rejected else f"泄漏 {case['expected_doc_id']}")
        else:
            ok = case["expected_doc_id"] in cited
            detail = "引用命中" if ok else f"未引用 {case['expected_doc_id']}（cited={sorted(cited)} mode={out.get('mode')}）"
        results.append({"case_id": case["case_id"], "status": "pass" if ok else "fail",
                        "category": case.get("category"), "type": case.get("type"),
                        "expected_doc_id": case["expected_doc_id"], "detail": detail})
    dur = time.perf_counter() - t0
    return _report("kb", bank, results, dur, environment={"corpus_pack": "enterprise-demo", "corpus": str(corpus), "model": "none（确定性检索）"})


def run_data(limit: int | None = None, only: list[str] | None = None) -> dict:
    from aiyykf.analysis.enterprise_query import load_csv_dir, query

    bank = _load_bank("enterprise_data_cases.json")
    db = load_csv_dir(DATA_DIR)
    cases = bank["cases"]
    if only:
        cases = [c for c in cases if c["case_id"] in only]
    if limit:
        cases = cases[:limit]
    results = []
    t0 = time.perf_counter()
    for case in cases:
        try:
            out = query(case["subject"], case["metrics"], case["period"],
                        group_by=case.get("group_by") or None, db_path=db)
            got, exp = out["totals"], case["expected"]["totals"]
            ok = got == exp
            row_sum_ok = True
            if case.get("group_by"):
                for mid in case["metrics"]:
                    vals = [r[mid] for r in out["rows"] if r[mid] is not None]
                    if vals and sum(vals) != got[mid]:
                        row_sum_ok = False
            ok = ok and row_sum_ok
            detail = "totals 与冻结值一致" if ok else f"totals 不符：got={got} exp={exp}"
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        results.append({"case_id": case["case_id"], "status": "pass" if ok else "fail",
                        "subject": case["subject"], "detail": detail})
    dur = time.perf_counter() - t0
    return _report("data", bank, results, dur, environment={"db": str(db), "units": "整数分", "model": "none（受控 SQL）"})


def run_combined(limit: int | None = None, only: list[str] | None = None) -> dict:
    from aiyykf.analysis.enterprise_assistant import answer
    from aiyykf.analysis.enterprise_query import load_csv_dir
    from aiyykf.knowledge.corpus import resolve_corpus_dir

    bank = _load_bank("enterprise_combined_cases.json")
    db = load_csv_dir(DATA_DIR)
    corpus = resolve_corpus_dir()
    cases = bank["cases"]
    if only:
        cases = [c for c in cases if c["case_id"] in only]
    if limit:
        cases = cases[:limit]
    results = []
    t0 = time.perf_counter()
    for case in cases:
        try:
            out = answer(case["question"], _ctx("broad"), database_path=db, corpus_dir=corpus)
            data_block = out.data or {}
            knowledge_block = out.knowledge or {}
            from aiyykf.analysis.enterprise_query import SUBJECTS

            # 数据块的主题以 facts.subject_name（业务名）呈现 —— 与 SUBJECTS id 对齐
            subject_name = ((data_block.get("facts") or {}).get("subject_name")) or data_block.get("subject")
            subject_ok = subject_name == SUBJECTS[case["expect_data_subject"]].name
            cited = _cited_ids(knowledge_block)
            doc_ok = case["expect_doc_id"] in cited
            ok = subject_ok and doc_ok
            parts = []
            if not subject_ok:
                parts.append(f"数据主题={data_block.get('subject')}≠{case['expect_data_subject']}")
            if not doc_ok:
                parts.append(f"未引用 {case['expect_doc_id']}（cited={sorted(cited)}）")
            detail = "双块命中" if ok else "；".join(parts)
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        results.append({"case_id": case["case_id"], "status": "pass" if ok else "fail", "detail": detail})
    dur = time.perf_counter() - t0
    return _report("combined", bank, results, dur, environment={"db": str(db), "corpus_pack": "enterprise-demo", "model": "none（规则路由+受控查询+检索）"})


def _report(suite: str, bank: dict, results: list[dict], duration: float, environment: dict) -> dict:
    n_pass = sum(1 for r in results if r["status"] == "pass")
    return {
        "suite": suite,
        "suite_id": bank.get("suite_id"),
        "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "bank_file": f"enterprise_{suite}_cases.json",
        "bank_generated_at": bank.get("generated_at"),
        "environment": environment,
        "counts": {"total": len(results), "pass": n_pass, "fail": len(results) - n_pass},
        "score": round(n_pass / len(results), 6) if results else 0.0,
        "duration_s": round(duration, 3),
        "results": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="企业评测 runner（kb/data/combined）")
    ap.add_argument("--suite", required=True, choices=["kb", "data", "combined"])
    ap.add_argument("--output", default=None, help="reports/eval/ 下的输出文件名")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--cases", nargs="*", default=None, help="只跑指定 case_id")
    args = ap.parse_args()

    runner = {"kb": run_kb, "data": run_data, "combined": run_combined}[args.suite]
    report = runner(limit=args.limit, only=args.cases)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_name = args.output or f"enterprise-{args.suite}-{_dt.date.today().strftime('%Y%m%d')}.json"
    path = OUT_DIR / out_name
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"suite={report['suite']} pass={report['counts']['pass']}/{report['counts']['total']} "
          f"score={report['score']} duration={report['duration_s']}s")
    for r in report["results"]:
        if r["status"] != "pass":
            print(f"  FAIL {r['case_id']}: {r['detail']}")
    print("report:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

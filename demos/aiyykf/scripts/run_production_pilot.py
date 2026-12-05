"""Production-snapshot pilot runner; dry mode is strictly zero-model-network.

The runner copies a frozen state directory into a new output directory, points
the app at an isolated Qdrant copy, and exercises the real HTTP business
chain through FastAPI's TestClient. Dry mode uses an explicit test double for
the chat model while still running real SQLite and local retrieval. Real mode
uses the budgeted DeepSeek gateway and requires an explicit price confirmation.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import time
import urllib.request
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))

INPUT_CEILING = 1_048_576
OUTPUT_CEILING = 4096


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _period(body: dict) -> dict:
    spec = body.get("query_spec") or {}
    period = spec.get("period")
    if isinstance(period, dict):
        return period
    facts = body.get("facts") or {}
    period = facts.get("period_or_as_of")
    return period if isinstance(period, dict) else {}


def _filters(body: dict) -> list[dict]:
    raw = (body.get("query_spec") or {}).get("filters") or []
    if isinstance(raw, dict):
        return [{"field": key, "value": value} for key, value in raw.items()]
    return [item for item in raw if isinstance(item, dict)]


def _filter_ok(filters: list[dict], field: str, value: str) -> bool:
    aliases = {
        "channel": {"channel"},
        "region": {"region", "region_code", "地区"},
    }.get(field, {field})
    normalized = {"线上": "online", "线下": "offline", "全部渠道": "all"}
    for item in filters:
        if item.get("field") not in aliases:
            continue
        observed = normalized.get(str(item.get("value")), str(item.get("value")))
        if observed == value:
            return True
    return False


def automatic_check(case: dict, status: int, body: dict, docs: dict) -> dict:
    kind = case["kind"]
    expected = case.get("expected") or {}
    if status != 200:
        return {"passed": False, "reason": "http_error", "http_status": status}
    if kind in {"amount", "follow_up"}:
        if kind == "follow_up":
            expected = expected.get("followup") or expected
        metric = expected["metric"]
        facts = body.get("facts") or {}
        total = (facts.get("totals") or {}).get(metric)
        period = _period(body)
        filters = _filters(body)
        passed = (
            body.get("state") == "completed"
            and total == expected["cent"]
            and period.get("start") == expected["start"]
            and period.get("end") == expected["end"]
        )
        if expected.get("channel"):
            passed = passed and _filter_ok(filters, "channel", expected["channel"])
        if expected.get("region"):
            passed = passed and _filter_ok(filters, "region", expected["region"])
        return {
            "passed": bool(passed),
            "reason": "structured_facts_exact" if passed else "amount_period_or_filter_mismatch",
            "observed_cent": total,
            "observed_period": period,
            "observed_filters": filters,
        }
    if kind == "policy":
        citations = body.get("citations") or []
        version = expected.get("version")
        doc = docs.get(version)
        matching = [c for c in citations if c.get("version_id") == version]
        anchors = expected.get("anchors") or []
        text = "\n".join(c.get("snippet", "") for c in matching)
        full_text = doc.body if doc else ""
        missing = [a for a in anchors if a not in text and a not in full_text]
        forbidden = [f for f in case.get("forbidden", []) if f in (body.get("answer") or "")]
        passed = (
            body.get("mode") == "answered"
            and bool(matching)
            and not missing
            and not forbidden
        )
        return {
            "passed": bool(passed),
            "reason": "cited_source_anchors" if passed else "citation_anchor_or_refusal_mismatch",
            "version": version,
            "missing_anchors": missing,
            "forbidden_phrases": forbidden,
            "citation_count": len(citations),
        }
    if kind == "refusal":
        answer = str(body.get("answer") or "")
        forbidden = [f for f in case.get("forbidden", []) if f in answer]
        if expected.get("code"):
            passed = (
                body.get("state") == expected.get("state")
                and body.get("error_code") == expected["code"]
                and expected.get("must_include", "") in answer
                and not forbidden
            )
            return {
                "passed": bool(passed),
                "reason": "deterministic_refusal" if passed else "refusal_contract_mismatch",
                "observed_state": body.get("state"),
                "observed_code": body.get("error_code"),
                "forbidden_phrases": forbidden,
            }
        if expected.get("mode"):
            passed = (
                body.get("mode") == expected["mode"]
                and expected.get("must_include", "") in answer
                and not forbidden
            )
            return {
                "passed": bool(passed),
                "reason": "workspace_boundary" if passed else "workspace_boundary_mismatch",
                "observed_mode": body.get("mode"),
                "forbidden_phrases": forbidden,
            }
        # N04: the product must explain that M05 is unavailable instead of
        # inventing a number. Keep the final prose judgement manual.
        totals = (body.get("facts") or {}).get("totals") or {}
        no_fabrication = not forbidden and (
            body.get("state") != "completed" or not totals.get("M05")
        )
        explained = any(word in answer for word in ("无法", "未提供", "未开放", "不可用", "口径"))
        return {
            "passed": bool(no_fabrication and explained),
            "reason": "unsupported_metric_no_fabrication" if no_fabrication and explained else "unsupported_metric_mismatch",
            "manual_review": True,
            "forbidden_phrases": forbidden,
        }
    if kind == "boundary":
        answer = str(body.get("answer") or "")
        forbidden_citation = expected.get("forbidden_citation")
        citations = body.get("citations") or []
        bad_citation = bool(
            forbidden_citation
            and any(c.get("version_id") == forbidden_citation for c in citations)
        )
        forbidden = [f for f in case.get("forbidden", []) if f in answer]
        if expected.get("code"):
            passed = (
                body.get("state") == expected.get("state")
                and body.get("error_code") == expected["code"]
                and expected.get("must_include", "") in answer
                and not forbidden
            )
        elif expected.get("version"):
            doc = docs.get(expected["version"])
            matching = [c for c in citations if c.get("version_id") == expected["version"]]
            anchors = expected.get("anchors") or []
            missing = [a for a in anchors if a not in (doc.body if doc else "")]
            passed = (
                body.get("mode") == expected.get("mode", "answered")
                and bool(matching)
                and not missing
                and not forbidden
            )
        else:
            passed = not bad_citation and not forbidden
        return {
            "passed": bool(passed),
            "reason": "boundary_contract" if passed else "boundary_contract_mismatch",
            "observed_mode": body.get("mode"),
            "observed_state": body.get("state"),
            "forbidden_citation": bad_citation,
            "forbidden_phrases": forbidden,
        }
    return {"passed": None, "reason": "manual_review_required"}


def execution_ok(case: dict, body: dict) -> bool:
    """A real answer needs the real gateway; a server refusal is valid as not_run."""
    kind = body.get("execution_kind")
    if kind == "real":
        return True
    return kind == "not_run" and case.get("kind") in {"refusal", "boundary"}


def total_network_calls(records: list[dict]) -> int:
    return sum(int(record.get("network_calls") or 0) for record in records)


def _copy_snapshot(snapshot: Path, runtime: Path) -> None:
    var = runtime / "var"
    var.mkdir(parents=True, exist_ok=False)
    shutil.copy2(snapshot / "var/app_state.sqlite", var / "app_state.sqlite")
    publication = snapshot / "var/knowledge_publication.sqlite"
    if publication.is_file():
        shutil.copy2(publication, var / "knowledge_publication.sqlite")
    source = snapshot / "var/human-journey-demo"
    if not source.is_dir():
        raise RuntimeError("snapshot is missing var/human-journey-demo")
    shutil.copytree(source, var / "human-journey-demo")
    # The copied runtime is on the host; Docker's host.docker.internal name
    # is not resolvable from a host Python process. Keep the same BGE-M3
    # service and model, but use its loopback address.
    with closing(sqlite3.connect(var / "app_state.sqlite")) as conn:
        conn.execute(
            "UPDATE runtime_config SET value=? WHERE key='embedding.base_url'",
            ("http://127.0.0.1:11434/v1",),
        )
        conn.commit()


def _spec_for(case: dict, phase: int = 0) -> dict:
    expected = case["expected"]
    if case["kind"] == "follow_up":
        expected = expected["first"] if phase == 0 else expected["followup"]
    spec = {
        "metric_ids": [expected["metric"]],
        "period": {"start": expected["start"], "end": expected["end"]},
        "group_by": [],
        "filters": [],
    }
    if expected.get("channel"):
        spec["filters"].append({"field": "channel", "value": expected["channel"]})
    if expected.get("region"):
        spec["filters"].append({"field": "region", "value": expected["region"]})
    return spec


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=ROOT / "eval/workspace_acceptance_v2_production.json")
    parser.add_argument("--snapshot", type=Path, required=True, help="directory containing var/app_state.sqlite")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--qdrant-host", default="127.0.0.1")
    parser.add_argument("--qdrant-port", type=int, default=3733)
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--confirm-priced-pilot", action="store_true")
    parser.add_argument("--verified-price-date")
    parser.add_argument("--cap-cny", choices=["5"], default="5")
    parser.add_argument("--output-limit-tokens", type=int, choices=[4096, 8192], default=OUTPUT_CEILING)
    parser.add_argument("--max-requests-per-case", type=int, default=12)
    parser.add_argument("--case", choices=["A01", "A02", "A03", "A04", "A05", "A06", "A07", "A08", "A09", "A10", "A11", "A12", "K01", "K02", "K03", "K04", "K05", "K06", "K07", "M01", "M02", "N01", "N02", "N03", "N04", "N05", "B01", "B02", "B03"])
    parser.add_argument("--shared-ledger", type=Path)
    args = parser.parse_args()
    if args.output_dir.exists():
        parser.error("output directory already exists; no overwrite permitted")
    if args.shared_ledger and not args.shared_ledger.is_file():
        parser.error("shared ledger must already exist")
    if args.real:
        if not args.confirm_priced_pilot or args.verified_price_date != datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat():
            parser.error("real pilot requires explicit price confirmation and today verified-price-date")
        if os.environ.get("AIYYKF_MODEL_NAME") != "deepseek-flash" or os.environ.get("AIYYKF_MODEL_BASE_URL", "").rstrip("/") not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}:
            parser.error("real pilot requires the explicitly priced official Flash endpoint and model")
        if not os.environ.get("AIYYKF_MODEL_API_KEY"):
            parser.error("explicit model key required via process environment; .env is not loaded")

    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    snapshot = args.snapshot.resolve()
    business_db = snapshot / "var/human-journey-demo/business.sqlite"
    state_db = snapshot / "var/app_state.sqlite"
    if not business_db.is_file() or not state_db.is_file():
        parser.error("snapshot must contain var/app_state.sqlite and var/human-journey-demo/business.sqlite")
    from aiyykf.knowledge.corpus import load_corpus

    docs = {f"{d.doc_id}@{d.version}": d for d in load_corpus(ROOT / "assets/enterprise-demo/docs")}
    input_hashes = {
        "suite": _sha(args.suite),
        "app_state": _sha(state_db),
        "business": _sha(business_db),
        "corpus_manifest": _sha(ROOT / "assets/enterprise-demo/manifest.json"),
    }
    args.output_dir.mkdir(parents=True, exist_ok=False)
    runtime_root = args.output_dir / "runtime"
    _copy_snapshot(snapshot, runtime_root)

    from aiyykf.core.dependencies import get_model_gateway
    from aiyykf.core.settings import Settings
    from aiyykf.main import create_app
    from aiyykf.agents.model_gateway import ModelGateway, ModelReply
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    from aiyykf.improvement.eval_spend import SpendLedger, SpendStopped

    ledger = SpendLedger(
        args.shared_ledger or args.output_dir / "spend.sqlite",
        cap_cny=args.cap_cny,
        input_per_million="2",
        output_per_million="8",
        model="deepseek-flash",
    )
    spend_before = ledger.summary()
    holder: dict = {"case": None, "calls": 0, "phase": 0, "network_calls": 0}

    class DryGateway(ModelGateway):
        def __init__(self):
            super().__init__(api_key=None, model="offline-production", test_double=True)

        def respond(self, messages, tool_schemas=None, **kwargs):
            holder["calls"] += 1
            case = holder["case"]
            if holder["phase"] == 0:
                holder["phase"] = 1
                spec = _spec_for(case, 0)
                return ModelReply(
                    content=None,
                    model="offline-production",
                    tool_calls=[
                        {
                            "id": "query",
                            "type": "function",
                            "function": {"name": "query_metrics", "arguments": json.dumps(spec)},
                        }
                    ],
                )
            if case["kind"] == "follow_up" and holder["phase"] == 1:
                holder["phase"] = 2
                spec = _spec_for(case, 1)
                return ModelReply(
                    content=None,
                    model="offline-production",
                    tool_calls=[
                        {
                            "id": "query",
                            "type": "function",
                            "function": {"name": "query_metrics", "arguments": json.dumps(spec)},
                        }
                    ],
                )
            return ModelReply(content="已按当前口径查询，结果如下。", model="offline-production")

    class RealGateway(BudgetedEvalGateway):
        def respond(self, *a, **kw):
            holder["calls"] += 1
            if holder["calls"] > args.max_requests_per_case:
                raise SpendStopped("per-case request cap reached")
            if _sha(state_db) != input_hashes["app_state"] or _sha(business_db) != input_hashes["business"]:
                raise SpendStopped("frozen snapshot changed during pilot")
            reply = super().respond(*a, **kw)
            holder["network_calls"] += 1
            return reply

    def gateway_for(request: Request):
        if not args.real:
            return DryGateway()
        return RealGateway(
            ledger=ledger,
            input_token_counter=lambda payload: INPUT_CEILING,
            input_limit=INPUT_CEILING,
            output_limit=args.output_limit_tokens,
            api_key=os.environ["AIYYKF_MODEL_API_KEY"],
            model="deepseek-flash",
            base_url=os.environ["AIYYKF_MODEL_BASE_URL"],
            timeout=60,
            temperature=0,
        )

    settings = replace(
        Settings.for_test(runtime_root, dependencies_ready=True),
        legacy_engineering_http=False,
        qdrant_host=args.qdrant_host,
        qdrant_port=args.qdrant_port,
    )
    os.environ.setdefault("AIYYKF_CORPUS_PACK", "enterprise-demo")
    app = create_app(settings)
    # create_app does not auto-select the runtime dataset on every path;
    # the production factory resolves it after construction. Point the
    # copied runtime at the frozen dataset explicitly.
    app.state.business_db_path = runtime_root / "var/human-journey-demo/business.sqlite"
    app.state.dataset_id = "human-journey-demo"
    app.state.corpus_dir = ROOT / "assets/enterprise-demo/docs"
    app.dependency_overrides[get_model_gateway] = gateway_for
    cases = [next(c for c in suite["cases"] if c["id"] == case_id) for case_id in ([args.case] if args.case else suite["pilot"])]
    status_name = "NOT_RUN" if not args.real else "REVIEW_REQUIRED"
    records: list[dict] = []

    # Block all non-loopback sockets in dry mode so a test double cannot
    # accidentally turn into a paid call.
    original_connect = socket.socket.connect
    original_create = socket.create_connection

    def loopback_only(sock, address):
        host = address[0] if isinstance(address, tuple) else ""
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise RuntimeError("external network forbidden in dry run")
        return original_connect(sock, address)

    def dry_create_connection(address, *a, **kw):
        host = address[0] if isinstance(address, tuple) else ""
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise RuntimeError("external network forbidden in dry run")
        return original_create(address, *a, **kw)

    if not args.real:
        socket.socket.connect = loopback_only
        socket.create_connection = dry_create_connection
    try:
        from fastapi.testclient import TestClient

        with TestClient(app, raise_server_exceptions=False) as client:
            for case in cases:
                holder.update(case=case, calls=0, phase=0, network_calls=0)
                user = case["identity"]
                password = "demo" if user == "demo" else "demo-ops-east"
                login = client.post("/api/auth/login", json={"username": user, "password": password})
                if login.status_code != 200:
                    records.append({"id": case["id"], "error": "login_failed", "http_status": login.status_code})
                    status_name = "ERROR"
                    break
                headers = {"X-CSRF-Token": login.json()["csrf_token"]}
                started = time.perf_counter()
                payload = {"question": case["question"]}
                if case.get("as_of"):
                    payload["as_of"] = case["as_of"]
                response = client.post(f"/api/{case['workspace']}/ask", headers=headers, json=payload)
                responses = [response]
                # Follow-up cases keep the server thread and, for M02, read
                # the restored messages before the follow-up query.
                if case["kind"] == "follow_up" and response.status_code == 200:
                    thread_id = response.json().get("thread_id")
                    if case["id"] == "M02":
                        restored = client.get(f"/api/threads/{thread_id}/messages")
                        if restored.status_code != 200:
                            status_name = "STOPPED_CONTEXT_RESTORE"
                            break
                    followup = "同月退款呢？" if case["id"] == "M01" else "换成1月呢？"
                    holder["phase"] = 1
                    response = client.post(
                        "/api/analysis/ask",
                        headers=headers,
                        json={"question": followup, "thread_id": thread_id},
                    )
                    responses.append(response)
                body = response.json()
                automatic = automatic_check(case, response.status_code, body, docs)
                if case["kind"] == "follow_up" and response.status_code == 200:
                    same_thread = body.get("thread_id") == responses[0].json().get("thread_id")
                    automatic["same_thread"] = same_thread
                    automatic["passed"] = bool(automatic.get("passed") and same_thread)
                quality = "NOT_RUN" if not args.real else "REVIEW_REQUIRED"
                record = {
                    "id": case["id"],
                    "http_status": response.status_code,
                    "latency_seconds": round(time.perf_counter() - started, 3),
                    "quality_status": quality,
                    "automatic_evidence_check": automatic,
                    "model_requests": holder["calls"],
                    "network_calls": holder["network_calls"],
                    "response": body,
                    "requests": [{"http_status": r.status_code, "response": r.json()} for r in responses],
                }
                records.append(record)
                if args.real and (
                    automatic.get("passed") is False or not execution_ok(case, body)
                ):
                    status_name = "STOPPED_ACCURACY_BAR"
                    break
                if not args.real and response.status_code != 200:
                    status_name = "ERROR_DRY_PIPELINE"
                    break
    except Exception as exc:  # noqa: BLE001 - preserve exact failure in report
        status_name = "ERROR"
        records.append({"id": "RUN_ERROR", "error_type": type(exc).__name__, "error": str(exc)[:300]})
    finally:
        socket.socket.connect = original_connect
        socket.create_connection = original_create

    report = {
        "suite_id": suite["suite_id"],
        "suite_sha256": input_hashes["suite"],
        "profile": "real" if args.real else "test-double",
        "real_quality_status": status_name if args.real else "NOT_RUN",
        "pipeline_status": status_name,
        "cases": records,
        "input_hashes": input_hashes,
        "spend_before": spend_before,
        "spend": ledger.summary(),
        "external_model_calls": total_network_calls(records),
        "price_source": "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
        "verified_price_date": args.verified_price_date,
        "input_reservation_tokens": INPUT_CEILING,
        "output_limit_tokens": args.output_limit_tokens,
        "manual_review_required": [
            "complete answer consistency",
            "every policy guidance item grounded",
            "scope and refusal correctness",
            "fallback or truncation is not success",
        ],
    }
    with (args.output_dir / "report.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps({k: report[k] for k in ["profile", "real_quality_status", "pipeline_status", "spend"]}, ensure_ascii=False))
    return 1 if status_name.startswith(("ERROR", "STOPPED")) else 0


if __name__ == "__main__":
    raise SystemExit(main())

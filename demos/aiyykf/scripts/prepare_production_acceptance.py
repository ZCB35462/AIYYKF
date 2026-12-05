"""Zero-network oracle audit for the production acceptance suite.

This script never calls the model or the embedding service. It checks that
every amount case matches an independent SQL aggregate over raw cash events,
that every policy case points to a real version and real source anchors, and
that the frozen dataset/corpus/semantic metadata is internally consistent.

It can also run negative self-checks: deliberately wrong amounts, policy
anchors, or semantic fingerprints must be rejected.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import closing
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
from urllib.parse import urlsplit
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))

DEFAULT_SUITE = ROOT / "eval/workspace_acceptance_v2_production.json"
DEFAULT_CORPUS = ROOT / "assets/enterprise-demo/docs"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def composite_docs_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _amount_value(conn: sqlite3.Connection, expected: dict) -> int:
    query = (
        "SELECT event_type, coalesce(sum(amount_cent), 0), "
        "count(distinct CASE WHEN event_type='payment' THEN source_ref END) "
        "FROM cash_events WHERE occurred_at >= ? AND occurred_at < ?"
    )
    params: list[str] = [expected["start"], expected["end"]]
    if expected.get("channel"):
        query += " AND channel = ?"
        params.append(expected["channel"])
    if expected.get("region"):
        query += " AND region_code = ?"
        params.append(expected["region"])
    query += " GROUP BY event_type"
    values = {row[0]: (int(row[1]), int(row[2])) for row in conn.execute(query, params)}
    payment = values.get("payment", (0, 0))[0]
    refund = values.get("refund", (0, 0))[0]
    orders = values.get("payment", (0, 0))[1]
    metric = expected["metric"]
    if metric == "M01":
        return payment
    if metric == "M02":
        return refund
    if metric == "M03":
        return payment - refund
    if metric == "M04":
        return orders
    if metric == "M06":
        return payment // orders if orders else 0
    raise ValueError(f"unknown metric {metric}")


def _load_state(state_db: Path | None) -> dict:
    if state_db is None:
        return {}
    state = sqlite3.connect(state_db.resolve().as_uri() + "?mode=ro", uri=True)
    state.row_factory = sqlite3.Row
    try:
        row = state.execute(
            "SELECT release_id, model_id, model_revision, fingerprint, state, "
            "snapshot_json FROM semantic_releases WHERE runtime_active=1"
        ).fetchone()
        if row is None:
            raise ValueError("no active semantic release in state database")
        release = dict(row)
        snapshot = json.loads(release.pop("snapshot_json"))
        config = {
            r["key"]: r["value"]
            for r in state.execute(
                "SELECT key, value FROM runtime_config WHERE key NOT LIKE '%api_key%'"
            )
        }
        accounts = {
            r["user_id"]: {
                "data_scopes": [x for x in str(r["data_scopes"]).split(",") if x],
                "doc_scopes": [x for x in str(r["doc_scopes"]).split(",") if x],
                "enabled": bool(r["enabled"]),
            }
            for r in state.execute(
                "SELECT user_id, data_scopes, doc_scopes, enabled FROM accounts"
            )
        }
        startup = json.loads(
            config.get("knowledge.index.startup_status", "{}") or "{}"
        )
        return {
            "release": release,
            "snapshot": snapshot,
            "runtime_config": config,
            "accounts": accounts,
            "index_startup": startup,
        }
    finally:
        state.close()


def _check_refusal_premise(case: dict, conn: sqlite3.Connection, state: dict) -> list[str]:
    """Independent premise checks for deterministic refusal cases."""
    errors: list[str] = []
    cid = case["id"]
    question = case["question"]
    if cid == "N01":
        if "报销" not in question or "我" not in question or "多少" not in question:
            errors.append(f"{cid}: personal-amount question wording changed")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(cash_events)")}
        if {"employee_id", "customer_id", "person_id"} & columns:
            errors.append(f"{cid}: cash_events unexpectedly has a person key")
    elif cid == "N02":
        metrics = (state.get("snapshot") or {}).get("catalog", {}).get("metrics", {})
        if any(("利润" in str(m.get("name", "")) or "毛利" in str(m.get("name", ""))) for m in metrics.values()):
            errors.append(f"{cid}: a profit metric is now published")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if any("cost" in t or "profit" in t for t in tables):
            errors.append(f"{cid}: a cost/profit table is present but the refusal case still expects refusal")
    elif cid == "N03":
        scopes = set(state.get("accounts", {}).get("ops_east", {}).get("data_scopes", []))
        if "CN-WEST" in scopes or {"*", "CN-ALL"} & scopes:
            errors.append(f"{cid}: ops_east can now read CN-WEST")
    elif cid == "N04":
        columns = {row[1] for row in conn.execute("PRAGMA table_info(cash_events)")}
        if "customer_id" in columns:
            errors.append(f"{cid}: cash_events now has customer_id; M05 availability must be rechecked")
        bindings = {b.get("metric_id") for b in (state.get("snapshot") or {}).get("metric_bindings", [])}
        if "M05" in bindings:
            errors.append(f"{cid}: M05 is now bound, so the unsupported-metric case is stale")
    elif cid == "N05":
        from aiyykf.core.question_intent import is_business_value

        if not is_business_value(question):
            errors.append(f"{cid}: question no longer classifies as a business value request")
    elif cid == "B01":
        doc_scopes = set(state.get("accounts", {}).get("ops_east", {}).get("doc_scopes", []))
        if "hr" in doc_scopes or "*" in doc_scopes:
            errors.append(f"{cid}: ops_east can now read hr documents")
    elif cid == "B02":
        first = conn.execute("SELECT min(occurred_at) FROM cash_events").fetchone()[0]
        if first and "2025年12月" not in question:
            errors.append(f"{cid}: the question is no longer the frozen pre-coverage month")
    return errors


def audit(
    suite: dict,
    *,
    business_db: Path,
    state_db: Path | None,
    corpus_dir: Path,
    qdrant_url: str | None = None,
    enforce_environment: bool = True,
) -> dict:
    errors: list[str] = []
    checks: list[dict] = []
    ids = [case["id"] for case in suite["cases"]]
    if len(ids) != len(set(ids)):
        errors.append("duplicate case id")
    if len(ids) < 24:
        errors.append("suite has fewer than 24 cases")
    if not set(suite.get("pilot", [])) <= set(ids):
        errors.append("pilot references an unknown case")
    if suite.get("status") != "preregistered_production_acceptance_not_holdout":
        errors.append("suite must be labelled as preregistered acceptance, not an unseen holdout")

    env = suite.get("environment", {})
    if enforce_environment:
        if sha256_file(business_db) != env.get("business_sqlite_sha256"):
            errors.append("business.sqlite hash does not match the frozen suite")
        if state_db is not None:
            if sha256_file(state_db) != env.get("app_state_sha256"):
                errors.append("app_state.sqlite hash does not match the frozen suite")
        docs = sorted(corpus_dir.glob("*.md"))
        if len(docs) != env.get("corpus_documents"):
            errors.append(f"corpus document count {len(docs)} != {env.get('corpus_documents')}")
        if composite_docs_hash(docs) != env.get("corpus_docs_composite_sha256"):
            errors.append("corpus composite hash does not match the frozen suite")
        manifest = corpus_dir.parent / "manifest.json"
        if manifest.is_file() and sha256_file(manifest) != env.get("corpus_manifest_sha256"):
            errors.append("corpus manifest hash does not match the frozen suite")

    state = _load_state(state_db)
    if enforce_environment and state:
        release = state["release"]
        if release["release_id"] != env.get("semantic_release_id"):
            errors.append("active semantic release id changed")
        if release["fingerprint"] != env.get("semantic_fingerprint"):
            errors.append("active semantic fingerprint changed")
        startup = state.get("index_startup") or {}
        if startup.get("collection") and startup.get("collection") != env.get("qdrant_collection"):
            errors.append("active Qdrant collection changed")
        if startup.get("points_before") is not None and int(startup["points_before"]) != env.get("qdrant_points"):
            errors.append("active Qdrant point count changed")

    if qdrant_url:
        parts = urlsplit(qdrant_url)
        if parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
            errors.append("Qdrant audit only accepts a loopback URL")
        else:
            try:
                collection = env["qdrant_collection"]
                info = json.loads(
                    urllib.request.urlopen(
                        f"{qdrant_url.rstrip('/')}/collections/{collection}", timeout=5
                    ).read()
                )["result"]
                if int(info.get("points_count") or 0) != env["qdrant_points"]:
                    errors.append("Qdrant live point count differs from the frozen suite")
                checks.append(
                    {
                        "id": "qdrant",
                        "evidence": "loopback_qdrant_collection",
                        "collection": collection,
                        "points": info.get("points_count"),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - report exact audit failure
                errors.append(f"Qdrant audit failed: {type(exc).__name__}")

    from aiyykf.knowledge.corpus import load_corpus

    docs = {f"{doc.doc_id}@{doc.version}": doc for doc in load_corpus(corpus_dir)}
    with closing(sqlite3.connect(business_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for case in suite["cases"]:
            cid = case["id"]
            if not case.get("question") or not case.get("expected") or not case.get("identity"):
                errors.append(f"{cid}: incomplete")
                continue
            if not set(case.get("depends_on", [])) <= set(ids):
                errors.append(f"{cid}: unknown dependency")
            if case["kind"] == "amount":
                actual = _amount_value(conn, case["expected"])
                if actual != case["expected"]["cent"]:
                    errors.append(
                        f"{cid}: raw-event oracle mismatch {actual} != {case['expected']['cent']}"
                    )
                checks.append(
                    {
                        "id": cid,
                        "evidence": "independent_raw_event_sql",
                        "cent": actual,
                    }
                )
            elif case["kind"] == "policy":
                doc = docs.get(case["expected"]["version"])
                if doc is None:
                    errors.append(f"{cid}: version {case['expected']['version']} missing from corpus")
                    continue
                if Path(doc.source_path).name != case["expected"]["file"]:
                    errors.append(f"{cid}: version/file mismatch")
                missing = [a for a in case["expected"]["anchors"] if a not in doc.body]
                if missing:
                    errors.append(f"{cid}: source anchors missing: {missing}")
                checks.append(
                    {
                        "id": cid,
                        "evidence": "source_anchor_check",
                        "version": case["expected"]["version"],
                        "content_hash": doc.content_hash,
                        "anchors": len(case["expected"]["anchors"]),
                    }
                )
            else:
                premise_errors = _check_refusal_premise(case, conn, state)
                errors.extend(premise_errors)
                checks.append(
                    {
                        "id": cid,
                        "evidence": "manual_rubric_schema_and_premise",
                        "quality_status": "NOT_RUN",
                        "premise_ok": not premise_errors,
                    }
                )

    return {
        "ok": not errors,
        "errors": errors,
        "checks": checks,
        "state": {
            "release_id": (state.get("release") or {}).get("release_id"),
            "semantic_fingerprint": (state.get("release") or {}).get("fingerprint"),
            "collection": (state.get("index_startup") or {}).get("collection"),
            "points": (state.get("index_startup") or {}).get("points_before"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--business-db", type=Path, required=True)
    parser.add_argument("--state-db", type=Path)
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--qdrant-url")
    parser.add_argument("--output", type=Path, required=True, help="new output file; never overwrites")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output file already exists; no overwrite permitted")

    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    # The oracle itself is local; refuse any accidental external connection.
    original_connect = socket.socket.connect

    def loopback_only(sock, address):
        host = address[0] if isinstance(address, tuple) else ""
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise RuntimeError("external network forbidden during acceptance preparation")
        return original_connect(sock, address)

    socket.socket.connect = loopback_only
    try:
        report = audit(
            suite,
            business_db=args.business_db,
            state_db=args.state_db,
            corpus_dir=args.corpus_dir,
            qdrant_url=args.qdrant_url,
        )
        if args.self_check:
            bad_amount = copy.deepcopy(suite)
            next(c for c in bad_amount["cases"] if c["kind"] == "amount")["expected"]["cent"] += 1
            bad_policy = copy.deepcopy(suite)
            next(c for c in bad_policy["cases"] if c["kind"] == "policy")["expected"]["anchors"].append(
                "THIS IS NOT A POLICY CLAUSE"
            )
            bad_release = copy.deepcopy(suite)
            bad_release["environment"]["semantic_fingerprint"] = "0" * 64
            for name, bad in [
                ("amount", bad_amount),
                ("policy", bad_policy),
                ("semantic", bad_release),
            ]:
                if audit(
                    bad,
                    business_db=args.business_db,
                    state_db=args.state_db,
                    corpus_dir=args.corpus_dir,
                    qdrant_url=None,
                )["ok"]:
                    raise RuntimeError(f"oracle accepted deliberately wrong {name} gold")
            report["oracle_negative_checks"] = 3
    finally:
        socket.socket.connect = original_connect

    report.update(
        suite_id=suite["suite_id"],
        suite_sha256=sha256_file(args.suite),
        business_db_sha256=sha256_file(args.business_db),
        state_db_sha256=sha256_file(args.state_db) if args.state_db else None,
        corpus_sha256=composite_docs_hash(sorted(args.corpus_dir.glob("*.md"))),
        profile="zero-network-oracle-audit",
        model_calls=0,
        embedding_calls=0,
        spend=0,
        spend_currency="CNY",
        real_quality_status="NOT_RUN",
        counts={
            kind: sum(case["kind"] == kind for case in suite["cases"])
            for kind in sorted({case["kind"] for case in suite["cases"]})
        },
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(
        json.dumps(
            {
                key: report[key]
                for key in [
                    "ok",
                    "errors",
                    "counts",
                    "model_calls",
                    "spend",
                    "real_quality_status",
                ]
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

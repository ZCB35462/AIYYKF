"""MCP server（P1-7，SQLBot fastapi-mcp / Superset v6.1 设计借鉴）。

零依赖自实现：JSON-RPC 2.0 over HTTP POST（MCP Streamable HTTP 的最小子集），
把受控问数暴露为 MCP 工具——任意 MCP 客户端（Claude/ChatGPT/IDE agent）可调用。
tools: query_metrics（受控查询）、list_metrics（指标目录）。
鉴权与业务端点一致：session cookie + X-CSRF-Token。
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse

from ..analysis.catalog import load_catalog
from ..core.audit import AuditLog
from ..core.contracts import RequestContext
from ..core.identity import AccessDenied, AccountStore, Identity
from ..core.policy import policy_budget


def build_mcp_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/mcp", tags=["mcp"])

    def _identity(session: str | None) -> Identity:
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _tools() -> list[dict[str, Any]]:
        return [
            {
                "name": "query_metrics",
                "description": (
                    "受控指标查询：按指标+期间+维度分组查经营数据（金额单位分，展示时÷100为元）。"
                    "period 左闭右开如 {start:'2026-02-01', end:'2026-03-01'}；"
                    "group_by 可选 ['channel','region','branch','store','sku']。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "metric_ids": {"type": "array", "items": {"type": "string"}},
                        "period": {
                            "type": "object",
                            "properties": {
                                "start": {"type": "string"},
                                "end": {"type": "string"},
                                "tz": {"type": "string"},
                            },
                        },
                        "group_by": {"type": "array", "items": {"type": "string"}},
                        "filters": {"type": "array"},
                    },
                    "required": ["metric_ids"],
                },
            },
            {
                "name": "list_metrics",
                "description": "列出指标目录（指标中文名/单位/粒度/可用维度）。",
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "find_metric_periods",
                "description": (
                    "反向期间查询：已知某指标的合计值（整数分），按月扫描数据集，"
                    "返回合计等于该值的会计期间列表；适合「某值对应哪个期间」类问题。"
                    "period 左闭右开如 {start:'2026-02-01', end:'2026-03-01'}。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "metric_id": {"type": "string"},
                        "target_cents": {
                            "type": "integer",
                            "description": "已知的指标合计值，整数分。",
                        },
                        "tolerance_cents": {
                            "type": "integer",
                            "description": "匹配容差（整数分），默认 0。",
                        },
                    },
                    "required": ["metric_id", "target_cents"],
                },
            },
            {
                "name": "list_caliber_versions",
                "description": (
                    "列出指标口径版本链（口径是业务决策，有版本、有生效日、有人审批）。"
                    "每条含：semver、valid_from/valid_to、status、口径定义、"
                    "变更原因 reason 与审批人 approved_by。"
                    "调用方据此判断：这个数字是哪一版口径算的、变了为什么、谁拍板。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "metric_id": {
                            "type": "string",
                            "description": "可选。只返回指定指标的口径版本链。",
                        },
                    },
                },
            },
            {
                "name": "list_data_products",
                "description": (
                    "列出数据产品卡（AI 应用消费数仓的契约）。每张卡含："
                    "口径版本 caliber_version、质量门禁 quality_gate（规则编号）、"
                    "数据新鲜度 freshness、覆盖指标、粒度、SLA。"
                    "调用方据此判断：这些数字是哪一版口径、过了哪些校验、多久没更新。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "product_id": {
                            "type": "string",
                            "description": "可选。只返回指定数据产品的完整契约（含 SLA）。",
                        },
                    },
                },
            },
        ]

    def _dispatch(request: Request, name: str, args: dict[str, Any], identity: Identity) -> dict[str, Any]:
        if name == "list_metrics":
            from pathlib import Path as _Path

            # 与 api/analysis._default_catalog_path 同源：打包 assets 优先，
            # 避免依赖 app.state.settings（TestClient 不进 lifespan 时不存在）
            from ..core.assets import catalog_path

            cat_path = catalog_path()
            cat = load_catalog(cat_path)
            from ..analysis.capabilities import resolve_capabilities
            available = {c.metric_id: c.dimensions for c in resolve_capabilities(
                catalog=cat,
                database_path=getattr(request.app.state, "business_db_path", _Path("/__missing_dataset__")),
                identity=identity) if c.available}
            metrics = [
                {
                    "metric_id": m.metric_id,
                    "name": m.name,
                    "unit": m.unit,
                    "grain": m.grain,
                    "dimensions": list(available[m.metric_id]),
                }
                for m in cat.metrics.values()
                if m.metric_id in available
            ]
            return {
                "content": [{"type": "text", "text": json.dumps(metrics, ensure_ascii=False)}]
            }
        if name == "list_caliber_versions":
            from ..core.assets import catalog_path

            # load_catalog 用模块顶部那次 import —— 在函数里再 import 一次
            # 会让它成为局部变量，把 list_metrics 分支的同名引用也变成未绑定。
            cat = load_catalog(catalog_path())
            wanted = str(args.get("metric_id") or "").strip()
            if wanted:
                metric = cat.metrics.get(wanted)
                if metric is None:
                    return {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"error": f"指标不存在: {wanted}"}, ensure_ascii=False
                                ),
                            }
                        ],
                        "isError": True,
                    }
                payload = {
                    "metric_id": wanted,
                    "name": metric.name,
                    "versions": [v.summary() for v in metric.versions],
                }
            else:
                payload = [
                    {
                        "metric_id": m.metric_id,
                        "name": m.name,
                        "version_count": len(m.versions),
                        "versions": [v.summary() for v in m.versions],
                    }
                    for m in cat.metrics.values()
                ]
            return {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
            }
        if name == "list_data_products":
            from ..core.assets import catalog_path
            from ..core.data_products import load_data_products
            from ..data.quality import load_quality_rules

            # load_catalog 用模块顶部那次 import —— 在函数里再 import 一次
            # 会让它成为局部变量，把 list_metrics 分支的同名引用也变成未绑定。
            cat = load_catalog(catalog_path())
            rules = load_quality_rules()
            registry = load_data_products(
                known_metrics=set(cat.metrics),
                known_rules=set(rules.rules),
                strict=True,
            )
            wanted = str(args.get("product_id") or "").strip()
            # D0 Task 5：没有技术元数据能力的调用方看不到物理落点。
            # 模型不需要知道数字存在哪张表，只需要知道它来自哪个 DM 视图。
            scrub = "view_technical_meta" not in identity.capabilities

            def _card(raw: dict) -> dict:
                return {**raw, "serving_table": ""} if scrub else raw

            if wanted:
                product = registry.get(wanted)
                payload = _card(product.detail()) if product else None
                if payload is None:
                    return {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"error": f"数据产品不存在: {wanted}"}, ensure_ascii=False
                                ),
                            }
                        ],
                        "isError": True,
                    }
            else:
                payload = [_card(p.summary()) for p in registry.products.values()]
            return {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
            }
        if name == "query_metrics":
            # S04：已发布语义模型覆盖的查询走**共享执行服务**（core/releases.run，
            # 与 HTTP /semantic-plan 同一入口、同一指纹/缓存）；未发布模型或
            # 超出模型覆盖面的查询回落 D0 受控执行器路径。技术 SQL 不进业务响应。
            _service = getattr(request.app.state, "release_service", None)
            _model = _service.active_model() if _service else None
            _release = _service.active_release() if _service else None
            _mids = [str(m) for m in (args.get("metric_ids") or [])]
            _dims = [str(d) for d in (args.get("group_by") or [])]
            _filters: dict[str, str] | None = {}
            for f in args.get("filters") or []:
                if (
                    isinstance(f, dict)
                    and str(f.get("op") or "eq") == "eq"
                    and f.get("field") is not None
                    and _filters is not None
                ):
                    _filters[str(f["field"])] = str(f.get("value") or "")
                else:
                    _filters = None
                    break
            if (
                not (getattr(request.app.state, "semantic_catalog_store", None)
                     and request.app.state.semantic_catalog_store.active_snapshot()[0])
                and
                _service is not None
                and _model is not None
                and _release is not None
                and _mids
                and all(m in _model.metric_bindings for m in _mids)
                and all(d in _model.dimensions for d in _dims)
                and _filters is not None
            ):
                from ..analysis.query_plan import PlanError, build_plan
                from ..core.releases import ReleaseBlocked

                _ctx = RequestContext(
                    identity=identity,
                    release_id=_release.release_id,
                    trace_id=secrets.token_hex(8),
                    budget=policy_budget(),
                )
                _period = dict(args.get("period") or {})
                _period.setdefault("tz", "Asia/Shanghai")
                try:
                    _plan = build_plan(
                        _model,
                        metric_ids=_mids,
                        period=_period,
                        ctx=_ctx,
                        release=_release,
                        dimensions=_dims,
                        filters=_filters,
                    )
                    _result = _service.run(
                        _plan,
                        _release,
                        identity,
                        database_path=request.app.state.business_db_path,
                        dataset_id=str(getattr(request.app.state, "dataset_id", "unknown")),
                    )
                except (PlanError, ReleaseBlocked) as exc:
                    return {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"code": exc.code, "message": exc.message},
                                    ensure_ascii=False,
                                ),
                            }
                        ],
                        "isError": True,
                    }
                return {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "status": _result.status,
                                    "totals": _result.totals,
                                    "rows": _result.rows[:50],
                                    "period": _result.period_or_as_of,
                                    "limitations": _result.limitations,
                                    "run_id": _result.run_id,
                                    "fingerprints": _service.run_fingerprints(
                                        _result.run_id
                                    ),
                                    "sql": None,
                                },
                                ensure_ascii=False,
                            ),
                        }
                    ]
                }
            from ..analysis.executor import query_metrics

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=policy_budget(),
            )
            spec = dict(args)
            spec.setdefault("filters", [])
            spec.setdefault("group_by", [])
            result = query_metrics(
                spec,
                ctx,
                database_path=request.app.state.business_db_path,
                dataset_id=str(request.app.state.dataset_id),
            )
            payload = {
                "status": result.status,
                "totals": result.totals,
                "rows": result.rows[:50],
                "period": result.period_or_as_of,
                "limitations": result.limitations,
                "sql": None,
            }
            return {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
            }
        if name == "find_metric_periods":
            from ..analysis.tools import make_find_metric_periods_tool

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=policy_budget(),
            )
            tool = make_find_metric_periods_tool(
                ctx=ctx,
                database_path=request.app.state.business_db_path,
                dataset_id=str(request.app.state.dataset_id),
            )
            result = tool(
                metric_id=str(args.get("metric_id") or ""),
                target_cents=int(args.get("target_cents") or 0),
                tolerance_cents=int(args.get("tolerance_cents") or 0),
            )
            return {
                "content": [
                    {"type": "text", "text": json.dumps(result, ensure_ascii=False)}
                ]
            }
        raise ValueError(f"unknown tool: {name}")

    @router.post("")
    async def mcp_endpoint(
        request: Request,
        session: str | None = Cookie(default=None, alias="session"),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
        except Exception as exc:  # noqa: BLE001
            return _rpc_error(None, -32700, f"parse error: {exc}")

        method = body.get("method")
        msg_id = body.get("id")
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if not sess or not x_csrf_token or not secrets.compare_digest(
                x_csrf_token, sess.csrf_token
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            if "run_analysis" not in identity.capabilities:
                raise AccessDenied("ACCESS_DENIED", "缺少分析能力")
        except AccessDenied as exc:
            return _rpc_error(msg_id, -32001, f"{exc.code}: {exc.message}")

        if method == "initialize":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "aiyykf-mcp", "version": "1.0.0"},
                    },
                }
            )
        if method == "tools/list":
            return JSONResponse(
                {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _tools()}}
            )
        if method == "tools/call":
            params = body.get("params") or {}
            audit.record(
                action="mcp.tools.call",
                user_id=identity.user_id,
                trace_id=secrets.token_hex(8),
                outcome=str(params.get("name") or ""),
                safe_details={},
            )
            try:
                result = _dispatch(
                    request,
                    str(params.get("name") or ""),
                    dict(params.get("arguments") or {}),
                    identity,
                )
                return JSONResponse({"jsonrpc": "2.0", "id": msg_id, "result": result})
            except AccessDenied as exc:
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "result": {
                            "content": [{"type": "text", "text": f"无权执行: {exc.message}"}],
                            "isError": True,
                        },
                    }
                )
            except Exception as exc:  # noqa: BLE001
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "result": {
                            "content": [{"type": "text", "text": f"工具执行失败: {exc}"}],
                            "isError": True,
                        },
                    }
                )
        if method == "ping":
            return JSONResponse({"jsonrpc": "2.0", "id": msg_id, "result": {}})
        return _rpc_error(msg_id, -32601, f"method not found: {method}")

    def _rpc_error(msg_id: Any, code: int, message: str) -> JSONResponse:
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": code, "message": message},
            }
        )

    return router

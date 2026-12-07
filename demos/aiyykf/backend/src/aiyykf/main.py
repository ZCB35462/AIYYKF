"""FastAPI application factory (T01/T02)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path
import threading
import asyncio
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .core.audit import AuditLog
from .core.identity import AccountStore
from .core.settings import Settings


def create_app(
    settings: Settings,
    account_store: AccountStore | None = None,
    audit: AuditLog | None = None,
) -> FastAPI:
    """Create the app. Connections open in lifespan, not at import time."""
    db_path = settings.root / "var" / "app_state.sqlite"
    store = account_store or AccountStore(db_path=db_path)
    if account_store is None:
        store.seed_demo_accounts()
    db_path = store._db_path or db_path
    from .core.account_admin import initialize_accounts
    from .core.maintenance import MaintenanceStore
    initialize_accounts(store)
    maintenance_store = MaintenanceStore(db_path)
    from .core.conversations import ConversationStore
    conversation_store = ConversationStore(db_path)
    audit_log = audit or AuditLog(db_path=db_path)
    from .core.runtime_config import RuntimeConfigStore

    runtime_config = RuntimeConfigStore(db_path=db_path)
    from .improvement.fewshot import FewShotStore

    fewshot_store = FewShotStore(db_path=db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        maintenance_store.recover(getattr(app.state,'publication_store',None))
        app.state.settings = settings
        app.state.account_store = store
        app.state.audit = audit_log
        app.state.runtime_config = runtime_config
        app.state.fewshot_store = fewshot_store
        # H5：知识索引启动自愈 —— 指纹不一致才重建一次；
        # 失败不阻断启动（记 last_error），问答门禁继续 fail-loud。
        try:
            from .knowledge.pipeline import startup_index_self_heal

            startup_index_self_heal(app, runtime_config)
        except Exception:  # noqa: BLE001 — 启动不被知识索引阻断
            import logging

            logging.getLogger("aiyykf.knowledge.index").warning(
                "knowledge index self-heal aborted", exc_info=True
            )
        if health_interval > 0:
            stop_health = threading.Event()

            def health_loop() -> None:
                while not stop_health.wait(health_interval):
                    try:
                        path = getattr(app.state, "business_db_path", None)
                        if path:
                            app.state.semantic_catalog_store.check_source(database_path=path)
                    except Exception:
                        import logging
                        logging.getLogger("aiyykf.semantic.health").warning(
                            "scheduled source health check failed", exc_info=True
                        )

            health_thread = threading.Thread(
                target=health_loop, name="aiyykf-source-health", daemon=True
            )
            app.state.health_stop_event = stop_health
            app.state.health_thread = health_thread
            health_thread.start()
        try:
            yield
        finally:
            if health_interval > 0:
                stop_health.set()
                await asyncio.to_thread(health_thread.join)
            store.close()
            runtime_config.close()

    app = FastAPI(title="AIYYKF", lifespan=lifespan)
    from .api.product_boundary import install_product_boundary
    install_product_boundary(app,store,settings)
    app.state.conversation_store = conversation_store
    app.state.account_store = store
    app.state.audit = audit_log
    app.state.maintenance_store = maintenance_store
    app.state.runtime_config = runtime_config
    publication_path = Path(db_path).parent / "knowledge_publication.sqlite"
    if publication_path.is_file():
        from .knowledge.publication import PublicationStore
        app.state.publication_store = PublicationStore(
            publication_path, active_dir=Path(db_path).parent / "active-corpus")
    # 挂在 lifespan 之外：TestClient 直用（不进 lifespan）时也可见
    app.state.fewshot_store = fewshot_store

    @app.exception_handler(RequestValidationError)
    async def validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        import secrets as _s

        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "请求字段不合法",
                    "trace_id": _s.token_hex(8),
                    "retryable": False,
                    "safe_details": {"fields": [e.get("loc") for e in exc.errors()]},
                }
            },
        )

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready")
    def ready() -> JSONResponse:
        from .core.runtime_config import resolve_model_settings

        resolved = resolve_model_settings(runtime_config)
        deps = settings.dependency_status(
            model_api_key=resolved.api_key,
            model_name=resolved.model,
        )
        missing = sorted(name for name, ok in deps.items() if not ok)
        if missing:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "missing": missing,
                    "dependencies": deps,
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "status": "ready",
                "missing": [],
                "dependencies": deps,
            },
        )

    from .api.auth import build_auth_router
    from .api.runs import build_runs_router
    from .api.analysis import build_analysis_router
    from .api.knowledge import build_knowledge_router
    from .api.admin_config import build_admin_config_router
    from .api.admin_settings import build_admin_settings_router
    from .api.feedback import build_feedback_router
    from .core.releases import ReleaseService
    from .improvement.evaluation import EvaluationStore
    from .improvement.feedback import FeedbackService
    from .improvement.preferences import PreferenceService

    evaluation_store = EvaluationStore()
    from .improvement.evaluation import load_eval_evidence

    # real on-disk eval runs become activatable evidence (restart-stable)
    load_eval_evidence(
        evaluation_store, settings.root / "reports" / "eval", settings.root / "eval"
    )
    release_service = ReleaseService(evaluation_store=evaluation_store)
    feedback_service = FeedbackService(db_path=db_path)
    preference_service = PreferenceService(db_path=db_path)
    app.state.evaluation_store = evaluation_store
    app.state.release_service = release_service
    app.state.feedback_service = feedback_service
    app.state.preference_service = preference_service

    app.include_router(build_auth_router(store, audit_log))
    app.include_router(build_runs_router(store, audit_log))
    from .api.analysis_actions import build_analysis_actions_router
    app.include_router(build_analysis_actions_router(store))
    app.include_router(build_analysis_router(store, audit_log))
    app.include_router(build_knowledge_router(store, audit_log))
    from .api.knowledge_library import build_knowledge_library_router
    app.include_router(build_knowledge_library_router(store))
    # P4-D：统一企业助手入口（数据/知识双块应答，复用同一条鉴权链）
    from .api.assistant import build_assistant_router

    app.include_router(build_assistant_router(store, audit_log))
    # MCP 化问数（P1-7）：/mcp JSON-RPC，任意 MCP 客户端可调受控查询
    from .api.mcp import build_mcp_router

    app.include_router(build_mcp_router(store, audit_log))
    app.include_router(build_admin_config_router(store, audit_log, release_service))
    app.include_router(build_admin_settings_router(store, audit_log, runtime_config))
    # P6-A：后台企业主题/指标只读视图（复用 admin 鉴权链，数据直读 SUBJECTS）
    from .api.admin_enterprise import build_admin_enterprise_router

    app.include_router(build_admin_enterprise_router(store, audit_log))
    # H5：知识索引重建/状态（admin + CSRF；与启动自愈同一条全量替换路径）
    from .api.admin_knowledge import build_admin_knowledge_router

    app.include_router(build_admin_knowledge_router(store, audit_log, runtime_config))
    app.include_router(
        build_feedback_router(store, audit_log, feedback_service, preference_service)
    )
    from .api.threads import build_threads_router
    from .api.admin_datasets import build_admin_datasets_router
    from .api.admin_evaluations import build_admin_evaluations_router
    from .data.jobs import JobStore

    def _current_dataset_tuple() -> tuple[Path, str]:
        return (
            getattr(app.state, "business_db_path", settings.root / "var"),
            str(getattr(app.state, "dataset_id", "toy-lifecycle-v1")),
        )

    app.include_router(
        build_threads_router(store, audit_log, settings.root, _current_dataset_tuple)
    )

    job_store = JobStore()

    def _switch_dataset(db_path, dataset_id: str) -> None:
        # 激活后新请求即读取新库（app.state 每请求解析）
        app.state.business_db_path = db_path
        app.state.dataset_id = dataset_id

    from .api.admin_workspace import build_admin_workspace_router, restore_maintenance_dataset
    app.include_router(
        build_admin_workspace_router(
            app,
            store,
            audit_log,
            runtime_config,
            maintenance_store,
            _switch_dataset,
            release_service=release_service,
        )
    )
    restore_maintenance_dataset(app, runtime_config)
    app.state.semantic_catalog_store.restore_runtime(release_service)
    health_interval = int(os.environ.get("AIYYKF_HEALTH_INTERVAL_SECONDS", "0") or "0")
    app.state.health_interval_seconds = health_interval
    app.state.semantic_catalog_store.health_interval_seconds = health_interval
    @app.middleware("http")
    async def published_catalog_context(request, call_next):
        from .analysis.catalog import (
            ACTIVE_MASKED_COLUMNS,
            ACTIVE_QUERY_CATALOG,
            ACTIVE_SCOPE_COLUMN,
            ACTIVE_SCOPE_RULES,
            ACTIVE_AGGREGATES,
        )
        from .data.connectors import ACTIVE_DB_CONNECTOR
        runtime_path = request.url.path.startswith('/api/analysis') or request.url.path.rstrip('/') == '/mcp' or (
            request.url.path == '/api/analysis/query'
        )
        release_id, snapshot = app.state.semantic_catalog_store.active_snapshot() if runtime_path else (None, None)
        if runtime_path and snapshot is None:
            release = release_service.active_release()
            release_id = release.release_id if release else None
        token = ACTIVE_QUERY_CATALOG.set(snapshot.get('catalog') if snapshot else None)
        aggregates_token = ACTIVE_AGGREGATES.set(
            (snapshot or {}).get('aggregates') or None
        )
        scope_token = ACTIVE_SCOPE_COLUMN.set(
            str((snapshot or {}).get('scope_column') or 'region_code')
        )
        rules_token = ACTIVE_SCOPE_RULES.set(
            tuple((snapshot or {}).get('scope_rules') or ())
        )
        mask_token = ACTIVE_MASKED_COLUMNS.set(
            dict((snapshot or {}).get('masked_columns') or {})
        )
        connector_token = ACTIVE_DB_CONNECTOR.set(
            app.state.semantic_catalog_store.connector_for_snapshot(
                snapshot,
                database_path=getattr(app.state, 'business_db_path', settings.root / 'var'),
            ) if snapshot else None
        )
        request.state.semantic_release_id = release_id
        try:
            return await call_next(request)
        finally:
            ACTIVE_DB_CONNECTOR.reset(connector_token)
            ACTIVE_SCOPE_COLUMN.reset(scope_token)
            ACTIVE_SCOPE_RULES.reset(rules_token)
            ACTIVE_MASKED_COLUMNS.reset(mask_token)
            ACTIVE_AGGREGATES.reset(aggregates_token)
            ACTIVE_QUERY_CATALOG.reset(token)

    app.include_router(
        build_admin_datasets_router(
            store, audit_log, job_store, runtime_config, settings.root, _switch_dataset
        )
    )

    def _current_dataset() -> tuple[Path, str]:
        return (
            getattr(app.state, "business_db_path", settings.root / "var"),
            str(getattr(app.state, "dataset_id", "toy-lifecycle-v1")),
        )

    app.include_router(
        build_admin_evaluations_router(
            store, audit_log, evaluation_store, runtime_config, settings.root, _current_dataset
        )
    )

    return app


def create_app_factory() -> FastAPI:
    """Uvicorn --factory entry: build app from environment/root settings."""
    import os

    settings = _settings_from_env()
    app = create_app(settings)
    root = Path(os.environ.get("AIYYKF_ROOT") or Path.cwd())
    # 激活指针优先（runtime_config），否则回退内置演示集
    from .core.runtime_config import RuntimeConfigStore

    rc = RuntimeConfigStore(root / "var" / "app_state.sqlite")
    from .api.admin_workspace import restore_maintenance_dataset
    if restore_maintenance_dataset(app, rc):
        rc.close()
        return app
    active = rc.get("active_dataset")
    rc.close()
    candidates = ([active] if active else []) + [
        "retail-demo-v2", "retail-demo-v1", "toy-lifecycle-v1"
    ]
    for dataset_id in candidates:
        if not dataset_id:
            continue
        candidate = root / "var" / dataset_id / "business.sqlite"
        if candidate.exists():
            app.state.business_db_path = candidate
            app.state.dataset_id = dataset_id
            break
    return app


def _settings_from_env() -> Settings:
    import os

    root = Path(os.environ.get("AIYYKF_ROOT") or Path.cwd())
    host = os.environ.get("AIYYKF_API_HOST") or "127.0.0.1"
    port = int(os.environ.get("AIYYKF_API_PORT") or "8765")
    # Qdrant may live in another container (compose: "qdrant"); .env.example has
    # always documented AIYYKF_QDRANT_HOST, but it was never read here, so the
    # readiness probe always talked to 127.0.0.1 regardless of configuration.
    qdrant_host = os.environ.get("AIYYKF_QDRANT_HOST") or "127.0.0.1"
    qdrant_port = int(os.environ.get("AIYYKF_QDRANT_PORT") or "6333")
    return Settings(
        root=root,
        api_host=host,
        api_port=port,
        qdrant_host=qdrant_host,
        qdrant_port=qdrant_port,
    )


def run() -> None:
    """CLI entry: bind 127.0.0.1 with configured port."""
    import uvicorn

    settings = _settings_from_env()
    uvicorn.run(
        create_app(settings),
        host=settings.api_host,
        port=settings.api_port,
    )


if __name__ == "__main__":
    run()

"""Task-oriented maintenance API; server owns candidates, revisions and scopes."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, timezone
from functools import wraps
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Cookie, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..analysis.capabilities import dataset_fingerprint, resolve_capabilities
from ..core.account_admin import ROLES, list_accounts, save_account
from ..core.identity import AccessDenied, authorize
from ..core.maintenance import MaintenanceError
from ..core.semantic_catalog import (
    BUILTIN_CONNECTION_ID,
    BUILTIN_MODEL_ID,
    SemanticCatalogError,
    SemanticCatalogStore,
)
from ..core.state_db import state_connection
from ..data.dm_views import validate_dm_views, verify_published_views
from ..data.imports import MAX_UPLOAD, import_package, template_package
from ..knowledge.corpus import READ_SCOPE_VOCABULARY, allowed_documents, load_corpus, REQUIRED_CATEGORIES
from ..knowledge.library import full_document
from ..knowledge.pipeline import _app_corpus_dir
from ..knowledge.publication import PublicationError, PublicationStore
from ..knowledge.versions import version_identity


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ImportIn(Input):
    request_id: str = Field(min_length=1, max_length=100)
    filename: str = Field(max_length=120)
    content_base64: str = Field(max_length=12*1024*1024)


class RevisionIn(Input):
    expected_revision: int = Field(ge=0)


class EmbeddingIn(RevisionIn):
    request_id: str = Field(min_length=1,max_length=100)
    provider: str
    base_url: str = Field(max_length=1000)
    model: str = Field(max_length=200)
    api_key: str | None = Field(default=None,max_length=2000)


class AccountIn(Input):
    user_id: str = ''
    role: str
    data_scopes: list[str] = Field(default_factory=list)
    doc_scopes: list[str] = Field(default_factory=list)
    enabled: bool = True
    password: str | None = Field(default=None, max_length=200)
    expected_revision: int | None = None


class FeedbackIn(RevisionIn):
    state: str
    note: str = Field(max_length=2000)


class SemanticDefinitionIn(Input):
    source_view: str | None = None
    source_column: str | None = None
    column: str | None = None
    operator: str | None = None
    unit: str | None = None
    type: str | None = None
    supported_dimensions: list[str] | None = Field(default=None, max_length=30)
    event_types: list[str] | None = Field(default=None, max_length=10)
    aliases: list[str] | None = Field(default=None, max_length=20)


class SemanticFieldIn(Input):
    expected_revision: int = Field(ge=0)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None
    definition: SemanticDefinitionIn | None = None


class SemanticCreateIn(RevisionIn):
    field_key: str = Field(pattern=r'^[a-zA-Z_][a-zA-Z0-9_]{0,63}$')
    kind: str = Field(pattern=r'^(metric|dimension)$')
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default='', max_length=2000)
    source_view: str
    source_column: str
    operator: str | None = None
    unit: str | None = None
    type: str = 'string'
    supported_dimensions: list[str] = Field(default_factory=list, max_length=30)
    event_types: list[str] = Field(default_factory=list, max_length=10)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class SemanticColumnIn(RevisionIn):
    exposed: bool | None = None
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    semantic_role: str | None = Field(default=None, max_length=40)
    unit: str | None = Field(default=None, max_length=40)


class SemanticSensitivityIn(RevisionIn):
    level: int = Field(ge=0, le=2)
    masking: bool = True


class SemanticModelConnectionIn(RevisionIn):
    connection_id: str = Field(min_length=1, max_length=100)


class SemanticScopeIn(RevisionIn):
    field_key: str = Field(min_length=1, max_length=100)


class SemanticScopeRuleIn(Input):
    scope_value: str = Field(min_length=1, max_length=100)
    field_key: str = Field(min_length=1, max_length=100)
    field_value: str = Field(min_length=1, max_length=200)
    enabled: bool = True


class SemanticScopeRulesIn(RevisionIn):
    rules: list[SemanticScopeRuleIn] = Field(default_factory=list, max_length=200)


class SemanticHealthIssueIn(Input):
    status: str = Field(pattern=r'^(open|acknowledged|resolved)$')
    assignee: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=2000)


class SemanticHealthPolicyIn(Input):
    overdue_hours: int = Field(ge=1, le=720)
    escalation_hours: int = Field(ge=1, le=720)
    notification_channel: str = Field(default="in_app", pattern=r'^(in_app|webhook|email)$')
    notification_format: str = Field(default="generic", pattern=r'^(generic|wecom|dingtalk)$')


class SemanticWatermarkIn(RevisionIn):
    model_id: str = Field(default=BUILTIN_MODEL_ID, max_length=100)
    view: str | None = Field(default=None, max_length=100)
    column: str | None = Field(default=None, max_length=100)


class SemanticConnectionEnabledIn(RevisionIn):
    enabled: bool


class SemanticConnectionIn(Input):
    name: str = Field(min_length=1, max_length=100)
    connector: str = Field(pattern=r'^(sqlite|postgres|mysql|doris)$')
    database_name: str = Field(min_length=1, max_length=200)
    schema_name: str | None = Field(default=None, max_length=100)
    secret_ref: str | None = Field(default=None, max_length=200)
    sslmode: str | None = Field(
        default=None,
        pattern=r'^(disable|allow|prefer|require|verify-ca|verify-full)$',
    )
    config: dict | None = None


class SemanticAssetIn(Input):
    exposed: bool | None = None
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    grain: str | None = Field(default=None, max_length=300)
    expected_revision: int = Field(ge=0)


class DocumentIn(Input):
    request_id: str = Field(min_length=1, max_length=100)
    doc_id: str = Field(default='', max_length=100)
    version: str = Field(default='', max_length=40)
    title: str = Field(min_length=1, max_length=200)
    category: str
    effective_start: date
    effective_end: date | None = None
    read_scopes: list[str]
    source: str = Field(min_length=1, max_length=500000)

    @field_validator('effective_end', mode='before')
    @classmethod
    def empty_end(cls, value):
        return value or None


def guarded(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except AccessDenied as exc:
            return JSONResponse({'error': {'code': exc.code, 'message': exc.message}}, status_code=401 if exc.code == 'UNAUTHORIZED' else 403)
        except KeyError:
            return JSONResponse({'error': {'code': 'NOT_FOUND', 'message': '记录不存在或不在可维护范围内'}}, status_code=404)
        except sqlite3.IntegrityError:
            return JSONResponse({'error': {'code': 'TASK_BUSY', 'message': '已有同类任务执行中，请等待完成后重试'}}, status_code=409)
        except SemanticCatalogError as exc:
            return JSONResponse({'error': {'code': exc.code, 'message': exc.message}}, status_code=409)
        except (ValueError, MaintenanceError) as exc:
            return JSONResponse({'error': {'code': 'MAINTENANCE_CONFLICT', 'message': str(exc)}}, status_code=409)
        except PublicationError:
            return JSONResponse({'error': {'code': 'PUBLICATION_FAILED', 'message': '发布未完成，原活动版本保持不变，请查看任务报告'}}, status_code=409)
    return wrapped


def restore_maintenance_dataset(app, runtime):
    saved = runtime.get('maintenance.active')
    if saved:
        pointer = json.loads(saved)
        path = Path(pointer['path'])
        if not path.is_file() or dataset_fingerprint(path) != pointer['fingerprint']:
            raise RuntimeError('active dataset changed; refusing fallback')
        app.state.business_db_path, app.state.dataset_id = path, pointer['id']
        return True
    return False


def build_admin_workspace_router(
    app,
    store,
    audit,
    runtime,
    tasks,
    switch_dataset,
    *,
    release_service=None,
):
    router = APIRouter(prefix='/api/admin/workspace', tags=['maintenance'])
    root = Path(store._db_path).parent / 'maintenance-data'
    semantic_catalog = SemanticCatalogStore(store._db_path)
    app.state.semantic_catalog_store = semantic_catalog

    def actor(session, csrf=None, *, caps=(), write=False):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied('UNAUTHORIZED', '请重新登录')
        if write:
            import secrets
            sess = store.get_session(session)
            if not sess or not csrf or not secrets.compare_digest(csrf, sess.csrf_token):
                raise AccessDenied('CSRF_FAILED', '会话校验失败，请刷新后重试')
        if caps and not identity.capabilities.intersection(caps):
            raise AccessDenied()
        return identity

    def current():
        path = getattr(app.state, 'business_db_path', None)
        if path is None:
            return None
        path = Path(path)
        return {'id': str(app.state.dataset_id), 'path': str(path.resolve()), 'fingerprint': dataset_fingerprint(path)}

    def current_business_db() -> tuple[Path, str]:
        path = Path(getattr(app.state, "business_db_path", ""))
        if not path.is_file():
            raise SemanticCatalogError("DATABASE_UNAVAILABLE", "当前业务数据尚未就绪")
        return path, str(getattr(app.state, "dataset_id", "unknown"))

    def revision():
        return int(runtime.get('maintenance.data_revision') or 0)

    def check_db(pointer):
        path = Path(pointer['path'])
        if not path.is_file() or dataset_fingerprint(path) != pointer['fingerprint']:
            raise ValueError('数据文件已变化，请重新上传并校验')
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            if verify_published_views(conn) or validate_dm_views(conn):
                raise ValueError('数据契约不兼容，不能切换，请重新导入')

    def write_pointer(pointer, previous, expected, identity, task_id=None):
        with tasks.lock, state_connection(store._db_path, write=True) as conn:
            row = conn.execute("SELECT value FROM runtime_config WHERE key='maintenance.data_revision'").fetchone()
            value = int(row[0]) if row else 0
            if value != expected:
                raise ValueError('活动版本已被其他管理员切换，请刷新预览')
            for key, item in [('maintenance.active', json.dumps(pointer)), ('maintenance.previous', json.dumps(previous)), ('maintenance.data_revision', str(value+1))]:
                conn.execute('INSERT OR REPLACE INTO runtime_config(key,value,is_secret,updated_by,updated_at) VALUES (?,?,0,?,?)', (key, item, identity.user_id, datetime.now(timezone.utc).isoformat()))
            if task_id:
                changed = conn.execute("UPDATE maintenance_tasks SET state='activated',phase='activated',revision=revision+1 WHERE task_id=? AND state='ready'", (task_id,))
                if changed.rowcount != 1:
                    raise ValueError('候选状态已变化，请刷新后重试')
        switch_dataset(Path(pointer['path']), pointer['id'])
        audit.record(action='maintenance.data.switch', user_id=identity.user_id, trace_id=uuid.uuid4().hex, outcome='success', safe_details={'dataset_id': pointer['id']})
        return {'revision': value+1, 'dataset_id': pointer['id']}

    @router.get('/data')
    @guarded
    def data(session: str | None = Cookie(None)):
        identity = actor(session, caps={'publish_config'})
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        pointer = current()
        if pointer is None:
            return {'revision': revision(), 'active': None, 'can_restore': False,
                'tasks': [tasks.public(t) for t in tasks.list('data')], 'metrics': [], 'regions': []}
        with closing(sqlite3.connect(Path(pointer['path']).resolve().as_uri()+'?mode=ro', uri=True)) as conn:
            coverage = conn.execute('SELECT min(attributed_date),max(attributed_date),count(*) FROM dm_cash').fetchone()
            manifest = dict(conn.execute('SELECT key,value FROM dataset_manifest'))
            regions = [r[0] for r in conn.execute('SELECT region_code FROM dim_region')]
        catalog = load_catalog(catalog_path())
        caps = resolve_capabilities(catalog=catalog, database_path=Path(pointer['path']), identity=identity)
        return {'revision': revision(), 'active': {'dataset_id': pointer['id'], 'coverage': {'start': coverage[0], 'end': coverage[1]}, 'rows': coverage[2], 'imported_at': manifest.get('imported_at'), 'is_demo': manifest.get('is_demo', 'true') != 'false'},
            'can_restore': bool(json.loads(runtime.get('maintenance.previous') or 'null')), 'tasks': [tasks.public(t) for t in tasks.list('data')],
            'metrics': [{'id': c.metric_id, 'name': catalog.get(c.metric_id).name, 'available': c.available, 'reason': c.reason} for c in caps], 'regions': regions}

    @router.get('/semantic-catalog')
    @guarded
    def semantic_catalog_view(session: str | None = Cookie(None)):
        actor(session, caps={'publish_config'})
        database_path, dataset_id = current_business_db()
        return semantic_catalog.view(
            database_path=database_path,
            dataset_id=dataset_id,
        )

    @router.get('/semantic-catalog/catalog')
    @guarded
    def semantic_catalog_coverage(session: str | None = Cookie(None)):
        actor(session, caps={'publish_config'})
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(database_path=database_path, dataset_id=dataset_id)
        return semantic_catalog.validate(BUILTIN_MODEL_ID)

    @router.get('/semantic-catalog/source-check')
    @guarded
    def semantic_catalog_source_check(session: str | None = Cookie(None)):
        identity = actor(session, caps={'publish_config'})
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(database_path=database_path, dataset_id=dataset_id)
        result = semantic_catalog.check_source(database_path=database_path)
        audit.record(
            action='maintenance.semantic.source_check',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success' if result['ok'] else 'drift',
            safe_details={
                'connection_id': result['connection_id'],
                'changed': result['changed'],
            },
        )
        return result

    @router.patch('/semantic-catalog/health-issues/{issue_id}')
    @guarded
    def update_semantic_health_issue(
        issue_id: str,
        payload: SemanticHealthIssueIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        assignee = payload.assignee
        if assignee is None and payload.status == 'acknowledged':
            assignee = identity.user_id
        result = semantic_catalog.update_health_issue(
            issue_id,
            status=payload.status,
            assignee=assignee,
            note=payload.note,
            actor=identity.user_id,
        )
        audit.record(
            action='maintenance.semantic.health_issue',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={'issue_id': issue_id, 'status': payload.status},
        )
        return result

    @router.patch('/semantic-catalog/health-policy')
    @guarded
    def update_semantic_health_policy(
        payload: SemanticHealthPolicyIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        result = semantic_catalog.set_health_policy(
            overdue_hours=payload.overdue_hours,
            escalation_hours=payload.escalation_hours,
            notification_channel=payload.notification_channel,
            notification_format=payload.notification_format,
        )
        audit.record(
            action='maintenance.semantic.health_policy',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'overdue_hours': payload.overdue_hours,
                'escalation_hours': payload.escalation_hours,
                'notification_channel': payload.notification_channel,
                'notification_format': payload.notification_format,
            },
        )
        return result

    @router.post('/semantic-catalog/health-notifications/dispatch')
    @guarded
    def dispatch_semantic_health_notifications(
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        result = semantic_catalog.dispatch_health_notifications()
        audit.record(
            action='maintenance.semantic.health_notification_dispatch',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details=result,
        )
        return result

    @router.get('/semantic-catalog/release-impact')
    @guarded
    def semantic_catalog_release_impact(session: str | None = Cookie(None)):
        actor(session, caps={'publish_config'})
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(database_path=database_path, dataset_id=dataset_id)
        return semantic_catalog.release_impact()

    @router.post('/data-connections/{connection_id}/test')
    @guarded
    def test_data_connection(
        connection_id: str,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        database_path, _dataset_id = current_business_db()
        result = semantic_catalog.test_connection(
            connection_id,
            database_path=database_path,
        )
        audit.record(
            action='maintenance.semantic.connection_test',
            user_id=actor(session).user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success' if result['ok'] else 'failed',
            safe_details={'connection_id': connection_id},
        )
        return result

    @router.post('/data-connections', status_code=201)
    @guarded
    def create_data_connection(payload: SemanticConnectionIn, session: str | None = Cookie(None),
                               x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        result = semantic_catalog.create_connection(payload.model_dump(exclude_none=True))
        audit.record(action='maintenance.semantic.connection_create', user_id=identity.user_id,
                     trace_id=uuid.uuid4().hex, outcome='success',
                     safe_details={'connection_id': result['connection_id'], 'connector': result['connector']})
        return result

    @router.post('/data-connections/{connection_id}/discover')
    @guarded
    def discover_data_connection(
        connection_id: str,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.discover(
            connection_id,
            database_path=database_path,
        )
        audit.record(
            action='maintenance.semantic.discover',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'connection_id': connection_id,
                'objects': result['objects'],
                'columns': result['columns'],
            },
        )
        return result

    @router.patch('/data-connections/{connection_id}/watermark')
    @guarded
    def update_data_watermark(
        connection_id: str,
        payload: SemanticWatermarkIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.set_watermark(
            connection_id,
            model_id=payload.model_id,
            view=payload.view,
            column=payload.column,
            expected_revision=payload.expected_revision,
        )
        audit.record(
            action='maintenance.semantic.watermark',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'connection_id': connection_id,
                'view': result['watermark']['view'] if result['watermark'] else None,
                'column': result['watermark']['column'] if result['watermark'] else None,
            },
        )
        return result

    @router.get('/data-connections/{connection_id}/impact')
    @guarded
    def data_connection_impact(
        connection_id: str,
        session: str | None = Cookie(None),
    ):
        actor(session, caps={'publish_config'})
        return semantic_catalog.connection_impact(connection_id)

    @router.patch('/data-connections/{connection_id}/enabled')
    @guarded
    def update_data_connection_enabled(
        connection_id: str,
        payload: SemanticConnectionEnabledIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        result = semantic_catalog.set_connection_enabled(
            connection_id,
            enabled=payload.enabled,
            expected_revision=payload.expected_revision,
        )
        audit.record(
            action='maintenance.semantic.connection_state',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={'connection_id': connection_id, 'enabled': payload.enabled},
        )
        return result

    @router.delete('/data-connections/{connection_id}')
    @guarded
    def delete_data_connection(
        connection_id: str,
        expected_revision: int,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        semantic_catalog.delete_connection(
            connection_id, expected_revision=expected_revision
        )
        audit.record(
            action='maintenance.semantic.connection_delete',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={'connection_id': connection_id},
        )
        return {"deleted": True, "connection_id": connection_id}

    @router.patch('/semantic-catalog/fields/{field_key}')
    @guarded
    def update_semantic_field(
        field_key: str,
        payload: SemanticFieldIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        changes = payload.model_dump(exclude_none=True)
        expected_revision = changes.pop("expected_revision")
        field = semantic_catalog.update_field(
            field_key,
            changes,
            expected_revision=expected_revision,
        )
        audit.record(
            action='maintenance.semantic.field_update',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'model_id': BUILTIN_MODEL_ID,
                'field_key': field_key,
                'changed': sorted(changes),
            },
        )
        return field

    @router.patch('/semantic-catalog/connection')
    @guarded
    def update_semantic_connection(payload: SemanticModelConnectionIn, session: str | None = Cookie(None),
                                   x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(database_path=database_path, dataset_id=dataset_id)
        result = semantic_catalog.set_model_connection(
            payload.connection_id, expected_revision=payload.expected_revision
        )
        audit.record(action='maintenance.semantic.connection_select', user_id=identity.user_id,
                     trace_id=uuid.uuid4().hex, outcome='success',
                     safe_details={'model_id': BUILTIN_MODEL_ID, 'connection_id': payload.connection_id})
        return result

    @router.post('/semantic-catalog/fields', status_code=201)
    @guarded
    def create_semantic_field(payload: SemanticCreateIn, session: str | None = Cookie(None),
                              x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        path, dataset_id = current_business_db()
        with semantic_catalog.lock:
            semantic_catalog.seed_builtin(database_path=path, dataset_id=dataset_id)
            data = payload.model_dump(exclude_none=True)
            expected = data.pop('expected_revision')
            result = semantic_catalog.create_field(data, expected_revision=expected)
        audit.record(action='maintenance.semantic.create', user_id=identity.user_id,
                     trace_id=uuid.uuid4().hex, outcome='success', safe_details={'field_key': payload.field_key})
        return result

    @router.patch('/semantic-catalog/assets/{asset_name}/columns/{column_name}')
    @guarded
    def select_semantic_column(asset_name: str, column_name: str, payload: SemanticColumnIn,
                               session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        path, dataset_id = current_business_db()
        with semantic_catalog.lock:
            semantic_catalog.seed_builtin(database_path=path, dataset_id=dataset_id)
            result = semantic_catalog.update_column(
                asset_name,
                column_name,
                payload=payload.model_dump(exclude_none=True, exclude={'expected_revision'}),
                expected_revision=payload.expected_revision,
            )
        audit.record(action='maintenance.semantic.column', user_id=identity.user_id,
            trace_id=uuid.uuid4().hex, outcome='success', safe_details={'asset': asset_name, 'column': column_name, 'exposed': payload.exposed})
        return result

    @router.patch('/semantic-catalog/assets/{asset_name}/columns/{column_name}/sensitivity')
    @guarded
    def update_semantic_column_sensitivity(
        asset_name: str,
        column_name: str,
        payload: SemanticSensitivityIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        result = semantic_catalog.set_column_sensitivity(
            asset_name,
            column_name,
            level=payload.level,
            masking=payload.masking,
            expected_revision=payload.expected_revision,
        )
        audit.record(
            action='maintenance.semantic.sensitivity',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'asset': asset_name,
                'column': column_name,
                'level': payload.level,
            },
        )
        return result

    @router.patch('/semantic-catalog/scope')
    @guarded
    def update_semantic_scope(
        payload: SemanticScopeIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.set_scope_field(
            payload.field_key, expected_revision=payload.expected_revision
        )
        audit.record(
            action='maintenance.semantic.scope',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={'model_id': BUILTIN_MODEL_ID, 'field_key': payload.field_key},
        )
        return result

    @router.patch('/semantic-catalog/scope-rules')
    @guarded
    def update_semantic_scope_rules(
        payload: SemanticScopeRulesIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        result = semantic_catalog.replace_scope_rules(
            [rule.model_dump() for rule in payload.rules],
            expected_revision=payload.expected_revision,
        )
        audit.record(
            action='maintenance.semantic.scope_rules',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={'model_id': BUILTIN_MODEL_ID, 'rules': len(result['rules'])},
        )
        return result

    @router.patch('/semantic-catalog/assets/{asset_name}')
    @guarded
    def update_semantic_asset(
        asset_name: str,
        payload: SemanticAssetIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.update_asset(
            asset_name,
            payload.model_dump(exclude_none=True),
        )
        audit.record(
            action='maintenance.semantic.asset_update',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'asset_name': asset_name,
                'exposed': result['exposed'],
            },
        )
        return result

    @router.post('/semantic-catalog/publish')
    @guarded
    def publish_semantic_catalog(
        payload: RevisionIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.publish(
            expected_revision=payload.expected_revision,
            published_by=identity.user_id,
            install_model=(
                lambda **kwargs: SemanticCatalogStore.prepare_runtime(
                    release_service, **kwargs
                )
                if release_service is not None
                else False
            ),
        )
        audit.record(
            action='maintenance.semantic.publish',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'model_id': BUILTIN_MODEL_ID,
                'release_id': result['release']['release_id'],
                'fingerprint': result['release']['fingerprint'],
            },
        )
        return result

    @router.post('/semantic-catalog/rollback')
    @guarded
    def rollback_semantic_catalog(
        payload: RevisionIn,
        session: str | None = Cookie(None),
        x_csrf_token: str | None = Header(None),
    ):
        identity = actor(
            session, x_csrf_token, caps={'publish_config'}, write=True
        )
        database_path, dataset_id = current_business_db()
        semantic_catalog.seed_builtin(
            database_path=database_path,
            dataset_id=dataset_id,
        )
        result = semantic_catalog.rollback(
            expected_revision=payload.expected_revision,
            published_by=identity.user_id,
            install_model=(
                lambda **kwargs: SemanticCatalogStore.prepare_runtime(
                    release_service, **kwargs
                )
                if release_service is not None
                else False
            ),
        )
        audit.record(
            action='maintenance.semantic.rollback',
            user_id=identity.user_id,
            trace_id=uuid.uuid4().hex,
            outcome='success',
            safe_details={
                'model_id': BUILTIN_MODEL_ID,
                'release_id': result['release']['release_id'],
                'fingerprint': result['release']['fingerprint'],
            },
        )
        return result

    @router.get('/data/template')
    @guarded
    def template(session: str | None = Cookie(None)):
        actor(session, caps={'publish_config'})
        return Response(template_package(), media_type='application/zip', headers={'Content-Disposition': 'attachment; filename="cash-csv-template.zip"'})

    def run_import(task_id, payload):
        task = tasks.get(task_id)
        if task['state'] != 'queued':
            return
        tasks.update(task_id, phase='validating')
        try:
            report = import_package(payload, root/task_id)
            if report['ok']:
                info = task['payload']
                info['candidate_path'] = str((root/task_id/'business.sqlite').resolve())
                info['candidate_fingerprint'] = dataset_fingerprint(Path(info['candidate_path']))
                tasks.update(task_id, payload=info)
            tasks.finish(task_id, 'ready' if report['ok'] else 'failed', report)
        except Exception:
            logging.getLogger('aiyykf.maintenance').exception('import failed')
            tasks.finish(task_id, 'failed', {'ok': False, 'errors': [{'file': 'package.zip', 'row': 1, 'field': 'file', 'message': '导入未完成，请检查模板后重试'}]})

    @router.post('/data/import')
    @guarded
    def upload(payload: ImportIn, background: BackgroundTasks, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        raw = base64.b64decode(payload.content_base64, validate=True)
        if len(raw) > MAX_UPLOAD:
            raise ValueError('数据包超过8MB')
        task, created = tasks.create('data', identity.user_id, payload.request_id, {'fingerprint': hashlib.sha256(raw).hexdigest(), 'filename': payload.filename, 'base': current()})
        if created:
            background.add_task(run_import, task['task_id'], raw)
        return tasks.public(task)

    @router.post('/data/{task_id}/activate')
    @guarded
    def activate(task_id: str, payload: RevisionIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        with tasks.lock:
            task = tasks.get(task_id)
            if not task or task['kind'] != 'data':
                raise KeyError(task_id)
            if task['state'] != 'ready' or task['payload']['base'] != current():
                raise ValueError('候选或活动数据已变化，请重新校验')
            pointer = {'id': task_id, 'path': task['payload']['candidate_path'], 'fingerprint': task['payload']['candidate_fingerprint']}
            check_db(pointer)
            return write_pointer(pointer, current(), payload.expected_revision, identity, task_id)

    @router.post('/data/restore')
    @guarded
    def restore(payload: RevisionIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config'}, write=True)
        with tasks.lock:
            previous = runtime.get('maintenance.previous')
            if not previous:
                raise ValueError('没有可恢复的上一版本')
            pointer = json.loads(previous)
            if pointer is None:
                raise ValueError('没有可恢复的上一版本')
            check_db(pointer)
            return write_pointer(pointer, current(), payload.expected_revision, identity)

    @router.post('/tasks/{task_id}/cancel')
    @guarded
    def cancel(task_id: str, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        task = tasks.get(task_id)
        if not task:
            raise KeyError(task_id)
        identity = actor(session, x_csrf_token, caps={'publish_config'} if task['kind']=='data' else {'edit_documents'}, write=True)
        if task['kind'] != 'data' and task['owner'] != identity.user_id:
            raise KeyError(task_id)
        tasks.cancel(task_id)
        return tasks.public(tasks.get(task_id))

    def regions():
        active = semantic_catalog.active_snapshot()[1]
        if active and active.get('scope_rules'):
            return sorted({'CN-ALL'} | {
                str(rule['scope_value']) for rule in active['scope_rules']
                if rule.get('enabled', True)
            })
        try:
            with closing(sqlite3.connect(Path(app.state.business_db_path).resolve().as_uri()+'?mode=ro', uri=True)) as conn:
                return sorted({'CN-ALL'} | {r[0] for r in conn.execute('SELECT region_code FROM dim_region')})
        except (AttributeError, sqlite3.Error):
            return []

    @router.get('/accounts')
    @guarded
    def accounts(session: str | None = Cookie(None)):
        identity = actor(session, caps={'manage_identities'})
        authorize(identity, 'manage_grants')
        return {'accounts': list_accounts(store), 'roles': list(ROLES), 'regions': regions(), 'doc_scopes': sorted(READ_SCOPE_VOCABULARY)}

    @router.get('/embedding')
    @guarded
    def embedding(session: str | None = Cookie(None)):
        from ..core.runtime_config import resolve_embedding_settings
        from ..core.embedding_maintenance import embedding_revision
        actor(session,caps={'publish_config'})
        config=resolve_embedding_settings(runtime)
        return {'provider':config.provider or 'auto','base_url':config.base_url,'model':config.model,'api_key_set':bool(config.api_key),
            'revision':embedding_revision(runtime),'tasks':[tasks.public(t) for t in tasks.list('embedding')]}

    @router.post('/embedding')
    @guarded
    def save_embedding(payload: EmbeddingIn, background: BackgroundTasks,session: str | None = Cookie(None),x_csrf_token: str | None = Header(None)):
        from ..core.embedding_maintenance import candidate_values,embedding_revision,run_embedding_task
        identity=actor(session,x_csrf_token,caps={'publish_config'},write=True)
        config=candidate_values(runtime,payload.model_dump())
        previous=next((t for t in tasks.list('embedding') if t['owner']==identity.user_id and t['request_id']==payload.request_id),None)
        safe={k:v for k,v in config.items() if k!='api_key'}
        safe.update(key_hash=hashlib.sha256(config['api_key'].encode()).hexdigest(),expected_revision=payload.expected_revision)
        if previous is None and embedding_revision(runtime)!=payload.expected_revision:
            raise ValueError('检索配置已被修改，请刷新后重试')
        task,created=tasks.create('embedding',identity.user_id,payload.request_id,safe)
        if created:background.add_task(run_embedding_task,app,store,runtime,tasks,task['task_id'],config,identity)
        return tasks.public(task)

    @router.post('/accounts')
    @guarded
    def create_account(payload: AccountIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'manage_identities'}, write=True)
        values = payload.model_dump()
        user_id = values.pop('user_id')
        result = save_account(store, identity, user_id, **values, allowed_regions=regions())
        audit.record(action='maintenance.account.create', user_id=identity.user_id, trace_id=uuid.uuid4().hex, outcome='success', safe_details={'account': user_id})
        return result

    @router.patch('/accounts/{user_id}')
    @guarded
    def update_account(user_id: str, payload: AccountIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'manage_identities'}, write=True)
        values = payload.model_dump(exclude={'user_id'})
        result = save_account(store, identity, user_id, **values, allowed_regions=regions())
        audit.record(action='maintenance.account.update', user_id=identity.user_id, trace_id=uuid.uuid4().hex, outcome='success', safe_details={'account': user_id})
        return result

    def reviewable(identity):
        service = app.state.feedback_service
        if 'review_feedback' in identity.capabilities:
            return service.list_for_review(identity)
        from ..core.conversation_access import readable_documents
        readable = readable_documents(app, identity)
        result = []
        with state_connection(store._db_path) as conn:
            for item in reversed(service._all()):
                view = item.view
                row = conn.execute('SELECT dependencies_json FROM query_results WHERE result_id=? AND workspace=?', (view.result_id, 'knowledge')).fetchone()
                deps = json.loads(row[0]).get('documents', []) if row else []
                if deps and all(readable.get(d['version_id']) == d['content_hash'] for d in deps):
                    result.append(view)
        return result

    @router.get('/feedback')
    @guarded
    def feedback(session: str | None = Cookie(None)):
        identity = actor(session, caps={'review_feedback', 'review_document_feedback'})
        return {'items': [v.model_dump(mode='json') for v in reviewable(identity)]}

    @router.patch('/feedback/{feedback_id}')
    @guarded
    def handle_feedback(feedback_id: str, payload: FeedbackIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'review_feedback', 'review_document_feedback'}, write=True)
        if not any(v.feedback_id == feedback_id for v in reviewable(identity)):
            raise KeyError(feedback_id)
        result = app.state.feedback_service.handle(identity, feedback_id, state=payload.state, note=payload.note, expected_revision=payload.expected_revision)
        audit.record(action='maintenance.feedback.handle', user_id=identity.user_id, trace_id=uuid.uuid4().hex, outcome='success', safe_details={'feedback_id': feedback_id, 'state': payload.state})
        return result.model_dump(mode='json')

    @router.get('/feedback/{feedback_id}/evidence')
    @guarded
    def feedback_evidence(feedback_id: str, session: str | None = Cookie(None)):
        from ..core.conversation_access import readable_documents, catalog_fingerprint
        from ..core.history_access import parse_thread_access
        identity=actor(session,caps={'review_feedback','review_document_feedback'})
        feedback=next((v for v in reviewable(identity) if v.feedback_id==feedback_id),None)
        if feedback is None:
            raise KeyError(feedback_id)
        with state_connection(store._db_path) as conn:
            row=conn.execute('SELECT * FROM query_results WHERE result_id=?',(feedback.result_id,)).fetchone()
            if row is None:
                raise KeyError(feedback.result_id)
            access=parse_thread_access(row['access_json'])
            deps=json.loads(row['dependencies_json'])
            if not access or not access.dependencies_complete:
                raise ValueError('证据缺少可核验依赖，请联系提交人重新提问')
            if row['workspace']=='analysis':
                if 'run_analysis' not in identity.capabilities or not identity.data_scopes or (not identity.data_scopes.intersection({'*','CN-ALL'}) and not set(access.data_scopes)<=identity.data_scopes):
                    raise AccessDenied('SCOPE_DENIED','当前没有这份经营证据的阅读范围')
                if deps.get('dataset_fingerprint')!=current()['fingerprint'] or deps.get('catalog_fingerprint')!=catalog_fingerprint():
                    raise ValueError('证据对应数据或指标版本已变化，请重新核对')
            else:
                readable=readable_documents(app,identity)
                if not set(access.document_keys)<=set(readable) or any(readable.get(d['version_id'])!=d['content_hash'] for d in deps.get('documents',[])):
                    raise AccessDenied('SCOPE_DENIED','当前没有这份制度证据的阅读范围')
            question=conn.execute("SELECT u.content FROM messages a JOIN messages u ON a.thread_id=u.thread_id AND a.turn_id=u.turn_id AND u.role='user' WHERE a.result_id=? LIMIT 1",(feedback.result_id,)).fetchone()
            return {'workspace':row['workspace'],'question':question[0] if question else '', 'result':json.loads(row['snapshot_json'])}

    def publication():
        if not getattr(app.state, 'publication_store', None):
            app.state.publication_store = PublicationStore(Path(store._db_path).parent/'knowledge_publication.sqlite', active_dir=Path(store._db_path).parent/'active-corpus')
        return app.state.publication_store

    def manageable(identity, scopes):
        if not scopes or ('*' not in identity.doc_scopes and not set(scopes) <= identity.doc_scopes):
            raise AccessDenied('SCOPE_DENIED', '只能维护当前授予的完整可读范围')

    def document_categories(identity):
        from types import SimpleNamespace
        # Keep baseline categories even after retirement; never expose an unreadable category.
        from ..core.assets import corpus_dir
        baseline = Path(getattr(app.state, 'corpus_dir', None) or corpus_dir())
        categories = set()
        for source in {baseline, Path(_app_corpus_dir(app))}:
            categories.update(doc.category for doc in allowed_documents(
                SimpleNamespace(identity=identity), load_corpus(source)))
        return sorted(categories)

    def document_task(identity, task_id):
        task = tasks.get(task_id)
        if not task or task['kind'] != 'document' or task['owner'] != identity.user_id:
            raise KeyError(task_id)
        manageable(identity, task['payload']['metadata']['read_scopes'])
        return task

    @router.get('/documents')
    @guarded
    def documents(session: str | None = Cookie(None)):
        from types import SimpleNamespace
        identity = actor(session, caps={'edit_documents', 'view_documents'})
        docs = allowed_documents(SimpleNamespace(identity=identity), load_corpus(_app_corpus_dir(app)))
        rows = [{**full_document(doc), 'read_scopes': list(doc.read_scopes), 'can_manage': '*' in identity.doc_scopes or set(doc.read_scopes)<=identity.doc_scopes} for doc in docs]
        own = [tasks.public(t) | {'draft': {'title': t['payload']['metadata']['title'], 'metadata': t['payload']['metadata'], 'source': t['payload']['source']}} for t in tasks.list('document') if t['owner']==identity.user_id and ('*' in identity.doc_scopes or set(t['payload']['metadata']['read_scopes'])<=identity.doc_scopes)]
        return {'documents': rows, 'tasks': own, 'revision': publication().revision, 'categories': document_categories(identity), 'read_scopes': sorted(identity.doc_scopes & READ_SCOPE_VOCABULARY), 'can_publish': bool(identity.capabilities.intersection({'publish_config','publish_documents'}))}

    @router.post('/documents')
    @guarded
    def draft(payload: DocumentIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'edit_documents'}, write=True)
        manageable(identity, payload.read_scopes)
        if payload.category not in document_categories(identity):
            raise ValueError('请选择有效制度分类')
        doc_id = payload.doc_id or 'POL-' + uuid.uuid4().hex[:10]
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', doc_id):
            raise ValueError('制度编号格式无效')
        version = payload.version or '1.0'
        if not re.fullmatch(r'v?\d+(?:\.\d+){0,2}', version):
            raise ValueError('版本号使用数字，可带v前缀，例如1.0或v1.0')
        if payload.effective_end and payload.effective_end < payload.effective_start:
            raise ValueError('失效日期不能早于生效日期')
        from types import SimpleNamespace
        existing = [d for d in load_corpus(_app_corpus_dir(app)) if d.doc_id == doc_id]
        for doc in existing:
            manageable(identity, doc.read_scopes)
        meta = {'doc_id': doc_id, 'version': version, 'title': payload.title.strip(), 'category': payload.category, 'status': 'active',
            'effective_range': f"{payload.effective_start.isoformat()}/{payload.effective_end.isoformat() if payload.effective_end else '9999-12-31'}", 'applicability_event': '*', 'read_scopes': payload.read_scopes}
        info = {'metadata': meta, 'source': payload.source, 'base_revision': publication().revision}
        # Generated identity must remain stable for a retried draft submission.
        previous = next((t for t in tasks.list('document') if t['owner']==identity.user_id and t['request_id']==payload.request_id), None)
        if previous and not payload.doc_id:
            info['metadata']['doc_id'] = previous['payload']['metadata']['doc_id']
        task, created = tasks.create('document', identity.user_id, payload.request_id, info, state='draft')
        return tasks.public(task)

    def publish_task(task_id, identity):
        task = document_task(identity, task_id)
        try:
            current_identity = store._load_identity(identity.user_id)
            if not current_identity or current_identity.grant_revision != identity.grant_revision:
                raise AccessDenied()
            manageable(current_identity, task['payload']['metadata']['read_scopes'])
            info = task['payload']
            pub = publication()
            candidate_id = pub.create_document_candidate(info['source'], info['metadata'], identity=current_identity)
            report = pub.validate_candidate(candidate_id, reviewer=current_identity.user_id, supersede=True)
            if not report.get('ok'):
                tasks.finish(task_id, 'failed', {'ok': False, 'message': '制度校验未通过', 'validation': report})
                return
            with tasks.lock:
                if tasks.get(task_id)['state'] != 'running':
                    return
                tasks.update(task_id, phase='publishing')
                tasks.update(task_id, payload={**info,'candidate_id':candidate_id})
                from ..core.assets import corpus_dir
                from ..knowledge.publication_index import snapshot_index_builder, record_snapshot_index, snapshot_marker
                build_index=snapshot_index_builder(app,runtime,pub.active_dir)
                def index_and_authorize(snapshot):
                    build_index(snapshot)
                    latest=store._load_identity(identity.user_id)
                    if not latest or latest.grant_revision!=identity.grant_revision:
                        raise AccessDenied('SCOPE_DENIED','发布期间授权已变化')
                result = pub.publish_candidate(candidate_id, identity=current_identity, expected_revision=info['base_revision'], base_dir=Path(getattr(app.state, 'corpus_dir', None) or corpus_dir()), preserve_versions=True, snapshot_indexer=index_and_authorize)
                tasks.finish(task_id, 'published', {'ok': True, 'message': '制度已发布', 'local_searchable': True, 'vector_state': snapshot_marker(app)['mode'], 'version_id': f"{info['metadata']['doc_id']}@{info['metadata']['version']}", 'publication_revision': result['revision']})
                try:
                    record_snapshot_index(app,runtime)
                except Exception:
                    logging.getLogger('aiyykf.maintenance').exception('index diagnostics persistence failed after publish')
            audit.record(action='maintenance.document.publish', user_id=identity.user_id, trace_id=task_id, outcome='success', safe_details={'doc_id': info['metadata']['doc_id']})
        except Exception:
            logging.getLogger('aiyykf.maintenance').exception('publication failed')
            tasks.finish(task_id, 'failed', {'ok': False, 'message': '检查或发布失败，原活动快照未被本任务替换；请刷新并核对版本或生效期后重试'})

    @router.post('/documents/{task_id}/publish')
    @guarded
    def publish(task_id: str, background: BackgroundTasks, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config', 'publish_documents'}, write=True)
        authorize(identity, 'edit_documents')
        task = document_task(identity, task_id)
        with tasks.lock:
            task = document_task(identity, task_id)
            if task['state'] == 'published':
                return tasks.public(task)
            if task['state'] not in {'draft'}:
                raise ValueError('任务已执行；失败或中断请从原草稿创建重试')
            tasks.update(task_id, phase='validating')
        background.add_task(publish_task, task_id, identity)
        return tasks.public(tasks.get(task_id))

    @router.post('/documents/{doc_id}/{version}/retire')
    @guarded
    def retire(doc_id: str, version: str, payload: RevisionIn, session: str | None = Cookie(None), x_csrf_token: str | None = Header(None)):
        identity = actor(session, x_csrf_token, caps={'publish_config', 'publish_documents'}, write=True)
        authorize(identity, 'edit_documents')
        docs = [d for d in load_corpus(_app_corpus_dir(app)) if d.doc_id==doc_id and d.version==version]
        if not docs:
            raise KeyError(doc_id)
        manageable(identity, docs[0].read_scopes)
        pub = publication()
        with tasks.lock, pub._lock:
            if pub.revision != payload.expected_revision:
                raise ValueError('制度版本已变化，请刷新')
            from ..core.assets import corpus_dir
            from ..knowledge.publication_index import snapshot_index_builder, record_snapshot_index
            result = pub.retire_version(doc_id, version, identity=identity, preserve_versions=True, base_dir=Path(getattr(app.state,'corpus_dir',None) or corpus_dir()), snapshot_indexer=snapshot_index_builder(app,runtime,pub.active_dir))
            record_snapshot_index(app,runtime)
        audit.record(action='maintenance.document.retire', user_id=identity.user_id, trace_id=uuid.uuid4().hex, outcome='success', safe_details={'doc_id': doc_id})
        return result

    return router

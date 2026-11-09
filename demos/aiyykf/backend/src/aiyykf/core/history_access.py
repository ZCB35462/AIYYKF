"""历史访问依赖（计划 12 §2.1、14 Task P01）：ThreadAccess + require_thread_access。

读取历史（列表/详情/恢复）前用**当前身份与权限修订**核验当时记录的依赖；
旧 access_json 为空、解析失败或依赖不全，一律失败关闭 —— 不返回旧内容，
也绝不删除旧记录（隐藏/409 HISTORY_REAUTH_REQUIRED）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .identity import AccessDenied, Identity

REAUTH_CODE = "HISTORY_REAUTH_REQUIRED"


class ThreadAccess(BaseModel):
    """一条历史记录生成时的访问依赖（由 query result / K02 / 当前权限生成）。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    grant_revision: int
    data_scopes: list[str] = Field(default_factory=list)
    document_keys: list[str] = Field(default_factory=list)
    dependencies_complete: bool = False


def parse_thread_access(raw: str | None) -> ThreadAccess | None:
    """空串/旧 JSON 解析失败 → None（旧不可核验数据），失败关闭、不抛异常。"""
    if not raw or not raw.strip():
        return None
    try:
        return ThreadAccess.model_validate_json(raw)
    except Exception:
        return None


def require_thread_access(
    access: ThreadAccess | None,
    identity: Identity,
    readable_document_keys: set[str] | None = None,
) -> None:
    """无完整依赖、权限修订变化、范围/文档不再可读 → AccessDenied。"""
    if access is None or not access.dependencies_complete:
        raise AccessDenied(REAUTH_CODE, "历史缺少可核验依赖，请重新提问")
    if access.grant_revision != identity.grant_revision:
        raise AccessDenied(REAUTH_CODE, "权限已变化，请重新提问")
    if not ({"*", "CN-ALL"} & set(identity.data_scopes)):
        if not set(access.data_scopes) <= set(identity.data_scopes):
            raise AccessDenied(REAUTH_CODE, "历史数据范围不再可读")
    if access.document_keys:
        if readable_document_keys is None or not set(access.document_keys) <= set(
            readable_document_keys
        ):
            raise AccessDenied(REAUTH_CODE, "历史文档不再可读")

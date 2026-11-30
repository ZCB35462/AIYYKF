"""Personal whitelist preferences (T19).

Rules (plan 01 T19):
- Only display unit / supported chart / authorized default filter are personal.
- Personal prefs cannot change shared formulas or the metric catalog.
- set_preference uses expected_revision optimistic concurrency (per user).
- Deleting a pref does not destroy explicitly specified historical conditions.
- Turn-explicit conditions take priority over stored defaults.
"""

from __future__ import annotations

from typing import Any
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..core.identity import Identity, AccessDenied

# Plan: 金额单位 / 受支持图表 / 有权默认筛选 — nothing formula-related.
ALLOWED_PREFERENCE_KEYS = frozenset(
    {
        "amount_display_unit",
        "chart_type",
        "default_filter_scope",
        # 交付包 V1.1 规则7：关闭后分析回答整块移除业务推演（on/off）
        "deduction_enabled",
    }
)

_ALLOWED_VALUES: dict[str, frozenset[str]] = {
    # yuan=元, wan=万元（仅显示换算，不改整数分事实）, cent=分
    "amount_display_unit": frozenset({"yuan", "wan", "cent"}),
    # G1-A/G1-C：饼图上线后白名单扩到含 pie（渲染侧对不适用数据自动回退）
    "chart_type": frozenset({"bar", "line", "pie", "table"}),
    "deduction_enabled": frozenset({"on", "off"}),
    # default_filter_scope: any authorized scope string; empty clears
}

# Keys that must never be settable via personal prefs (shared formulas/catalog).
_FORMULA_LIKE = frozenset(
    {
        "formula",
        "metric_formula",
        "metric_catalog",
        "catalog",
        "shared_formula",
    }
)


class UnknownPreferenceKey(Exception):
    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"preference key not in personal whitelist: {key}")


class PreferenceValueTypeError(Exception):
    def __init__(self, key: str, value: Any) -> None:
        self.key = key
        self.value = value
        super().__init__(f"invalid value for preference {key}: {value!r}")


class PreferenceView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str
    key: str
    value: str
    revision: int
    shared_formula: str | None = None  # always None; prefs never carry formulas


class PreferenceService:
    """In-memory per-user preference store. Never touches shared catalog."""

    def __init__(self, *, db_path: Path | str | None = None) -> None:
        # user_id -> key -> PreferenceView
        self._prefs: dict[str, dict[str, PreferenceView]] = {}
        # user_id -> revision counter (optimistic concurrency)
        self._revisions: dict[str, int] = {}
        # user_id -> list of explicitly specified historical business conditions
        self._explicit_conditions: dict[str, list[dict[str, Any]]] = {}
        self._db_path = Path(db_path) if db_path is not None else None
        if self._db_path is not None:
            from ..core.state_db import initialize_state
            initialize_state(self._db_path)

    def _read(self, user_id: str) -> tuple[dict, int, list]:
        from ..core.state_db import state_connection
        with state_connection(self._db_path) as conn:
            row = conn.execute("SELECT preferences_json,preferences_revision,explicit_conditions_json FROM accounts WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            raise KeyError(user_id)
        return json.loads(row[0]), row[1], json.loads(row[2])

    def set_preference(
        self,
        identity: Identity,
        key: str,
        value: str,
        *,
        expected_revision: int,
    ) -> PreferenceView:
        self._check_key(key)
        self._check_value(key, value)
        if key == "default_filter_scope" and value and not ({"CN-ALL", "*"} & set(identity.data_scopes)) and value not in identity.data_scopes:
            raise AccessDenied("SCOPE_DENIED", "默认筛选不能扩大数据范围")

        if self._db_path is not None:
            from ..core.state_db import state_connection
            with state_connection(self._db_path, write=True) as conn:
                row = conn.execute("SELECT preferences_json,preferences_revision FROM accounts WHERE user_id=?", (identity.user_id,)).fetchone()
                if row is None:
                    raise KeyError(identity.user_id)
                if row[1] != expected_revision:
                    raise ValueError("revision mismatch")
                view = PreferenceView(user_id=identity.user_id, key=key, value=value, revision=row[1]+1)
                prefs = json.loads(row[0])
                prefs[key] = view.model_dump()
                conn.execute("UPDATE accounts SET preferences_json=?,preferences_revision=? WHERE user_id=?",
                    (json.dumps(prefs), view.revision, identity.user_id))
                return view

        user_id = identity.user_id
        current = self._revisions.get(user_id, 0)
        if expected_revision != current:
            raise ValueError(
                f"revision mismatch: expected {expected_revision}, current {current}"
            )

        new_revision = current + 1
        view = PreferenceView(
            user_id=user_id,
            key=key,
            value=value,
            revision=new_revision,
            shared_formula=None,
        )
        self._prefs.setdefault(user_id, {})[key] = view
        self._revisions[user_id] = new_revision
        return view

    def get_preference(
        self, identity: Identity, key: str
    ) -> PreferenceView | None:
        self._check_key(key)
        if self._db_path is not None:
            raw = self._read(identity.user_id)[0].get(key)
            return PreferenceView(**raw) if raw else None
        return self._prefs.get(identity.user_id, {}).get(key)

    def list_mine(self, identity: Identity) -> dict[str, str]:
        if self._db_path is not None:
            return {k: v["value"] for k, v in self._read(identity.user_id)[0].items()}
        return {k: v.value for k, v in self._prefs.get(identity.user_id, {}).items()}

    def delete_preference(self, identity: Identity, key: str) -> None:
        """Remove a personal pref. Does NOT destroy historical explicit conditions."""
        self._check_key(key)
        user_id = identity.user_id
        if self._db_path is not None:
            from ..core.state_db import state_connection
            with state_connection(self._db_path, write=True) as conn:
                row = conn.execute("SELECT preferences_json FROM accounts WHERE user_id=?", (user_id,)).fetchone()
                if row is None:
                    raise KeyError(user_id)
                prefs = json.loads(row[0])
                prefs.pop(key, None)
                conn.execute("UPDATE accounts SET preferences_json=?,preferences_revision=preferences_revision+1 WHERE user_id=?", (json.dumps(prefs), user_id))
            return
        self._prefs.get(user_id, {}).pop(key, None)
        # revision still advances so clients can observe the change
        self._revisions[user_id] = self._revisions.get(user_id, 0) + 1

    def current_revision(self, identity: Identity) -> int:
        if self._db_path is not None:
            return self._read(identity.user_id)[1]
        return self._revisions.get(identity.user_id, 0)

    # -- historical explicit conditions (survive pref delete) ----------------

    def record_explicit_condition(
        self, user_id: str, condition: dict[str, Any]
    ) -> None:
        if self._db_path is not None:
            from ..core.state_db import state_connection
            with state_connection(self._db_path, write=True) as conn:
                row = conn.execute("SELECT explicit_conditions_json FROM accounts WHERE user_id=?", (user_id,)).fetchone()
                if row is None:
                    raise KeyError(user_id)
                conditions = json.loads(row[0]) + [dict(condition)]
                conn.execute("UPDATE accounts SET explicit_conditions_json=? WHERE user_id=?", (json.dumps(conditions), user_id))
            return
        self._explicit_conditions.setdefault(user_id, []).append(dict(condition))

    def list_explicit_conditions(self, user_id: str) -> list[dict[str, Any]]:
        if self._db_path is not None:
            return self._read(user_id)[2]
        return list(self._explicit_conditions.get(user_id, []))

    def effective_scope(
        self, user_id: str, *, turn_explicit: dict[str, str] | None = None
    ) -> dict[str, str]:
        """Turn-explicit conditions win over stored defaults."""
        base = ({k: v["value"] for k, v in self._read(user_id)[0].items()} if self._db_path is not None
                else {k: v.value for k, v in self._prefs.get(user_id, {}).items()})
        if turn_explicit:
            base.update(turn_explicit)
        return base

    # -- guards ---------------------------------------------------------------

    def _check_key(self, key: str) -> None:
        if key in _FORMULA_LIKE or key not in ALLOWED_PREFERENCE_KEYS:
            # personal prefs can never modify shared formulas
            raise UnknownPreferenceKey(key)

    def _check_value(self, key: str, value: str) -> None:
        allowed = _ALLOWED_VALUES.get(key)
        if allowed is not None and value not in allowed:
            raise PreferenceValueTypeError(key, value)
        if key == "default_filter_scope" and not isinstance(value, str):
            raise PreferenceValueTypeError(key, value)

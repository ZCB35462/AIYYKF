"""T02-persist: AccountStore backed by app_state.sqlite (survives restart)."""

from __future__ import annotations

from pathlib import Path

from aiyykf.core.identity import AccountStore, hash_password, verify_password


def test_password_hash_roundtrip() -> None:
    h = hash_password("secret-1")
    assert verify_password("secret-1", h) is True
    assert verify_password("wrong", h) is False


def test_account_store_persists_across_restart(tmp_path: Path) -> None:
    db = tmp_path / "var" / "app_state.sqlite"
    store1 = AccountStore(db_path=db)
    store1.seed_demo_accounts()
    identity = store1.verify_login("ops_east", "demo-ops-east")
    assert identity is not None
    session = store1.create_session(identity)

    # simulate process restart
    store2 = AccountStore(db_path=db)
    restored = store2.identity_for_session(session.session_id)
    assert restored is not None
    assert restored.user_id == "ops_east"
    assert "run_analysis" in restored.capabilities


def test_revoke_grants_persists(tmp_path: Path) -> None:
    db = tmp_path / "var" / "app_state.sqlite"
    store = AccountStore(db_path=db)
    store.seed_demo_accounts()
    identity = store.verify_login("ops_east", "demo-ops-east")
    assert identity is not None
    session = store.create_session(identity)
    store.revoke_user_grants("ops_east")

    # new store instance still sees revoked grants
    store2 = AccountStore(db_path=db)
    assert store2.identity_for_session(session.session_id) is None
    login = store2.verify_login("ops_east", "demo-ops-east")
    assert login is not None
    assert "run_analysis" not in login.capabilities


def test_settings_ready_sees_app_state(tmp_path: Path) -> None:
    from aiyykf.core.settings import Settings

    db = tmp_path / "var" / "app_state.sqlite"
    store = AccountStore(db_path=db)
    store.seed_demo_accounts()

    settings = Settings(root=tmp_path, qdrant_port=59999)
    object.__setattr__(settings, "_dependency_checker", None)
    status = settings.dependency_status()
    assert status["business_db"] is True

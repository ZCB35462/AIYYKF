"""AccountStore / RuntimeConfigStore 的线程安全（2026-11-08 事故收口）。

事故经过（实测复现，非推测）：

前端归因卡一次发 6 个并发查询（`AnalysisPage.tsx` 的 `runAttribution` 里
的 `Promise.all`），FastAPI 的同步端点跑在 anyio 线程池里 —— 8 个线程
同时用同一条 sqlite 连接。sqlite3 直接抛异常：

- `InterfaceError: bad parameter or other API misuse`（连接内部状态被踩坏）
- `IndexError: tuple index out of range`（row 读到半截，`row["col"]` 取不到）

实测数据：

- 8 线程 × 200 次 `identity_for_session` -> **532 次异常**
  （InterfaceError 312 + IndexError 220）
- 同 6 个查询并发打到 HTTP 层 -> **5 个失败**（403 / 500 / 401）
- 同 6 个查询串行 -> **6 个全部 200**

注意 401 的来源：并发下 `identity_for_session` 读到的 session 不完整，
于是走了 `revoke_session` 分支，把**别人正在用的会话删掉了** ——
登录态被并发请求互相踢掉，这比 500 更隐蔽。

修法：给两个 store 各加一把 `threading.RLock`，把所有连接访问串行化。
**不是**改成 thread-local 连接 —— 那会让 sessions 表分裂成多份，
登录态互相看不见（那才是真的把 bug 换了个形状）。
"""

from __future__ import annotations

import threading
from pathlib import Path

from aiyykf.core.identity import AccountStore
from aiyykf.core.runtime_config import RuntimeConfigStore


def _hammer(fn, *, threads: int = 8, rounds: int = 200) -> list[BaseException]:
    """并发跑 fn，收集异常 —— 修复前这里会收到几百个。"""
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(rounds):
            try:
                fn()
            except BaseException as exc:  # noqa: BLE001 — 这里就是要收集异常
                with lock:
                    errors.append(exc)

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for t in workers:
        t.start()
    for t in workers:
        t.join()
    return errors


def test_reading_a_session_concurrently_never_raises(tmp_path: Path) -> None:
    """核心回归点：并发读会话不能抛 sqlite 异常。

    修复前实测 532 次异常（InterfaceError 312 + IndexError 220）。
    """
    store = AccountStore(db_path=tmp_path / "app_state.sqlite")
    try:
        store.seed_demo_accounts()
        identity = store._load_identity("ops_east")
        assert identity is not None
        session = store.create_session(identity)

        errors = _hammer(lambda: store.identity_for_session(session.session_id))

        assert errors == [], f"{len(errors)} concurrent errors: {errors[:3]}"
    finally:
        store.close()


def test_concurrent_reads_never_invalidate_a_live_session(tmp_path: Path) -> None:
    """并发读**不能把会话踢掉**。

    修复前 `identity_for_session` 会因为读到半截 row 而走 revoke_session，
    结果是并发请求互相踢掉登录态（实测表现为大量 401）。
    """
    store = AccountStore(db_path=tmp_path / "app_state.sqlite")
    try:
        store.seed_demo_accounts()
        identity = store._load_identity("ops_east")
        assert identity is not None
        session = store.create_session(identity)

        errors = _hammer(lambda: store.identity_for_session(session.session_id))
        assert errors == []

        # 会话必须还在，而且仍然能换回身份
        assert store.get_session(session.session_id) is not None
        assert store.identity_for_session(session.session_id) is not None
    finally:
        store.close()


def test_concurrent_logins_all_succeed(tmp_path: Path) -> None:
    """并发登录不能互相失败 —— 密码哈希与插入会话都要正确。"""
    store = AccountStore(db_path=tmp_path / "app_state.sqlite")
    try:
        store.seed_demo_accounts()
        results: list[object] = []
        lock = threading.Lock()

        def worker() -> None:
            ident = store.verify_login("ops_east", "demo-ops-east")
            assert ident is not None
            sess = store.create_session(ident)
            with lock:
                results.append(sess.session_id)

        workers = [threading.Thread(target=worker) for _ in range(8)]
        for t in workers:
            t.start()
        for t in workers:
            t.join()

        assert len(results) == 8
        assert len(set(results)) == 8, "会话 id 必须互不相同"
    finally:
        store.close()


def test_the_runtime_config_store_is_thread_safe(tmp_path: Path) -> None:
    """同一条连接、同一种踩法 —— runtime_config 也必须加锁。"""
    store = RuntimeConfigStore(db_path=tmp_path / "app_state.sqlite")
    try:
        store.set("model.name", "flash")
        errors = _hammer(lambda: store.get("model.name"))
        assert errors == [], f"{len(errors)} concurrent errors: {errors[:3]}"

        errors = _hammer(lambda: store.snapshot(), threads=4, rounds=100)
        assert errors == [], f"{len(errors)} concurrent errors: {errors[:3]}"
        assert store.get("model.name") == "flash"
    finally:
        store.close()

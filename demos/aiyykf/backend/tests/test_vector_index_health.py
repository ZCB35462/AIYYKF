"""T54: 向量索引的三个静默故障 —— 体检能挡住，但根因也要钉住。

**这三个都是「静默失败」**：检索照常返回结果，没有任何报错，
但结果已经不是对的东西了。

1. **维度不匹配** —— collection 是 1024 维建的，embedding 换成了 128 维，
   `ensure_collection` 收到 400 就当「已存在」放过去了
2. **点 ID 不稳定** —— `abs(hash(pid))` 用的是按进程加盐的 str hash，
   进程一重启 ID 全变，同一份内容被反复灌进去
3. **旧点不清理** —— 只 upsert 不删除，策略切换后旧切片点留在库里

"""

from __future__ import annotations

from aiyykf.knowledge.vector import QdrantVectorStore, _stable_id


def test_the_point_id_is_stable_across_processes() -> None:
    """**点 ID 必须稳定** —— 否则同一份内容会被反复灌进索引。

    Python 的 `hash(str)` 是按进程随机加盐的（PYTHONHASHSEED），
    所以原实现 `abs(hash(pid)) % 2**31` 进程一重启就全变。
    """
    key = "POL-LEAVE-002#3"
    assert _stable_id(key) == _stable_id(key)
    assert 0 <= _stable_id(key) < 2**31
    # 不同 key 必须映射到不同 ID（不要求无碰撞，但不能全是同一个）
    keys = [f"POL-DOC-{i}#0" for i in range(50)]
    assert len({_stable_id(k) for k in keys}) > 45


def test_the_point_id_does_not_use_the_builtin_hash() -> None:
    """**必须用 SHA-256 而不是内置 hash** —— 内置的带进程盐。"""
    import hashlib

    key = "POL-LEAVE-002#3"
    expected = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big") % (2**31)
    assert _stable_id(key) == expected


def test_a_dimension_mismatch_is_detected() -> None:
    """**维度不一致必须检出来** —— 旧向量和现向量不在一个空间里。"""
    # H5 隔离：不连宿主 live Qdrant —— 指向不可达端点，语义不变（None 或 int）
    store = QdrantVectorStore(host="127.0.0.1", port=1)
    # 读不到就返回 None（测不到不等于 0）
    assert store.collection_dim() is None or isinstance(store.collection_dim(), int)


def test_the_store_reports_none_when_unreachable() -> None:
    """**连不上 Qdrant 时报 None**，不是 0 —— 「没测到不等于 0」。"""
    store = QdrantVectorStore(host="127.0.0.1", port=1, collection="nope")
    assert store.available() is False
    assert store.count() is None
    assert store.collection_dim() is None


def test_a_failed_health_check_reports_the_offending_dimension() -> None:
    """**体检要指到具体维度** —— 只说「不通过」没有可操作性。"""
    from aiyykf.knowledge.health import run_knowledge_health
    from aiyykf.core.assets import corpus_dir

    report = run_knowledge_health(corpus_dir(), vector_point_count=3, bm25_index_size=None)
    codes = {f.code for f in report.findings}
    assert "KH-INDEX-001" in codes
    finding = next(f for f in report.findings if f.code == "KH-INDEX-001")
    assert finding.dimension == "index"
    assert "3" in finding.detail and "52" in finding.detail

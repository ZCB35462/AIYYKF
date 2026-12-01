"""Optional Qdrant vector store for T10 dense retrieval."""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from typing import Any


def _stable_id(key: str) -> int:
    """**稳定的点 ID** —— 同一个 chunk_id 永远映射到同一个整数 ID。

    原来用的是 `abs(hash(pid)) % (2**31)`，
    而 **Python 的 str hash 是按进程随机加盐的**（PYTHONHASHSEED）——
    进程一重启，ID 全变，同一个 chunk 会被当成新点再灌一遍，
    **collection 里堆的是同一份内容的重复点**。

    这就是「索引点数和块数对不上」的另一个来源。
    """
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % (2**31)


class QdrantVectorStore:
    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 6333,
        collection: str = "aiyykf-chunks",
    ) -> None:
        self.base = f"http://{host}:{port}"
        self.collection = collection

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base}/readyz", timeout=1.5) as resp:
                return resp.status == 200
        except Exception:
            return False

    def _req(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.base}{path}", data=data, method=method, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def collection_dim(self) -> int | None:
        """collection 的向量维度。读不到返回 None。"""
        try:
            res = self._req("GET", f"/collections/{self.collection}")
        except Exception:
            return None
        result = res.get("result") or {}
        params = (result.get("config") or {}).get("params") or {}
        vectors = params.get("vectors") or {}
        size = vectors.get("size")
        return int(size) if isinstance(size, int) else None

    def ensure_collection(self, dim: int) -> bool:
        """确保 collection 存在且维度一致。返回是否重建过。

        **维度不一致必须重建，不能静默吞掉。**

        实测踩过：collection 是用 1024 维的真实 embedding 建的，
        后来 embedding provider 换成了 128 维的 hash-v1 兜底，
        `ensure_collection` 收到 400 就当作「已存在」放过去了 ——
        结果 upsert 全部 400 失败，**索引从此再也没更新过**，
        而检索照常返回结果，没有任何报错。

        **维度不同的索引里全是另一个向量空间的旧向量 ——
        拿它做相似度检索，结果是没有意义的。**
        """
        if getattr(self, 'read_only', False):
            raise RuntimeError('Published index is read-only; build a candidate instead')
        existing = self.collection_dim()
        if existing is not None and existing != dim:
            # 维度对不上 —— 旧向量没有参考价值，直接重建
            self.drop()
            self._req(
                "PUT",
                f"/collections/{self.collection}",
                {"vectors": {"size": dim, "distance": "Cosine"}},
            )
            return True
        try:
            self._req(
                "PUT",
                f"/collections/{self.collection}",
                {"vectors": {"size": dim, "distance": "Cosine"}},
            )
        except urllib.error.HTTPError as exc:
            # 400/409 均为「collection 已存在」(不同 Qdrant 版本语义不同)
            if exc.code not in (400, 409):
                raise
        return False

    def upsert(self, points: list[tuple[str, list[float], dict[str, Any]]]) -> None:
        if getattr(self, 'read_only', False):
            raise RuntimeError('Published index is read-only; build a candidate instead')
        payload = {
            "points": [
                {"id": _stable_id(pid), "vector": vec, "payload": {**meta, "point_key": pid}}
                for pid, vec, meta in points
            ]
        }
        # use string ids via payload mapping; Qdrant wants uint64/uuid — map stable
        self._req("PUT", f"/collections/{self.collection}/points?wait=true", payload)

    def count(self) -> int | None:
        """collection 的点数。读不到返回 None（**测不到不等于 0**）。"""
        try:
            res = self._req("GET", f"/collections/{self.collection}")
        except Exception:
            return None
        result = res.get("result") or {}
        count = result.get("points_count")
        return int(count) if isinstance(count, int) else None

    def delete_points(self, keys: list[str]) -> int:
        if getattr(self, 'read_only', False):
            raise RuntimeError('Published index is read-only; build a candidate instead')
        """按 payload 里的 point_key 删点。返回删除条数。

        Qdrant 的 /points/delete 只认**点 ID**（uint64/uuid）——
        而 keys 是业务键（chunk_id），必须先过 _stable_id 映射
        （与 upsert 写入时同一映射）。直接把业务键当点 ID 发会 400。
        """
        if not keys:
            return 0
        payload = {"points": [_stable_id(k) for k in keys]}
        self._req(
            "POST",
            f"/collections/{self.collection}/points/delete",
            payload,
        )
        return len(keys)

    def collection_exists(self) -> bool | None:
        try:
            self._req('GET', f'/collections/{self.collection}')
            return True
        except urllib.error.HTTPError as exc:
            return False if exc.code == 404 else None
        except Exception:
            return None

    def detect_versioned_keys(self) -> bool:
        result = self._req('POST', f'/collections/{self.collection}/points/scroll',
            {'limit': 1, 'with_payload': True, 'with_vector': False})
        points = (result.get('result') or {}).get('points') or []
        if not points:
            return False
        payload = points[0].get('payload') or {}
        key = str(payload.get('point_key') or '')
        return bool(payload.get('version_id') and key.startswith(str(payload['version_id']) + '#'))

    def replace_all(self, points: list[tuple[str, list[float], dict[str, Any]]]) -> dict[str, int]:
        """**全量替换索引** —— 先删掉不在本次集合里的旧点，再灌新的。

        **为什么要这一步**：

        稠密检索路径是**懒建索引** —— 每次检索都 upsert 当前块。
        但它**从不删除**旧块。

        实测踩到过：T51 把切片策略从段落切换成标题切，
        块数从 33 变成 52，Qdrant 里却还留着 33 个**旧策略**的点。

        **这种脏索引是静默的** —— 检索照常返回结果，
        只是 dense 腿一直在拿旧切片的向量参与排序。

        T54 的索引体检就是为了把这种问题挡住。
        """
        if getattr(self, 'read_only', False):
            raise RuntimeError('Published index is read-only; build a candidate instead')
        keep = {pid for pid, _vec, _meta in points}
        stale = self._stale_keys(keep)
        self.delete_points(stale)
        if points:
            self.upsert(points)
        return {"upserted": len(points), "deleted": len(stale)}

    def _stale_keys(self, keep: set[str]) -> list[str]:
        """列出 collection 里**不在 keep 集合中**的 point_key。"""
        stale: list[str] = []
        offset = None
        while True:
            path = f"/collections/{self.collection}/points/scroll"
            body: dict[str, Any] = {"limit": 1000, "with_payload": True}
            if offset is not None:
                body["offset"] = offset
            res = self._req("POST", path, body)
            result = res.get("result") or {}
            points = result.get("points") or []
            for item in points:
                payload = item.get("payload") or {}
                key = payload.get("point_key")
                if key is not None and key not in keep:
                    stale.append(str(key))
            offset = result.get("next_page_offset")
            if offset is None or not points:
                break
        return stale

    def search(self, vector: list[float], k: int = 5, *, allowed_ids: list[str] | None = None) -> list[tuple[str, float, dict[str, Any]]]:
        if allowed_ids is not None and not allowed_ids:
            return []
        body = {"vector": vector, "limit": k, "with_payload": True}
        if allowed_ids is not None:
            body['filter'] = {'must': [{'has_id': [_stable_id(key) for key in allowed_ids]}]}
        res = self._req(
            "POST",
            f"/collections/{self.collection}/points/search",
            body,
        )
        out = []
        for item in res.get("result", []):
            payload = item.get("payload") or {}
            out.append((payload.get("point_key", str(item.get("id"))), float(item.get("score") or 0), payload))
        return out

    def drop(self) -> None:
        if getattr(self, 'read_only', False):
            raise RuntimeError('Published index is read-only; build a candidate instead')
        try:
            self._req("DELETE", f"/collections/{self.collection}")
        except urllib.error.HTTPError:
            pass

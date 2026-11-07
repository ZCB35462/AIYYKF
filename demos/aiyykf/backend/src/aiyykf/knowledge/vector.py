"""Optional Qdrant vector store for T10 dense retrieval."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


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

    def ensure_collection(self, dim: int) -> None:
        try:
            self._req("PUT", f"/collections/{self.collection}", {"vectors": {"size": dim, "distance": "Cosine"}})
        except urllib.error.HTTPError as exc:
            # 400/409 均为「collection 已存在」(不同 Qdrant 版本语义不同)
            if exc.code not in (400, 409):
                raise

    def upsert(self, points: list[tuple[str, list[float], dict[str, Any]]]) -> None:
        payload = {
            "points": [
                {"id": abs(hash(pid)) % (2**31), "vector": vec, "payload": {**meta, "point_key": pid}}
                for pid, vec, meta in points
            ]
        }
        # use string ids via payload mapping; Qdrant wants uint64/uuid — map stable
        self._req("PUT", f"/collections/{self.collection}/points?wait=true", payload)

    def search(self, vector: list[float], k: int = 5) -> list[tuple[str, float, dict[str, Any]]]:
        res = self._req(
            "POST",
            f"/collections/{self.collection}/points/search",
            {"vector": vector, "limit": k, "with_payload": True},
        )
        out = []
        for item in res.get("result", []):
            payload = item.get("payload") or {}
            out.append((payload.get("point_key", str(item.get("id"))), float(item.get("score") or 0), payload))
        return out

    def drop(self) -> None:
        try:
            self._req("DELETE", f"/collections/{self.collection}")
        except urllib.error.HTTPError:
            pass

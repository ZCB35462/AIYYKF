"""Few-shot 例库（2026-10-25，对标 Vanna 自学习 + SuperSonic Chat Memory）。

借鉴说明（设计级，未复制任何外部代码）：
- Vanna：成功执行的查询自动回收为训练对（question→SQL）；
- SuperSonic：Chat Memory 把成功问数轨迹作为 few-shot 召回。

本项目是受控查询（模型产查询意图，不产 SQL），例库存的是
**问句 → 受控查询参数（metric_ids/period/group_by/filters 的 JSON）**。
来源：ask 成功（state=completed 且有成功 query_metrics 观测）自动回收；
检索：字符二元组重合度打分（零依赖、对中文稳），top-k 注入 graph。

存储复用 app_state.sqlite（与 threads 同库，短事务多连接安全）。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections import Counter
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS few_shot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL UNIQUE,
    spec_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'auto',
    hit_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


class FewShotStore:
    """问句→受控查询参数 例库。线程安全（uvicorn 线程池并发 ask）。"""

    def __init__(self, db_path: Path | str) -> None:
        self._path = Path(db_path)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, question: str, spec: dict, *, source: str = "auto") -> bool:
        """按问句去重入库；已存在则不覆盖（首个来源为准）。返回是否新增。"""
        q = (question or "").strip()
        if not q or not isinstance(spec, dict):
            return False
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO few_shot(question, spec_json, source) VALUES (?,?,?)",
                (q, json.dumps(spec, ensure_ascii=False, sort_keys=True), source),
            )
            return cur.rowcount > 0

    @staticmethod
    def _score(query: str, candidate: str) -> float:
        """字符二元组重合度（Jaccard）。中文友好、零依赖。"""
        def bigrams(s: str) -> Counter:
            s = "".join(ch for ch in s.lower() if ch.isalnum())
            return Counter(s[i : i + 2] for i in range(len(s) - 1))

        a, b = bigrams(query), bigrams(candidate)
        if not a or not b:
            return 0.0
        inter = sum((a & b).values())
        union = sum((a | b).values())
        return inter / union if union else 0.0

    def search(self, question: str, *, k: int = 3, exclude_exact: bool = True) -> list[dict]:
        """返回 top-k 相似例（question + spec），命中自动累计 hit_count。"""
        q = (question or "").strip()
        if not q:
            return []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, question, spec_json FROM few_shot ORDER BY id DESC LIMIT 500"
            ).fetchall()
        scored = []
        for r in rows:
            if exclude_exact and r["question"] == q:
                continue  # 当前问句本身不入 few-shot（避免自我复读）
            s = self._score(q, r["question"])
            if s > 0.12:  # 相似度阈值：过滤噪声
                scored.append((s, r))
        scored.sort(key=lambda t: -t[0])
        out = []
        for s, r in scored[:k]:
            try:
                spec = json.loads(r["spec_json"])
            except json.JSONDecodeError:
                continue
            out.append({"question": r["question"], "spec": spec, "score": round(s, 4)})
        if out:
            with self._lock, self._connect() as conn:
                conn.executemany(
                    "UPDATE few_shot SET hit_count = hit_count + 1 WHERE id = ?",
                    [(r["id"],) for _, r in scored[:k]],
                )
        return out

    def count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM few_shot").fetchone()[0]

    def list_mine(self, *, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT question, spec_json, source, hit_count, created_at "
                "FROM few_shot ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            try:
                spec = json.loads(r["spec_json"])
            except json.JSONDecodeError:
                spec = {}
            out.append(
                {
                    "question": r["question"],
                    "spec": spec,
                    "source": r["source"],
                    "hit_count": r["hit_count"],
                    "created_at": r["created_at"],
                }
            )
        return out

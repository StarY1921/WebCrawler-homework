"""LLM 结果缓存与每日 token 计数。

缓存键是「模型 + 提示词版本 + 完整 messages + 采样参数」的哈希，所以同一段
正文、同一组字段、同一模型重复跑时不会二次花钱。TTL 默认一天，可在 .env
里用 ``LLM_CACHE_TTL`` 调整；``LLM_CACHE=off`` 时完全绕过缓存。

用 SQLite 而不是 JSON 文件，原因和项目里的去重索引一样：并发写入不怕写坏，
进程被 Ctrl+C 打断也不会留下半个文件。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_usage (
    day TEXT PRIMARY KEY,
    tokens INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
"""


class LlmCache:
    """线程安全的 SQLite 缓存；``path=None`` 时退化为内存字典。"""

    def __init__(self, path: Optional[str | Path], ttl: int = 86_400) -> None:
        self.path = Path(path) if path else None
        self.ttl = max(0, int(ttl))
        self._lock = threading.Lock()
        self._memory: dict[str, tuple[float, Any]] = {}
        self._conn: Optional[sqlite3.Connection] = None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(self.path), timeout=5.0, check_same_thread=False
            )
            self._conn.execute("PRAGMA busy_timeout=5000")
            # WAL + NORMAL：并发读不挡写，写入也不必每次都 fsync；
            # 缓存丢了可以重算，不需要 SQLite 默认的强同步开销。
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_CACHE_SCHEMA)
            self._conn.commit()

    @property
    def persistent(self) -> bool:
        return self._conn is not None

    def _expired(self, created_at: float) -> bool:
        return self.ttl > 0 and (time.time() - created_at) > self.ttl

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if self._conn is None:
                item = self._memory.get(key)
                if item is None:
                    return None
                created_at, value = item
                if self._expired(created_at):
                    self._memory.pop(key, None)
                    return None
                return value
            row = self._conn.execute(
                "SELECT value, created_at FROM llm_cache WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            value_text, created_at = row
            if self._expired(float(created_at)):
                self._conn.execute("DELETE FROM llm_cache WHERE key = ?", (key,))
                self._conn.commit()
                return None
            try:
                return json.loads(value_text)
            except ValueError:
                self._conn.execute("DELETE FROM llm_cache WHERE key = ?", (key,))
                self._conn.commit()
                return None

    def set(self, key: str, value: Any) -> None:
        now = time.time()
        with self._lock:
            if self._conn is None:
                self._memory[key] = (now, value)
                return
            payload = json.dumps(value, ensure_ascii=False, default=str)
            self._conn.execute(
                "INSERT INTO llm_cache (key, value, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, created_at = excluded.created_at",
                (key, payload, now),
            )
            self._conn.commit()

    def add_tokens(self, day: str, tokens: int) -> None:
        if tokens <= 0:
            return
        with self._lock:
            if self._conn is None:
                return
            self._conn.execute(
                "INSERT INTO llm_usage (day, tokens, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET tokens = tokens + excluded.tokens, "
                "updated_at = excluded.updated_at",
                (day, int(tokens), time.time()),
            )
            self._conn.commit()

    def daily_tokens(self, day: str) -> int:
        with self._lock:
            if self._conn is None:
                return 0
            row = self._conn.execute(
                "SELECT tokens FROM llm_usage WHERE day = ?", (day,)
            ).fetchone()
            return int(row[0]) if row else 0

    def purge_expired(self) -> int:
        """清掉过期缓存；返回删除条数。没有 TTL 时不做事。"""
        if self.ttl <= 0:
            return 0
        cutoff = time.time() - self.ttl
        with self._lock:
            if self._conn is None:
                expired = [key for key, (created, _) in self._memory.items() if created < cutoff]
                for key in expired:
                    self._memory.pop(key, None)
                return len(expired)
            cursor = self._conn.execute("DELETE FROM llm_cache WHERE created_at < ?", (cutoff,))
            self._conn.commit()
            return int(cursor.rowcount or 0)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

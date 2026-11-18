"""失败清单：把页面级失败落进 SQLite，供之后只补跑失败的 URL。

为什么单独存一份：
* CSV / JSONL 是"结果"，失败不是结果，混进去会让数据难读；
* 失败清单需要跨次保留：今天超时的详情页，明天只想补这一条，不想整站重跑；
* SQLite 自带 upsert 语义，按 (站点, 阶段, URL) 去重，同一个 URL 反复失败只留一行。

文件放在输出前缀旁：`data/quotes.failures.sqlite3`。
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from .storage import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS failures (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    site       TEXT NOT NULL,
    stage      TEXT NOT NULL,
    url        TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    item       TEXT,
    attempts   INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    resolved   INTEGER NOT NULL DEFAULT 0,
    UNIQUE(site, stage, url)
);
CREATE INDEX IF NOT EXISTS idx_failures_pending
    ON failures(site, resolved, stage);
"""


def failure_path(base_path: str | Path) -> Path:
    """失败清单路径：与输出前缀同目录，文件名加 `.failures.sqlite3`。"""
    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db"):
        base = base.with_suffix("")
    return base.with_name(f"{base.name}.failures.sqlite3")


class FailureStore:
    """一个站点一份失败清单；记录、列出、标记已解决。"""

    def __init__(
        self,
        path: str | Path,
        site: str = "",
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.path = Path(path)
        self.site = str(site or "")
        self.logger = logger or logging.getLogger("crawler")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            self.conn.commit()
        except sqlite3.Error:
            self.conn.close()
            raise

    # ------------------------------------------------------------------

    def record(
        self,
        stage: str,
        url: str,
        reason: str,
        item: Optional[Dict[str, Any]] = None,
    ) -> None:
        """记一条失败；同一 URL 重复失败时累加 attempts 并更新原因。"""
        now = now_iso()
        payload = (
            json.dumps(item, ensure_ascii=False, default=str) if item is not None else None
        )
        try:
            self.conn.execute(
                "INSERT INTO failures"
                "(site, stage, url, reason, item, attempts, first_seen, last_seen, resolved) "
                "VALUES (?, ?, ?, ?, ?, 1, ?, ?, 0) "
                "ON CONFLICT(site, stage, url) DO UPDATE SET "
                "reason = excluded.reason, "
                "item = COALESCE(excluded.item, failures.item), "
                "attempts = failures.attempts + 1, "
                "last_seen = excluded.last_seen, "
                "resolved = 0",
                (self.site, str(stage), str(url), str(reason), payload, now, now),
            )
            self.conn.commit()
        except sqlite3.Error as exc:
            self.conn.rollback()
            self.logger.warning("失败清单写入失败：%s", exc)

    def pending(self, stage: Optional[str] = None) -> List[Dict[str, Any]]:
        """还没解决的失败；可按阶段过滤（list / detail）。"""
        sql = (
            "SELECT stage, url, reason, item, attempts, first_seen, last_seen "
            "FROM failures WHERE site = ? AND resolved = 0"
        )
        params: List[Any] = [self.site]
        if stage:
            sql += " AND stage = ?"
            params.append(str(stage))
        sql += " ORDER BY id"
        rows = self.conn.execute(sql, params).fetchall()
        result: List[Dict[str, Any]] = []
        for stage_value, url, reason, item_json, attempts, first_seen, last_seen in rows:
            item: Optional[Dict[str, Any]] = None
            if item_json:
                try:
                    parsed = json.loads(item_json)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    item = parsed
            result.append(
                {
                    "stage": stage_value,
                    "url": url,
                    "reason": reason,
                    "item": item,
                    "attempts": int(attempts),
                    "first_seen": first_seen,
                    "last_seen": last_seen,
                }
            )
        return result

    def count_pending(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM failures WHERE site = ? AND resolved = 0",
            (self.site,),
        ).fetchone()
        return int(row[0]) if row else 0

    def resolve(self, stage: str, url: str) -> None:
        try:
            self.conn.execute(
                "UPDATE failures SET resolved = 1, last_seen = ? "
                "WHERE site = ? AND stage = ? AND url = ?",
                (now_iso(), self.site, str(stage), str(url)),
            )
            self.conn.commit()
        except sqlite3.Error as exc:
            self.conn.rollback()
            self.logger.warning("失败清单更新失败：%s", exc)

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            finally:
                self.conn = None  # type: ignore[assignment]

    def __enter__(self) -> "FailureStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

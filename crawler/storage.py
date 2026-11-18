"""SQLite 持久化：把抓到的数据存成可查询、可跨次增量去重的本地库。

和 CSV / JSONL 的分工：
* CSV  —— 给人看、给 Excel 用，一次运行一个文件；
* JSONL —— 给程序流式处理；
* SQLite —— 给"长期跑同一个站"用：同一个唯一键只存一次，第二次跑自动跳过已抓过的行。

为什么单独一个模块：sqlite3 的连接、建表、唯一索引和去重键都只应该有一份实现，
GUI 和 CLI 共用；Pipeline 只负责按格式分发。
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# 去重键里用的分隔符：选一个几乎不会出现在正文里的控制字符
KEY_SEPARATOR = "\x1f"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    site       TEXT NOT NULL,
    unique_key TEXT,
    data       TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_items_unique
    ON items(site, unique_key) WHERE unique_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_items_site ON items(site);
"""


def now_iso() -> str:
    """本地时区的 ISO 时间，精确到秒，方便直接看。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


class SqliteStore:
    """一个站点一个数据库文件；同一唯一键跨次运行只保留第一条。"""

    def __init__(
        self,
        path: str | Path,
        site: str = "",
        unique_by: Sequence[str] = (),
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.path = Path(path)
        self.site = str(site or "")
        self.unique_by = list(unique_by)
        self.logger = logger or logging.getLogger(__name__)

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        try:
            # WAL 让"抓取中另一个程序读库"不会互相卡住
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            # 多个进程/线程同时写库时先等一会，而不是立刻报 database is locked
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.conn.executescript(SCHEMA)
            self.conn.commit()
        except sqlite3.Error:
            self.conn.close()
            raise

        self._inserted = 0

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    def add(self, item: Dict[str, Any]) -> bool:
        """写入一条；返回 False 表示唯一键已存在（本次不重复写）。

        只有唯一键冲突才算"重复"；磁盘满、锁库等错误必须上抛，
        否则调用方会把这条数据当成重复跳过，连 CSV/JSONL 都不写。
        """
        key = self.key_for(item)
        try:
            self.conn.execute(
                "INSERT INTO items(site, unique_key, data, fetched_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    self.site,
                    key,
                    json.dumps(item, ensure_ascii=False, default=str),
                    now_iso(),
                ),
            )
            self.conn.commit()
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()
            if "UNIQUE constraint failed" in str(exc):
                return False
            self.logger.error("SQLite 写入失败：%s", exc)
            raise
        except sqlite3.Error as exc:
            self.conn.rollback()
            self.logger.error("SQLite 写入失败：%s", exc)
            raise

        self._inserted += 1
        return True

    def upsert(self, item: Dict[str, Any]) -> bool:
        """按唯一键更新已有记录；不存在时插入。用于失败重跑补全字段。"""
        key = self.key_for(item)
        if key is None:
            return self.add(item)
        try:
            cursor = self.conn.execute(
                "UPDATE items SET data = ?, fetched_at = ? "
                "WHERE site = ? AND unique_key = ?",
                (
                    json.dumps(item, ensure_ascii=False, default=str),
                    now_iso(),
                    self.site,
                    key,
                ),
            )
            self.conn.commit()
        except sqlite3.Error as exc:
            self.conn.rollback()
            self.logger.error("SQLite 更新失败：%s", exc)
            raise
        if cursor.rowcount > 0:
            return True
        return self.add(item)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    @property
    def inserted(self) -> int:
        """本次运行实际写入的条数。"""
        return self._inserted

    def count(self) -> int:
        """当前站点在库里的总条数（跨所有运行）。"""
        row = self.conn.execute(
            "SELECT COUNT(*) FROM items WHERE site = ?", (self.site,)
        ).fetchone()
        return int(row[0]) if row else 0

    def exists(self, key: str) -> bool:
        """只读检查唯一键是否已在库里；用于抓详情页之前提前跳过。"""
        if not key:
            return False
        row = self.conn.execute(
            "SELECT 1 FROM items WHERE site = ? AND unique_key = ? LIMIT 1",
            (self.site, key),
        ).fetchone()
        return row is not None

    def total(self) -> int:
        """库里所有站点的总条数。"""
        row = self.conn.execute("SELECT COUNT(*) FROM items").fetchone()
        return int(row[0]) if row else 0

    def recent(self, limit: int = 5) -> List[Dict[str, Any]]:
        """最近写入的几条，调试 / 展示用。"""
        rows = self.conn.execute(
            "SELECT data, fetched_at FROM items WHERE site = ? "
            "ORDER BY id DESC LIMIT ?",
            (self.site, int(limit)),
        ).fetchall()
        result = []
        for data, fetched_at in rows:
            try:
                item = json.loads(data)
            except ValueError:
                continue
            item["_fetched_at"] = fetched_at
            result.append(item)
        return result

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------

    def key_for(self, item: Dict[str, Any]) -> Optional[str]:
        """按 unique_by 拼出去重键；没配置唯一字段时返回 None（不去重）。"""
        if not self.unique_by:
            return None
        return KEY_SEPARATOR.join(
            str(item.get(name, "")).strip() for name in self.unique_by
        )

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            finally:
                self.conn = None  # type: ignore[assignment]

    def __enter__(self) -> "SqliteStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

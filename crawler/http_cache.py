"""HTTP 条件请求缓存：用 ETag / Last-Modified 把重复抓取压成 304。

为什么只存验证器 + 正文，而不是做完整页面缓存：
* 服务器才是"内容是否变化"的唯一裁决者，本地缓存只负责把上次的正文留下来；
* 每次请求仍然真实打到服务器，遵守 robots 与限速，不会绕过站点统计；
* 命中 304 时只传几十字节响应头，正文直接复用本地，省流量也更快。

缓存文件放在输出前缀旁边（``<output>.cache.sqlite``），随数据一起清理；
缓存只是加速手段，打不开或读坏了就自动降级，绝不影响抓取本身。
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union

# 单条正文上限：超过这个大小的页面不做缓存，避免数据库被大文件拖垮
MAX_BODY_CHARS = 4 * 1024 * 1024

CACHE_SUFFIX = ".cache.sqlite"

logger = logging.getLogger(__name__)


def cache_path_for(output: Union[str, Path]) -> Path:
    """由输出前缀得到缓存文件路径：data/quotes → data/quotes.cache.sqlite。"""
    return Path(f"{output}{CACHE_SUFFIX}")


class HttpCache:
    """一个站点一个 SQLite 文件，key = URL，value = 验证器 + 正文。"""

    def __init__(self, path: Union[str, Path, None]) -> None:
        self.path = Path(path) if path else None
        self._conn: Optional[sqlite3.Connection] = None
        self._broken = False
        # 详情页并发时缓存会被多个线程同时读写；串行化后单连接即可安全工作。
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    def get(self, url: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            if conn is None:
                return None
            try:
                row = conn.execute(
                    "SELECT etag, last_modified, encoding, body FROM http_cache WHERE url = ?",
                    (url,),
                ).fetchone()
            except sqlite3.Error as exc:
                self._degrade(exc)
                return None
            if row is None:
                return None
            return {
                "etag": row[0] or "",
                "last_modified": row[1] or "",
                "encoding": row[2] or None,
                "body": row[3] or "",
            }

    def put(
        self,
        url: str,
        *,
        etag: Optional[str],
        last_modified: Optional[str],
        encoding: Optional[str],
        body: str,
    ) -> None:
        if not etag and not last_modified:
            return
        if not body or len(body) > MAX_BODY_CHARS:
            return
        with self._lock:
            conn = self._connect()
            if conn is None:
                return
            try:
                conn.execute(
                    "INSERT INTO http_cache(url, etag, last_modified, encoding, body, saved_at) "
                    "VALUES(?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(url) DO UPDATE SET etag=excluded.etag, "
                    "last_modified=excluded.last_modified, encoding=excluded.encoding, "
                    "body=excluded.body, saved_at=excluded.saved_at",
                    (url, etag or "", last_modified or "", encoding or "", body, time.time()),
                )
                conn.commit()
            except sqlite3.Error as exc:
                self._degrade(exc)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _connect(self) -> Optional[sqlite3.Connection]:
        if self._broken or self.path is None:
            return None
        if self._conn is not None:
            return self._conn
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 访问已由 _lock 串行化；允许连接跨线程复用。
            self._conn = sqlite3.connect(str(self.path), timeout=5, check_same_thread=False)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS http_cache ("
                "url TEXT PRIMARY KEY, etag TEXT, last_modified TEXT, "
                "encoding TEXT, body TEXT, saved_at REAL)"
            )
            self._conn.commit()
        except (sqlite3.Error, OSError) as exc:
            self._degrade(exc)
            return None
        return self._conn

    def _degrade(self, exc: Exception) -> None:
        """缓存出错就关掉自己，只写一条 debug 日志，抓取继续。"""
        if not self._broken:
            logger.debug("本地缓存不可用，已降级为不缓存：%s", exc)
        self._broken = True
        self.close()

"""MySQL 落盘：把抓取结果写进 MySQL 8+，按唯一键跨次去重。

表结构只有固定几列，站点字段整体存进 `data` 的 JSON 列：

    id          自增主键
    site        站点 key
    unique_key  由 unique_by 拼出的去重键；没有配置时为 NULL
    data        整条数据的 JSON
    fetched_at  写入时间

这样不需要为每个站点改表结构，新增站点、改字段都不用迁移；
需要按字段查询时，可以直接用 MySQL 的 JSON 表达式，例如
`SELECT data->>'$.title' FROM crawler_items`。

`unique_key` 为 NULL 时 MySQL 的唯一索引允许多行，和 SQLite 的行为一致：
没有配置 unique_by 就保留重复行。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, Optional, Sequence

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_KEY_COLUMN_LIMIT = 512


class MysqlError(RuntimeError):
    """MySQL 连接或写入失败；消息面向使用者，不包含 SQL 细节。"""


def _identifier(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not _IDENT_RE.match(text):
        raise MysqlError(
            f"{label}不合法：{text!r}；只允许字母、数字、下划线，且不能以数字开头"
        )
    return text


def _unique_key(item: Dict[str, Any], unique_by: Sequence[str]) -> Optional[str]:
    if not unique_by:
        return None
    parts = [str(item.get(name, "")).strip() for name in unique_by]
    text = "\x1f".join(parts)
    if len(text) <= _KEY_COLUMN_LIMIT:
        return text
    # 评论正文这类长字段不能直接塞进唯一索引，改存摘要，去重语义不变
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class MysqlStore:
    """一条一条写入并提交；中途 Ctrl+C 时已写入的行不会丢。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 3306,
        user: str = "root",
        password: str = "",
        database: str = "webcrawler",
        table: str = "crawler_items",
        site: str = "",
        unique_by: Sequence[str] = (),
        logger: Optional[logging.Logger] = None,
        create_database: bool = True,
        connect_timeout: int = 8,
    ) -> None:
        self.host = str(host or "127.0.0.1").strip()
        self.port = int(port)
        self.user = str(user or "").strip()
        self.password = str(password or "")
        self.database = _identifier(database, "数据库名")
        self.table = _identifier(table, "表名")
        self.site = str(site or "")[:64]
        self.unique_by = list(unique_by)
        self.logger = logger or logging.getLogger(__name__)
        self._added = 0

        try:
            import pymysql
        except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可执行建议
            raise MysqlError(
                "缺少 MySQL 驱动：请先执行 pip install pymysql"
            ) from exc

        self._pymysql = pymysql
        try:
            self._conn = pymysql.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                charset="utf8mb4",
                autocommit=False,
                connect_timeout=max(1, int(connect_timeout)),
                read_timeout=15,
                write_timeout=15,
            )
            with self._conn.cursor() as cur:
                if create_database:
                    cur.execute(
                        f"CREATE DATABASE IF NOT EXISTS `{self.database}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                self._conn.select_db(self.database)
                cur.execute(self._create_table_sql())
            self._conn.commit()
        except pymysql.MySQLError as exc:
            self._close_quietly()
            raise MysqlError(self._explain(exc)) from exc

    # ------------------------------------------------------------------

    def add(self, item: Dict[str, Any]) -> bool:
        """写入一条；返回 False 表示唯一键已存在。"""
        try:
            payload = json.dumps(
                item, ensure_ascii=False, default=str, allow_nan=False
            )
        except (TypeError, ValueError) as exc:
            raise MysqlError(f"字段无法序列化为 JSON：{exc}") from exc

        key = _unique_key(item, self.unique_by)
        sql = (
            f"INSERT INTO `{self.table}` "
            "(`site`, `unique_key`, `data`, `fetched_at`) VALUES (%s, %s, %s, %s)"
        )
        values = (
            self.site,
            key,
            payload,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, values)
            self._conn.commit()
        except self._pymysql.err.IntegrityError as exc:
            self._conn.rollback()
            if exc.args and exc.args[0] == 1062:
                return False
            raise MysqlError(f"MySQL 写入失败：{exc}") from exc
        except self._pymysql.MySQLError as exc:
            self._conn.rollback()
            raise MysqlError(f"MySQL 写入失败：{exc}") from exc

        self._added += 1
        return True

    def upsert(self, item: Dict[str, Any]) -> None:
        """按唯一键覆盖 data；补跑回写用，没有记录时插入。"""
        try:
            payload = json.dumps(
                item, ensure_ascii=False, default=str, allow_nan=False
            )
        except (TypeError, ValueError) as exc:
            raise MysqlError(f"字段无法序列化为 JSON：{exc}") from exc

        key = _unique_key(item, self.unique_by)
        if key is None:
            self.add(item)
            return
        sql = (
            f"INSERT INTO `{self.table}` "
            "(`site`, `unique_key`, `data`, `fetched_at`) VALUES (%s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE `data` = VALUES(`data`), "
            "`fetched_at` = VALUES(`fetched_at`)"
        )
        values = (
            self.site,
            key,
            payload,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, values)
            self._conn.commit()
        except self._pymysql.MySQLError as exc:
            self._conn.rollback()
            raise MysqlError(f"MySQL 回写失败：{exc}") from exc

    def count(self) -> int:
        sql = f"SELECT COUNT(*) FROM `{self.table}` WHERE `site` = %s"
        with self._conn.cursor() as cur:
            cur.execute(sql, (self.site,))
            row = cur.fetchone()
        return int(row[0]) if row else 0

    def exists(self, item: Dict[str, Any]) -> bool:
        """只读检查唯一键是否已存在；不改变连接状态。"""
        key = _unique_key(item, self.unique_by)
        if key is None:
            return False
        sql = (
            f"SELECT 1 FROM `{self.table}` "
            "WHERE `site` = %s AND `unique_key` = %s LIMIT 1"
        )
        with self._conn.cursor() as cur:
            cur.execute(sql, (self.site, key))
            return cur.fetchone() is not None

    def describe(self) -> str:
        return (
            f"{self.user}@{self.host}:{self.port}/"
            f"{self.database}.{self.table}"
        )

    def close(self) -> None:
        if not getattr(self, "_conn", None):
            return
        try:
            self._conn.close()
        except self._pymysql.MySQLError:
            pass
        self._conn = None

    def __enter__(self) -> "MysqlStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ------------------------------------------------------------------

    def _create_table_sql(self) -> str:
        return (
            f"CREATE TABLE IF NOT EXISTS `{self.table}` (\n"
            "  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,\n"
            "  `site` VARCHAR(64) NOT NULL DEFAULT '',\n"
            "  `unique_key` VARCHAR(512) NULL,\n"
            "  `data` JSON NOT NULL,\n"
            "  `fetched_at` DATETIME NOT NULL,\n"
            "  PRIMARY KEY (`id`),\n"
            "  UNIQUE KEY `uniq_site_key` (`site`, `unique_key`)\n"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
        )

    def _close_quietly(self) -> None:
        conn = getattr(self, "_conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 关闭失败不覆盖真正的连接错误
                pass
            self._conn = None

    def _explain(self, exc: Exception) -> str:
        code = exc.args[0] if getattr(exc, "args", None) else None
        if code == 1045:
            return "MySQL 用户名或密码不正确（错误码 1045）"
        if code in (2002, 2003):
            return f"无法连接 MySQL {self.host}:{self.port}，请确认服务已启动（错误码 {code}）"
        if code == 1049:
            return f"数据库 {self.database} 不存在，且当前账号无权创建"
        if code == 1044:
            return f"账号 {self.user} 无权访问数据库 {self.database}（错误码 1044）"
        return f"MySQL 连接失败：{exc}"

"""MySQL 落盘辅助逻辑测试；不依赖真实数据库。"""

import logging
import unittest
from types import SimpleNamespace

from crawler.pipeline import Pipeline, expand_formats
from crawler.storage_mysql import MysqlError, MysqlStore, _identifier, _unique_key


class MysqlHelperTest(unittest.TestCase):
    def test_identifier_accepts_normal_names(self):
        self.assertEqual(_identifier("crawler_items", "表名"), "crawler_items")

    def test_identifier_rejects_injection(self):
        for value in ("bad-name", "1abc", "items`; DROP TABLE x", ""):
            with self.assertRaises(MysqlError):
                _identifier(value, "表名")

    def test_short_key_is_kept(self):
        key = _unique_key({"title": "a", "author": "b"}, ["title", "author"])
        self.assertEqual(key, "a\x1fb")

    def test_long_key_is_hashed(self):
        key = _unique_key({"text": "x" * 800}, ["text"])
        self.assertTrue(key.startswith("sha256:"))
        self.assertEqual(len(key), len("sha256:") + 64)

    def test_no_unique_by_returns_none(self):
        self.assertIsNone(_unique_key({"title": "a"}, []))


class MysqlPipelineTest(unittest.TestCase):
    def test_mysql_format_is_supported(self):
        self.assertEqual(expand_formats(["mysql"]), ["mysql"])

    def test_missing_connection_options_raises_before_connecting(self):
        with self.assertRaises(ValueError):
            Pipeline("out", ["mysql"], ["title"], ["title"])


class _FakeCursor:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def execute(self, sql, values):
        self.log.append((sql, values))


class _FakeConn:
    def __init__(self, log):
        self.log = log

    def cursor(self):
        return _FakeCursor(self.log)

    def commit(self):
        self.log.append(("commit", None))

    def rollback(self):
        self.log.append(("rollback", None))


class MysqlUpsertTest(unittest.TestCase):
    def _store(self, unique_by=("id",)):
        log = []
        store = MysqlStore.__new__(MysqlStore)
        store.table = "items"
        store.site = "demo"
        store.unique_by = list(unique_by)
        store.logger = logging.getLogger("test")
        store._pymysql = SimpleNamespace(MySQLError=RuntimeError)
        store._conn = _FakeConn(log)
        store._added = 0
        return store, log

    def test_upsert_uses_on_duplicate_key_update(self):
        store, log = self._store()
        store.upsert({"id": "1", "title": "a"})
        sql, values = log[0]
        self.assertIn("ON DUPLICATE KEY UPDATE", sql)
        self.assertEqual(values[0], "demo")
        self.assertEqual(values[1], "1")
        self.assertIn('"title": "a"', values[2])
        self.assertEqual(log[-1][0], "commit")

    def test_upsert_without_unique_by_falls_back_to_insert(self):
        store, log = self._store(unique_by=())
        store.upsert({"id": "1"})
        sql, _values = log[0]
        self.assertIn("INSERT INTO", sql)
        self.assertNotIn("ON DUPLICATE", sql)


if __name__ == "__main__":
    unittest.main()

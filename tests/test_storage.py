"""SQLite 存储测试：唯一键去重、跨次持久化、计数。"""

import tempfile
import unittest
from pathlib import Path

from crawler.storage import SqliteStore


class SqliteStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "data" / "demo.sqlite3"

    def make(self, unique_by=("title",), site="demo"):
        store = SqliteStore(self.path, site=site, unique_by=unique_by)
        self.addCleanup(store.close)
        return store

    def test_insert_and_duplicate(self):
        store = self.make()
        self.assertTrue(store.add({"title": "a", "n": 1}))
        self.assertFalse(store.add({"title": "a", "n": 2}))
        self.assertEqual(store.count(), 1)
        self.assertEqual(store.inserted, 1)

    def test_persists_across_reopen(self):
        store = self.make()
        store.add({"title": "a"})
        store.close()

        reopened = self.make()
        self.assertEqual(reopened.count(), 1)
        self.assertFalse(reopened.add({"title": "a"}))  # 跨次去重
        self.assertTrue(reopened.add({"title": "b"}))
        self.assertEqual(reopened.count(), 2)

    def test_without_unique_by_keeps_everything(self):
        store = self.make(unique_by=())
        self.assertTrue(store.add({"title": "a"}))
        self.assertTrue(store.add({"title": "a"}))
        self.assertEqual(store.count(), 2)
        self.assertIsNone(store.key_for({"title": "a"}))

    def test_key_uses_unique_fields_only(self):
        store = self.make(unique_by=("title", "author"))
        self.assertEqual(
            store.key_for({"title": " t ", "author": "a", "x": 1}), "t\x1fa"
        )

    def test_total_counts_all_sites(self):
        one = self.make(site="one")
        one.add({"title": "a"})
        one.close()

        two = self.make(site="two")
        two.add({"title": "b"})
        self.assertEqual(two.count(), 1)
        self.assertEqual(two.total(), 2)

    def test_recent_returns_latest_first(self):
        store = self.make()
        store.add({"title": "a"})
        store.add({"title": "b"})
        titles = [item["title"] for item in store.recent(2)]
        self.assertEqual(titles, ["b", "a"])

    def test_creates_parent_directory(self):
        store = self.make()
        store.add({"title": "a"})
        self.assertTrue(self.path.parent.is_dir())

    def test_upsert_updates_existing_row(self):
        store = self.make()
        store.add({"title": "a", "born": ""})

        self.assertTrue(store.upsert({"title": "a", "born": "1879"}))

        self.assertEqual(store.count(), 1)
        self.assertEqual(store.recent(1)[0]["born"], "1879")

    def test_upsert_inserts_missing_row(self):
        store = self.make()

        self.assertTrue(store.upsert({"title": "b", "born": "1900"}))

        self.assertEqual(store.count(), 1)
        self.assertEqual(store.recent(1)[0]["title"], "b")


if __name__ == "__main__":
    unittest.main()

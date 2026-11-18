"""落盘层单元测试：字段顺序、去重、CSV 序列化、路径处理、SQLite。"""

import json
import tempfile
import unittest
from pathlib import Path

from crawler.pipeline import Pipeline, expand_formats, with_auto_dedupe


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_writes_csv_and_jsonl(self):
        pipeline = Pipeline(
            self.root / "out" / "demo",
            ["csv", "jsonl"],
            ["title", "tags"],
            ["title"],
        )
        self.assertTrue(pipeline.add({"title": "a", "tags": ["x", "y"]}))
        self.assertFalse(pipeline.add({"title": "a", "tags": ["z"]}))   # 重复
        self.assertTrue(pipeline.add({"title": "b", "tags": []}))
        pipeline.close()

        csv_text = (self.root / "out" / "demo.csv").read_text(encoding="utf-8-sig")
        self.assertIn("title,tags", csv_text)
        self.assertIn("a,x | y", csv_text)   # 列表在 CSV 里拼成字符串
        self.assertEqual(len(csv_text.strip().splitlines()), 3)

        lines = (self.root / "out" / "demo.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0]), {"title": "a", "tags": ["x", "y"]})
        self.assertEqual(pipeline.count, 2)

    def test_csv_column_order_follows_field_names(self):
        pipeline = Pipeline(self.root / "x", ["csv"], ["b", "a"])
        pipeline.add({"a": 1, "b": 2})
        pipeline.close()

        lines = (self.root / "x.csv").read_text(encoding="utf-8-sig").strip().splitlines()
        self.assertEqual(lines[0], "b,a")
        self.assertEqual(lines[1], "2,1")

    def test_missing_field_becomes_empty_cell(self):
        pipeline = Pipeline(self.root / "y", ["csv"], ["a", "b"])
        pipeline.add({"a": 1})
        pipeline.close()

        lines = (self.root / "y.csv").read_text(encoding="utf-8-sig").strip().splitlines()
        self.assertEqual(lines[1], "1,")

    def test_base_with_suffix_is_not_doubled(self):
        pipeline = Pipeline(self.root / "z.csv", ["csv"], ["a"])
        pipeline.add({"a": 1})
        pipeline.close()
        self.assertTrue((self.root / "z.csv").exists())

    def test_no_unique_by_keeps_duplicates(self):
        pipeline = Pipeline(self.root / "d", ["jsonl"], ["a"])
        self.assertTrue(pipeline.add({"a": 1}))
        self.assertTrue(pipeline.add({"a": 1}))
        pipeline.close()
        self.assertEqual(pipeline.count, 2)

    def test_empty_crawl_still_creates_files(self):
        pipeline = Pipeline(self.root / "e", ["csv", "jsonl"], ["a"])
        pipeline.close()
        self.assertEqual(pipeline.count, 0)
        self.assertTrue((self.root / "e.csv").exists())
        self.assertTrue((self.root / "e.jsonl").exists())


class FormatAliasTest(unittest.TestCase):
    def test_both_expands(self):
        self.assertEqual(expand_formats(["both"]), ["csv", "jsonl"])

    def test_all_expands(self):
        self.assertEqual(
            expand_formats(["all"]), ["csv", "jsonl", "sqlite", "xlsx"]
        )

    def test_mysql_is_supported(self):
        self.assertEqual(expand_formats(["mysql"]), ["mysql"])

    def test_dedupes_and_keeps_order(self):
        self.assertEqual(
            expand_formats(["sqlite", "both", "csv"]), ["sqlite", "csv", "jsonl"]
        )

    def test_unknown_format_raises(self):
        with self.assertRaises(ValueError):
            expand_formats(["xml"])

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            expand_formats([])


class SqlitePipelineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_creates_database_and_dedupes_within_run(self):
        pipeline = Pipeline(
            self.root / "s", ["sqlite"], ["title"], ["title"], site_key="demo"
        )
        self.addCleanup(pipeline.close)
        self.assertTrue(pipeline.add({"title": "a"}))
        self.assertFalse(pipeline.add({"title": "a"}))
        self.assertEqual(pipeline.count, 1)
        self.assertEqual(pipeline.total(), 1)
        self.assertTrue((self.root / "s.sqlite3").exists())

    def test_dedupes_across_runs(self):
        first = Pipeline(
            self.root / "s", ["sqlite"], ["title"], ["title"], site_key="demo"
        )
        first.add({"title": "a"})
        first.add({"title": "b"})
        first.close()

        second = Pipeline(
            self.root / "s", ["sqlite"], ["title"], ["title"], site_key="demo"
        )
        self.addCleanup(second.close)
        self.assertFalse(second.add({"title": "a"}))   # 上次抓过
        self.assertTrue(second.add({"title": "c"}))
        self.assertEqual(second.count, 1)
        self.assertEqual(second.total(), 3)

    def test_all_writes_four_outputs(self):
        pipeline = Pipeline(
            self.root / "m", ["all"], ["title"], ["title"], site_key="demo"
        )
        pipeline.add({"title": "a"})
        pipeline.close()

        names = sorted(path.name for path in pipeline.paths)
        self.assertEqual(
            names, ["m.csv", "m.jsonl", "m.sqlite3", "m.xlsx"]
        )
        for name in names:
            self.assertTrue((self.root / name).exists())

    def test_sqlite_without_unique_by_keeps_rows(self):
        pipeline = Pipeline(
            self.root / "n", ["sqlite"], ["title"], [], site_key="demo"
        )
        self.addCleanup(pipeline.close)
        self.assertTrue(pipeline.add({"title": "a"}))
        self.assertTrue(pipeline.add({"title": "a"}))
        self.assertEqual(pipeline.total(), 2)

    def test_total_is_none_without_sqlite(self):
        pipeline = Pipeline(self.root / "c", ["csv"], ["title"])
        self.addCleanup(pipeline.close)
        self.assertIsNone(pipeline.total())

    def test_total_survives_close(self):
        pipeline = Pipeline(
            self.root / "t", ["sqlite"], ["title"], ["title"], site_key="demo"
        )
        pipeline.add({"title": "a"})
        pipeline.close()
        self.assertEqual(pipeline.total(), 1)


class AutoDedupeTest(unittest.TestCase):
    def test_adds_sqlite_for_both_and_csv(self):
        self.assertEqual(
            with_auto_dedupe(["both"], ["title"], True), ["both", "sqlite"]
        )
        self.assertEqual(
            with_auto_dedupe(["csv"], ["title"], True), ["csv", "sqlite"]
        )

    def test_keeps_existing_sqlite_mysql_and_all(self):
        self.assertEqual(
            with_auto_dedupe(["sqlite"], ["title"], True), ["sqlite"]
        )
        self.assertEqual(
            with_auto_dedupe(["mysql"], ["title"], True), ["mysql"]
        )
        self.assertEqual(with_auto_dedupe(["all"], ["title"], True), ["all"])

    def test_disabled_or_no_unique_by_keeps_formats(self):
        self.assertEqual(with_auto_dedupe(["both"], ["title"], False), ["both"])
        self.assertEqual(with_auto_dedupe(["both"], [], True), ["both"])


if __name__ == "__main__":
    unittest.main()

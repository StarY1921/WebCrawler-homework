# -*- coding: utf-8 -*-
"""字段质量报告与变更快照测试（纯本地文件，不联网）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from crawler.pipeline import Pipeline
from crawler.quality import QualityTracker, format_quality_line
from crawler.snapshot import (
    changes_path,
    compare_and_save,
    item_key,
    item_values,
    snapshot_path,
)


class QualityTest(unittest.TestCase):
    def test_tracker_counts_filled_and_empty(self):
        tracker = QualityTracker(["title", "author", "tags"])
        tracker.observe({"title": "a", "author": "x", "tags": ["t"]})
        tracker.observe({"title": "b", "author": "", "tags": []})
        tracker.observe({"title": "", "author": "y"})
        report = tracker.report()
        self.assertEqual(report["items"], 3)
        by_name = {item["name"]: item for item in report["fields"]}
        self.assertEqual(by_name["title"]["filled"], 2)
        self.assertEqual(by_name["title"]["empty"], 1)
        self.assertEqual(by_name["author"]["filled"], 2)
        self.assertEqual(by_name["tags"]["empty"], 2)
        self.assertEqual(tracker.weakest(1)[0].name, "tags")
        self.assertIn("字段质量", format_quality_line(tracker))

    def test_pipeline_writes_quality_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = Pipeline(root / "q", ["jsonl"], ["title", "author"], ["title"])
            pipeline.add({"title": "a", "author": ""})
            pipeline.add({"title": "b"})
            pipeline.close()
            path = pipeline.quality_report_path()
            self.assertIsNotNone(path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["items"], 2)
            fields = {item["name"]: item for item in payload["fields"]}
            self.assertEqual(fields["author"]["empty"], 2)
            self.assertEqual(pipeline.quality.items, 2)


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name) / "data" / "demo"
        self.base.parent.mkdir(parents=True)
        self.fields = ["id", "title"]

    def _entries(self, rows):
        return {
            item_key(row, ["id"], self.fields): item_values(row, self.fields)
            for row in rows
        }

    def test_baseline_then_new_and_changed(self):
        first = self._entries([{"id": "1", "title": "a"}])
        report = compare_and_save(self.base, first, field_names=self.fields)
        self.assertTrue(report.baseline)
        self.assertEqual(report.added, 0)
        self.assertTrue(snapshot_path(self.base).is_file())
        self.assertTrue(changes_path(self.base).is_file())

        second = self._entries(
            [{"id": "1", "title": "a"}, {"id": "2", "title": "b"}]
        )
        report = compare_and_save(self.base, second, field_names=self.fields)
        self.assertFalse(report.baseline)
        self.assertEqual(report.added, 1)
        self.assertEqual(report.changed, 0)

        changed = self._entries(
            [
                {"id": "1", "title": "a2"},
                {"id": "2", "title": "b"},
                {"id": "3", "title": "c"},
            ]
        )
        report = compare_and_save(self.base, changed, field_names=self.fields)
        self.assertEqual(report.added, 1)
        self.assertEqual(report.changed, 1)
        self.assertEqual(report.changed_items[0].key, "1")
        self.assertEqual(report.changed_items[0].fields["title"], ["a", "a2"])

        payload = json.loads(changes_path(self.base).read_text(encoding="utf-8"))
        self.assertEqual(payload["changed"], 1)
        self.assertEqual(payload["added"], 1)

    def test_empty_run_keeps_file_and_reports_nothing(self):
        compare_and_save(
            self.base,
            self._entries([{"id": "1", "title": "a"}]),
            field_names=self.fields,
        )
        before = snapshot_path(self.base).read_text(encoding="utf-8")
        report = compare_and_save(self.base, {}, field_names=self.fields)
        self.assertEqual(report.added, 0)
        self.assertEqual(snapshot_path(self.base).read_text(encoding="utf-8"), before)

    def test_save_false_does_not_write_snapshot(self):
        report = compare_and_save(
            self.base,
            self._entries([{"id": "1", "title": "a"}]),
            field_names=self.fields,
            save=False,
        )
        self.assertTrue(report.baseline)
        self.assertFalse(snapshot_path(self.base).exists())

    def test_existing_keys_are_kept_when_page_size_shrinks(self):
        compare_and_save(
            self.base,
            self._entries(
                [{"id": "1", "title": "a"}, {"id": "2", "title": "b"}]
            ),
            field_names=self.fields,
        )
        compare_and_save(
            self.base,
            self._entries([{"id": "1", "title": "a"}]),
            field_names=self.fields,
        )
        raw = json.loads(snapshot_path(self.base).read_text(encoding="utf-8"))
        self.assertEqual(len(raw["items"]), 2)

    def test_corrupt_snapshot_treated_as_baseline(self):
        snapshot_path(self.base).write_text("not json", encoding="utf-8")
        report = compare_and_save(
            self.base,
            self._entries([{"id": "1", "title": "a"}]),
            field_names=self.fields,
        )
        self.assertTrue(report.baseline)

    def test_v1_snapshot_still_compares(self):
        snapshot_path(self.base).parent.mkdir(parents=True, exist_ok=True)
        snapshot_path(self.base).write_text(
            json.dumps(
                {
                    "version": 1,
                    "items": {"1": "deadbeef"},
                }
            ),
            encoding="utf-8",
        )
        report = compare_and_save(
            self.base,
            self._entries([{"id": "1", "title": "a"}]),
            field_names=self.fields,
        )
        self.assertFalse(report.baseline)
        self.assertEqual(report.changed, 1)


if __name__ == "__main__":
    unittest.main()

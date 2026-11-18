"""运行历史与任务健康：记录、读取、状态判断。"""

import json
import tempfile
import time
import unittest
from pathlib import Path

from crawler.history import (
    history_path,
    last_by_task,
    read_history,
    record_run,
    summarize_history,
)
from crawler.task_health import (
    abnormal_rows,
    build_task_alert,
    format_task_table,
    load_scheduled_tasks,
    should_alert_tasks,
    task_health,
)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_record_and_read_newest_first(self):
        record_run(self.root, kind="run", site="a", ok=True, items=3, elapsed=1.2)
        record_run(self.root, kind="run", site="b", ok=False, errors=2)
        rows = read_history(self.root)
        self.assertEqual([row["site"] for row in rows], ["b", "a"])
        self.assertEqual(rows[0]["errors"], 2)
        self.assertTrue(rows[1]["ok"])

    def test_filters(self):
        record_run(self.root, kind="run", site="a", ok=True, task="T1")
        record_run(self.root, kind="retry", site="a", ok=True, task="T2")
        record_run(self.root, kind="run", site="b", ok=True)
        self.assertEqual(len(read_history(self.root, site="a")), 2)
        self.assertEqual(len(read_history(self.root, task="T1")), 1)
        self.assertEqual(len(read_history(self.root, site="b", task="T1")), 0)

    def test_bad_lines_are_skipped(self):
        path = history_path(self.root)
        path.parent.mkdir(parents=True)
        path.write_text('{"site": "a", "ok": true}\nnope\n[]\n', encoding="utf-8")
        rows = read_history(self.root)
        self.assertEqual(len(rows), 1)

    def test_last_by_task(self):
        record_run(self.root, kind="run", site="a", ok=True, task="T1")
        record_run(self.root, kind="run", site="a", ok=False, task="T1")
        record_run(self.root, kind="run", site="a", ok=True)
        last = last_by_task(self.root)
        self.assertFalse(last["T1"]["ok"])

    def test_trim_keeps_recent(self):
        for index in range(700):
            record_run(self.root, kind="run", site=f"s{index}", ok=True)
        rows = read_history(self.root, limit=0)
        self.assertLessEqual(len(rows), 650)
        self.assertEqual(rows[0]["site"], "s699")

    def test_summarize_history(self):
        record_run(self.root, kind="run", site="a", ok=True, items=3)
        record_run(self.root, kind="run", site="b", ok=False, errors=2, items=0)
        summary = summarize_history(self.root, days=7)
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["items"], 3)
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(len(summary["by_day"]), 1)
        self.assertEqual(summary["by_day"][0]["runs"], 2)

    def test_summarize_history_cutoff_and_site(self):
        record_run(self.root, kind="run", site="a", ok=True, items=4)
        record_run(self.root, kind="run", site="b", ok=True, items=5)
        path = history_path(self.root)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"at": "2020-01-01 00:00:00", "site": "a", "ok": True, "items": 99}
                )
                + "\n"
            )
        summary = summarize_history(self.root, days=7)
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["items"], 9)
        filtered = summarize_history(self.root, days=7, site="a")
        self.assertEqual(filtered["runs"], 1)
        self.assertEqual(filtered["items"], 4)


def _task(name="日报", site="demo", **extra):
    task = {
        "id": "t1",
        "name": name,
        "task_name": "WebCrawler_t1",
        "site": site,
        "kind": "crawl",
        "frequency": "daily",
        "time": "09:00",
    }
    task.update(extra)
    return task


class TaskHealthTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "settings.json").write_text(
            json.dumps({"scheduled_tasks": [_task()]}, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_load_tasks_from_settings(self):
        tasks = load_scheduled_tasks(self.root)
        self.assertEqual(tasks[0]["site"], "demo")
        self.assertEqual(tasks[0]["name"], "日报")

    def test_never(self):
        rows = task_health(self.root)
        self.assertEqual(rows[0]["status"], "never")
        self.assertEqual(rows[0]["status_label"], "未运行")

    def test_ok_and_stale(self):
        record_run(
            self.root, kind="run", site="demo", ok=True, items=2, task="WebCrawler_t1"
        )
        rows = task_health(self.root)
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(rows[0]["last"]["items"], 2)

        rows = task_health(self.root, now=time.time() + 4 * 86400)
        self.assertEqual(rows[0]["status"], "stale")

    def test_fail_and_warn(self):
        record_run(
            self.root, kind="run", site="demo", ok=False, task="WebCrawler_t1"
        )
        self.assertEqual(task_health(self.root)[0]["status"], "fail")
        record_run(
            self.root, kind="run", site="demo", ok=True, errors=1,
            task="WebCrawler_t1",
        )
        self.assertEqual(task_health(self.root)[0]["status"], "warn")

    def test_missing_when_not_registered(self):
        record_run(
            self.root, kind="run", site="demo", ok=True, task="WebCrawler_t1"
        )
        rows = task_health(self.root, registered=["Other_Task"])
        self.assertEqual(rows[0]["status"], "missing")
        self.assertFalse(rows[0]["registered"])

    def test_site_fallback_record(self):
        record_run(self.root, kind="run", site="demo", ok=True, items=5)
        rows = task_health(self.root)
        self.assertEqual(rows[0]["last"]["items"], 5)

    def test_table_text(self):
        text = format_task_table(task_health(self.root))
        self.assertIn("日报", text)
        self.assertIn("未运行", text)


class TaskAlertTest(unittest.TestCase):
    def _rows(self, *statuses):
        return [
            {
                "name": f"任务{i}",
                "site": "demo",
                "status": status,
                "status_label": status,
                "last": {"at": "2026-11-19 00:00:00", "items": 0}
                if status != "never"
                else None,
            }
            for i, status in enumerate(statuses)
        ]

    def test_abnormal_rows(self):
        rows = self._rows("ok", "never", "warn", "fail", "stale", "missing")
        self.assertEqual(
            [row["status"] for row in abnormal_rows(rows)],
            ["warn", "fail", "stale", "missing"],
        )

    def test_should_alert_tasks_modes(self):
        healthy = self._rows("ok", "never")
        broken = self._rows("fail")
        stale = self._rows("stale")
        missing = self._rows("missing")
        self.assertFalse(should_alert_tasks(healthy, "any"))
        self.assertTrue(should_alert_tasks(broken, "any"))
        self.assertTrue(should_alert_tasks(stale, "any"))
        self.assertFalse(should_alert_tasks(stale, "fail"))
        self.assertTrue(should_alert_tasks(stale, "stale"))
        self.assertFalse(should_alert_tasks(broken, "missing"))
        self.assertTrue(should_alert_tasks(missing, "missing"))
        self.assertFalse(should_alert_tasks(broken, "never"))

    def test_build_task_alert_text(self):
        rows = self._rows("ok", "fail", "stale")
        text = build_task_alert(rows)
        self.assertIn("3 个任务，2 个需要留意", text)
        self.assertIn("任务1", text)
        self.assertIn("任务2", text)
        self.assertNotIn("任务0", text)

    def test_build_task_alert_limit(self):
        rows = self._rows(*(["fail"] * 5))
        text = build_task_alert(rows, limit=2)
        self.assertIn("另有 3 个异常任务", text)


if __name__ == "__main__":
    unittest.main()

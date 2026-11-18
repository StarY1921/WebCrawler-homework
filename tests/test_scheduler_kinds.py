# -*- coding: utf-8 -*-
"""计划任务类型（抓取 / 保活 / 补跑）测试；不注册真实系统任务。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from crawler import scheduler

SITE = SimpleNamespace(
    key="demo",
    name="演示",
    needs_keyword=False,
    max_pages=2,
    unique_by=["id"],
    storage_state=None,
)

TASK = {
    "id": "demo_20261116_090000",
    "name": "演示任务",
    "task_name": "WebCrawler_demo_20261116_090000",
    "site": "demo",
    "max_pages": 2,
    "format": "both",
    "auto_dedupe": True,
    "frequency": "daily",
    "time": "09:00",
    "weekdays": [],
    "webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
    "alert_on": "fail",
}


class TaskKindTest(unittest.TestCase):
    def test_refresh_arguments(self):
        args = scheduler.build_cli_arguments(
            dict(
                TASK,
                kind="refresh",
                storage_state="data/demo.storage.json",
            )
        )
        self.assertEqual(args[0], "refresh")
        self.assertIn("--storage-state", args)
        self.assertNotIn("--max-pages", args)
        self.assertNotIn("--webhook", args)

    def test_retry_arguments_with_mysql(self):
        args = scheduler.build_cli_arguments(
            dict(TASK, kind="retry", format="mysql", out="data/demo")
        )
        self.assertEqual(args[0], "retry")
        self.assertIn("-o", args)
        self.assertIn("--mysql", args)
        self.assertNotIn("--auto-dedupe", args)

    def test_crawl_default_unchanged(self):
        args = scheduler.build_cli_arguments(TASK)
        self.assertEqual(args[0], "run")
        self.assertIn("--auto-dedupe", args)

    def test_validate_refresh_requires_state(self):
        errors = scheduler.validate_task(
            dict(TASK, kind="refresh"), {"demo": SITE}
        )
        self.assertTrue(any("登录态" in item for item in errors))

    def test_validate_refresh_accepts_task_state(self):
        errors = scheduler.validate_task(
            dict(
                TASK,
                kind="refresh",
                storage_state="data/demo.storage.json",
            ),
            {"demo": SITE},
        )
        self.assertEqual(errors, [])

    def test_validate_retry_requires_unique_by(self):
        site = SimpleNamespace(
            key="demo", name="演示", needs_keyword=False, max_pages=1,
            unique_by=[], storage_state=None,
        )
        errors = scheduler.validate_task(
            dict(TASK, kind="retry"), {"demo": site}
        )
        self.assertTrue(any("unique_by" in item for item in errors))

    def test_validate_unknown_kind(self):
        errors = scheduler.validate_task(
            dict(TASK, kind="oops"), {"demo": SITE}
        )
        self.assertTrue(any("任务类型" in item for item in errors))

    def test_script_description_includes_kind(self):
        script = scheduler.build_script(
            dict(TASK, kind="refresh"),
            executable="WebCrawler.exe",
            argument="--cli refresh demo",
            working_dir="C:/app",
        )
        self.assertIn("保活登录态", script)
        self.assertIn("refresh demo", script)

    def test_launch_wraps_cli(self):
        exe, argument = scheduler.build_launch(
            dict(TASK, kind="retry"), executable="WebCrawler.exe", frozen=True
        )
        self.assertEqual(exe, "WebCrawler.exe")
        self.assertIn("--cli retry demo", argument)


if __name__ == "__main__":
    unittest.main()

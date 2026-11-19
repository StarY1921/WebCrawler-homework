"""1.37.0：附件并发 / 断点续传与任务巡检计划任务。"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from crawler import cli
from crawler.config import DownloadRule
from crawler.download import Downloader, format_size
from crawler.scheduler import (
    build_cli_arguments,
    build_launch,
    validate_task,
)


def _rule(**extra) -> DownloadRule:
    values = {"url_from": "file", "directory": "files", "name": "{id}"}
    values.update(extra)
    return DownloadRule(**values)


class FakeFetcher:
    def __init__(self, payload: bytes = b"x" * 100, resumed: bool = False):
        self.payload = payload
        self.resumed = resumed
        self.calls = []

    def download_to(self, url, target, *, max_size=20 * 1024 * 1024, resume=True):
        self.calls.append((url, target.name))
        if max_size and len(self.payload) > max_size:
            from crawler.fetcher import FetchError

            raise FetchError("too big")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.payload)
        return {
            "size": len(self.payload),
            "content_type": "application/pdf",
            "disposition": "",
            "resumed": self.resumed,
        }


class DownloaderConcurrencyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_concurrent_downloads(self):
        fetcher = FakeFetcher()
        downloader = Downloader(
            _rule(concurrency=3), fetcher, base_dir=self.root
        )
        items = [{"file": f"https://e.com/{index}.pdf", "id": f"f{index}"} for index in range(5)]
        for item in items:
            self.assertIsNone(downloader.handle(item))
        downloader.close()
        self.assertEqual(downloader.saved, 5)
        self.assertEqual(downloader.failed, 0)
        self.assertEqual(len(list((self.root / "files").glob("*.pdf"))), 5)
        self.assertIn("下载附件 5 个", downloader.summary())

    def test_concurrent_same_name_reserves_unique_paths(self):
        fetcher = FakeFetcher()
        downloader = Downloader(
            _rule(concurrency=2), fetcher, base_dir=self.root
        )
        downloader.handle({"file": "https://e.com/a", "id": "same"})
        downloader.handle({"file": "https://e.com/b", "id": "same"})
        downloader.close()
        names = sorted(path.name for path in (self.root / "files").glob("*.pdf"))
        self.assertEqual(names, ["same.pdf", "same_2.pdf"])

    def test_resume_counter(self):
        fetcher = FakeFetcher(resumed=True)
        downloader = Downloader(_rule(), fetcher, base_dir=self.root)
        downloader.handle({"file": "https://e.com/a", "id": "a"})
        downloader.close()
        self.assertEqual(downloader.resumed, 1)
        self.assertIn("续传 1", downloader.summary())

    def test_concurrency_clamped(self):
        fetcher = FakeFetcher()
        downloader = Downloader(
            _rule(concurrency=9), fetcher, base_dir=self.root
        )
        self.assertEqual(downloader.concurrency, 4)
        downloader.close()

    def test_format_size(self):
        self.assertIn("KB", format_size(2048))
        self.assertIn("MB", format_size(3 * 1024 * 1024))


class HealthTaskTest(unittest.TestCase):
    def _task(self, **extra):
        task = {
            "name": "任务巡检",
            "site": "",
            "kind": "health",
            "format": "both",
            "frequency": "daily",
            "time": "09:00",
            "webhook": "https://example.com/hook",
            "alert_on": "any",
            "task_name": "WebCrawler_health_patrol",
        }
        task.update(extra)
        return task

    def test_build_cli_arguments(self):
        args = build_cli_arguments(self._task())
        self.assertEqual(args[0], "tasks")
        self.assertIn("--check-system", args)
        self.assertIn("--webhook", args)
        self.assertIn("https://example.com/hook", args)
        self.assertNotIn("--run-source", args)

    def test_build_launch_frozen(self):
        exe, argument = build_launch(
            self._task(), executable="WebCrawler.exe", frozen=True
        )
        self.assertEqual(exe, "WebCrawler.exe")
        self.assertIn("--cli", argument)
        self.assertIn("tasks", argument)

    def test_validate_health(self):
        self.assertEqual(validate_task(self._task(), {}), [])
        errors = validate_task(self._task(webhook=""), {})
        self.assertTrue(any("Webhook" in error for error in errors))

    def test_validate_health_needs_no_site(self):
        self.assertEqual(validate_task(self._task(), {}), [])


class HealthCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        path = self.root / "config" / "sites.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(
            yaml.safe_dump(
                {
                    "sites": {
                        "demo": {
                            "name": "演示",
                            "start_urls": ["https://example.com/"],
                            "list": {"container": "div.item", "fields": {"t": "span"}},
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.config = path

    def _run(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def test_create_task_calls_scheduler(self):
        with mock.patch(
            "crawler.scheduler.create_task", return_value=(True, "")
        ) as create, mock.patch(
            "crawler.scheduler.list_task_names", return_value=[]
        ):
            code, output = self._run(
                [
                    "tasks", "--create-task", "--webhook", "https://example.com/h",
                    "--task-time", "08:30", "--task-title", "每日巡检",
                    "-c", str(self.config),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("已创建每日巡检任务", output)
        task = create.call_args.args[0]
        self.assertEqual(task["kind"], "health")
        self.assertEqual(task["time"], "08:30")
        self.assertEqual(task["webhook"], "https://example.com/h")

    def test_create_task_requires_webhook(self):
        code, output = self._run(
            ["tasks", "--create-task", "-c", str(self.config)]
        )
        self.assertEqual(code, 2)
        self.assertIn("--webhook", output)


class WorkflowFileTest(unittest.TestCase):
    def test_workflows_are_valid_yaml(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("ci.yml", "release.yml"):
            path = root / ".github" / "workflows" / name
            self.assertTrue(path.is_file(), name)
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            self.assertIn("jobs", data)


if __name__ == "__main__":
    unittest.main()

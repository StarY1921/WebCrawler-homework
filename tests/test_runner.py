"""CrawlRunner：本地 HTTP 上核对条数、上限、失败清单和快照。

不依赖外网。条数预期与 tests/test_spider.py 的示例站点一致：
两页一共 4 条，其中 1 条重复，写入 3 条。
"""

from __future__ import annotations

import http.server
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import yaml

from crawler import cli
from crawler.config import load_config
from crawler.failures import FailureStore, failure_path
from crawler.fetcher import Fetcher
from crawler.runner import CrawlRequest, CrawlRunner, RunEvents
from crawler.snapshot import snapshot_path
from crawler.ui.panels.crawl import CrawlFlowMixin

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class _Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FIXTURES), **kwargs)

    def log_message(self, *args):
        pass


class CrawlRunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config_path = self.root / "sites.yaml"
        self.config_path.write_text(
            yaml.safe_dump(self._config(), allow_unicode=True), encoding="utf-8"
        )
        self.site = load_config(self.config_path).get("demo")

    def _config(self, max_pages=5):
        return {
            "defaults": {
                "delay": 0,
                "jitter": 0,
                "timeout": 5,
                "retries": 0,
                "respect_robots": False,
            },
            "sites": {
                "demo": {
                    "name": "示例",
                    "start_urls": [f"{self.base}/quotes_page1.html"],
                    "list": {
                        "container": "div.quote",
                        "fields": {
                            "text": "span.text",
                            "author": "small.author",
                            "tags": {"selector": "div.tags a.tag", "multiple": True},
                            "link": {"selector": "a.detail", "attr": "href"},
                        },
                    },
                    "next": {"selector": "li.next a", "attr": "href"},
                    "max_pages": max_pages,
                    "detail": {
                        "url_from": "link",
                        "fields": {"born": "span.author-born-date"},
                    },
                    "unique_by": ["text"],
                    "output": str(self.root / "data" / "demo"),
                }
            },
        }

    def _request(self, **overrides):
        output = overrides.pop("output", self.root / "data" / "demo")
        values = dict(
            site=self.site,
            output=output,
            formats=["both"],
            use_cache=False,
        )
        values.update(overrides)
        return CrawlRequest(**values)

    def _run(self, **overrides):
        return CrawlRunner(self._request(**overrides), logger=self._logger()).run()

    def _logger(self):
        import logging

        logger = logging.getLogger("crawler.test.runner")
        logger.setLevel(logging.WARNING)
        return logger

    def test_count_matches_fixture_and_writes_both_formats(self):
        result = self._run()
        self.assertEqual(result.stats.pages, 2)
        self.assertEqual(result.stats.items, 3)
        self.assertEqual(result.stats.duplicates, 1)
        self.assertEqual(result.stats.errors, 0)
        self.assertIsNotNone(result.change)
        self.assertTrue(result.change.baseline)
        self.assertTrue(snapshot_path(self.site.output).exists())

        jsonl = Path(str(self.site.output) + ".jsonl").read_text(encoding="utf-8").splitlines()
        csv_lines = Path(str(self.site.output) + ".csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(len(jsonl), 3)
        self.assertEqual(len(csv_lines), 4)  # 表头 + 3 条
        names = {path.name for path in result.output_paths}
        self.assertIn("demo.csv", names)
        self.assertIn("demo.jsonl", names)

    def test_limit_and_overrides_do_not_rewrite_the_site(self):
        self.site.delay = 1.25
        self.site.jitter = 0.4
        seen = {}
        real = Fetcher

        def wrapping(site, *args, **kwargs):
            seen["site"] = site
            seen["same"] = site is self.site
            return real(site, *args, **kwargs)

        with mock.patch("crawler.runner.Fetcher", wrapping):
            result = self._run(max_pages=1, delay=0, jitter=0, limit=1)

        self.assertEqual(result.stats.pages, 1)
        self.assertEqual(result.stats.items, 1)
        self.assertFalse(seen["same"])
        self.assertEqual(seen["site"].max_pages, 1)
        self.assertEqual(seen["site"].delay, 0)
        self.assertEqual(seen["site"].jitter, 0)
        self.assertEqual(self.site.max_pages, 5)
        self.assertEqual(self.site.delay, 1.25)
        self.assertEqual(self.site.jitter, 0.4)
        lines = Path(str(self.site.output) + ".jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)

    def test_expanded_queries_share_dedupe_and_limit(self):
        self.site.start_urls = [f"{self.base}/quotes_page{{keyword}}.html"]
        events = mock.Mock(spec=RunEvents)
        events.should_stop = None
        events.should_pause = None
        progress = []
        events.on_progress.side_effect = lambda stats, *_: progress.append((stats.pages, stats.items))
        result = CrawlRunner(
            self._request(keyword="1", queries=["1", "1", "2", "missing"], max_pages=1, limit=3),
            events=events,
            logger=self._logger(),
        ).run()
        self.assertEqual(result.stats.pages, 3)
        self.assertEqual(result.stats.items, 3)
        self.assertGreaterEqual(result.stats.duplicates, 2)
        self.assertEqual(result.stats.errors, 0)
        self.assertEqual(result.accepted, 3)
        self.assertEqual(len(result.snapshot), 3)
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(self.site.max_pages, 5)

    def test_stop_between_queries_does_not_save_partial_snapshot(self):
        self.site.start_urls = [f"{self.base}/quotes_page{{keyword}}.html"]
        stopped = threading.Event()
        result = CrawlRunner(
            self._request(keyword="1", queries=["1", "2"], max_pages=1),
            events=RunEvents(
                should_stop=stopped.is_set,
                on_progress=lambda _stats, phase, _url: stopped.set() if phase == "list" else None,
            ),
            logger=self._logger(),
        ).run()
        self.assertEqual(result.stats.pages, 1)
        self.assertIsNone(result.change)
        self.assertFalse(snapshot_path(self.site.output).exists())

    def test_stop_callback_ends_before_the_first_page(self):
        seen = []
        result = CrawlRunner(
            self._request(),
            logger=self._logger(),
            events=RunEvents(
                on_item=lambda item, accepted, count: seen.append((accepted, count)),
                should_stop=lambda: True,
            ),
        ).run()
        self.assertEqual(result.stats.pages, 0)
        self.assertEqual(result.stats.items, 0)
        self.assertEqual(seen, [])

    def test_second_run_snapshot_has_no_added_rows(self):
        first = self._run()
        self.assertTrue(first.change.baseline)
        second = self._run()
        self.assertFalse(second.change.baseline)
        self.assertEqual(second.change.added, 0)
        self.assertEqual(second.change.changed, 0)
        self.assertEqual(second.stats.added, 0)
        self.assertEqual(second.stats.items, 3)

    def test_dry_run_counts_items_without_writing_files(self):
        # 不建 Pipeline 时没有去重，重复条也计入「写入」。这是原来命令行 dry-run 的计数方式。
        output = self.root / "dry" / "demo"
        result = self._run(output=output, dry_run=True, formats=["jsonl"])
        self.assertEqual(result.stats.items, 4)
        self.assertEqual(result.stats.duplicates, 0)
        self.assertIsNone(result.pipeline)
        self.assertEqual(result.output_paths, [])
        self.assertFalse(Path(str(output) + ".jsonl").exists())
        self.assertFalse(snapshot_path(output).exists())
        self.assertIsNotNone(result.change)
        self.assertTrue(result.change.baseline)

    def test_list_failure_is_recorded_and_not_used_as_baseline(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - 标准库要求这个名字
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b"no")

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: thread.join(timeout=5))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/missing"
        data = self._config(max_pages=1)
        data["sites"] = {
            "boom": {
                "name": "失败",
                "start_urls": [url],
                "list": {"container": "div.quote", "fields": {"text": "span.text"}},
                "output": str(self.root / "data" / "boom"),
            }
        }
        path = self.root / "boom.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        site = load_config(path).get("boom")
        output = self.root / "data" / "boom"
        result = CrawlRunner(
            CrawlRequest(site=site, output=output, formats=["jsonl"], use_cache=False),
            logger=self._logger(),
        ).run()
        self.assertGreaterEqual(result.stats.errors, 1)
        self.assertEqual(result.stats.items, 0)
        self.assertEqual(result.pending_failures, 1)
        self.assertIsNone(result.change)
        store = FailureStore(failure_path(output), site="boom")
        try:
            pending = store.pending()
        finally:
            store.close()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["stage"], "list")
        self.assertIn(url, pending[0]["url"])

    def test_cli_run_uses_overrides_without_rewriting_the_site(self):
        self.site.delay = 1.25
        self.site.jitter = 0.4
        out = self.root / "cli" / "demo"
        args = cli.build_parser().parse_args(
            [
                "-c", str(self.config_path),
                "run", "demo",
                "-o", str(out),
                "-f", "jsonl",
                "--max-pages", "1",
                "--delay", "0",
                "--jitter", "0",
                "--no-robots",
                "--no-cache",
            ]
        )
        code = cli._cmd_run(self.site, args)
        self.assertEqual(code, 0)
        self.assertEqual(self.site.max_pages, 5)
        self.assertEqual(self.site.delay, 1.25)
        self.assertEqual(self.site.jitter, 0.4)
        lines = Path(str(out) + ".jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)

    def test_gui_worker_passes_overrides_without_rewriting_the_site(self):
        """界面工作线程走同一个 runner，且不把页数 / 间隔写回站点。"""
        import queue

        self.site.delay = 1.25
        host = type("Host", (), {})()
        host.ui_queue = queue.Queue()
        host.stop_event = threading.Event()
        host.pause_event = threading.Event()
        host.base_dir = self.root
        host._login_state_for = lambda site: None
        output = self.root / "gui" / "demo"
        CrawlFlowMixin._crawl_worker(
            host,
            self.site,
            output,
            ["jsonl"],
            0,
            {},
            "",
            {},
            1,
            None,
            max_pages=1,
            delay=0.0,
        )
        self.assertEqual(self.site.max_pages, 5)
        self.assertEqual(self.site.delay, 1.25)
        messages = []
        while True:
            try:
                messages.append(host.ui_queue.get_nowait())
            except queue.Empty:
                break
        done = [item for item in messages if item[0] == "done"]
        self.assertEqual(len(done), 1)
        kind, stats, paths, out_base, total, mysql_target, diagnosis, review = done[0]
        self.assertEqual(review.output.items, 2)
        self.assertEqual(diagnosis.code, "healthy")
        self.assertEqual(kind, "done")
        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.items, 2)
        self.assertLess(stats.elapsed, 1.0)
        self.assertEqual(out_base, output)
        self.assertIsNone(total)
        self.assertIsNone(mysql_target)
        self.assertTrue(any(path.endswith("demo.jsonl") for path in paths))

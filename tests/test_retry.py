"""失败清单与失败重跑测试：不联网，全部走临时目录与假 Fetcher。"""

from __future__ import annotations

import csv
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from crawler.config import DetailRule, FieldRule, ListRule, SiteConfig, SitemapRule
from crawler.failures import FailureStore, failure_path
from crawler.fetcher import FetchError, Fetcher
from crawler.pipeline import Pipeline
from crawler.retry import (
    merge_outputs,
    retry_all_failures,
    retry_detail_failures,
    retry_list_failures,
)
from crawler.storage import SqliteStore


def make_site() -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="演示",
        start_urls=["https://example.com/list"],
        list_rule=ListRule(
            container="div.item",
            fields={"title": FieldRule("span.title")},
        ),
        output="data/demo",
        detail=DetailRule(url_from="link", fields={"born": FieldRule("span.born")}),
        unique_by=["title"],
    )


class FailureStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "data" / "demo.failures.sqlite3"

    def test_path(self):
        self.assertEqual(
            failure_path("data/demo"), Path("data/demo.failures.sqlite3")
        )
        self.assertEqual(
            failure_path("data/demo.csv"), Path("data/demo.failures.sqlite3")
        )

    def test_record_and_pending(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)

        store.record("detail", "https://example.com/a", "超时", {"title": "A"})
        pending = store.pending("detail")

        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["url"], "https://example.com/a")
        self.assertEqual(pending[0]["item"], {"title": "A"})
        self.assertEqual(store.count_pending(), 1)

    def test_repeat_failure_bumps_attempts(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)

        store.record("detail", "https://example.com/a", "第一次")
        store.record("detail", "https://example.com/a", "第二次")

        pending = store.pending("detail")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["attempts"], 2)
        self.assertEqual(pending[0]["reason"], "第二次")

    def test_resolve(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)

        store.record("detail", "https://example.com/a", "超时")
        store.resolve("detail", "https://example.com/a")

        self.assertEqual(store.pending(), [])
        self.assertEqual(store.count_pending(), 0)

    def test_filter_by_stage(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)

        store.record("list", "https://example.com/list", "500")
        store.record("detail", "https://example.com/a", "超时")

        self.assertEqual(len(store.pending("list")), 1)
        self.assertEqual(len(store.pending("detail")), 1)


class _FakeFetcher:
    def __init__(self, html: str = "", error: Exception | None = None) -> None:
        self.html = html
        self.error = error
        self.calls: list[str] = []

    def get(self, url: str):
        self.calls.append(url)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(text=self.html, url=url, status=200)


class RetryDetailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "demo.failures.sqlite3"
        self.site = make_site()
        self.html = '<html><body><span class="born">1879</span></body></html>'

    def test_success_merges_and_resolves(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)
        store.record(
            "detail", "https://example.com/a", "超时", {"title": "A", "link": "/a"}
        )
        fetcher = _FakeFetcher(self.html)

        result = retry_detail_failures(self.site, fetcher, store)  # type: ignore[arg-type]

        self.assertEqual(result.attempted, 1)
        self.assertEqual(result.ok, 1)
        self.assertEqual(result.failed, 0)
        self.assertEqual(result.remaining, 0)
        self.assertEqual(result.updates[0]["born"], "1879")
        self.assertEqual(result.updates[0]["title"], "A")
        self.assertEqual(len(store.pending()), 0)

    def test_failure_keeps_item_and_counts(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)
        store.record(
            "detail", "https://example.com/a", "超时", {"title": "A", "link": "/a"}
        )
        fetcher = _FakeFetcher(error=FetchError("仍然超时"))

        result = retry_detail_failures(self.site, fetcher, store)  # type: ignore[arg-type]

        self.assertEqual(result.failed, 1)
        self.assertEqual(result.ok, 0)
        self.assertEqual(result.remaining, 1)
        pending = store.pending("detail")
        self.assertEqual(pending[0]["attempts"], 2)
        self.assertEqual(pending[0]["item"]["title"], "A")

    def test_limit(self):
        store = FailureStore(self.path, site="demo")
        self.addCleanup(store.close)
        for index in range(3):
            store.record(
                "detail",
                f"https://example.com/{index}",
                "超时",
                {"title": str(index), "link": f"/{index}"},
            )
        fetcher = _FakeFetcher(self.html)

        result = retry_detail_failures(  # type: ignore[arg-type]
            self.site, fetcher, store, limit=2
        )

        self.assertEqual(result.attempted, 2)
        self.assertEqual(result.ok, 2)
        self.assertEqual(result.remaining, 1)


class RetryListTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = {"ok": False}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if not cls.state["ok"]:
                    body = b"boom"
                    self.send_response(500)
                else:
                    body = (
                        '<div class="item"><span class="title">A</span></div>'
                        '<div class="item"><span class="title">B</span></div>'
                    ).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/page"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.state = type(self).state
        self.state["ok"] = False
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = FailureStore(
            Path(self._tmp.name) / "demo.failures.sqlite3", site="demo"
        )
        self.addCleanup(self.store.close)
        self.site = SiteConfig(
            key="demo",
            name="列表重跑",
            start_urls=[self.url],
            list_rule=ListRule(
                container="div.item",
                fields={"title": FieldRule("span.title")},
            ),
            output="data/demo",
            unique_by=["title"],
            delay=0,
            retries=0,
            respect_robots=False,
        )
        self.store.record("list", self.url, "HTTP 500")

    def test_list_page_retry(self):
        with Fetcher(self.site) as fetcher:
            first = retry_list_failures(self.site, fetcher, self.store)
        self.assertEqual(first.failed, 1)
        self.assertEqual(self.store.count_pending(), 1)

        self.state["ok"] = True
        with Fetcher(self.site) as fetcher:
            second = retry_list_failures(self.site, fetcher, self.store)
        self.assertEqual(second.ok, 1)
        self.assertEqual(
            [item["title"] for item in second.new_updates], ["A", "B"]
        )
        self.assertEqual(self.store.count_pending(), 0)

    def test_retry_all_combines(self):
        self.state["ok"] = True
        with Fetcher(self.site) as fetcher:
            result = retry_all_failures(self.site, fetcher, self.store)
        self.assertEqual(result.ok, 1)
        self.assertEqual(len(result.new_updates), 2)
        self.assertEqual(result.remaining, 0)

    def test_retry_sitemap_content_page_without_refetching_index(self):
        self.site.start_urls = []
        self.site.sitemap = SitemapRule(f"{self.url}/sitemap.xml")
        self.state["ok"] = True
        with Fetcher(self.site) as fetcher, mock.patch.object(fetcher, "get_bytes") as get_bytes:
            result = retry_list_failures(self.site, fetcher, self.store)
            get_bytes.assert_not_called()
        self.assertEqual([item["title"] for item in result.new_updates], ["A", "B"])
        self.assertEqual(result.remaining, 0)

    def test_retry_failed_sitemap_index_expands_pages(self):
        sitemap = f"{self.url}/sitemap.xml"
        self.site.start_urls = []
        self.site.sitemap = SitemapRule(sitemap)
        self.store.resolve("list", self.url)
        self.store.record("list", sitemap, "HTTP 500")
        self.state["ok"] = True
        xml = f"<urlset><url><loc>{self.url}</loc></url></urlset>".encode()
        with Fetcher(self.site) as fetcher, mock.patch.object(fetcher, "get_bytes", return_value=xml) as get_bytes:
            result = retry_list_failures(self.site, fetcher, self.store)
            get_bytes.assert_called_once()
        self.assertEqual([item["title"] for item in result.new_updates], ["A", "B"])
        self.assertEqual(result.remaining, 0)


class MergeOutputsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.base = self.root / "out" / "demo"
        self.fields = ["title", "link", "born"]
        self.unique_by = ["title"]

    def _write(self):
        pipeline = Pipeline(
            self.base, ["csv", "jsonl", "sqlite"], self.fields, self.unique_by,
            site_key="demo",
        )
        pipeline.add({"title": "A", "link": "/a", "born": ""})
        pipeline.add({"title": "B", "link": "/b", "born": ""})
        pipeline.close()

    def test_merge_updates_without_duplicates(self):
        self._write()
        updates = [{"title": "A", "link": "/a", "born": "1879"}]

        files = merge_outputs(
            self.base, self.fields, self.unique_by, updates, site_key="demo"
        )

        self.assertEqual(len(files), 3)
        rows = list(
            csv.DictReader(
                (self.root / "out" / "demo.csv").read_text(encoding="utf-8-sig").splitlines()
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["born"], "1879")
        self.assertEqual(rows[1]["born"], "")

        lines = (self.root / "out" / "demo.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["born"], "1879")

        store = SqliteStore(
            self.root / "out" / "demo.sqlite3", site="demo", unique_by=self.unique_by
        )
        self.addCleanup(store.close)
        self.assertEqual(store.count(), 2)
        latest = {item["title"]: item for item in store.recent(5)}
        self.assertEqual(latest["A"]["born"], "1879")

    def test_new_row_is_appended(self):
        self._write()
        updates = [{"title": "C", "link": "/c", "born": "2000"}]

        merge_outputs(self.base, self.fields, self.unique_by, updates, site_key="demo")

        lines = (self.root / "out" / "demo.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)

    def test_only_new_keeps_existing_row(self):
        self._write()
        merge_outputs(
            self.base,
            self.fields,
            self.unique_by,
            [{"title": "A", "link": "/a", "born": "1879"}],
            site_key="demo",
        )
        merge_outputs(
            self.base,
            self.fields,
            self.unique_by,
            [{"title": "A", "link": "/a", "born": "changed"}],
            site_key="demo",
            only_new=True,
        )
        # 普通更新里的空值也不能把已有的详情字段抹掉
        merge_outputs(
            self.base,
            self.fields,
            self.unique_by,
            [{"title": "A", "link": "/a", "born": ""}],
            site_key="demo",
        )

        lines = (self.root / "out" / "demo.jsonl").read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines]
        self.assertEqual(rows[0]["born"], "1879")

    def test_no_unique_by_is_skipped(self):
        self._write()
        files = merge_outputs(
            self.base, self.fields, [], [{"title": "A", "born": "x"}], site_key="demo"
        )
        self.assertEqual(files, [])


class _FakeMysqlStore:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.upserts = []
        self.closed = False
        _FakeMysqlStore.instances.append(self)

    def describe(self) -> str:
        return "fake/db"

    def exists(self, item) -> bool:
        return False

    def upsert(self, item) -> None:
        self.upserts.append(item)

    def close(self) -> None:
        self.closed = True


class MysqlMergeTest(unittest.TestCase):
    def setUp(self):
        _FakeMysqlStore.instances = []
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name) / "demo"

    def test_mysql_merge_upserts_and_reports_target(self):
        with mock.patch(
            "crawler.storage_mysql.MysqlStore", _FakeMysqlStore
        ):
            files = merge_outputs(
                self.base,
                ["id", "title"],
                ["id"],
                [{"id": "1", "title": "a"}],
                site_key="demo",
                mysql={"host": "h", "port": 3306},
            )
        self.assertIn("MySQL fake/db", files)
        store = _FakeMysqlStore.instances[0]
        self.assertEqual(store.kwargs["host"], "h")
        self.assertEqual(store.upserts, [{"id": "1", "title": "a"}])
        self.assertTrue(store.closed)

    def test_mysql_only_new_skips_existing(self):
        _FakeMysqlStore.exists = lambda self, item: True
        try:
            with mock.patch(
                "crawler.storage_mysql.MysqlStore", _FakeMysqlStore
            ):
                merge_outputs(
                    self.base,
                    ["id"],
                    ["id"],
                    [{"id": "1"}],
                    site_key="demo",
                    only_new=True,
                    mysql={"host": "h"},
                )
            self.assertEqual(_FakeMysqlStore.instances[0].upserts, [])
        finally:
            _FakeMysqlStore.exists = lambda self, item: False


if __name__ == "__main__":
    unittest.main()

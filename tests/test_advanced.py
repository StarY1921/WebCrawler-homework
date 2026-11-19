"""抓取能力增强（1.35.0）：XPath、iframe/Shadow、附件下载、熔断、请求头预设。"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from crawler.config import ConfigError, FieldRule, SiteConfig, load_config
from crawler.download import Downloader, sanitize_filename
from crawler.fetcher import FetchError
from crawler.parser import extract, extract_items, find_next_url, make_soup
from crawler.spider import Spider

import yaml


def _html() -> str:
    return """<html><body>
    <div class="item"><span class="t">甲</span><a href="/a/1">link1</a></div>
    <div class="item"><span class="t">乙</span><a href="/a/2">link2</a></div>
    <a class="next" href="/page/2">下一页</a>
    </body></html>"""


def _site(**extra) -> SiteConfig:
    from crawler.config import ListRule

    return SiteConfig(
        key="demo",
        name="演示",
        start_urls=["https://example.com/"],
        list_rule=ListRule(
            container="div.item",
            fields={},
        ),
        output="data/demo",
        delay=0.0,
        timeout=5.0,
        **extra,
    )


class XPathTest(unittest.TestCase):
    def test_xpath_field_inside_css_container(self):
        from crawler.config import FieldRule

        fields = {
            "title": FieldRule(selector="xpath:.//span[@class='t']"),
            "link": FieldRule(selector="xpath:.//a", attr="href"),
        }
        items = extract(make_soup(_html()).select("div.item")[0], fields, "https://example.com/")
        self.assertEqual(items["title"], "甲")
        self.assertEqual(items["link"], "https://example.com/a/1")

    def test_xpath_container(self):
        from crawler.config import FieldRule, ListRule

        site = _site()
        site.list_rule = ListRule(
            container="xpath://div[@class='item']",
            fields={"title": FieldRule(selector="span.t")},
        )
        items = extract_items(make_soup(_html()), site, "https://example.com/")
        self.assertEqual([item["title"] for item in items], ["甲", "乙"])

    def test_xpath_next(self):
        from crawler.config import NextRule

        url = find_next_url(
            make_soup(_html()),
            "https://example.com/list",
            NextRule(selector="xpath://a[@class='next']", attr="href"),
        )
        self.assertEqual(url, "https://example.com/page/2")

    def test_xpath_multiple_and_text(self):
        from crawler.config import FieldRule

        fields = {
            "all": FieldRule(
                selector="xpath://div[@class='item']//span", multiple=True, join="|"
            )
        }
        item = extract(make_soup(_html()), fields, "https://example.com/")
        self.assertEqual(item["all"], "甲|乙")

    def test_invalid_xpath_rejected(self):
        data = {
            "sites": {
                "demo": {
                    "start_urls": "https://example.com/",
                    "list": {"container": "div.item", "fields": {"t": "xpath://///"}},
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)


class ConfigAdvancedTest(unittest.TestCase):
    def _load(self, site: dict):
        data = {"sites": {"demo": site}}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "sites.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return load_config(path).get("demo")

    def test_download_rule(self):
        site = self._load(
            {
                "start_urls": "https://example.com/",
                "list": {
                    "container": "div.item",
                    "fields": {"file": {"selector": "a", "attr": "href"}, "t": "span"},
                },
                "download": {"url_from": "file", "dir": "data/pdf", "name": "{t}", "max_size": 1024},
            }
        )
        self.assertIsNotNone(site.download)
        self.assertEqual(site.download.directory, "data/pdf")
        self.assertEqual(site.download.max_size, 1024)

    def test_download_unknown_field(self):
        with self.assertRaises(ConfigError) as ctx:
            self._load(
                {
                    "start_urls": "https://example.com/",
                    "list": {"container": "div.item", "fields": {"t": "span"}},
                    "download": {"url_from": "missing"},
                }
            )
        self.assertIn("download.url_from", str(ctx.exception))

    def test_circuit_breaker_and_headers(self):
        site = self._load(
            {
                "start_urls": "https://example.com/",
                "list": {"container": "div.item", "fields": {"t": "span"}},
                "max_consecutive_errors": 3,
                "header_preset": "api",
                "strict_delay": True,
                "include_frames": True,
                "include_shadow": True,
            }
        )
        self.assertEqual(site.max_consecutive_errors, 3)
        self.assertEqual(site.header_preset, "api")
        self.assertTrue(site.strict_delay)
        self.assertTrue(site.include_frames)
        self.assertTrue(site.include_shadow)

    def test_bad_preset(self):
        with self.assertRaises(ConfigError):
            self._load(
                {
                    "start_urls": "https://example.com/",
                    "list": {"container": "div.item", "fields": {"t": "span"}},
                    "header_preset": "netscape",
                }
            )


class _FakeFetcher:
    def __init__(self, payload=b"%PDF-1.4 test", content_type="application/pdf"):
        self.payload = payload
        self.content_type = content_type
        self.calls = []

    def get(self, url):
        return SimpleNamespace(url=url, text=_html(), status_code=200)

    def request(self, url, **kwargs):
        return self.get(url)

    def get_bytes(self, url, *, max_size=20 * 1024 * 1024, timeout=None):
        self.calls.append(url)
        if len(self.payload) > max_size:
            raise FetchError("too big")
        return self.payload, self.content_type, ""

    def download_to(self, url, target, *, max_size=20 * 1024 * 1024, resume=True):
        self.calls.append(url)
        if len(self.payload) > max_size:
            raise FetchError("too big")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.payload)
        return {
            "size": len(self.payload),
            "content_type": self.content_type,
            "disposition": "",
            "resumed": False,
        }


class DownloaderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _rule(self, **extra):
        from crawler.config import DownloadRule

        values = {"url_from": "file", "directory": "files", "name": "{id}"}
        values.update(extra)
        return DownloadRule(**values)

    def test_naming_and_content_type(self):
        fetcher = _FakeFetcher()
        downloader = Downloader(self._rule(), fetcher, base_dir=self.root)
        path = downloader.handle(
            {"file": "https://example.com/doc", "id": "a1"}
        )
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "a1.pdf")
        self.assertEqual(downloader.saved, 1)
        self.assertEqual(downloader.failed, 0)

    def test_duplicate_url_skipped(self):
        fetcher = _FakeFetcher()
        downloader = Downloader(self._rule(), fetcher, base_dir=self.root)
        item = {"file": "https://example.com/doc", "id": "a1"}
        downloader.handle(item)
        downloader.handle(item)
        self.assertEqual(downloader.saved, 1)
        self.assertEqual(downloader.skipped, 1)
        self.assertEqual(len(fetcher.calls), 1)

    def test_unique_suffix(self):
        fetcher = _FakeFetcher()
        downloader = Downloader(self._rule(), fetcher, base_dir=self.root)
        downloader.handle({"file": "https://example.com/1", "id": "same"})
        second = downloader.handle({"file": "https://example.com/2", "id": "same"})
        self.assertEqual(second.name, "same_2.pdf")

    def test_max_size_failure(self):
        fetcher = _FakeFetcher(payload=b"x" * 5000)
        downloader = Downloader(self._rule(max_size=1024), fetcher, base_dir=self.root)
        self.assertIsNone(downloader.handle({"file": "https://e.com/x", "id": "a"}))
        self.assertEqual(downloader.failed, 1)

    def test_min_size_skipped(self):
        fetcher = _FakeFetcher(payload=b"x")
        downloader = Downloader(self._rule(min_size=10), fetcher, base_dir=self.root)
        self.assertIsNone(downloader.handle({"file": "https://e.com/x", "id": "a"}))
        self.assertEqual(downloader.skipped, 1)

    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename('a/b:c*?"'), "a_b_c___")
        self.assertEqual(sanitize_filename("   ", fallback="f"), "f")


class SpiderHardeningTest(unittest.TestCase):
    def _run(self, fetcher, site, **kwargs):
        accepted = []
        spider = Spider(
            site,
            fetcher,
            lambda item: accepted.append(item) or True,
            **kwargs,
        )
        stats = spider.run()
        return stats, accepted, spider

    def _site(self, **extra):
        from crawler.config import ListRule

        start_urls = extra.pop("start_urls", ["https://example.com/"])
        return SiteConfig(
            key="demo",
            name="演示",
            start_urls=start_urls,
            list_rule=ListRule(
                container="div.item", fields={"t": FieldRule(selector="span")}
            ),
            output="data/demo",
            delay=0.0,
            timeout=5.0,
            **extra,
        )

    def test_circuit_breaker(self):
        class Broken:
            def get(self, url):
                raise FetchError("boom")

            def request(self, url, **kwargs):
                raise FetchError("boom")

        site = self._site(
            start_urls=[
                "https://example.com/1",
                "https://example.com/2",
                "https://example.com/3",
            ],
            max_consecutive_errors=2,
        )
        stats, _accepted, spider = self._run(Broken(), site)
        self.assertTrue(stats.aborted)
        self.assertIn("连续", stats.abort_reason)
        self.assertEqual(stats.errors, 2)

    def test_downloader_called_for_accepted_items(self):
        class FakeDownloader:
            def __init__(self):
                self.saved = 0
                self.failed = 0
                self.bytes = 0
                self.paths = []

            def handle(self, item):
                self.saved += 1
                self.bytes += 10
                path = Path(tempfile.mkdtemp()) / f"f{self.saved}.bin"
                path.write_bytes(b"x" * 10)
                self.paths.append(path)
                return path

        downloader = FakeDownloader()
        stats, accepted, _spider = self._run(
            _FakeFetcher(), self._site(), downloader=downloader
        )
        self.assertEqual(len(accepted), 2)
        self.assertEqual(stats.downloads, 2)
        self.assertEqual(stats.download_bytes, 20)


class FetcherHardeningTest(unittest.TestCase):
    def test_header_preset_and_strict_delay(self):
        from crawler.fetcher import Fetcher

        site = _site()
        site.header_preset = "api"
        site.strict_delay = True
        site.delay = 0.05
        fetcher = Fetcher(site, respect_robots=False)
        try:
            self.assertEqual(
                fetcher._base_headers.get("X-Requested-With"), "XMLHttpRequest"
            )
            start = time.monotonic()
            fetcher._throttle("https://example.com/a")
            fetcher._throttle("https://example.com/b")
            self.assertGreaterEqual(time.monotonic() - start, 0.04)
        finally:
            fetcher.close()


class FlattenJsTest(unittest.TestCase):
    def test_flatten_js_flags(self):
        from crawler.cdp import _flatten_js

        both = _flatten_js(include_frames=True, include_shadow=True)
        self.assertIn("collectShadow(document)", both)
        self.assertIn("__frame__", both)
        none = _flatten_js(include_frames=False, include_shadow=False)
        self.assertIn("if (false) collectShadow(document);", none)


class EditorAdvancedTest(unittest.TestCase):
    def test_editor_roundtrip(self):
        from crawler.ui.editor import form_values_from_site, site_dict_from_form

        site = {
            "name": "演示",
            "start_urls": ["https://example.com/"],
            "list": {"container": "div.item", "fields": {"t": "span", "file": {"selector": "a", "attr": "href"}}},
            "header_preset": "chrome",
            "strict_delay": True,
            "include_frames": True,
            "include_shadow": True,
            "max_consecutive_errors": 3,
            "download": {"url_from": "file", "dir": "data/pdf", "name": "{t}", "max_size": 2048},
        }
        values = form_values_from_site("demo", site)
        self.assertEqual(values["header_preset"], "chrome")
        self.assertEqual(values["download_url_from"], "file")
        self.assertEqual(values["download_max_kb"], "2")

        collected = site_dict_from_form(values)
        self.assertEqual(collected["header_preset"], "chrome")
        self.assertTrue(collected["strict_delay"])
        self.assertTrue(collected["include_frames"])
        self.assertTrue(collected["include_shadow"])
        self.assertEqual(collected["max_consecutive_errors"], 3)
        self.assertEqual(collected["download"]["dir"], "data/pdf")
        self.assertEqual(collected["download"]["max_size"], 2048)


if __name__ == "__main__":
    unittest.main()

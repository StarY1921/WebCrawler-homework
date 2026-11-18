"""离线示例站点：本机服务与整条抓取链路（不联网）。"""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from crawler.fetcher import Fetcher
from crawler.offline_demo import (
    DemoServer,
    make_demo_json_site,
    make_demo_site,
)
from crawler.pipeline import Pipeline
from crawler.spider import Spider

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "assets" / "demo" / "quotes.html"


class OfflineDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = DemoServer(HTML)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def test_serves_demo_page(self):
        body = urllib.request.urlopen(self.server.url, timeout=3).read().decode("utf-8")
        self.assertIn('class="quote"', body)
        self.assertIn("示例作者 A", body)

    def test_robots_is_absent(self):
        robots = self.server.url.replace("demo.html", "robots.txt")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(robots, timeout=3)
        self.assertEqual(caught.exception.code, 404)

    def test_demo_site_crawls_all_rows(self):
        site = make_demo_site(self.server.url)
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = Pipeline(
                Path(tmp) / "demo", ["jsonl"], site.field_names, site.unique_by
            )
            fetcher = Fetcher(site)
            try:
                stats = Spider(site, fetcher, pipeline.add).run()
            finally:
                fetcher.close()
                pipeline.close()

            lines = pipeline.paths[0].read_text(encoding="utf-8").splitlines()
            items = [json.loads(line) for line in lines]

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.items, 5)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(items[0]["author"], "示例作者 A")
        self.assertEqual(items[0]["tags"], ["专注", "节奏"])

    def test_json_endpoint(self):
        raw = urllib.request.urlopen(self.server.json_url, timeout=3).read()
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["code"], 0)
        self.assertEqual(len(payload["data"]["list"]), 4)

    def test_json_site_crawls_all_rows(self):
        site = make_demo_json_site(self.server.json_url)
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = Pipeline(
                Path(tmp) / "api", ["jsonl"], site.field_names, site.unique_by
            )
            fetcher = Fetcher(site)
            try:
                stats = Spider(site, fetcher, pipeline.add).run()
            finally:
                fetcher.close()
                pipeline.close()

            lines = pipeline.paths[0].read_text(encoding="utf-8").splitlines()
            items = [json.loads(line) for line in lines]

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.items, 4)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(items[0]["author"], "UP-A")
        self.assertEqual(items[0]["play"], "1200")


if __name__ == "__main__":
    unittest.main()

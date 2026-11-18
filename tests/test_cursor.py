"""JSON 游标翻页：本地 API 模拟下一页 cursor，不联网。"""

from __future__ import annotations

import http.server
import json
import threading
import unittest
from urllib.parse import parse_qs, urlparse

from crawler.config import CursorRule, ListRule, SiteConfig
from crawler.fetcher import Fetcher
from crawler.spider import Spider


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        cursor = (query.get("cursor") or [""])[0]
        pages = {
            "0": (["1", "2"], "abc", False),
            "abc": (["3"], "def", False),
            "def": (["4"], "", True),
        }
        ids, next_cursor, ended = pages.get(cursor, ([], "", True))
        body = json.dumps(
            {
                "data": {
                    "items": [{"id": value} for value in ids],
                    "cursor": next_cursor,
                    "is_end": ended,
                }
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CursorPaginationTest(unittest.TestCase):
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

    def make_site(self, max_pages: int = 10) -> SiteConfig:
        return SiteConfig(
            key="demo",
            name="游标接口",
            source="json",
            start_urls=[f"{self.base}/items?cursor={{cursor}}"],
            list_rule=ListRule.parse_json(
                {"container": "data.items", "fields": {"id": "id"}}, "list"
            ),
            cursor=CursorRule(
                path="data.cursor", start="0", end_path="data.is_end"
            ),
            max_pages=max_pages,
            delay=0,
            retries=0,
            respect_robots=False,
            output="data/demo",
        )

    def collect(self, site: SiteConfig) -> tuple[list[dict], int]:
        items: list[dict] = []

        def on_item(item):
            items.append(dict(item))
            return True

        with Fetcher(site) as fetcher:
            stats = Spider(site, fetcher, on_item).run()
        return items, stats.pages

    def test_follows_cursor_until_end(self):
        items, pages = self.collect(self.make_site())
        self.assertEqual(pages, 3)
        self.assertEqual([item["id"] for item in items], ["1", "2", "3", "4"])

    def test_max_pages_limits_cursor(self):
        items, pages = self.collect(self.make_site(max_pages=2))
        self.assertEqual(pages, 2)
        self.assertEqual([item["id"] for item in items], ["1", "2", "3"])


if __name__ == "__main__":
    unittest.main()

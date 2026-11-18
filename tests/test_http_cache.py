"""HTTP 条件缓存测试：SQLite 往返 + 本地服务的 304 复用。

不联网：本地起一个会回 ETag / 304 的 HTTP 服务，验证第二次抓取
只发验证器、正文来自缓存，并且缓存文件落在输出前缀旁边。
"""

import http.server
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from crawler.config import FieldRule, ListRule, SiteConfig
from crawler.fetcher import Fetcher
from crawler.http_cache import HttpCache, cache_path_for

ETAG = '"page-v1"'
LAST_MODIFIED = "Wed, 01 Nov 2026 00:00:00 GMT"


class _CacheHandler(http.server.BaseHTTPRequestHandler):
    hits = 0
    if_none_match = []

    def do_GET(self):
        type(self).hits += 1
        header = self.headers.get("If-None-Match")
        type(self).if_none_match.append(header)
        if header == ETAG:
            self.send_response(304)
            self.send_header("ETag", ETAG)
            self.end_headers()
            return
        body = b"<html><body>cached page</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", ETAG)
        self.send_header("Last-Modified", LAST_MODIFIED)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class HttpCacheTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "quotes.cache.sqlite"

    def test_cache_path_follows_output_prefix(self):
        self.assertEqual(
            cache_path_for("data/quotes"), Path("data/quotes.cache.sqlite")
        )

    def test_round_trip_keeps_validators_and_body(self):
        cache = HttpCache(self.path)
        cache.put(
            "https://example.com/a",
            etag=ETAG,
            last_modified=LAST_MODIFIED,
            encoding="utf-8",
            body="hello",
        )
        entry = cache.get("https://example.com/a")
        cache.close()

        self.assertEqual(entry["body"], "hello")
        self.assertEqual(entry["etag"], ETAG)
        self.assertEqual(entry["last_modified"], LAST_MODIFIED)
        self.assertEqual(entry["encoding"], "utf-8")
        self.assertTrue(self.path.is_file())

    def test_missing_url_returns_none(self):
        cache = HttpCache(self.path)
        self.assertIsNone(cache.get("https://example.com/missing"))
        cache.close()

    def test_response_without_validators_is_not_stored(self):
        cache = HttpCache(self.path)
        cache.put("https://example.com/a", etag=None, last_modified=None,
                  encoding="utf-8", body="hello")
        self.assertIsNone(cache.get("https://example.com/a"))
        cache.close()


class FetcherCacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CacheHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        _CacheHandler.hits = 0
        _CacheHandler.if_none_match = []
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache_path = Path(self._tmp.name) / "page.cache.sqlite"
        self.site = SiteConfig(
            key="cache",
            name="缓存测试",
            start_urls=[f"{self.base}/page"],
            list_rule=ListRule(container="div", fields={"x": FieldRule("p")}),
            output=str(Path(self._tmp.name) / "out"),
            delay=0,
            jitter=0,
            timeout=5,
            retries=0,
            respect_robots=False,
        )

    def test_second_fetch_reuses_cache_via_304(self):
        with Fetcher(self.site, use_cache=True, cache_path=self.cache_path) as fetcher:
            first = fetcher.get(f"{self.base}/page")
        self.assertIn("cached page", first.text)

        with Fetcher(self.site, use_cache=True, cache_path=self.cache_path) as fetcher:
            second = fetcher.get(f"{self.base}/page")
            hits = fetcher.cache_hits

        self.assertIn("cached page", second.text)
        self.assertEqual(hits, 1)
        self.assertEqual(first.encoding, second.encoding)
        self.assertEqual(_CacheHandler.hits, 2)
        # 第二次请求带上了上一次拿到的 ETag
        self.assertEqual(_CacheHandler.if_none_match[1], ETAG)

    def test_cache_disabled_sends_no_conditional_headers(self):
        with Fetcher(
            self.site, use_cache=False, cache_path=self.cache_path
        ) as fetcher:
            fetcher.get(f"{self.base}/page")
            self.assertEqual(fetcher.cache_hits, 0)

        self.assertEqual(_CacheHandler.if_none_match, [None])
        self.assertFalse(self.cache_path.exists())


if __name__ == "__main__":
    unittest.main()

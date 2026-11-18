"""Fetcher 网络层测试：本地 HTTP 服务，不联网。

重点覆盖两件事：
* 手动跟随重定向时，robots.txt 禁止的中间地址不会被请求；
* robots.txt 里的 Crawl-delay 会被记录并用于限速。
"""

import http.server
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

from crawler.config import FieldRule, ListRule, SiteConfig
from crawler.fetcher import FetchError, Fetcher

ROBOTS = """User-agent: *
Disallow: /blocked
Crawl-delay: 1
"""


class _Handler(http.server.BaseHTTPRequestHandler):
    hits = []
    counts = {}

    def do_GET(self):
        type(self).hits.append(self.path)
        count = type(self).counts.get(self.path, 0) + 1
        type(self).counts[self.path] = count
        if self.path == "/robots.txt":
            self._send(200, ROBOTS.encode("utf-8"), "text/plain")
        elif self.path == "/start":
            self._redirect("/blocked")
        elif self.path == "/ok-start":
            self._redirect("/ok")
        elif self.path == "/blocked":
            self._send(200, b"<html>blocked</html>", "text/html")
        elif self.path == "/flaky" and count <= 2:
            self._send(503, b"busy", "text/html")
        elif self.path == "/retry-after" and count == 1:
            self.send_response(503)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/always-503":
            self._send(503, b"busy", "text/html")
        else:
            self._send(200, b"<html>ok</html>", "text/html")

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, target):
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class FetcherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.host = urlparse(cls.base).netloc.lower()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        _Handler.hits = []
        _Handler.counts = {}
        self.site = SiteConfig(
            key="test",
            name="测试",
            start_urls=[f"{self.base}/start"],
            list_rule=ListRule(container="div", fields={"x": FieldRule("p")}),
            output="data/test",
            delay=0,
            jitter=0,
            timeout=5,
            retries=0,
            respect_robots=True,
        )

    def test_redirect_to_disallowed_path_is_blocked(self):
        with Fetcher(self.site) as fetcher:
            with self.assertRaises(FetchError):
                fetcher.get(f"{self.base}/start")
            self.assertEqual(fetcher._crawl_delay.get(self.host), 1.0)

        self.assertIn("/robots.txt", _Handler.hits)
        self.assertIn("/start", _Handler.hits)
        self.assertNotIn("/blocked", _Handler.hits)

    def test_follows_allowed_redirect(self):
        with Fetcher(self.site) as fetcher:
            resp = fetcher.get(f"{self.base}/ok-start")

        self.assertEqual(resp.url, f"{self.base}/ok")
        self.assertIn("ok", resp.text)
        self.assertIn("/ok", _Handler.hits)

    def test_network_overrides(self):
        """设置面板的代理 / UA 池 / Cookie 覆盖只影响这一轮 Fetcher。"""
        with Fetcher(
            self.site,
            proxy="http://127.0.0.1:7890",
            user_agents=["UA-Test"],
            cookie="sid=abc",
        ) as fetcher:
            self.assertEqual(fetcher.user_agent, "UA-Test")
            self.assertEqual(
                fetcher.session.proxies.get("http"), "http://127.0.0.1:7890"
            )
            self.assertEqual(fetcher.session.headers.get("Cookie"), "sid=abc")

    def test_proxy_pool_rotates_in_order(self):
        with Fetcher(self.site, proxies=["http://a:1", "http://b:2"]) as fetcher:
            first = fetcher._next_proxy()
            second = fetcher._next_proxy()
            third = fetcher._next_proxy()

        self.assertEqual(first["http"], "http://a:1")
        self.assertEqual(second["http"], "http://b:2")
        self.assertEqual(third["http"], "http://a:1")

    def test_single_proxy_and_pool_are_merged(self):
        with Fetcher(
            self.site, proxy="http://a:1", proxies=["http://b:2", "http://a:1"]
        ) as fetcher:
            self.assertEqual(len(fetcher._proxies), 2)

    def test_ua_pool_rotates_per_request(self):
        with Fetcher(self.site, user_agents=["UA-A", "UA-B"]) as fetcher:
            self.assertTrue(fetcher._rotate_agents)
            with mock.patch(
                "crawler.fetcher.random.choice", side_effect=lambda seq: seq[-1]
            ):
                headers = fetcher._request_headers()

        self.assertEqual(headers["User-Agent"], "UA-B")
        self.assertIn("Accept-Language", headers)

    def test_explicit_user_agent_keeps_fixed(self):
        with Fetcher(
            self.site, user_agent="Fixed-UA", user_agents=["UA-A", "UA-B"]
        ) as fetcher:
            self.assertFalse(fetcher._rotate_agents)
            self.assertIsNone(fetcher._request_headers())

    def test_same_fetcher_is_safe_for_concurrent_gets(self):
        """详情并发复用同一个 Fetcher：会话、缓存和限速都不能互相踩。"""
        site = replace(self.site, respect_robots=False, retries=1)
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "concurrent.cache.sqlite"
            with Fetcher(site, use_cache=True, cache_path=cache_path) as fetcher:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    responses = list(
                        pool.map(
                            lambda index: fetcher.get(f"{self.base}/ok?i={index}"),
                            range(8),
                        )
                    )

            self.assertEqual([item.status for item in responses], [200] * 8)
            self.assertTrue(all("ok" in item.text for item in responses))
            self.assertTrue(cache_path.is_file(), "并发访问后缓存文件应可用")

    def test_concurrent_cache_reads_do_not_break(self):
        site = replace(self.site, respect_robots=False, retries=1)
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "concurrent.cache.sqlite"
            with Fetcher(site, use_cache=True, cache_path=cache_path) as fetcher:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda _i: fetcher.get(f"{self.base}/ok"), range(8)))
                self.assertEqual(fetcher.cache_hits, 0)

    def test_robots_crawl_delay_is_global_across_threads(self):
        """robots 的 Crawl-delay 不能被并发突破：三个线程应排队起跑。"""
        site = replace(self.site, respect_robots=False, delay=0, jitter=0)
        fetcher = Fetcher(site)
        self.addCleanup(fetcher.close)
        fetcher._crawl_delay[self.host] = 0.5

        clock = {"value": 0.0}
        clock_lock = threading.Lock()
        starts: list[float] = []

        def fake_now() -> float:
            return clock["value"]

        def fake_sleep(seconds: float) -> None:
            if seconds <= 0:
                return
            with clock_lock:
                clock["value"] += seconds
                starts.append(clock["value"])

        def call() -> None:
            fetcher._throttle(f"{self.base}/ok")

        with mock.patch("crawler.fetcher.time.monotonic", side_effect=fake_now), mock.patch(
            "crawler.fetcher.time.sleep", side_effect=fake_sleep
        ):
            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(lambda _i: call(), range(3)))

        # 第一个线程直接起跑不 sleep；后两个线程各排一个 Crawl-delay 时间槽。
        self.assertEqual(len(starts), 2)
        ordered = sorted(starts)
        self.assertGreaterEqual(ordered[0], 0.5)
        self.assertGreaterEqual(ordered[1] - ordered[0], 0.5)

    def test_robots_disabled_logs_warning(self):
        site = replace(self.site, respect_robots=False)
        with self.assertLogs("crawler.fetcher", level="WARNING") as logs:
            Fetcher(site).close()

        self.assertTrue(any("robots.txt" in line for line in logs.output))

    def test_retry_recovers_and_each_attempt_is_throttled(self):
        site = replace(self.site, respect_robots=False, retries=2, delay=0, jitter=0)
        with Fetcher(site) as fetcher:
            with mock.patch("crawler.fetcher._RETRY_BACKOFF", 0.01), mock.patch.object(
                fetcher, "_throttle", wraps=fetcher._throttle
            ) as throttle:
                resp = fetcher.get(f"{self.base}/flaky")

        self.assertIn("ok", resp.text)
        self.assertEqual(_Handler.counts.get("/flaky"), 3)
        self.assertEqual(throttle.call_count, 3)

    def test_retry_after_header_is_respected(self):
        site = replace(self.site, respect_robots=False, retries=1, delay=0, jitter=0)
        started = time.monotonic()
        with Fetcher(site) as fetcher:
            resp = fetcher.get(f"{self.base}/retry-after")
        elapsed = time.monotonic() - started

        self.assertIn("ok", resp.text)
        self.assertEqual(_Handler.counts.get("/retry-after"), 2)
        self.assertGreaterEqual(elapsed, 0.9)

    def test_retries_exhausted_raises_fetch_error(self):
        site = replace(self.site, respect_robots=False, retries=1, delay=0, jitter=0)
        with Fetcher(site) as fetcher:
            with mock.patch(
                "crawler.fetcher._RETRY_BACKOFF", 0.01
            ), self.assertRaises(FetchError):
                fetcher.get(f"{self.base}/always-503")

        self.assertEqual(_Handler.counts.get("/always-503"), 2)


class _FakeResponse:
    def __init__(self, status: int, text: str, url: str = "") -> None:
        self.status_code = status
        self.text = text
        self.headers = {}
        self.url = url or "https://api.bilibili.com/x/web-interface/search/type"
        self.is_redirect = False
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []
        self.headers = {}
        self.proxies = {}
        self.max_redirects = 5

    def get(self, url, **_kwargs):
        self.calls.append(url)
        return self._responses.pop(0)


class BilibiliFetcherTest(unittest.TestCase):
    """B 站匿名 Cookie 注入与风控重试；全部用假会话，不联网。"""

    def make_site(self, **overrides):
        site = SiteConfig(
            key="bili",
            name="B站",
            start_urls=["https://api.bilibili.com/x/web-interface/search/type"],
            list_rule=ListRule(container="data.result", fields={"b": FieldRule("b")}),
            source="json",
            respect_robots=False,
            delay=0,
            jitter=0,
            retries=1,
            output="data/bili",
        )
        return replace(site, **overrides)

    def test_bootstrap_adds_buvid_cookie(self):
        with Fetcher(self.make_site(), respect_robots=False) as fetcher:
            with mock.patch(
                "crawler.fetcher.bilibili.fetch_anonymous_cookies",
                return_value={"buvid3": "b3", "buvid4": "b4"},
            ):
                fetcher._ensure_bilibili_session("https://api.bilibili.com/x")

            cookie = fetcher.session.headers.get("Cookie", "")
            self.assertIn("buvid3=b3", cookie)
            self.assertIn("buvid4=b4", cookie)

    def test_bootstrap_skipped_for_other_hosts(self):
        with Fetcher(self.make_site(), respect_robots=False) as fetcher:
            with mock.patch(
                "crawler.fetcher.bilibili.fetch_anonymous_cookies"
            ) as fetch:
                fetcher._ensure_bilibili_session("https://example.com/")
            fetch.assert_not_called()

    def test_bootstrap_skipped_when_cookie_has_buvid(self):
        site = self.make_site(headers={"Cookie": "buvid3=user-provided; foo=1"})
        with Fetcher(site, respect_robots=False) as fetcher:
            with mock.patch(
                "crawler.fetcher.bilibili.fetch_anonymous_cookies"
            ) as fetch:
                fetcher._ensure_bilibili_session("https://api.bilibili.com/x")
            fetch.assert_not_called()
        self.assertIn("buvid3=user-provided", site.headers["Cookie"])

    def test_risk_response_is_retried_after_refresh(self):
        site = self.make_site(retries=1)
        fake = _FakeSession(
            [
                _FakeResponse(200, '{"code": -352, "message": "请求被拦截"}'),
                _FakeResponse(200, '{"code": 0, "data": {"result": []}}'),
            ]
        )
        with Fetcher(site, respect_robots=False) as fetcher:
            fetcher._session_for_thread = lambda: fake  # type: ignore[method-assign]
            with mock.patch.object(fetcher, "_ensure_bilibili_session"), mock.patch.object(
                fetcher, "_refresh_bilibili_cookies"
            ) as refresh, mock.patch("crawler.fetcher.time.sleep"):
                resp = fetcher.get(site.start_urls[0])

        self.assertEqual(resp.status, 200)
        self.assertIn('"code": 0', resp.text)
        self.assertEqual(len(fake.calls), 2)
        refresh.assert_called_once()

    def test_risk_exhausted_raises_with_hint(self):
        site = self.make_site(retries=1)
        fake = _FakeSession(
            [
                _FakeResponse(200, '{"code": -352, "message": "请求被拦截"}'),
                _FakeResponse(200, '{"code": -352, "message": "请求被拦截"}'),
            ]
        )
        with Fetcher(site, respect_robots=False) as fetcher:
            fetcher._session_for_thread = lambda: fake  # type: ignore[method-assign]
            with mock.patch.object(fetcher, "_ensure_bilibili_session"), mock.patch.object(
                fetcher, "_refresh_bilibili_cookies"
            ), mock.patch("crawler.fetcher.time.sleep"), self.assertRaises(
                FetchError
            ) as ctx:
                fetcher.get(site.start_urls[0])

        message = str(ctx.exception)
        self.assertIn("风控", message)
        self.assertIn("buvid", message)
        self.assertEqual(len(fake.calls), 2)

    def test_voucher_is_not_retried(self):
        site = self.make_site(retries=2)
        fake = _FakeSession(
            [_FakeResponse(200, '{"code":0,"data":{"v_voucher":"x"}}')]
        )
        with Fetcher(site, respect_robots=False) as fetcher:
            fetcher._session_for_thread = lambda: fake  # type: ignore[method-assign]
            with mock.patch.object(fetcher, "_ensure_bilibili_session"), mock.patch(
                "crawler.fetcher.time.sleep"
            ), self.assertRaises(FetchError) as ctx:
                fetcher.get(site.start_urls[0])

        self.assertIn("WBI", str(ctx.exception))
        self.assertEqual(len(fake.calls), 1)


if __name__ == "__main__":
    unittest.main()

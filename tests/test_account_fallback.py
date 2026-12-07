# -*- coding: utf-8 -*-
"""账号保底切换测试：401 / 登录跳转时自动换下一个登录态。"""

from __future__ import annotations

import http.server
import tempfile
import threading
import unittest
from pathlib import Path

import yaml

from crawler.config import SitemapRule, load_config
from crawler.fetcher import Fetcher
from crawler.login import save_storage_state


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        cookie = self.headers.get("Cookie") or ""
        if "sid=good" in cookie:
            body = b"<div class='item'><span>ok</span></div>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/login"):
            self.send_response(302)
            self.send_header("Location", "/login?redirect")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"unauthorized"
        self.send_response(401)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class AccountFallbackTest(unittest.TestCase):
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
        config = self.root / "sites.yaml"
        config.write_text(
            yaml.safe_dump(
                {
                    "defaults": {
                        "delay": 0,
                        "jitter": 0,
                        "timeout": 5,
                        "retries": 0,
                        "respect_robots": False,
                    },
                    "sites": {
                        "demo": {
                            "start_urls": [f"{self.base}/data"],
                            "list": {
                                "container": "div.item",
                                "fields": {"text": "span"},
                            },
                            "output": "data/demo",
                        }
                    },
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        self.site = load_config(config).get("demo")
        self.bad = self.root / "bad.storage.json"
        self.good = self.root / "good.storage.json"
        save_storage_state(
            self.bad,
            [{"name": "sid", "value": "bad", "domain": "127.0.0.1", "path": "/"}],
        )
        save_storage_state(
            self.good,
            [{"name": "sid", "value": "good", "domain": "127.0.0.1", "path": "/"}],
        )

    def test_401_switches_to_fallback(self):
        with Fetcher(
            self.site,
            storage_state=str(self.bad),
            fallback_states=[str(self.good)],
        ) as fetcher:
            resp = fetcher.get(f"{self.base}/data")
        self.assertEqual(resp.status, 200)
        self.assertIn("ok", resp.text)

    def test_no_fallback_raises(self):
        with Fetcher(self.site, storage_state=str(self.bad)) as fetcher:
            with self.assertRaises(Exception):
                fetcher.get(f"{self.base}/data")

    def test_sitemap_without_start_urls_can_load_and_switch_login_state(self):
        self.site.start_urls = []
        self.site.sitemap = SitemapRule(f"{self.base}/sitemap.xml")
        with Fetcher(self.site, storage_state=str(self.bad), fallback_states=[str(self.good)]) as fetcher:
            self.assertEqual(fetcher.session.headers.get("Cookie"), "sid=bad")
            resp = fetcher.get(f"{self.base}/data")
        self.assertEqual(resp.status, 200)

    def test_login_redirect_switches(self):
        with Fetcher(
            self.site,
            storage_state=str(self.bad),
            fallback_states=[str(self.good)],
        ) as fetcher:
            resp = fetcher.get(f"{self.base}/login")
        self.assertEqual(resp.status, 200)
        self.assertIn("ok", resp.text)


if __name__ == "__main__":
    unittest.main()

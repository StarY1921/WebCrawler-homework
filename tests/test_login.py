"""登录态读写与 HTTP 复用测试（不联网）。"""

from __future__ import annotations

import http.server
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from crawler.config import ListRule, SiteConfig
from crawler.fetcher import Fetcher
from crawler.login import (
    cookie_dict_from_state,
    cookie_header_from_state,
    login_state_path,
    read_state_data,
    save_storage_state,
    state_base_dir,
    state_cookies,
    state_summary,
)


def make_site(**kwargs) -> SiteConfig:
    values = dict(
        key="demo",
        name="Demo",
        start_urls=["https://www.example.com/list"],
        list_rule=ListRule(container="div.item", fields={}),
        output="data/demo",
    )
    values.update(kwargs)
    return SiteConfig(**values)


class StorageStateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "data" / "demo.storage.json"
        self.cookies = [
            {"name": "sid", "value": "abc", "domain": ".example.com", "path": "/"},
            {"name": "other", "value": "xyz", "domain": ".other.com", "path": "/"},
            {
                "name": "old",
                "value": "gone",
                "domain": ".example.com",
                "path": "/",
                "expires": time.time() - 10,
            },
        ]

    def test_default_path(self):
        self.assertEqual(
            login_state_path(Path("app"), "demo"),
            Path("app") / "data" / "demo.storage.json",
        )

    def test_state_base_dir(self):
        self.assertEqual(
            state_base_dir(Path("app/config/sites.yaml")), Path("app")
        )
        self.assertEqual(
            state_base_dir(Path("examples/sites.demo.yaml")), Path("examples")
        )

    def test_save_and_load(self):
        count = save_storage_state(
            self.path, self.cookies, [{"origin": "https://www.example.com"}]
        )
        self.assertEqual(count, 3)

        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("sid=abc", raw)
        self.assertNotIn('"cookies"', raw)
        data = read_state_data(self.path)
        self.assertEqual(len(data["cookies"]), 3)
        self.assertEqual(data["origins"][0]["origin"], "https://www.example.com")

        summary = state_summary(self.path)
        self.assertTrue(summary["encrypted"])
        self.assertEqual(summary["cookies"], 3)

        self.assertEqual(cookie_header_from_state(self.path), "sid=abc; other=xyz")
        self.assertEqual(
            cookie_header_from_state(self.path, "www.example.com"), "sid=abc"
        )
        self.assertEqual(
            cookie_dict_from_state(self.path, "sub.example.com"), {"sid": "abc"}
        )

    def test_state_cookies_sorted_and_clean(self):
        save_storage_state(
            self.path,
            [
                {"name": "zeta", "value": "z", "domain": ".b.example", "path": "/"},
                {"name": "alpha", "value": "a", "domain": ".a.example", "path": "/"},
                {"name": "", "value": "ignored", "domain": ".a.example", "path": "/"},
                "not-a-dict",
            ],
            [{"origin": "https://www.example.com", "localStorage": []}],
        )

        cookies, origins = state_cookies(self.path)
        self.assertEqual([item["name"] for item in cookies], ["alpha", "zeta"])
        self.assertEqual(cookies[0]["value"], "a")
        self.assertEqual(origins[0]["origin"], "https://www.example.com")

    def test_state_cookies_plaintext(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {
                    "cookies": [
                        {"name": "sid", "value": "legacy", "domain": ".example.com"}
                    ]
                }
            ),
            encoding="utf-8",
        )
        cookies, origins = state_cookies(self.path)
        self.assertEqual(len(cookies), 1)
        self.assertEqual(cookies[0]["value"], "legacy")
        self.assertEqual(origins, [])

    def test_legacy_plaintext_is_still_readable(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {
                    "cookies": [
                        {
                            "name": "sid",
                            "value": "legacy",
                            "domain": ".example.com",
                            "path": "/",
                        }
                    ],
                    "origins": [],
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(
            cookie_dict_from_state(self.path, "www.example.com"), {"sid": "legacy"}
        )
        self.assertFalse(state_summary(self.path)["encrypted"])

    def test_broken_encryption_reports_error(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"version": 1, "encrypted": "dpapi:not-base64!!"}),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            read_state_data(self.path)
        self.assertIn("无法解密", state_summary(self.path)["error"])

    def test_missing_or_bad_file(self):
        self.assertEqual(cookie_header_from_state(self.path), "")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            cookie_header_from_state(self.path)


class FetcherStorageStateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "demo.storage.json"
        save_storage_state(
            self.path,
            [
                {"name": "sid", "value": "abc", "domain": ".example.com", "path": "/"},
            ],
        )

    def test_cookie_header_is_applied(self):
        with Fetcher(
            make_site(), respect_robots=False, storage_state=self.path
        ) as fetcher:
            self.assertIn("sid=abc", fetcher._base_headers.get("Cookie", ""))

    def test_explicit_cookie_wins(self):
        with Fetcher(
            make_site(),
            respect_robots=False,
            cookie="sid=user",
            storage_state=self.path,
        ) as fetcher:
            header = fetcher._base_headers.get("Cookie", "")
            self.assertIn("sid=user", header)
            self.assertEqual(header.count("sid="), 1)

    def test_render_gets_state(self):
        with Fetcher(
            make_site(render=True), respect_robots=False, storage_state=self.path
        ) as fetcher:
            self.assertEqual(fetcher._storage_state, str(self.path))

    def test_missing_state_is_ignored(self):
        with Fetcher(
            make_site(), respect_robots=False, storage_state=self.path.with_name("nope.json")
        ) as fetcher:
            self.assertNotIn("sid=", fetcher._base_headers.get("Cookie", ""))

    def test_expiry_warning_once(self):
        with Fetcher(
            make_site(), respect_robots=False, storage_state=self.path
        ) as fetcher:
            with self.assertLogs("crawler.fetcher", level="WARNING") as logs:
                fetcher._note_login_expiry(401, "https://www.example.com/api")
                fetcher._note_login_expiry(401, "https://www.example.com/api")
            text = "\n".join(logs.output)
            self.assertEqual(text.count("登录态可能已过期"), 1)
            self.assertIn("crawler login demo", text)


class FetcherStatePersistTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"<html><body>ok</body></html>"
                self.send_response(200)
                if self.path == "/refresh":
                    self.send_header("Set-Cookie", "fresh=1; Path=/")
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_response_cookie_is_written_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.storage.json"
            save_storage_state(
                path,
                [
                    {
                        "name": "sid",
                        "value": "abc",
                        "domain": "127.0.0.1",
                        "path": "/",
                    }
                ],
            )
            site = make_site(start_urls=[f"{self.base}/refresh"])

            with Fetcher(
                site, respect_robots=False, storage_state=path
            ) as fetcher:
                fetcher.get(f"{self.base}/refresh")

            cookies = cookie_dict_from_state(path)
            self.assertEqual(cookies.get("sid"), "abc")
            self.assertEqual(cookies.get("fresh"), "1")


if __name__ == "__main__":
    unittest.main()

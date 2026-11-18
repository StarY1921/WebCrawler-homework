"""轻量浏览器驱动的离线单元测试：不启动浏览器，只验证路径选择与数据解析。"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from crawler.cdp import BrowserError, CDPBrowser, find_browser
from crawler.ui.picker import _decode_binding


class ApplyStateTest(unittest.TestCase):
    def test_apply_state_sets_cookies_without_browser(self):
        class FakeSession:
            def __init__(self):
                self.calls = []

            def call(self, method, params=None, timeout=30):
                self.calls.append((method, params or {}))
                return {}

        browser = CDPBrowser(
            storage_state_data={"cookies": [], "origins": []}
        )
        browser.session = FakeSession()
        browser._apply_state(
            {
                "cookies": [
                    {
                        "name": "sid",
                        "value": "abc",
                        "domain": ".example.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        )
        methods = [method for method, _params in browser.session.calls]
        self.assertIn("Network.setCookie", methods)


class FindBrowserTest(unittest.TestCase):
    def test_env_override_points_to_existing_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "msedge.exe"
            fake.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WEBCRAWLER_BROWSER": str(fake)}):
                path, name = find_browser()
        self.assertEqual(Path(path), fake)
        self.assertEqual(name, "msedge.exe")

    def test_env_override_missing_raises(self):
        with mock.patch.dict(
            os.environ, {"WEBCRAWLER_BROWSER": r"C:\no\such\browser.exe"}
        ):
            with self.assertRaises(BrowserError):
                find_browser()


class LaunchArgsTest(unittest.TestCase):
    def _args(self, **kwargs):
        browser = CDPBrowser(**kwargs)
        browser._profile = r"C:\temp\profile"
        return browser._launch_args("edge.exe")

    def test_headless_and_proxy_flags(self):
        args = self._args(headless=True, proxy="http://127.0.0.1:7890")

        self.assertIn("--headless=new", args)
        self.assertIn("--proxy-server=http://127.0.0.1:7890", args)
        self.assertTrue(args[-1] == "about:blank")

    def test_headed_has_window_size(self):
        args = self._args(headless=False, width=1360, height=900)

        self.assertNotIn("--headless=new", args)
        self.assertIn("--window-size=1360,900", args)
        self.assertIn(r"--user-data-dir=C:\temp\profile", args)


class DecodeBindingTest(unittest.TestCase):
    def test_valid_payload(self):
        self.assertEqual(
            _decode_binding('{"selector": "div.item", "count": 2}')["selector"],
            "div.item",
        )

    def test_bad_payload_returns_empty(self):
        self.assertEqual(_decode_binding("not-json"), {})
        self.assertEqual(_decode_binding("[1, 2]"), {})
        self.assertEqual(_decode_binding(""), {})


if __name__ == "__main__":
    unittest.main()

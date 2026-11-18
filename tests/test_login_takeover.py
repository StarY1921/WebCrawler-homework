"""人工接管登录（takeover）与 CLI --takeover 的测试。"""

from __future__ import annotations

import argparse
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from crawler.account_login import (
    AccountLoginError,
    LoginNeedsHuman,
    LoginTakeoverCancelled,
    takeover_login,
)
from crawler.accounts import import_account, state_path
from crawler.config import ListRule, LoginRule, SiteConfig


def make_site(login: bool = True) -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="Demo",
        start_urls=["https://example.com/"],
        list_rule=ListRule(container="div.item", fields={}),
        output="data/demo",
        login=LoginRule(
            url="https://example.com/login",
            username="#user",
            password="#pass",
            submit="#go",
            success="div.home",
        )
        if login
        else None,
    )


class FakeBrowser:
    """够用的 CDPBrowser 替身：可控当前 URL、Cookie 与页面内容。"""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.url = ""
        self.closed = False
        self._cookie_calls = 0

    def start(self):
        pass

    def navigate(self, url, **kwargs):
        self.url = url

    def cookies(self):
        self._cookie_calls += 1
        base = [{"name": "sid", "value": "1", "domain": "example.com", "path": "/"}]
        if self._cookie_calls >= 2:
            base.append(
                {"name": "uid", "value": "2", "domain": "example.com", "path": "/"}
            )
        return base

    def current_url(self):
        return self.url

    def local_storage(self):
        return {"token": "abc"}

    def evaluate(self, expression):
        return "home" in expression

    def close(self):
        self.closed = True


class TakeoverLoginTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name) / "acc.storage.json"
        self.browser = FakeBrowser()

    def _factory(self, **kwargs):
        self.browser.kwargs = kwargs
        return self.browser

    def _run(self, **kwargs):
        return takeover_login(
            make_site(),
            state_file=self.state,
            browser_factory=self._factory,
            poll=0.05,
            **kwargs,
        )

    def test_opens_visible_browser_and_saves_state(self):
        result = self._run()
        self.assertFalse(self.browser.kwargs["headless"])
        self.assertTrue(self.state.is_file())
        self.assertEqual(result["cookies"], 2)
        from crawler.login import read_state_data

        data = read_state_data(self.state)
        names = {cookie["name"] for cookie in data["cookies"]}
        self.assertEqual(names, {"sid", "uid"})
        self.assertEqual(data["origins"][0]["origin"], "https://example.com")
        self.assertTrue(self.browser.closed)

    def test_done_event_finishes_immediately(self):
        done = threading.Event()
        done.set()
        result = self._run(done_event=done)
        self.assertEqual(result["cookies"], 2)
        self.assertTrue(self.browser.closed)

    def test_cancel_event_raises_and_keeps_state(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(LoginTakeoverCancelled):
            self._run(cancel_event=cancel)
        self.assertFalse(self.state.exists())
        self.assertTrue(self.browser.closed)

    def test_without_login_rule_uses_start_url(self):
        site = make_site(login=False)
        done = threading.Event()
        done.set()
        result = takeover_login(
            site,
            state_file=self.state,
            done_event=done,
            browser_factory=lambda **kw: self.browser,
            poll=0.05,
        )
        self.assertTrue(self.state.is_file())
        self.assertEqual(result["cookies"], 2)

    def test_no_target_url_raises(self):
        site = make_site(login=False)
        site.start_urls = []
        with self.assertRaises(AccountLoginError):
            takeover_login(
                site,
                state_file=self.state,
                browser_factory=lambda **kw: self.browser,
            )

    def test_cookies_missing_raises(self):
        self.browser.cookies = lambda: []
        done = threading.Event()
        done.set()
        with self.assertRaises(AccountLoginError):
            self._run(done_event=done)
        self.assertFalse(self.state.exists())


class AccountLoginTakeoverCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = self.root / "config" / "sites.yaml"
        self.config.parent.mkdir(parents=True)
        import_account(self.root, "demo", "acc", username="u", password="p")

    def _args(self, **overrides):
        values = {
            "action": "login",
            "name": None,
            "name_option": "acc",
            "config": str(self.config),
            "takeover": True,
            "timeout": 5.0,
            "verbose": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_takeover_branch_saves_and_reports(self):
        saved = {
            "path": str(state_path(self.root, "demo", "acc")),
            "cookies": 3,
        }
        with mock.patch("builtins.print"):
            with mock.patch(
                "crawler.cli.auto_login", side_effect=LoginNeedsHuman("captcha")
            ), mock.patch(
                "crawler.cli._takeover_cli_login", return_value=saved
            ) as takeover:
                from crawler import cli

                code = cli._cmd_accounts(make_site(), self._args())
        self.assertEqual(code, 0)
        takeover.assert_called_once()

    def test_without_takeover_prints_hint(self):
        from crawler import cli

        with mock.patch("crawler.cli.auto_login", side_effect=LoginNeedsHuman("captcha")), mock.patch(
            "builtins.print"
        ) as fake_print:
            code = cli._cmd_accounts(make_site(), self._args(takeover=False))
        self.assertEqual(code, 1)
        printed = " ".join(str(call.args[0]) for call in fake_print.call_args_list)
        self.assertIn("--takeover", printed)

    def test_takeover_helper_passes_events(self):
        from crawler import cli

        captured = {}

        def fake_takeover(site, **kwargs):
            captured.update(kwargs)
            kwargs["done_event"].set()
            return {"path": "x", "cookies": 1}

        with mock.patch("crawler.account_login.takeover_login", side_effect=fake_takeover):
            result = cli._takeover_cli_login(make_site(), self._args(), "acc", self.root)
        self.assertEqual(result["cookies"], 1)
        self.assertIsInstance(captured["done_event"], threading.Event)
        self.assertIsInstance(captured["cancel_event"], threading.Event)
        self.assertEqual(captured["timeout"], 5.0)


if __name__ == "__main__":
    unittest.main()

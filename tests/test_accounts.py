# -*- coding: utf-8 -*-
"""多账号与保底测试：加密存取、导入、选号与自动登录（不启动真实浏览器）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from crawler.account_flow import prepare_account_states, resolve_account_names
from crawler.account_login import AccountLoginError, LoginNeedsHuman, auto_login
from crawler.accounts import (
    delete_account,
    import_account,
    list_accounts,
    load_account,
    ordered_accounts,
    parse_accounts_file,
    parse_cookie_header,
    parse_netscape_cookies,
    save_account,
    set_primary,
    state_path,
)
from crawler.config import load_config


def make_config(root: Path, *, with_login: bool = True) -> Path:
    site = {
        "start_urls": ["https://example.com/list"],
        "list": {"container": "div.item", "fields": {"title": "h3"}},
        "output": "data/demo",
        "respect_robots": False,
    }
    if with_login:
        site["login"] = {
            "url": "https://example.com/login",
            "username": "#user",
            "password": "#pass",
            "submit": "#submit",
            "captcha": ["#captcha"],
        }
    path = root / "config" / "sites.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump({"sites": {"demo": site}}, allow_unicode=True),
        encoding="utf-8",
    )
    return path


class AccountStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.base = self.root

    def test_save_load_and_encrypt(self):
        path = save_account(
            self.base, "demo", "主号", username="alice", password="secret"
        )
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("alice", raw)
        self.assertNotIn("secret", raw)
        data = load_account(self.base, "demo", "主号")
        self.assertEqual(data["username"], "alice")
        self.assertEqual(data["password"], "secret")

    def test_primary_and_order(self):
        save_account(self.base, "demo", "a")
        save_account(self.base, "demo", "b")
        save_account(self.base, "demo", "c")
        set_primary(self.base, "demo", "b")
        self.assertEqual(ordered_accounts(self.base, "demo"), ["b", "a", "c"])
        rows = list_accounts(self.base, "demo")
        self.assertTrue(rows[0].primary)
        self.assertEqual(rows[0].name, "b")

    def test_delete_removes_state(self):
        import_account(
            self.base,
            "demo",
            "a",
            url="https://example.com",
            cookie_text="sid=1",
        )
        self.assertTrue(state_path(self.base, "demo", "a").is_file())
        delete_account(self.base, "demo", "a")
        self.assertFalse(state_path(self.base, "demo", "a").is_file())
        self.assertEqual(ordered_accounts(self.base, "demo"), [])

    def test_import_cookie_header(self):
        self.assertEqual(
            [item["name"] for item in parse_cookie_header("a=1; b=2")],
            ["a", "b"],
        )
        summary = import_account(
            self.base,
            "demo",
            "cookie号",
            url="https://example.com",
            cookie_text="sid=abc; uid=1",
        )
        self.assertEqual(summary["cookies"], 2)
        info = list_accounts(self.base, "demo")[0]
        self.assertEqual(info.cookies, 2)

    def test_import_storage_state(self):
        raw = json.dumps(
            {
                "cookies": [
                    {"name": "sid", "value": "x", "domain": "example.com", "path": "/"}
                ],
                "origins": [],
            }
        )
        summary = import_account(
            self.base, "demo", "state号", state_text=raw
        )
        self.assertEqual(summary["cookies"], 1)

    def test_parse_netscape(self):
        text = ".example.com\tTRUE\t/\tFALSE\t0\tsid\tabc\n"
        rows = parse_netscape_cookies(text)
        self.assertEqual(rows[0]["name"], "sid")
        self.assertEqual(rows[0]["domain"], ".example.com")

    def test_bulk_file_csv(self):
        text = "name,username,password,cookie\nA,alice,secret,\"sid=1; uid=2\"\n"
        rows = parse_accounts_file(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].name, "A")
        self.assertEqual(rows[0].username, "alice")

    def test_missing_or_broken_account(self):
        self.assertIsNone(load_account(self.base, "demo", "nope"))
        path = self.base / "data" / "accounts" / "demo" / "bad.account.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"encrypted": "dpapi:bad!!"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_account(self.base, "demo", "bad")


class _FakeBrowser:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.url = "https://example.com/login"
        self.filled = []
        self.clicked = []
        _FakeBrowser.instances.append(self)

    def start(self):
        pass

    def navigate(self, url, **kwargs):
        self.url = url

    def evaluate(self, expression):
        if "captcha" in expression:
            return False
        if "document.querySelector" in expression and "el.focus" in expression:
            self.filled.append(expression)
            return True
        if "el.click" in expression:
            self.clicked.append(expression)
            return True
        if "requestSubmit" in expression:
            return True
        if "document.body" in expression:
            return ""
        return True

    def current_url(self):
        return "https://example.com/home"

    def cookies(self):
        return [
            {"name": "sid", "value": "abc", "domain": "example.com", "path": "/"}
        ]

    def local_storage(self):
        return {}

    def close(self):
        pass


class _CaptchaBrowser(_FakeBrowser):
    def evaluate(self, expression):
        if "captcha" in expression:
            return True
        return super().evaluate(expression)


class AutoLoginTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = load_config(make_config(self.root)).get("demo")
        self.state = self.root / "data" / "demo.storage.json"

    def test_auto_login_saves_state(self):
        with mock.patch("crawler.account_login.CDPBrowser", _FakeBrowser):
            result = auto_login(
                self.config,
                username="alice",
                password="secret",
                state_file=self.state,
            )
        self.assertTrue(self.state.is_file())
        self.assertEqual(result["cookies"], 1)
        raw = self.state.read_text(encoding="utf-8")
        self.assertNotIn("sid=abc", raw)

    def test_captcha_stops_and_raises(self):
        with mock.patch("crawler.account_login.CDPBrowser", _CaptchaBrowser):
            with self.assertRaises(LoginNeedsHuman):
                auto_login(
                    self.config,
                    username="alice",
                    password="secret",
                    state_file=self.state,
                )
        self.assertFalse(self.state.exists())

    def test_missing_login_rule(self):
        config = load_config(make_config(self.root, with_login=False)).get("demo")
        with self.assertRaises(AccountLoginError):
            auto_login(
                config, username="a", password="b", state_file=self.state
            )


class PrepareAccountTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = load_config(make_config(self.root)).get("demo")

    def test_uses_existing_state(self):
        import_account(
            self.root,
            "demo",
            "主号",
            url="https://example.com",
            cookie_text="sid=1",
        )
        set_primary(self.root, "demo", "主号")
        states, attempts = prepare_account_states(
            self.root, self.config, requested=["主号"], auto_login_enabled=False
        )
        self.assertEqual(len(states), 1)
        self.assertTrue(attempts[0].state.endswith("主号.storage.json"))

    def test_no_accounts_falls_back(self):
        states, attempts = prepare_account_states(
            self.root, self.config, requested=[], auto_login_enabled=False
        )
        self.assertEqual(states, [])
        self.assertEqual(attempts, [])

    def test_auto_login_on_missing_state(self):
        import_account(
            self.root,
            "demo",
            "新号",
            username="alice",
            password="secret",
        )
        with mock.patch("crawler.account_login.CDPBrowser", _FakeBrowser):
            states, attempts = prepare_account_states(
                self.root, self.config, requested=["新号"], auto_login_enabled=True
            )
        self.assertEqual(len(states), 1)
        self.assertTrue(attempts[0].auto_logged)

    def test_captcha_skips_and_no_anonymous_state(self):
        import_account(
            self.root, "demo", "验证号", username="alice", password="secret"
        )
        with mock.patch("crawler.account_login.CDPBrowser", _CaptchaBrowser):
            states, attempts = prepare_account_states(
                self.root, self.config, requested=["验证号"], auto_login_enabled=True
            )
        self.assertEqual(states, [])
        self.assertIn("人工验证", attempts[0].error)

    def test_requested_order_wins(self):
        save_account(self.root, "demo", "a")
        save_account(self.root, "demo", "b")
        set_primary(self.root, "demo", "b")
        self.assertEqual(resolve_account_names(self.root, "demo"), ["b", "a"])
        self.assertEqual(
            resolve_account_names(self.root, "demo", ["a", "b"]), ["a", "b"]
        )


if __name__ == "__main__":
    unittest.main()

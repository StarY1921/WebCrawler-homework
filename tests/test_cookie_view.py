# -*- coding: utf-8 -*-
"""登录态 Cookie 明细测试：CLI 输出与只读窗口（默认打码）。"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from crawler import cli
from crawler.config import ListRule, SiteConfig
from crawler.login import save_storage_state
from crawler.ui import cookie_dialog
from crawler.ui.cookie_dialog import CookieDialog, _expiry, _flags, _mask

COOKIES = [
    {
        "name": "SESSDATA",
        "value": "secret-abcdef",
        "domain": ".bilibili.com",
        "path": "/",
        "expires": 1893456000,
        "httpOnly": True,
        "secure": True,
        "sameSite": "Lax",
    },
    {
        "name": "buvid3",
        "value": "xyz",
        "domain": ".bilibili.com",
        "path": "/",
        "expires": -1,
    },
]


def _tk_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.withdraw()
    root.destroy()
    return True


TK_OK = _tk_available()


def make_site() -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="Demo",
        start_urls=["https://example.com/"],
        list_rule=ListRule(container="div.item", fields={}),
        output="data/demo",
    )


def make_args(**overrides) -> argparse.Namespace:
    values = {"show_values": False, "json": False, "storage_state": None}
    values.update(overrides)
    return argparse.Namespace(**values)


class MaskHelpersTest(unittest.TestCase):
    def test_mask_keeps_tail(self):
        self.assertEqual(_mask("secret-abcdef"), "***cdef")
        self.assertEqual(_mask("abc"), "***")
        self.assertEqual(_mask(""), "")
        self.assertEqual(_mask(None), "")

    def test_expiry_text(self):
        self.assertEqual(_expiry(-1), "会话")
        self.assertEqual(_expiry(None), "会话")
        self.assertEqual(_expiry("1700000000"), _expiry(1700000000))
        self.assertEqual(_expiry("oops"), "oops")

    def test_flags(self):
        self.assertEqual(
            _flags({"httpOnly": True, "secure": True, "sameSite": "Strict"}),
            "HttpOnly,Secure,Strict",
        )
        self.assertEqual(_flags({}), "")


class CliCookiesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "demo.storage.json"
        save_storage_state(
            self.path,
            COOKIES,
            [
                {
                    "origin": "https://www.bilibili.com",
                    "localStorage": [
                        {"name": "token", "value": "secret-token-1234"}
                    ],
                }
            ],
        )

    def _run(self, args: argparse.Namespace) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
            cli, "_resolve_storage_state", return_value=str(self.path)
        ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli._cmd_cookies(make_site(), args)
        return code, out.getvalue(), err.getvalue()

    def test_masked_by_default(self):
        code, out, _ = self._run(make_args())
        self.assertEqual(code, 0)
        self.assertNotIn("secret-abcdef", out)
        self.assertIn("***cdef", out)
        self.assertIn("SESSDATA", out)
        self.assertIn("HttpOnly,Secure,Lax", out)
        self.assertIn("会话", out)

    def test_show_values(self):
        code, out, err = self._run(make_args(show_values=True))
        self.assertEqual(code, 0)
        self.assertIn("secret-abcdef", out)
        self.assertIn("明文", err)

    def test_json_output(self):
        code, out, _ = self._run(make_args(json=True))
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["site"], "demo")
        self.assertTrue(payload["encrypted"])
        self.assertEqual(len(payload["cookies"]), 2)
        self.assertEqual(payload["cookies"][0]["value"], "***cdef")
        self.assertEqual(payload["origins"][0]["origin"], "https://www.bilibili.com")
        self.assertEqual(
            payload["origins"][0]["localStorage"][0]["value"], "***1234"
        )

    def test_json_show_values(self):
        code, out, _ = self._run(make_args(json=True, show_values=True))
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["cookies"][0]["value"], "secret-abcdef")
        self.assertEqual(
            payload["origins"][0]["localStorage"][0]["value"], "secret-token-1234"
        )

    def test_missing_state_exit_code(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
            cli, "_resolve_storage_state", return_value=None
        ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli._cmd_cookies(make_site(), make_args())
        self.assertEqual(code, 2)
        self.assertIn("没有登录态", err.getvalue())

    def test_broken_state(self):
        self.path.write_text('{"encrypted": "dpapi:bad!!"}', encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
            cli, "_resolve_storage_state", return_value=str(self.path)
        ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli._cmd_cookies(make_site(), make_args())
        self.assertEqual(code, 1)
        self.assertIn("读取登录态失败", err.getvalue())


class CookieParserTest(unittest.TestCase):
    def test_parser_flags(self):
        args = cli.build_parser().parse_args(
            ["cookies", "demo", "--show-values", "--json"]
        )
        self.assertEqual(args.command, "cookies")
        self.assertTrue(args.show_values)
        self.assertTrue(args.json)


@unittest.skipUnless(TK_OK, "没有图形环境")
class CookieDialogTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dialog = CookieDialog(
            self.root,
            make_site(),
            Path("data/demo.storage.json"),
            COOKIES,
            [{"origin": "https://www.bilibili.com", "localStorage": []}],
            encrypted=True,
        )
        self.addCleanup(self.dialog.destroy)

    def _values(self) -> list:
        tree = self.dialog._tree
        return [tree.item(item, "values") for item in tree.get_children()]

    def test_rows_masked(self):
        values = self._values()
        self.assertEqual(len(values), 2)
        self.assertEqual(values[0][0], "SESSDATA")
        self.assertEqual(values[0][1], "***cdef")

    def test_toggle_shows_plaintext(self):
        self.dialog._toggle_values()
        self.assertEqual(self._values()[0][1], "secret-abcdef")
        self.assertTrue(self.dialog._status_var.get())
        self.dialog._toggle_values()
        self.assertEqual(self._values()[0][1], "***cdef")

    def test_copy_header(self):
        self.dialog._copy_header()
        self.assertEqual(
            self.root.clipboard_get(),
            "SESSDATA=secret-abcdef; buvid3=xyz",
        )

    def test_empty_cookies_copy_reports(self):
        self.dialog._cookies = []
        with mock.patch.object(cookie_dialog.messagebox, "showinfo") as info:
            self.dialog._copy_header()
        info.assert_called_once()
        self.assertEqual(self.dialog._origins[0]["origin"], "https://www.bilibili.com")


if __name__ == "__main__":
    unittest.main()

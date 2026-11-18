# -*- coding: utf-8 -*-
"""Tests for CLI exit codes and friendly error messages."""

from __future__ import annotations

import argparse
import sqlite3
import unittest
from unittest import mock

from crawler import cli
from crawler.config import ListRule, SiteConfig
from crawler.selector_check import FieldStat, SelectorReport
from crawler.storage_mysql import MysqlError


def make_site() -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="Demo",
        start_urls=["https://example.com/"],
        list_rule=ListRule(container="div.item", fields={}),
        output="data/demo",
    )


def make_args(**overrides) -> argparse.Namespace:
    values = {"no_robots": False, "show": 3, "url": None, "user_agent": None}
    values.update(overrides)
    return argparse.Namespace(**values)


def make_report(hits: int, error: str = None) -> SelectorReport:
    return SelectorReport(
        url="https://example.com/",
        final_url="https://example.com/",
        status=200,
        encoding="utf-8",
        page_chars=100,
        container="div.item",
        hits=hits,
        fields=[FieldStat(name="title", filled=hits, empty=0)],
        error=error,
    )


class CheckExitCodeTest(unittest.TestCase):
    def _run(self, report: SelectorReport) -> int:
        with mock.patch.object(cli, "run_selector_check", return_value=report), mock.patch(
            "builtins.print"
        ):
            return cli._cmd_check(make_site(), make_args())

    def test_zero_hits_returns_non_zero(self):
        self.assertEqual(self._run(make_report(0)), 1)

    def test_hits_return_zero(self):
        self.assertEqual(self._run(make_report(2)), 0)

    def test_error_returns_non_zero(self):
        self.assertEqual(self._run(make_report(0, error="HTTP 403")), 1)


class SqliteErrorExitTest(unittest.TestCase):
    def test_main_reports_sqlite_error_without_traceback(self):
        site = make_site()
        args = argparse.Namespace(command="run", config="unused.yaml", site="demo", verbose=False)
        with mock.patch.object(cli, "load_config") as load, mock.patch.object(
            cli, "build_parser"
        ) as parser, mock.patch.object(cli, "_cmd_run", side_effect=sqlite3.OperationalError("database is locked")), mock.patch(
            "builtins.print"
        ) as fake_print:
            load.return_value.get.return_value = site
            parser.return_value.parse_args.return_value = args
            code = cli.main(["run", "demo"])

        self.assertEqual(code, 1)
        self.assertIn("SQLite 写入失败", fake_print.call_args_list[0].args[0])


class NetworkPoolArgsTest(unittest.TestCase):
    def test_run_accepts_repeatable_pools(self):
        args = cli.build_parser().parse_args(
            [
                "run",
                "demo",
                "--proxy-pool",
                "http://a:1",
                "--proxy-pool",
                "http://b:2",
                "--ua-pool",
                "UA-A",
                "--ua-pool",
                "UA-B",
            ]
        )
        self.assertEqual(args.proxy_pool, ["http://a:1", "http://b:2"])
        self.assertEqual(args.ua_pool, ["UA-A", "UA-B"])

    def test_pools_default_to_none(self):
        args = cli.build_parser().parse_args(["run", "demo"])
        self.assertIsNone(args.proxy_pool)
        self.assertIsNone(args.ua_pool)


class ConcurrencyArgsTest(unittest.TestCase):
    def test_run_accepts_concurrency(self):
        args = cli.build_parser().parse_args(["run", "demo", "--concurrency", "3"])
        self.assertEqual(args.concurrency, 3)

    def test_concurrency_defaults_to_none(self):
        args = cli.build_parser().parse_args(["run", "demo"])
        self.assertIsNone(args.concurrency)


class MysqlEnvTest(unittest.TestCase):
    def test_invalid_port_falls_back(self):
        with mock.patch.dict("os.environ", {"CRAWLER_MYSQL_PORT": "not-a-port"}):
            self.assertEqual(cli._env_int("CRAWLER_MYSQL_PORT", 3306), 3306)

    def test_valid_port_is_used(self):
        with mock.patch.dict("os.environ", {"CRAWLER_MYSQL_PORT": "3307"}):
            self.assertEqual(cli._env_int("CRAWLER_MYSQL_PORT", 3306), 3307)


class MysqlErrorExitTest(unittest.TestCase):
    def test_main_reports_mysql_error_without_traceback(self):
        site = make_site()
        args = argparse.Namespace(command="run", config="unused.yaml", site="demo", verbose=False)
        with mock.patch.object(cli, "load_config") as load, mock.patch.object(
            cli, "build_parser"
        ) as parser, mock.patch.object(
            cli, "_cmd_run", side_effect=MysqlError("用户名或密码不正确（错误码 1045）")
        ), mock.patch("builtins.print") as fake_print:
            load.return_value.get.return_value = site
            parser.return_value.parse_args.return_value = args
            code = cli.main(["run", "demo"])

        self.assertEqual(code, 1)
        self.assertIn("MySQL 写入失败", fake_print.call_args_list[0].args[0])


class ParseVarsTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(cli._parse_vars(["oid=123"]), {"oid": "123"})
        self.assertEqual(cli._parse_vars(["a=1", "b=x=y"]), {"a": "1", "b": "x=y"})
        self.assertEqual(cli._parse_vars(None), {})

    def test_bad_format(self):
        with self.assertRaises(ValueError):
            cli._parse_vars(["oops"])
        with self.assertRaises(ValueError):
            cli._parse_vars(["=123"])


if __name__ == "__main__":
    unittest.main()

"""搜索词扩展与多查询运行测试：不联网，用假的 Spider / Fetcher 验证编排。"""

from __future__ import annotations

import unittest
from unittest import mock

from crawler import cli, runner
from crawler.config import ListRule, LlmExtractRule, LlmFieldSpec, LlmSiteRule, SiteConfig
from crawler.llm_client import LlmConfig, QueryRewriteResult
from crawler.spider import Stats


def make_site() -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="Demo",
        start_urls=["https://example.com/search?q={keyword}"],
        list_rule=ListRule(container="div.item", fields={}),
        output="data/demo",
    )


class StatsMergeTest(unittest.TestCase):
    def test_merge_sums_counters_and_keeps_abort(self):
        total = Stats(pages=1, items=2, elapsed=1.5)
        part = Stats(pages=3, items=4, elapsed=2.5, aborted=True, abort_reason="连续失败")
        total.merge(part)
        self.assertEqual(total.pages, 4)
        self.assertEqual(total.items, 6)
        self.assertAlmostEqual(total.elapsed, 4.0)
        self.assertTrue(total.aborted)
        self.assertEqual(total.abort_reason, "连续失败")


class ExpandQueriesTest(unittest.TestCase):
    def config(self) -> LlmConfig:
        return LlmConfig(enabled=True, profile="local", api_key="k", autostart=False)

    def test_original_query_comes_first_and_duplicates_dropped(self):
        with mock.patch.object(
            cli,
            "rewrite_query",
            return_value=QueryRewriteResult(queries=["猫", "猫粮", " 猫粮 ", "pet food"]),
        ):
            queries = cli._expand_queries(self.config(), make_site(), "猫", 3)
        self.assertEqual(queries, ["猫", "猫粮", "pet food"])

    def test_respects_max_queries(self):
        with mock.patch.object(
            cli, "rewrite_query", return_value=QueryRewriteResult(queries=["a", "b", "c"])
        ):
            self.assertEqual(cli._expand_queries(self.config(), make_site(), "猫", 2), ["猫", "a"])

    def test_failure_falls_back_to_original(self):
        with mock.patch.object(cli, "rewrite_query", side_effect=RuntimeError("boom")):
            self.assertEqual(cli._expand_queries(self.config(), make_site(), "猫", 3), ["猫"])

    def test_skip_returns_original_without_calling_model(self):
        with mock.patch.object(cli, "rewrite_query") as rewrite:
            self.assertEqual(
                cli._expand_queries(self.config(), make_site(), "猫", 3, skip=True), ["猫"]
            )
        rewrite.assert_not_called()


class FakeSpider:
    runs = []

    def __init__(self, site, fetcher, on_item, logger, **kwargs):
        type(self).runs.append(kwargs.get("keyword"))
        self.snapshot = {}

    def run(self):
        return Stats(pages=1, items=0, elapsed=0.01)


class FakeFetcher:
    cache_hits = 0

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def risk_summary(self):
        return None


class MultiQueryRunTest(unittest.TestCase):
    def setUp(self):
        FakeSpider.runs = []

    def test_run_executes_each_query(self):
        args = cli.build_parser().parse_args(
            ["run", "demo", "--keyword", "猫", "--llm-expand", "--dry-run"]
        )
        args.config = "sites.yaml"
        with mock.patch.object(runner, "Spider", FakeSpider), mock.patch.object(
            runner, "Fetcher", FakeFetcher
        ), mock.patch.object(
            cli, "_expand_queries", return_value=["猫", "cat"]
        ), mock.patch.object(
            cli, "build_enricher", return_value=None
        ), mock.patch.object(
            cli, "_prepare_run_state", return_value=(None, None)
        ), mock.patch.object(
            cli, "_record_history"
        ), mock.patch.object(
            cli, "_print_summary"
        ):
            code = cli._cmd_run(make_site(), args)
        self.assertEqual(code, 0)
        self.assertEqual(FakeSpider.runs, ["猫", "cat"])

    def test_cli_llm_field_override_leaves_existing_fields_unchanged(self):
        site = make_site()
        site.llm = LlmSiteRule(extract=LlmExtractRule(fields=[LlmFieldSpec(name="original")]))
        args = cli.build_parser().parse_args(
            ["run", "demo", "--keyword", "猫", "--llm-fields", "temporary", "--dry-run"]
        )
        with mock.patch.object(runner, "Spider", FakeSpider), mock.patch.object(
            runner, "Fetcher", FakeFetcher
        ), mock.patch.object(cli, "_prepare_run_state", return_value=(None, [])), mock.patch.object(
            cli, "_record_history"
        ), mock.patch.object(cli, "_print_summary"), mock.patch.object(cli, "build_enricher") as enricher:
            enricher.return_value = None
            self.assertEqual(cli._cmd_run(site, args), 0)
        self.assertEqual(site.llm_output_fields, ["original"])
        self.assertEqual(enricher.call_args.args[0].llm_output_fields, ["temporary"])

    def test_stops_after_abort(self):
        args = cli.build_parser().parse_args(
            ["run", "demo", "--keyword", "猫", "--llm-expand", "--dry-run"]
        )
        args.config = "sites.yaml"
        with mock.patch.object(runner, "Spider", FakeSpider), mock.patch.object(
            runner, "Fetcher", FakeFetcher
        ), mock.patch.object(
            cli, "_expand_queries", return_value=["猫", "cat"]
        ), mock.patch.object(
            cli, "build_enricher", return_value=None
        ), mock.patch.object(
            cli, "_prepare_run_state", return_value=(None, None)
        ), mock.patch.object(
            cli, "_record_history"
        ), mock.patch.object(
            cli, "_print_summary"
        ), mock.patch.object(
            FakeSpider,
            "run",
            return_value=Stats(pages=1, items=0, aborted=True, abort_reason="熔断"),
        ):
            code = cli._cmd_run(make_site(), args)
        self.assertEqual(code, 1)
        self.assertEqual(FakeSpider.runs, ["猫"])


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""Selector assistant unit tests (offline fixtures, no network)."""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote_plus

from crawler.config import CursorRule, FieldRule, ListRule, load_config
from crawler.selector_check import analyze_page, fill_check_url, format_report_text

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parents[1]


class SelectorCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # reuse demo yaml shape against local HTML fixtures
        cfg_path = ROOT / "examples" / "sites.demo.yaml"
        # demo points at 127.0.0.1 — we only need SiteConfig structure
        site = load_config(cfg_path).get("demo")
        cls.site = site
        cls.html = (FIXTURES / "quotes_page1.html").read_text(encoding="utf-8")

    def test_fill_check_url_uses_variables(self):
        site = replace(
            self.site,
            start_urls=["https://example.com/list?oid={oid}&k={keyword}&p={page}"],
            variables={"oid": "117528072358675"},
        )
        url = fill_check_url(site, keyword="猫", variables={"oid": "999"})
        self.assertIn("oid=999", url)
        self.assertIn(f"k={quote_plus('猫')}", url)
        self.assertIn("p=1", url)

        default_url = fill_check_url(site, keyword="猫")
        self.assertIn("oid=117528072358675", default_url)

    def test_fill_check_url_uses_cursor_start(self):
        site = replace(
            self.site,
            source="json",
            start_urls=["https://example.com/items?next={cursor}"],
            cursor=CursorRule(path="data.cursor", start="0", end_path="data.is_end"),
        )
        self.assertEqual(
            fill_check_url(site), "https://example.com/items?next=0"
        )
    def test_hits_and_fill_rates(self):
        report = analyze_page(self.site, self.html, "http://127.0.0.1:8000/quotes_page1.html", show=2)
        self.assertGreater(report.hits, 0)
        self.assertGreaterEqual(report.hits, 2)
        self.assertEqual(len(report.samples), 2)
        names = {f.name for f in report.fields}
        self.assertIn("text", names)
        self.assertIn("author", names)
        text_stat = next(f for f in report.fields if f.name == "text")
        self.assertEqual(text_stat.empty, 0)
        self.assertGreater(text_stat.fill_rate, 0.9)
        self.assertTrue(report.next_url)

    def test_zero_hits_hints(self):
        # shallow copy container
        from dataclasses import replace
        from crawler.config import ListRule
        bad_list = ListRule(container="div.nope", fields=self.site.list_rule.fields)
        site = replace(self.site, list_rule=bad_list)
        report = analyze_page(site, self.html, "http://example.com/", show=1)
        self.assertEqual(report.hits, 0)
        self.assertTrue(any("未命中" in h or "容器" in h or "选择器" in h for h in report.hints))
        text = format_report_text(report)
        self.assertIn("命中条数", text)

    def test_format_includes_fill_rates(self):
        report = analyze_page(self.site, self.html, "http://example.com/", show=1)
        text = format_report_text(report)
        self.assertIn("字段填充率", text)
        self.assertIn("text", text)

    def _json_site(self):
        return replace(
            self.site,
            source="json",
            next_rule=None,
            detail=None,
            list_rule=ListRule(
                container="data.list",
                fields={
                    "bvid": FieldRule("bvid"),
                    "title": FieldRule("title"),
                    "author": FieldRule("owner.name"),
                    "play": FieldRule("stat.view", default="0"),
                },
            ),
        )

    def test_json_report_uses_dot_paths(self):
        payload = (FIXTURES / "ranking.json").read_text(encoding="utf-8")
        report = analyze_page(self._json_site(), payload, "http://example.com/api", show=2)
        self.assertEqual(report.source, "json")
        self.assertEqual(report.hits, 2)
        self.assertEqual(len(report.samples), 2)
        self.assertIsNone(report.next_url)
        self.assertEqual(report.samples[0]["author"], "UP-A")
        text = format_report_text(report)
        self.assertIn("容器点路径", text)
        self.assertNotIn("容器选择器", text)

    def test_check_url_fills_keyword_and_first_page(self):
        site = replace(
            self.site,
            start_urls=[
                "https://example.com/search?q={keyword}&page={page}"
            ],
        )
        target = fill_check_url(site, keyword="猫 狗")
        self.assertEqual(
            target,
            f"https://example.com/search?q={quote_plus('猫 狗')}&page=1",
        )

    def test_check_url_without_template_is_unchanged(self):
        site = replace(self.site, start_urls=["https://example.com/list"])
        self.assertEqual(
            fill_check_url(site, keyword="猫"), "https://example.com/list"
        )

    def test_invalid_json_payload_is_reported(self):
        report = analyze_page(
            self._json_site(), "<html>not json</html>", "http://example.com/api", show=1
        )
        self.assertEqual(report.hits, 0)
        self.assertIn("不是合法 JSON", report.error or "")

    def test_json_business_error_is_reported(self):
        payload = '{"code": -352, "message": "风控校验失败", "data": null}'
        report = analyze_page(
            self._json_site(), payload, "http://example.com/api", show=1
        )
        self.assertEqual(report.hits, 0)
        self.assertIn("code=-352", report.error or "")
        text = format_report_text(report)
        self.assertIn("结果         : 失败", text)
        self.assertIn("风控校验失败", text)
        self.assertNotIn("选择器看起来正常", text)


if __name__ == "__main__":
    unittest.main()

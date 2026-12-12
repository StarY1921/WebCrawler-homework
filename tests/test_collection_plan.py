import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from crawler.collection_plan import make_plan, model_query, preview_plan
from crawler.offline_demo import DemoServer, make_demo_json_site, make_demo_site
from crawler.smart_search import SmartQuery


class CollectionPlanTest(unittest.TestCase):
    def setUp(self):
        site = make_demo_site("https://example.invalid/{keyword}")
        self.site = replace(site, key="github", aliases=["开源仓库"], max_pages=5)
        self.sites = {self.site.key: self.site}

    def test_limits_and_output(self):
        plan = make_plan("帮我在 GitHub 搜 Python，前 2 页，最多 12 条，保存为 Excel", self.sites)
        self.assertEqual((plan.keyword, plan.pages, plan.limit, plan.fmt), ("Python", 2, 12, "xlsx"))
        self.assertEqual(self.site.max_pages, 5)

    def test_requires_explicit_input(self):
        for text in ("", "GitHub", "找相机", "GitHub 猫 0 条", "GitHub 猫 10000页",
                     "GitHub 猫 1 页 3 页", "GitHub 猫 输出为 csv 导出为 excel"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                make_plan(text, self.sites)

    def test_keeps_keyword_with_format_name_and_numbers(self):
        plan = make_plan("开源仓库 搜 Excel 2024", self.sites)
        self.assertEqual((plan.keyword, plan.fmt), ("Excel 2024", "both"))

    def test_ai_can_only_choose_registered_site(self):
        with self.assertRaises(ValueError):
            make_plan("猫", self.sites, resolve=lambda *_: SmartQuery("invented", "猫"))
        plan = make_plan("猫，3 条", self.sites, resolve=lambda *_: SmartQuery("github", "猫"))
        self.assertEqual((plan.site.key, plan.limit), ("github", 3))

    def test_preview_uses_real_runner_and_leaves_output_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            html = root / "demo.html"
            html.write_text("demo", encoding="utf8")
            server = DemoServer(html)
            self.addCleanup(server.close)
            site = replace(make_demo_json_site(server.json_url), output=str(root / "out" / "rows"))
            for limit in (2, 10):
                plan = make_plan(f"demo_json 前{limit}条", {site.key: site})
                sample = preview_plan(plan)
                self.assertEqual(len(sample.rows), min(3, limit))
                self.assertEqual(sample.rows[0]["title"], "离线示例一")
            self.assertFalse((root / "out").exists())

    def test_preview_caps_start_urls_and_skips_writes(self):
        self.site.start_urls.append("https://example.invalid/other")
        plan = make_plan("github 搜猫", self.sites)
        with patch("crawler.collection_plan.CrawlRunner") as runner:
            preview_plan(plan)
            request = runner.call_args.args[0]
            self.assertTrue(request.dry_run)
            self.assertFalse(request.use_cache)
            self.assertEqual((request.limit, request.max_pages, len(request.site.start_urls)), (3, 1, 1))
            self.assertEqual(len(self.site.start_urls), 2)

    def test_model_receives_only_site_metadata(self):
        from unittest.mock import Mock
        client = Mock()
        client.structured.return_value = {"key": "github", "keyword": "python"}
        suggestion = model_query(client, "查 python", self.sites)
        self.assertEqual((suggestion.site_key, suggestion.keyword), ("github", "python"))
        messages = str(client.structured.call_args.args)
        self.assertNotIn("example.invalid", messages)
        self.assertNotIn(self.site.output, messages)
        client.structured.return_value = {"key": "github", "keyword": ["x"]}
        with self.assertRaises(ValueError):
            model_query(client, "查 python", self.sites)

    def test_sitemap_cannot_expand_preview(self):
        from crawler.config import SitemapRule
        site = replace(self.site, key="map", start_urls=[], sitemap=SitemapRule(
            url="https://example.invalid/sitemap.xml", max_urls=9))
        with self.assertRaises(ValueError):
            make_plan("map 8 页", {"map": site})
        with patch("crawler.collection_plan.CrawlRunner") as runner:
            preview_plan(make_plan("map 最多 2 条", {"map": site}))
            self.assertEqual(runner.call_args.args[0].site.page_limit, 1)
        self.assertEqual(site.page_limit, 9)

    def test_fractional_limits_are_not_silently_truncated(self):
        with self.assertRaises(ValueError):
            make_plan("github 搜 python 2.5 页", self.sites)

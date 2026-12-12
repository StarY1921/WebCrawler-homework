"""离线验证网址助手的真实页面请求和规则回放。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from crawler.offline_demo import DemoServer
from crawler.url_plan import discover, split_request


HTML = """<html><head><title>实验周刊</title></head><body>
<section class="tiles">{}</section><main>{}</main>
<a rel="next" href="/page2">下一页</a></body></html>""".format(
    '<div class="card"><a href="/a">站内推荐</a></div>' * 12,
    "".join(f'<article><h2><a href="/p/{i}">新闻 {i}</a></h2>'
            f'<small class="author">作者 {i}</small><time>周一</time>'
            f'<span class="views">{i} 次</span></article>' for i in range(5))
)


class UrlPlanTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.page = Path(temp.name) / "sample.html"
        self.page.write_text(HTML, encoding="utf8")

    def server(self):
        server = DemoServer(self.page)
        self.addCleanup(server.close)
        return server

    def test_split_url_preserves_query(self):
        url = "https://example.org/list?a=b&n=5"
        self.assertEqual(split_request("", f"抓取 {url}，只要标题、作者"), (url, "抓取 只要标题、作者"))
        self.assertEqual(split_request(url, "价格"), (url, "价格"))
        self.assertEqual(split_request("", "GitHub 搜 Python"), ("", "GitHub 搜 Python"))
        for bad in ["file:///tmp/a", "https://", "https://u:p@example.org/", "https://a:99999",
                    "https://a/{keyword}", "https://a/ https://b/"]:
            with self.subTest(url=bad), self.assertRaises(ValueError):
                split_request(bad, "")

    def test_demand_prioritizes_matching_container_and_replays_single_response(self):
        from crawler.fetcher import Fetcher
        server = self.server()
        with patch.object(Fetcher, "get", autospec=True, side_effect=Fetcher.get) as get:
            draft = discover(server.url, "抓标题、作者和链接，最多 2 条，前 2 页，导出为 Excel", set())
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].site.respect_robots)
        self.assertEqual(draft.hits, 5)
        self.assertEqual(draft.plan.site.field_names, ["title", "author", "link"])
        self.assertEqual(draft.plan.site.unique_by, ["link"])
        self.assertEqual((draft.plan.limit, draft.plan.pages, draft.plan.fmt), (2, 2, "xlsx"))
        self.assertIsNotNone(draft.plan.site.next_rule)
        self.assertEqual(len(draft.sample.rows), 2)
        self.assertTrue(draft.sample.rows[0]["link"].endswith("/p/0"))
        self.assertEqual(draft.sample.rows[0]["author"], "作者 0")
        self.assertFalse(draft.missing)

    def test_missing_fields_and_paging_are_visible(self):
        self.page.write_text(HTML.replace("下一页", "").replace('rel="next"', ''), encoding="utf8")
        server = self.server()
        result = discover(server.url, "标题、价格、图片，3 页", set())
        self.assertEqual(set(result.missing), {"price", "image"})
        self.assertEqual(result.plan.pages, 1)
        self.assertEqual(len(result.sample.rows), 3)
        self.assertEqual(result.plan.site.field_names, ["title"])
        self.assertTrue(result.warning)
        with self.assertRaises(ValueError):
            discover(server.url, "只要价格", set())

    def test_no_matching_list(self):
        self.page.write_text("<h1>空白页</h1>", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "列表"):
            discover(self.server().url, "标题", set())

    def test_model_only_gets_structure_and_must_pass_real_replay(self):
        server = self.server()
        client = Mock()
        client.structured.return_value = {
            "container": "article", "fields": {
                "views": {"selector": "span.views", "attr": "text"},
                "bogus": {"selector": ".absent", "attr": "text"}},
            "next": "a[href]", "notes": "",
        }
        result = discover(server.url, "只要阅读次数", set(), client=client)
        self.assertEqual(result.plan.site.field_names, ["views"])
        self.assertEqual(result.sample.rows[1]["views"], "1 次")
        messages = str(client.structured.call_args.args)
        self.assertIn("views", messages)
        for value in ("作者 0", "新闻 0", "/p/0", "127.0.0.1", "实验周刊"):
            self.assertNotIn(value, messages)
        self.assertNotEqual(result.plan.site.next_rule.selector, "a[href]")

    def test_cancel_prevents_fetch(self):
        with patch("crawler.url_plan.fetch_page") as fetch, self.assertRaises(ValueError):
            discover("https://example.invalid", "作者", set(), stop=lambda: True)
        fetch.assert_not_called()

    def test_auto_fields_and_query_specific_outputs(self):
        with patch("crawler.url_plan.fetch_page", return_value=(HTML, "https://example.org/list")):
            a = discover("https://example.org/list", "", set())
            b = discover("https://example.org/list", "标题和链接", set())
            c = discover("https://example.org/list", "", {a.plan.site.key})
        self.assertIn("author", a.plan.site.field_names)
        self.assertNotEqual(a.plan.site.output, b.plan.site.output)
        self.assertNotEqual(a.plan.site.key, c.plan.site.key)
        self.assertTrue(a.plan.site.respect_robots)

    def test_incomplete_model_rule_does_not_replace_local_matches(self):
        client = Mock()
        client.structured.return_value = {
            "container": "article",
            "fields": {"title": "h2", "author": ".missing"},
        }
        with patch("crawler.url_plan.fetch_page", return_value=(HTML, "https://example.org/list")):
            draft = discover("https://example.org/list", "标题、作者", set(), client=client)
        self.assertEqual(draft.origin, "本地")
        self.assertEqual(draft.fill["author"], 5)

    def test_cannot_follow_cross_origin_next_link(self):
        page = HTML.replace("/page2", "https://example.org:8890/p2")
        with patch("crawler.url_plan.fetch_page", return_value=(page, "https://example.org/list")):
            draft = discover("https://example.org/list", "标题、作者，前 3 页", set())
        self.assertEqual(draft.plan.pages, 1)
        self.assertIsNone(draft.plan.site.next_rule)

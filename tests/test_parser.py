"""解析层单元测试：纯函数，不联网、不发请求。"""

import unittest
from pathlib import Path
from types import SimpleNamespace

from crawler.config import FieldRule, ListRule, NextRule
from crawler.parser import extract, extract_items_json, find_next_url, make_soup

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BASE = "http://example.com/pages/quotes_page1.html"


class ParserTest(unittest.TestCase):
    def setUp(self):
        html = (FIXTURES / "quotes_page1.html").read_text(encoding="utf-8")
        self.soup = make_soup(html)
        self.fields = {
            "text": FieldRule("span.text"),
            "author": FieldRule("small.author"),
            "tags": FieldRule("div.tags a.tag", multiple=True),
            "link": FieldRule("a.detail", attr="href"),
        }

    def first(self):
        return extract(self.soup.select_one("div.quote"), self.fields, BASE)

    # ------------------------------------------------------------------

    def test_extract_all_fields(self):
        item = self.first()
        self.assertIn("process of our thinking", item["text"])
        self.assertEqual(item["author"], "Albert Einstein")
        self.assertEqual(item["tags"], ["change", "deep-thoughts"])

    def test_relative_link_becomes_absolute(self):
        self.assertEqual(
            self.first()["link"],
            "http://example.com/pages/detail_einstein.html",
        )

    def test_multiple_with_join(self):
        fields = {"tags": FieldRule("a.tag", multiple=True, join=",")}
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertEqual(item["tags"], "change,deep-thoughts")

    def test_alternate_selector_used_when_primary_missing(self):
        fields = {
            "author": FieldRule("small.wrong", alternates=["small.author"]),
            "text": FieldRule("span.wrong", alternates=["span.text"]),
        }
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertEqual(item["author"], "Albert Einstein")
        self.assertIn("process of our thinking", item["text"])

    def test_alternate_multiple_selector(self):
        fields = {
            "tags": FieldRule(
                "div.wrong a.tag", multiple=True, alternates=["a.tag"]
            )
        }
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertEqual(item["tags"], ["change", "deep-thoughts"])

    def test_extract_items_json_single_object(self):
        site = SimpleNamespace(
            list_rule=ListRule(
                container="data",
                fields={"bvid": FieldRule("bvid"), "title": FieldRule("title")},
            )
        )
        payload = {"code": 0, "data": {"bvid": "BV1xx", "title": "标题"}}

        rows = extract_items_json(payload, site)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["bvid"], "BV1xx")
        self.assertEqual(rows[0]["title"], "标题")

    def test_extract_items_json_alternate_path(self):
        site = SimpleNamespace(
            list_rule=ListRule(
                container="data.list",
                fields={
                    "title": FieldRule(
                        "title", alternates=["subject", "name"]
                    )
                },
            )
        )
        payload = {"data": {"list": [{"subject": "副标题"}, {"name": "另一个"}]}}
        items = extract_items_json(payload, site)
        self.assertEqual([item["title"] for item in items], ["副标题", "另一个"])

    def test_extract_items_json_missing_path(self):
        site = SimpleNamespace(
            list_rule=ListRule(container="data.missing", fields={"a": FieldRule("a")})
        )
        self.assertEqual(extract_items_json({"data": {}}, site), [])

    def test_extract_items_json(self):
        site = SimpleNamespace(
            list_rule=ListRule(
                container="data.list",
                fields={
                    "title": FieldRule("title"),
                    "author": FieldRule("owner.name"),
                    "play": FieldRule("stat.view", default="0"),
                },
            )
        )
        payload = {
            "code": 0,
            "data": {
                "list": [
                    {"title": "A", "owner": {"name": "UP"}, "stat": {"view": 1234}},
                    {"title": "B"},
                ]
            },
        }
        items = extract_items_json(payload, site)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["author"], "UP")
        self.assertEqual(items[0]["play"], "1234")
        # 缺字段时落回 default，而不是抛错或留空
        self.assertEqual(items[1]["play"], "0")
        self.assertEqual(items[1]["author"], "")

    def test_html_replace_runs_before_regex(self):
        scope = make_soup("<div><p class='price'>￥ 99 元</p></div>")
        fields = {
            "price": FieldRule(
                "p.price",
                replace=[("￥", ""), ("元", "")],
                regex=r"(\d+)",
            )
        }
        item = extract(scope, fields, BASE)
        self.assertEqual(item["price"], "99")

    def test_json_replace_runs_before_regex(self):
        site = SimpleNamespace(
            list_rule=ListRule(
                container="data.list",
                fields={
                    "price": FieldRule(
                        "price", replace=[("￥", ""), ("元", "")], regex=r"(\d+)"
                    )
                },
            )
        )
        items = extract_items_json(
            {"data": {"list": [{"price": "￥ 99 元"}]}}, site
        )
        self.assertEqual(items[0]["price"], "99")

    def test_regex_capture_group(self):
        fields = {"author": FieldRule("small.author", regex=r"^(\w+)")}
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertEqual(item["author"], "Albert")

    def test_missing_field_uses_default(self):
        fields = {"isbn": FieldRule("span.isbn", default="N/A")}
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertEqual(item["isbn"], "N/A")

    def test_html_attribute(self):
        fields = {"tags_html": FieldRule("div.tags", attr="html")}
        item = extract(self.soup.select_one("div.quote"), fields, BASE)
        self.assertIn('<a class="tag">change</a>', item["tags_html"])

    def test_whitespace_is_collapsed(self):
        html = '<div class="x"><span class="t">  你好\n\n   世界  </span></div>'
        soup = make_soup(html)
        item = extract(soup.select_one("div.x"), {"t": FieldRule("span.t")}, "http://example.com/")
        self.assertEqual(item["t"], "你好 世界")

    def test_empty_href_is_ignored(self):
        html = '<div class="x"><a class="d" href="#">x</a></div>'
        soup = make_soup(html)
        item = extract(soup.select_one("div.x"), {"link": FieldRule("a.d", attr="href")}, BASE)
        self.assertEqual(item["link"], "")

    def test_single_field_skips_empty_first_match(self):
        html = '<div class="x"><span class="t"></span><span class="t">ok</span></div>'
        soup = make_soup(html)
        item = extract(soup.select_one("div.x"), {"t": FieldRule("span.t")}, BASE)
        self.assertEqual(item["t"], "ok")

    def test_next_url(self):
        url = find_next_url(self.soup, BASE, NextRule("li.next a", "href"))
        self.assertEqual(url, "http://example.com/pages/quotes_page2.html")

    def test_next_url_none_on_last_page(self):
        html = (FIXTURES / "quotes_page2.html").read_text(encoding="utf-8")
        soup = make_soup(html)
        self.assertIsNone(find_next_url(soup, BASE, NextRule("li.next a", "href")))

    def test_no_next_rule(self):
        self.assertIsNone(find_next_url(self.soup, BASE, None))


if __name__ == "__main__":
    unittest.main()

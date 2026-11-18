# -*- coding: utf-8 -*-
"""Tests for page structure autodetection."""

from __future__ import annotations

import unittest
from unittest import mock

from crawler.autodetect import detect, detect_from_url
from crawler.fetcher import Response

NEWS_HTML = """
<html><head><title>示例新闻</title></head><body>
<main>
  <ul class="news-list">
    <li class="news-item">
      <a class="title" href="/n/1">第一条新闻</a>
      <span class="date">2026-10-01</span>
      <img src="/img/1.jpg">
      <p class="summary">摘要一</p>
    </li>
    <li class="news-item">
      <a class="title" href="/n/2">第二条新闻</a>
      <span class="date">2026-10-02</span>
      <img src="/img/2.jpg">
      <p class="summary">摘要二</p>
    </li>
    <li class="news-item">
      <a class="title" href="/n/3">第三条新闻</a>
      <span class="date">2026-10-03</span>
      <img src="/img/3.jpg">
      <p class="summary">摘要三</p>
    </li>
    <li class="news-item">
      <a class="title" href="/n/4">第四条新闻</a>
      <span class="date">2026-10-04</span>
      <img src="/img/4.jpg">
      <p class="summary">摘要四</p>
    </li>
  </ul>
  <div class="pager"><a href="/page/2">下一页</a></div>
</main>
</body></html>
"""

BARE_LIST_HTML = """
<ul id="list">
  <li><a href="/1">第一条</a></li>
  <li><a href="/2">第二条</a></li>
  <li><a href="/3">第三条</a></li>
</ul>
"""

EMPTY_HTML = "<html><body><div><p>只有一段话</p><span>x</span></div></body></html>"

NAV_HTML = """
<html><body>
  <nav>
    <a class="menu" href="/a">首页</a>
    <a class="menu" href="/b">产品</a>
    <a class="menu" href="/c">联系我们</a>
  </nav>
  <main><p>正文</p></main>
</body></html>
"""

PARTIAL_DATE_HTML = """
<ul class="rows">
  <li class="row"><h3>标题一</h3><span class="date">2026-10-01</span></li>
  <li class="row"><h3>标题二</h3></li>
  <li class="row"><h3>标题三</h3></li>
  <li class="row"><h3>标题四</h3></li>
</ul>
"""


BODY_LIST_HTML = """
<html><body>
  <div class="item"><h2>标题一</h2><a href="/1">链接</a></div>
  <div class="item"><h2>标题二</h2><a href="/2">链接</a></div>
  <div class="item"><h2>标题三</h2><a href="/3">链接</a></div>
</body></html>
"""


class DetectTest(unittest.TestCase):
    def test_detects_classed_list(self):
        result = detect(NEWS_HTML, "https://example.com/news")
        self.assertTrue(result.candidates)
        best = result.candidates[0]
        self.assertEqual(best.container, "li.news-item")
        self.assertEqual(best.item_count, 4)
        self.assertIn("title", best.fields)
        self.assertEqual(best.fields["title"], '[class*="title"]')
        self.assertEqual(best.fields["link"], {"selector": "a[href]", "attr": "href"})
        self.assertEqual(best.fields["image"], {"selector": "img", "attr": "src"})
        self.assertIn("date", best.fields)
        self.assertEqual(best.samples[0]["title"], "第一条新闻")
        self.assertEqual(result.next_selector, "div.pager > a")
        self.assertEqual(result.page_title, "示例新闻")

    def test_detects_items_directly_under_body(self):
        result = detect(BODY_LIST_HTML, "https://example.com/list")
        self.assertTrue(result.candidates)
        best = result.candidates[0]
        self.assertEqual(best.container, "div.item")
        self.assertEqual(best.item_count, 3)

    def test_detects_list_without_classes(self):
        result = detect(BARE_LIST_HTML, "https://example.com/list")
        self.assertTrue(result.candidates)
        best = result.candidates[0]
        self.assertEqual(best.container, "#list > li")
        self.assertEqual(best.item_count, 3)
        self.assertIn("title", best.fields)
        self.assertIn("link", best.fields)

    def test_no_repeated_structure(self):
        result = detect(EMPTY_HTML, "https://example.com/")
        self.assertEqual(result.candidates, [])
        self.assertIsNone(result.next_selector)

    def test_skips_navigation_groups(self):
        result = detect(NAV_HTML, "https://example.com/")
        self.assertEqual(result.candidates, [])

    def test_skips_fields_with_low_fill_rate(self):
        result = detect(PARTIAL_DATE_HTML, "https://example.com/")
        self.assertTrue(result.candidates)
        self.assertNotIn("date", result.candidates[0].fields)

    def test_detect_from_url_plumbs_fetch(self):
        class FakeFetcher:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def get(self, url):
                return Response(url=url, status=200, text=NEWS_HTML, encoding="utf-8")

        with mock.patch("crawler.autodetect.Fetcher", FakeFetcher):
            result = detect_from_url("https://example.com/news")
        self.assertEqual(result.final_url, "https://example.com/news")
        self.assertTrue(result.candidates)


if __name__ == "__main__":
    unittest.main()

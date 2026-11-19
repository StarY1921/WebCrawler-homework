"""实验功能（1.38.0）：结构化数据源、正文提取与 Markdown、sitemap 模式。"""

from __future__ import annotations

import gzip
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

from crawler.config import (
    ConfigError,
    ExtractRule,
    FieldRule,
    ListRule,
    SiteConfig,
    SitemapRule,
    load_config,
)
from crawler.parser import extract, make_soup
from crawler.readable import extract_text, page_content, to_markdown
from crawler.sitemap import SitemapError, collect, decode, matches, parse
from crawler.spider import Spider

ARTICLE_HTML = """<html><head>
<meta property="og:title" content="OG 标题">
<meta name="description" content="页面描述">
<script type="application/ld+json">
{"@type": "Article", "headline": "结构化标题", "author": {"name": "张三"},
 "image": "/img/a.jpg", "datePublished": "2026-11-01"}
</script>
</head><body>
<nav class="site-nav"><a href="/">首页</a><a href="/about">关于</a></nav>
<article>
  <h1>正文标题</h1>
  <p>这是第一段正文，写得足够长，用来验证正文提取会保留它而不是导航。</p>
  <p>第二段包含一个<a href="/detail/1">站内链接</a>和一段<strong>加粗</strong>文字。</p>
  <ul><li>条目一</li><li>条目二</li></ul>
  <pre><code>print("hi")</code></pre>
  <table><tr><th>列 A</th><th>列 B</th></tr><tr><td>1</td><td>2</td></tr></table>
</article>
<footer>页脚版权信息</footer>
<div class="item" itemprop="items">
  <span itemprop="name" content="微数据标题"></span>
  <a href="/a/1">链接</a>
</div>
</body></html>"""

SITEMAP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/post/1</loc><lastmod>2026-11-01</lastmod></url>
  <url><loc>https://example.com/post/2</loc></url>
  <url><loc>https://example.com/tag/skip</loc></url>
</urlset>"""

INDEX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.com/sitemap-a.xml</loc></sitemap>
</sitemapindex>"""


def _site(list_rule=None, **extra) -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="演示",
        start_urls=["https://example.com/"],
        list_rule=list_rule or ListRule(container="div.item", fields={}),
        output="data/demo",
        delay=0.0,
        timeout=5.0,
        **extra,
    )


def _logger() -> logging.Logger:
    logger = logging.getLogger("test.experimental")
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


class StructuredSelectorConfigTest(unittest.TestCase):
    def _write(self, root: Path, **site_extra) -> Path:
        site = {
            "name": "演示",
            "start_urls": ["https://example.com/"],
            "output": "data/demo",
            "list": {
                "container": "div.item",
                "fields": {
                    "og": "meta:og:title",
                    "headline": {"selector": "jsonld:headline"},
                    "author": "jsonld:author.name",
                    "micro": "microdata:name",
                },
            },
        }
        site.update(site_extra)
        path = root / "sites.yaml"
        path.write_text(
            yaml.safe_dump({"defaults": {"delay": 0}, "sites": {"demo": site}},
                           allow_unicode=True),
            encoding="utf-8",
        )
        return path

    def test_structured_selectors_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(self._write(Path(tmp)))
        site = config.sites["demo"]
        self.assertEqual(site.list_rule.fields["og"].selector, "meta:og:title")
        self.assertEqual(site.list_rule.fields["author"].selector, "jsonld:author.name")

    def test_empty_or_comma_payload_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError):
                load_config(self._write(Path(tmp), list={
                    "container": "div.item",
                    "fields": {"bad": "jsonld:"},
                }))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError):
                load_config(self._write(Path(tmp), list={
                    "container": "div.item",
                    "fields": {"bad": "meta:a,b"},
                }))


class StructuredFieldsTest(unittest.TestCase):
    def _extract(self, **fields):
        soup = make_soup(ARTICLE_HTML)
        scope = soup.select_one("div.item")
        rules = {name: FieldRule(selector=selector) for name, selector in fields.items()}
        return extract(scope, rules, "https://example.com/post/1", page=soup)

    def test_jsonld_meta_microdata(self):
        values = self._extract(
            og="meta:og:title",
            desc="meta:description",
            headline="jsonld:headline",
            author="jsonld:author.name",
            image="jsonld:image",
            published="jsonld:datePublished",
            micro="microdata:name",
            link="a",
        )
        self.assertEqual(values["og"], "OG 标题")
        self.assertEqual(values["desc"], "页面描述")
        self.assertEqual(values["headline"], "结构化标题")
        self.assertEqual(values["author"], "张三")
        self.assertEqual(values["image"], "https://example.com/img/a.jpg")
        self.assertEqual(values["published"], "2026-11-01")
        self.assertEqual(values["micro"], "微数据标题")
        self.assertEqual(values["link"], "链接")

    def test_missing_keys_become_default(self):
        values = self._extract(missing="jsonld:no.such.key", og2="meta:no-such")
        self.assertEqual(values["missing"], "")
        self.assertEqual(values["og2"], "")

    def test_broken_jsonld_is_skipped(self):
        soup = make_soup('<html><body><script type="application/ld+json">{oops</script>'
                         '<div class="item">x</div></body></html>')
        data = extract(soup.select_one("div.item"),
                       {"head": FieldRule(selector="jsonld:headline")},
                       "https://example.com/", page=soup)
        self.assertEqual(data["head"], "")


class ReadableTest(unittest.TestCase):
    def test_text_keeps_article_and_drops_noise(self):
        text = extract_text(ARTICLE_HTML)
        self.assertIn("第一段正文", text)
        self.assertIn("第二段", text)
        self.assertNotIn("首页", text)
        self.assertNotIn("页脚版权", text)

    def test_markdown_structure(self):
        markdown = to_markdown(ARTICLE_HTML, "https://example.com/post/1")
        self.assertIn("# 正文标题", markdown)
        self.assertIn("[站内链接](https://example.com/detail/1)", markdown)
        self.assertIn("**加粗**", markdown)
        self.assertIn("- 条目一", markdown)
        self.assertIn("```", markdown)
        self.assertIn("| 列 A | 列 B |", markdown)
        self.assertIn("| --- | --- |", markdown)

    def test_page_content_pair(self):
        text, markdown = page_content(ARTICLE_HTML, base_url="https://example.com/")
        self.assertIn("第一段正文", text)
        self.assertTrue(markdown.startswith("# 正文标题") or "# 正文标题" in markdown)

    def test_min_chars_fallbacks(self):
        html = '<html><body><article>短</article></body></html>'
        self.assertEqual(extract_text(html, min_chars=10), "短")


class SitemapParseTest(unittest.TestCase):
    def test_urlset(self):
        pages, children = parse(SITEMAP_XML)
        self.assertEqual([loc for loc, _ in pages],
                         ["https://example.com/post/1", "https://example.com/post/2",
                          "https://example.com/tag/skip"])
        self.assertEqual(pages[0][1], "2026-11-01")
        self.assertEqual(children, [])

    def test_sitemapindex(self):
        pages, children = parse(INDEX_XML)
        self.assertEqual(children, ["https://example.com/sitemap-a.xml"])
        self.assertEqual(pages, [])

    def test_gzip_and_encoding(self):
        raw = gzip.compress(SITEMAP_XML.encode("utf-8"))
        self.assertIn("<urlset", decode(raw))
        self.assertIn("post/1", decode(SITEMAP_XML.encode("gbk")))

    def test_bad_xml(self):
        with self.assertRaises(SitemapError):
            parse("<urlset><url>")
        with self.assertRaises(SitemapError):
            parse("<html></html>")

    def test_matches(self):
        self.assertTrue(matches("https://x.com/post/1", include="/post/"))
        self.assertFalse(matches("https://x.com/tag/1", include="/post/"))
        self.assertFalse(matches("https://x.com/tag/1", exclude="/tag/"))
        self.assertTrue(matches("https://x.com/tag/1", include="/tag", exclude="/skip"))

    def test_collect_follows_index_and_filters(self):
        payload = {
            "https://example.com/sitemap.xml": INDEX_XML.encode("utf-8"),
            "https://example.com/sitemap-a.xml": SITEMAP_XML.encode("utf-8"),
        }
        pages = collect(lambda url: payload[url], "https://example.com/sitemap.xml",
                        max_urls=10, include="/post/")
        self.assertEqual(pages, ["https://example.com/post/1",
                                 "https://example.com/post/2"])

    def test_collect_respects_max_urls_and_follow_index(self):
        payload = {
            "https://example.com/sitemap.xml": INDEX_XML.encode("utf-8"),
            "https://example.com/sitemap-a.xml": SITEMAP_XML.encode("utf-8"),
        }
        limited = collect(lambda url: payload[url], "https://example.com/sitemap.xml",
                          max_urls=1)
        self.assertEqual(limited, ["https://example.com/post/1"])
        no_follow = collect(lambda url: payload[url], "https://example.com/sitemap.xml",
                            follow_index=False)
        self.assertEqual(no_follow, [])

    def test_collect_survives_fetch_error(self):
        def boom(url):
            raise OSError("连接被重置")

        self.assertEqual(collect(boom, "https://example.com/sitemap.xml"), [])

    def test_collect_accepts_fetcher_tuple(self):
        # Fetcher.get_bytes 返回 (正文, Content-Type, 最终地址)，不能让上层踩坑
        payload = {
            "https://example.com/sitemap.xml": (
                SITEMAP_XML.encode("utf-8"), "application/xml", "https://example.com/sitemap.xml"
            )
        }
        pages = collect(lambda url: payload[url], "https://example.com/sitemap.xml",
                        max_urls=10, include="/post/")
        self.assertEqual(len(pages), 2)


class SiteRuleTest(unittest.TestCase):
    def test_sitemap_and_extract_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(
                yaml.safe_dump({
                    "defaults": {"delay": 0},
                    "sites": {"demo": {
                        "name": "演示",
                        "start_urls": ["https://example.com/"],
                        "output": "data/demo",
                        "list": {"container": "article",
                                 "fields": {"title": "h1"}},
                        "sitemap": {"url": "https://example.com/sitemap.xml",
                                    "max_urls": 5, "include": "/post/"},
                        "extract": {"markdown": False, "min_chars": 50},
                    }},
                }, allow_unicode=True),
                encoding="utf-8",
            )
            config = load_config(path)
        site = config.sites["demo"]
        self.assertEqual(site.sitemap.url, "https://example.com/sitemap.xml")
        self.assertEqual(site.sitemap.max_urls, 5)
        self.assertEqual(site.sitemap.include, "/post/")
        self.assertTrue(site.extract.main)
        self.assertFalse(site.extract.markdown)
        self.assertEqual(site.extract.min_chars, 50)
        # markdown 关掉时只多一列 _text
        self.assertIn("_text", site.field_names)
        self.assertNotIn("_markdown", site.field_names)

    def test_bad_sitemap_url(self):
        with self.assertRaises(ConfigError):
            SitemapRule.parse({"url": "example.com/sitemap.xml"}, "sites.demo.sitemap")

    def test_sitemap_rejected_for_json_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(
                yaml.safe_dump({
                    "defaults": {"delay": 0},
                    "sites": {"demo": {
                        "name": "演示",
                        "start_urls": ["https://example.com/api"],
                        "output": "data/demo",
                        "source": "json",
                        "list": {"container": "data.items",
                                 "fields": {"title": "title"}},
                        "sitemap": "https://example.com/sitemap.xml",
                    }},
                }, allow_unicode=True),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_config(path)

    def test_extract_rule_defaults(self):
        rule = ExtractRule.parse(True, "sites.demo.extract")
        self.assertTrue(rule.main)
        self.assertTrue(rule.markdown)
        self.assertEqual(rule.min_chars, 200)

    def test_sitemap_site_needs_no_start_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(
                yaml.safe_dump({
                    "defaults": {"delay": 0},
                    "sites": {"demo": {
                        "name": "演示",
                        "output": "data/demo",
                        "list": {"container": "article",
                                 "fields": {"title": "h1"}},
                        "sitemap": {"url": "https://example.com/sitemap.xml"},
                    }},
                }, allow_unicode=True),
                encoding="utf-8",
            )
            config = load_config(path)
        self.assertEqual(config.sites["demo"].start_urls, [])


class CliFlagsTest(unittest.TestCase):
    def test_run_accepts_sitemap_and_extract(self):
        from crawler.cli import build_parser

        args = build_parser().parse_args([
            "run", "demo",
            "--sitemap", "https://example.com/sitemap.xml",
            "--extract",
        ])
        self.assertEqual(args.sitemap, "https://example.com/sitemap.xml")
        self.assertTrue(args.extract)


class SitemapSpiderTest(unittest.TestCase):
    """sitemap 模式：每个 URL 当一页抽条目，正文写进 _text / _markdown。"""

    def _page(self, title: str) -> str:
        return (f"<html><body><article><h1>{title}</h1>"
                f"<p>{title} 的正文内容，长度足够通过 min_chars 检查，"
                f"用来验证正文与 Markdown 两列会写出来。</p></article></body></html>")

    def test_sitemap_mode_collects_items_with_content(self):
        pages = {
            "https://example.com/post/1": self._page("第一篇"),
            "https://example.com/post/2": self._page("第二篇"),
        }

        class FakeFetcher:
            def get(self, url):
                return SimpleNamespace(text=pages[url], url=url)

            def get_bytes(self, url, *, max_size=None):
                return SITEMAP_XML.encode("utf-8")

        site = _site(
            list_rule=ListRule(container="article", fields={
                "title": FieldRule(selector="h1"),
            }),
            sitemap=SitemapRule(url="https://example.com/sitemap.xml",
                                max_urls=10, include="/post/"),
            extract=ExtractRule(min_chars=20),
        )
        collected = []
        spider = Spider(site, FakeFetcher(), collected.append, logger=_logger())
        stats = spider.run()

        self.assertEqual(len(collected), 2)
        self.assertEqual(stats.pages, 2)
        self.assertIn("_text", site.field_names)
        self.assertIn("_markdown", site.field_names)
        for item in collected:
            self.assertIn("_text", item)
            self.assertIn("_markdown", item)
            self.assertIn(item["title"], item["_text"])
        self.assertIn("# 第一篇", collected[0]["_markdown"])

    def test_sitemap_mode_stops_at_max_urls(self):
        pages = {f"https://example.com/post/{i}": self._page(f"第{i}篇")
                 for i in (1, 2)}
        pages["https://example.com/tag/skip"] = self._page("标签页")

        class FakeFetcher:
            def get(self, url):
                return SimpleNamespace(text=pages[url], url=url)

            def get_bytes(self, url, *, max_size=None):
                return SITEMAP_XML.encode("utf-8")

        site = _site(
            list_rule=ListRule(container="article", fields={
                "title": FieldRule(selector="h1"),
            }),
            sitemap=SitemapRule(url="https://example.com/sitemap.xml", max_urls=1),
        )
        collected = []
        Spider(site, FakeFetcher(), collected.append, logger=_logger()).run()
        self.assertEqual(len(collected), 1)


class DetailContentTest(unittest.TestCase):
    def test_detail_page_content_goes_to_columns(self):
        list_html = ('<html><body><div class="item">'
                     '<a class="link" href="/post/1">第一篇</a></div></body></html>')
        detail_html = ('<html><body><article><h1>详情标题</h1>'
                       '<p>详情页正文内容，同样要足够长，确保正文与 Markdown 都会生成。</p>'
                       '</article></body></html>')

        class FakeFetcher:
            def get(self, url):
                text = list_html if url.endswith("/") else detail_html
                return SimpleNamespace(text=text, url=url)

        site = _site(
            list_rule=ListRule(container="div.item", fields={
                "title": FieldRule(selector="a.link"),
                "link": FieldRule(selector="a.link", attr="href"),
            }),
            detail=__import__("crawler.config", fromlist=["DetailRule"]).DetailRule(
                url_from="link", fields={"body": FieldRule(selector="article p")}
            ),
            extract=ExtractRule(min_chars=20),
        )
        collected = []
        Spider(site, FakeFetcher(), collected.append, logger=_logger()).run()
        self.assertEqual(len(collected), 1)
        item = collected[0]
        self.assertEqual(item["body"], "详情页正文内容，同样要足够长，确保正文与 Markdown 都会生成。")
        self.assertIn("详情页正文内容", item["_text"])
        self.assertIn("# 详情标题", item["_markdown"])


if __name__ == "__main__":
    unittest.main()

"""网址一键抓的纯函数测试：key、站点字典与配置校验。"""

import unittest

from crawler.autodetect import Candidate
from crawler.ui.quick_crawl import (
    build_site_dict,
    make_quick_key,
    normalize_url,
    site_config_from_dict,
)


def _candidate() -> Candidate:
    return Candidate(
        container="div.item",
        fields={
            "title": "h2",
            "link": {"selector": "a.detail", "attr": "href"},
            "price": '[class*="price"]',
        },
        item_count=10,
        samples=[{"title": "样例", "link": "https://example.com/1"}],
    )


class QuickCrawlHelperTest(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(
            normalize_url(" https://example.com/list "),
            "https://example.com/list",
        )
        self.assertEqual(normalize_url("http://example.com"), "http://example.com")
        self.assertEqual(normalize_url("example.com/list"), "")
        self.assertEqual(normalize_url(""), "")

    def test_make_quick_key_is_valid_and_unique(self):
        key = make_quick_key("127.0.0.1:8000", set())
        self.assertRegex(key, r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
        self.assertTrue(key.startswith("quick_"))

        second = make_quick_key("127.0.0.1:8000", {key})
        self.assertNotEqual(second, key)
        self.assertRegex(second, r"^[A-Za-z][A-Za-z0-9_]{0,31}$")

        long_key = make_quick_key("a" * 80, set())
        self.assertLessEqual(len(long_key), 32)
        self.assertRegex(long_key, r"^[A-Za-z][A-Za-z0-9_]{0,31}$")

        empty_key = make_quick_key("", set())
        self.assertTrue(empty_key.startswith("quick"))

    def test_build_site_dict(self):
        site = build_site_dict(
            key="quick_example_com",
            url="https://example.com/list",
            title="示例列表",
            candidate=_candidate(),
            next_selector="a.next",
            pages=2,
            render=False,
        )

        self.assertEqual(site["name"], "示例列表")
        self.assertEqual(site["start_urls"], ["https://example.com/list"])
        self.assertEqual(site["list"]["container"], "div.item")
        self.assertEqual(site["list"]["fields"]["link"]["attr"], "href")
        self.assertEqual(site["unique_by"], ["link"])
        self.assertEqual(site["max_pages"], 2)
        self.assertEqual(site["next"], {"selector": "a.next", "attr": "href"})
        self.assertEqual(site["output"], "data/quick_example_com")
        self.assertNotIn("render", site)

    def test_build_site_dict_without_link_or_next(self):
        candidate = Candidate(
            container="div.item",
            fields={"title": "h2"},
            item_count=3,
        )
        site = build_site_dict(
            key="quick_site",
            url="https://example.com/",
            title="",
            candidate=candidate,
            next_selector=None,
            pages=1,
            render=True,
        )

        self.assertEqual(site["name"], "example.com")
        self.assertEqual(site["unique_by"], ["title"])
        self.assertNotIn("next", site)
        self.assertTrue(site["render"])

    def test_site_config_from_dict_validates_and_builds_fields(self):
        site = build_site_dict(
            key="quick_example_com",
            url="https://example.com/list",
            title="示例列表",
            candidate=_candidate(),
            next_selector="a.next",
            pages=3,
            render=False,
        )
        config = site_config_from_dict("quick_example_com", site, {})

        self.assertEqual(config.key, "quick_example_com")
        self.assertEqual(config.field_names, ["title", "link", "price"])
        self.assertEqual(config.unique_by, ["link"])
        self.assertEqual(config.max_pages, 3)
        self.assertTrue(config.next_rule is not None)
        self.assertEqual(config.next_rule.selector, "a.next")


if __name__ == "__main__":
    unittest.main()

"""一句话智能搜索测试：站点别名识别 + 口语剥离，不联网。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from crawler.config import load_config
from crawler.smart_search import available_names, parse_smart_query

SITES_YAML = """
sites:
  bili:
    name: B站搜索
    aliases: [bilibili, 哔哩哔哩, b站, 小破站]
    start_urls: ["https://example.com/search?keyword={keyword}"]
    list:
      container: "div"
      fields:
        x: "span"
  bili_comments:
    name: B站评论
    aliases: [b站评论, 评论]
    start_urls: ["https://example.com/comments"]
    list:
      container: "div"
      fields:
        x: "span"
"""


class SmartSearchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = Path(self._tmp.name) / "sites.yaml"
        path.write_text(SITES_YAML, encoding="utf-8")
        self.sites = load_config(path).sites

    def test_site_alias_and_keyword(self):
        query = parse_smart_query("B站 猫", self.sites)
        self.assertEqual(query.site_key, "bili")
        self.assertEqual(query.keyword, "猫")

    def test_colloquial_sentence_is_cleaned(self):
        query = parse_smart_query("帮我在b站搜一下猫的视频", self.sites)
        self.assertEqual(query.site_key, "bili")
        self.assertEqual(query.keyword, "猫")

    def test_full_width_alias_is_normalized(self):
        query = parse_smart_query("Ｂ站 猫", self.sites)
        self.assertEqual(query.site_key, "bili")
        self.assertEqual(query.keyword, "猫")

    def test_longest_alias_wins(self):
        query = parse_smart_query("b站评论", self.sites)
        self.assertEqual(query.site_key, "bili_comments")
        self.assertEqual(query.keyword, "")

    def test_unknown_site_keeps_keyword(self):
        query = parse_smart_query("猫", self.sites)
        self.assertIsNone(query.site_key)
        self.assertEqual(query.keyword, "猫")

    def test_empty_text(self):
        query = parse_smart_query("   ", self.sites)
        self.assertIsNone(query.site_key)
        self.assertEqual(query.keyword, "")

    def test_available_names_lists_aliases(self):
        names = available_names(self.sites, limit=5)
        self.assertIn("bilibili", names)
        self.assertIn("b站评论", names)


if __name__ == "__main__":
    unittest.main()

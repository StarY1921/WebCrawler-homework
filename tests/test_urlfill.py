"""URL 占位符替换：顺序、编码与变量合并。"""

from __future__ import annotations

import unittest

from crawler.urlfill import fill_url, merge_variables


class FillUrlTest(unittest.TestCase):
    def test_keyword_is_encoded(self):
        url = fill_url("https://example.com/s?k={keyword}", keyword="猫 狗")
        self.assertEqual(url, "https://example.com/s?k=%E7%8C%AB+%E7%8B%97")

    def test_page(self):
        self.assertEqual(
            fill_url("https://example.com/list?p={page}", page=2),
            "https://example.com/list?p=2",
        )

    def test_variables(self):
        url = fill_url(
            "https://example.com/x?oid={oid}&root={root}",
            variables={"oid": "BV1", "root": "42"},
        )
        self.assertEqual(url, "https://example.com/x?oid=BV1&root=42")

    def test_order_keyword_then_variables_then_page(self):
        url = fill_url(
            "https://example.com/x?k={keyword}&oid={oid}&p={page}",
            keyword="a",
            variables={"oid": "9"},
            page=3,
        )
        self.assertEqual(url, "https://example.com/x?k=a&oid=9&p=3")

    def test_missing_placeholder_untouched(self):
        url = "https://example.com/x?oid={oid}"
        self.assertEqual(fill_url(url, keyword="猫"), url)

    def test_none_means_skip(self):
        url = "https://example.com/x?k={keyword}&p={page}"
        self.assertEqual(fill_url(url), url)


class MergeVariablesTest(unittest.TestCase):
    def test_override(self):
        merged = merge_variables({"oid": "1", "root": "2"}, {"oid": "9"})
        self.assertEqual(merged, {"oid": "9", "root": "2"})

    def test_empty_override_keeps_default(self):
        merged = merge_variables({"oid": "1"}, {"oid": "  "})
        self.assertEqual(merged, {"oid": "1"})

    def test_none(self):
        self.assertEqual(merge_variables(None, None), {})


if __name__ == "__main__":
    unittest.main()

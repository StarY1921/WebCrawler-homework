"""站点 llm: 配置的解析与校验测试（离线）。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from crawler.config import ConfigError, load_config

BASE = """
defaults:
  max_pages: 1
sites:
  demo:
    start_urls: ["http://example.test/"]
    output: "data/demo"
    list:
      container: "li"
      fields:
        title: "h2"
{llm}
"""


def _load(llm: str, unique_by: str = ""):
    unique = f"    unique_by: {unique_by}\n" if unique_by else ""
    text = BASE.format(llm=llm).replace(
        '    list:\n', unique + '    list:\n'
    )
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.yaml"
        path.write_text(text, encoding="utf-8")
        return load_config(path).get("demo")


class LlmSiteConfigTest(unittest.TestCase):
    def test_extract_fields_become_output_columns(self):
        site = _load(
            "    llm:\n"
            "      allow_content: true\n"
            "      extract:\n"
            "        fields:\n"
            "          company: 公司\n"
            "          salary: 薪资\n"
        )
        self.assertIsNotNone(site.llm)
        self.assertTrue(site.llm.allow_content)
        self.assertEqual(site.llm_output_fields, ["company", "salary"])
        self.assertIn("company", site.field_names)
        self.assertIn("salary", site.field_names)

    def test_classify_and_score_fields_are_added(self):
        site = _load(
            "    llm:\n"
            "      classify:\n"
            "        field: category\n"
            "        labels: [招聘, 新闻]\n"
            "        target: 招聘\n"
            "      score:\n"
            "        field: relevance\n"
            "        query: java\n"
            "        threshold: 0.6\n"
        )
        self.assertEqual(site.llm_output_fields, ["category", "relevance"])
        self.assertIn("category", site.field_names)
        self.assertIn("relevance", site.field_names)

    def test_unique_by_cannot_use_llm_field(self):
        with self.assertRaises(ConfigError) as ctx:
            _load(
                "    llm:\n"
                "      extract:\n"
                "        fields:\n"
                "          company: 公司\n",
                unique_by='["company"]',
            )
        self.assertIn("LLM 输出字段", str(ctx.exception))

    def test_invalid_field_type_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            _load(
                "    llm:\n"
                "      extract:\n"
                "        fields:\n"
                "          company: {description: 公司, type: money}\n"
            )
        self.assertIn("type", str(ctx.exception))

    def test_target_must_be_in_labels(self):
        with self.assertRaises(ConfigError) as ctx:
            _load(
                "    llm:\n"
                "      classify:\n"
                "        labels: [招聘]\n"
                "        target: 新闻\n"
            )
        self.assertIn("target", str(ctx.exception))

    def test_disabled_empty_block_is_allowed(self):
        site = _load("    llm:\n      enabled: false\n")
        self.assertIsNotNone(site.llm)
        self.assertFalse(site.llm.enabled)

    def test_unknown_key_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            _load("    llm:\n      prompt: 自定义\n")
        self.assertIn("不支持的配置项", str(ctx.exception))

    def test_duplicate_output_field_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            _load(
                "    llm:\n"
                "      extract:\n"
                "        fields:\n"
                "          category: 分类\n"
                "      classify:\n"
                "        field: category\n"
                "        labels: [招聘]\n"
            )
        self.assertIn("重名", str(ctx.exception))

    def test_list_style_fields(self):
        site = _load(
            "    llm:\n"
            "      extract:\n"
            "        fields:\n"
            "          - name: company\n"
            "            description: 公司\n"
            "            type: string\n"
        )
        self.assertEqual(site.llm.extract.fields[0].name, "company")
        self.assertEqual(site.llm.extract.fields[0].type, "string")


if __name__ == "__main__":
    unittest.main()
